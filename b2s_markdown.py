"""Markdown-first lecture authoring and isolated, revisioned Pandoc/Quarto builds.

No provider requests are made by this module. Markdown is the editable source;
generated files are snapshots and never overwrite the source or old exports.
Render only trusted local material. Code cells are not executed by the renderer.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import unquote, urlsplit

FORMATS = {"pptx": ".pptx", "pptx-libreoffice": ".pptx", "beamer": ".pdf", "revealjs": ".html"}
ENGINES = ("pandoc", "quarto")
READER = "markdown+fenced_divs+tex_math_dollars-raw_html-raw_tex-raw_attribute"
MAX_BYTES = 2_000_000
MAX_SLIDES = 150
MAX_ASSET_BYTES = 35_000_000


def engine_path(name):
    # Match the existing reader's private Pandoc fallback on Ubuntu 22.04;
    # desktop launchers may not add their virtual environment to PATH.
    if name=="pandoc" and sys.prefix!=sys.base_prefix:
        private=(Path(sys.prefix)/"Scripts"/"pandoc.exe" if os.name=="nt" else Path(sys.prefix)/"bin"/"pandoc")
        if private.is_file() and os.access(private,os.X_OK):
            return str(private)
    return shutil.which(name)


def available():
    return {name: engine_path(name) for name in ("pandoc", "quarto", "pdflatex", "xelatex", "tectonic", "soffice")}


def _run(args, cwd, text=None, timeout=180):
    result = subprocess.run([str(a) for a in args], cwd=cwd, input=text,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace", timeout=timeout)
    if result.returncode:
        raise RuntimeError(f"{Path(str(args[0])).name} failed ({result.returncode}):\n"
                           + (result.stderr + "\n" + result.stdout)[-8000:])
    return result.stdout, result.stderr


def _tool(name):
    path = engine_path(name)
    if not path:
        raise RuntimeError(f"{name} is not installed or is not on PATH. See docs/markdown-studio.md.")
    return path


def atomic_text(path, contents, *, expected=None, new=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if expected is not None and (not path.is_file() or sha256(path.read_bytes()).hexdigest() != expected):
        raise ValueError("The file changed on disk. Reopen it or use Save As.")
    if new and path.exists():
        raise FileExistsError(path)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as output:
        output.write(contents)
        tmp = Path(output.name)
    try:
        if new:
            os.link(tmp, path)
        else:
            os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return path


def plain_md(value):
    """Preserve literal imported text rather than treating it as executable markup."""
    return re.sub(r"([\\`*_{}\[\]<>#$|!:])", r"\\\1", str(value)).strip()


def _slide(title, body, notes, asset=None, math=None):
    result = ["## " + plain_md(title), "", plain_md(body), ""]
    if asset:
        result += [f"![]({asset}){{width=72%}}", ""]
    if math:
        # The original editable math is retained; display math is verified at build.
        result += ["$$", math, "$$", ""]
    result += ["::: notes", plain_md(notes), ":::", ""]
    return "\n".join(result)


def seed_course(project, number, destination):
    """Create a NEW independent Markdown lecture from existing draft/agent work."""
    number = int(number)
    if not 1 <= number <= len(project.outline["lessons"]):
        raise ValueError("Select a valid course lecture.")
    blocks = project.range_info(number)
    lesson = project.outline["lessons"][number-1]
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=f"lecture-{number:03}-", dir=destination))
    rows = []
    if project.is_approved():
        from b2s_agents import Team
        team = Team(project.root, project.approved(verify_source=True), number)
        if all(k in team.results for k in ("slides", "notes", "visuals")):
            from b2s_figures import catalog, checked_path
            images = catalog(team.blocks)
            for index, row in enumerate(team.board()["slides"], 1):
                asset = math = None
                ref = row.get("visual")
                if ref in images:
                    original, data = checked_path(project.source.parent, images[ref])
                    ext = original.suffix.lower()
                    asset = f"figures/slide-{index:03}{ext}"
                    (folder/"figures").mkdir(exist_ok=True)
                    (folder/asset).write_bytes(data)
                elif ref in team.visuals:
                    math = team.visuals[ref].get("equation")
                math = row.get("equation") or math
                # Complex visual arrangements stay in the legacy slide board.
                citation = "; ".join(f"{team.blocks[k]['file']} pp./lines {team.blocks[k]['start']}–{team.blocks[k]['end']}"
                                     for k in row["source_ids"] if k in team.blocks)
                rows.append(_slide(row["title"], row["body"], row["notes"]+"\n\nSource: "+citation, asset, math))
    if not rows:
        # A compact, editable outline seed, not a fabricated AI lecture.
        for objective in lesson["objectives"]:
            rows.append(_slide(objective, "Develop this objective using the source passages.",
                               "Review the source before teaching."))
        passages = "\n\n".join(f"{b.file}, pp./lines {b.start}–{b.end}: {b.text}" for b in blocks)
        atomic_text(folder/"source-passages.md", passages, new=True)
        rows.append(_slide("Source review", "Open source-passages.md and revise the lecture.",
                           f"Source: {project.source.name}. This outline seed requires instructor editing."))
    title = "---\ntitle: " + json.dumps(lesson["title"], ensure_ascii=False) + "\n---\n\n"
    atomic_text(folder/"lecture.md", title+"\n".join(rows), new=True)
    atomic_text(folder/"provenance.json", json.dumps({"project":str(project.root), "lesson":number,
        "source_hash":project.outline["source_hash"], "source_ids":[b.id for b in blocks]},indent=2),new=True)
    return folder/"lecture.md"


def import_research(run, destination):
    """Copy the current independent research plan to a new Markdown draft."""
    from b2s_research_pipeline import read_json
    from b2s_math_ocr import safe_latex
    from b2s_pdf import display_pdf_text
    plan = read_json(run.artifact("plan"))
    reviews = run.math_reviews()
    provenance = []
    folder = Path(destination).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="research-markdown-", dir=folder))
    (folder/"figures").mkdir()
    rows = []
    for index, row in enumerate(plan["slides"], 1):
        equation = row.get("equation") or {}
        review = reviews.get(equation.get("path"), {})
        # Only a reviewed snapshot matching the CURRENT crop/review becomes editable math.
        latex = None
        if (review.get("status") == "approved" and equation.get("reviewed_latex") == review.get("latex")):
            latex = safe_latex(review["latex"])
        notes = row["notes"]
        if not latex and equation.get("reviewed_latex"):
            notes = notes.replace("\nReviewed LaTeX: " + equation["reviewed_latex"], "")
        parts = [_slide(display_pdf_text(row["title"]), display_pdf_text(row["body"]),
                        display_pdf_text(notes+"\n\nSource: "+plan["source"]+f", PDF page {row['page']}."), math=latex)]
        for kind in ("figure","equation"):
            if row.get(kind):
                src = (run.directory/row[kind]["path"]).resolve(strict=True)
                if not src.is_relative_to(run.directory):
                    raise ValueError("Research asset outside its run.")
                rel = f"figures/{index:03}-{kind}.png"
                shutil.copyfile(src, folder/rel)
                if kind == "equation":
                    provenance.append({"slide": index, "page": row["page"], "box": equation["box"],
                                       "source_crop": rel, "latex": latex, "status": "approved" if latex else "crop"})
                if kind != "equation" or not latex:
                    parts[0] = parts[0].replace("::: notes", f"![Review the {kind} crop]({rel}){{width=65%}}\n\n::: notes",1)
        rows.append(parts[0])
    atomic_text(folder/"equation-provenance.json", json.dumps({"source_sha256": run.manifest["sha256"],
                "equations": provenance}, indent=2, ensure_ascii=False), new=True)
    return atomic_text(folder/"lecture.md", "\n".join(rows),new=True)


def _nodes(value):
    if isinstance(value, dict):
        if "t" in value:
            yield value
        for v in value.values():
            yield from _nodes(v)
    elif isinstance(value, list):
        for v in value:
            yield from _nodes(v)


def _asset(root, url):
    parsed = urlsplit(url)
    name = unquote(parsed.path)
    relative = Path(name)
    if (parsed.scheme or parsed.netloc or parsed.query or parsed.fragment or relative.is_absolute()
            or ".." in relative.parts or relative.suffix.lower() not in (".png",".jpg",".jpeg")
            or "\\" in name or not relative.parts):
        raise ValueError("Use a local PNG/JPEG below the Markdown folder: "+url)
    path = (root/relative).resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file() or path.stat().st_size > MAX_ASSET_BYTES:
        raise ValueError("Image missing, too large, or outside the Markdown folder: "+url)
    return path, relative


def inspect(source, contents=None):
    source = Path(source).resolve()
    if contents is None:
        if source.stat().st_size > MAX_BYTES:
            raise ValueError("Split long source into independent lecture files.")
        contents = source.read_text(encoding="utf-8")
    if len(contents.encode("utf-8")) > MAX_BYTES:
        raise ValueError("Split long source into independent lecture files.")
    output, diagnostics = _run([_tool("pandoc"), "--from="+READER, "--to=json", "--sandbox"],
                               source.parent, contents, timeout=30)
    ast = json.loads(output)
    skipped = sorted(set(ast["meta"])-{"title","subtitle","author","date"})
    ast["meta"] = {k:v for k,v in ast["meta"].items() if k not in skipped}
    headings=[]; images={}; equations=0; notes=0
    for node in _nodes(ast):
        kind, c = node["t"], node.get("c")
        if kind == "Header" and c[0] in (1,2):
            headings.append(" ".join(n["c"] for n in _nodes(c[2]) if n["t"]=="Str"))
        elif kind == "Image":
            url = c[2][0]
            path, relative = _asset(source.parent, url)
            images[relative.as_posix()] = path
            c[2][0] = relative.as_posix()
        elif kind == "Math":
            equations += 1
            if re.search(r"\\(?:input|include|write|openout|read|catcode|csname|usepackage|directlua|special|immediate|def|let|newcommand|usefont|documentclass)\b", c[1], re.I):
                raise ValueError("Unsupported TeX command in math; use ordinary LaTeX notation.")
        elif kind == "Div" and "notes" in c[0][1]:
            notes += 1
        elif kind in ("RawBlock","RawInline"):
            raise ValueError("Raw HTML/TeX is not supported in portable lecture source.")
        elif kind == "CodeBlock":
            # Normalize attributes to plain highlighted code; Quarto never executes cells.
            c[0][2] = []
            c[0][1] = [v for v in c[0][1] if re.fullmatch(r"[A-Za-z0-9_+-]+",v)]
    if not headings or len(headings) > MAX_SLIDES:
        raise ValueError(f"Use 1–{MAX_SLIDES} slide headings (##).")
    return ast, images, dict(headings=headings, equations=equations, notes=notes,
                            images=len(images), ignored_metadata=skipped, diagnostics=diagnostics)


def build(source, destination, engine="pandoc", format="pptx", pdf_engine="pdflatex",
          theme="Madrid", reference=None, preview=True):
    if engine not in ENGINES or format not in FORMATS or pdf_engine not in ("pdflatex","xelatex","tectonic"):
        raise ValueError("Unsupported renderer or format.")
    if theme not in ("Madrid","default","Boadilla","metropolis"):
        raise ValueError("Choose a supported Beamer theme.")
    typeset = format == "pptx-libreoffice"
    target_format = "pptx" if typeset else format
    if typeset and engine != "pandoc":
        raise ValueError("LibreOffice typeset PPTX uses the Pandoc engine.")
    source = Path(source).resolve(strict=True)
    if source.suffix.lower() not in (".md",".markdown",".qmd"):
        raise ValueError("Choose a Markdown (.md/.qmd) lecture.")
    if source.stat().st_size > MAX_BYTES:
        raise ValueError("Split long source into independent lecture files.")
    contents = source.read_text(encoding="utf-8")
    ast, assets, stats = inspect(source,contents)
    print(f"Validated {len(stats['headings'])} headings, {stats['equations']} math expressions, "
          f"{stats['images']} figures, {stats['notes']} notes blocks.", flush=True)
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    revision = Path(tempfile.mkdtemp(prefix=f"{source.stem}-{engine}-{format}-",dir=destination))
    # Isolate the converter from any surrounding Quarto project, extensions and filters.
    log = []
    with tempfile.TemporaryDirectory(prefix="b2s-markdown-") as temp:
        work=Path(temp)
        asset_hashes={}
        for rel,path in assets.items():
            target=work/rel
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(path,target)
            asset_hashes[rel]=sha256(target.read_bytes()).hexdigest()
        if reference:
            reference=Path(reference).resolve(strict=True)
            if reference.suffix.lower()!=".pptx":
                raise ValueError("Choose a PowerPoint reference template.")
            shutil.copyfile(reference,work/"reference.pptx")
        if typeset:
            from b2s_typeset_math import typeset_display_math
            ast,math_stats=typeset_display_math(ast,work,engine_path("pdflatex"))
            stats.update(math_stats)
            log.append("LibreOffice typeset math: "+json.dumps(math_stats))
        file="lecture"+FORMATS[format]
        if engine=="pandoc":
            args=[_tool("pandoc"),"--from=json","--to="+target_format,"--slide-level=2","--standalone","-o",file]
            if format=="beamer":
                _tool(pdf_engine)
                args += ["-V","aspectratio=169","-V",f"theme={theme}","--pdf-engine="+pdf_engine]
                if pdf_engine != "tectonic":args+=["--pdf-engine-opt=-no-shell-escape"]
            if target_format=="pptx" and reference:args+=["--reference-doc=reference.pptx"]
            if format=="revealjs":args+=["--embed-resources","--mathjax"]
            out,err=_run(args,work,json.dumps(ast),timeout=240)
        else:
            # Re-serialize the allowlisted AST before applying Book2Slides options.
            # No user-supplied filters, project hooks or execution settings are inherited.
            cleaned,_=_run([_tool("pandoc"),"--from=json","--to=markdown","--standalone","--wrap=none"],
                           work,json.dumps(ast),timeout=30)
            (work/"lecture.qmd").write_text(cleaned,encoding="utf-8")
            args=[_tool("quarto"),"render","lecture.qmd","--to",format,"--no-execute","--output",file,
                  "--slide-level=2"]
            if format=="beamer":
                _tool(pdf_engine)
                args+=["-V","aspectratio=169","-V",f"theme={theme}","--pdf-engine",pdf_engine]
                if pdf_engine!="tectonic":args+=["--pdf-engine-opt=-no-shell-escape"]
            elif format=="pptx" and reference:args+=["--reference-doc","reference.pptx"]
            elif format=="revealjs":args+=["--embed-resources"]
            out,err=_run(args,work,timeout=240)
        log.append(out+err)
        artifact=work/file
        if not artifact.is_file() or not artifact.stat().st_size:
            raise RuntimeError("Renderer did not produce an output.")
        if target_format=="pptx":
            from b2s_pptx_math import add_fallbacks
            compatibility=add_fallbacks(artifact)
            stats.update(compatibility)
            log.append("Office Math compatibility: "+json.dumps(compatibility))
        shutil.copyfile(artifact,revision/file)
        # Preserve the standalone Beamer source as an additional editable output.
        if format=="beamer":
            args=[_tool("pandoc"),"--from=json","--to=beamer","--standalone","--slide-level=2",
                  "-V","aspectratio=169","-V",f"theme={theme}","-o","lecture.tex"]
            _run(args,work,json.dumps(ast))
            shutil.copyfile(work/"lecture.tex",revision/"lecture.tex")
            for rel in assets:
                dst=revision/rel
                dst.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(work/rel,dst)
        # Convert PPTX locally for preview; do not substitute a different deck.
        preview_pdf = None
        if format=="beamer":
            preview_pdf=revision/file
        elif preview and target_format=="pptx" and (engine_path("soffice") or engine_path("libreoffice")):
            try:
                lo=engine_path("soffice") or engine_path("libreoffice")
                out,err=_run([lo,f"-env:UserInstallation={(work/'profile').as_uri()}","--headless",
                              "--convert-to","pdf","--outdir",str(revision),str(revision/file)], work,timeout=90)
                log.append(out+err)
                if (revision/"lecture.pdf").is_file():preview_pdf=revision/"lecture.pdf"
            except (RuntimeError,subprocess.TimeoutExpired) as exc:
                log.append("Preview unavailable: "+str(exc))
        previews=[]
        if preview and preview_pdf:
            from b2s_pdf import document, render_page
            with document(preview_pdf) as doc:
                count=len(doc)
            for index in range(1,count+1):
                path=revision/f"slide-{index:03}.png"
                path.write_bytes(render_page(preview_pdf,index,width=1280))
                previews.append(path.name)
    (revision/"source.md").write_text(contents,encoding="utf-8")
    (revision/"build.log").write_text("\n".join(log),encoding="utf-8")
    manifest={"schema":1, "source":str(source),"source_sha256":sha256(contents.encode()).hexdigest(),
              "created":datetime.now(timezone.utc).isoformat(),"engine":engine,"format":format,
              "artifact":file,"previews":previews,"statistics":stats,"asset_sha256":asset_hashes,
              "preview_pdf":preview_pdf.name if preview_pdf else None}
    # Last write is the completion marker. Failed and interrupted builds cannot appear successful.
    atomic_text(revision/"build.json",json.dumps(manifest,indent=2,ensure_ascii=False),new=True)
    return revision/"build.json"


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="command",required=True)
    sub.add_parser("doctor")
    render=sub.add_parser("build")
    render.add_argument("source",type=Path)
    render.add_argument("destination",type=Path)
    render.add_argument("--engine",choices=ENGINES,default="pandoc")
    render.add_argument("--format",choices=FORMATS,default="pptx")
    render.add_argument("--pdf-engine",choices=("pdflatex","xelatex","tectonic"),default="pdflatex")
    render.add_argument("--theme",choices=("Madrid","default","Boadilla","metropolis"),default="Madrid")
    render.add_argument("--reference",type=Path)
    render.add_argument("--no-preview",action="store_true")
    args=parser.parse_args(argv)
    if args.command=="doctor":
        print(json.dumps(available(),indent=2));return 0
    try:
        result=build(args.source,args.destination,args.engine,args.format,args.pdf_engine,args.theme,args.reference,
                     not args.no_preview)
        print("B2S_MARKDOWN_BUILD="+str(result),flush=True);return 0
    except (ValueError,OSError,RuntimeError,subprocess.TimeoutExpired) as exc:
        message="Build error: "+str(exc)
        try:
            args.destination.mkdir(parents=True,exist_ok=True)
            with tempfile.NamedTemporaryFile("w",dir=args.destination,prefix="failed-",suffix=".log",
                                             encoding="utf-8",delete=False) as log:
                log.write(message+"\n")
                print("Failure log: "+log.name,file=__import__("sys").stderr)
        except OSError:pass
        print(message,file=__import__("sys").stderr,flush=True);return 1


if __name__=="__main__":
    raise SystemExit(main())
