"""Offline, source-linked PDF research stages and optional local CPU math OCR."""
from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
import json
import shutil
import subprocess
import tempfile
import uuid

from b2s_pdf import document, engine, fingerprint, page_numbers, read_pdf, render_page, display_pdf_text

STAGES = ("extract", "visuals", "plan", "export", "preview")


def write_json(path, value):
    path = Path(path)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def shorten(value, maximum):
    value = " ".join(str(value).split())
    if len(value) > maximum:
        return (value[:maximum-1].rsplit(" ", 1)[0] or value[:maximum-1]) + "…"
    return value


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


class ResearchRun:
    """A run owns a new directory. Completed revisions remain available for review.

    Each stage can execute independently, including in a fresh Python process,
    once its prerequisite is complete. Rerunning a stage invalidates later stages
    in the active manifest without deleting their previous revision files.
    One writer per run is supported.
    """
    def __init__(self, directory):
        self.directory = Path(directory).resolve()
        self.manifest_path = self.directory / "run.json"
        self.manifest = read_json(self.manifest_path)
        if self.manifest.get("schema") != 1:
            raise ValueError("Unsupported research run format")

    def __repr__(self):
        return f"ResearchRun({self.directory.name!r})"

    @classmethod
    def create(cls, pdf, workspace, pages):
        pdf = Path(pdf).resolve(strict=True)
        with document(pdf) as doc:
            selected = page_numbers(pages, len(doc))
        workspace = Path(workspace).expanduser().resolve()
        workspace.mkdir(parents=True, exist_ok=True)
        directory = Path(tempfile.mkdtemp(prefix="research-", dir=workspace))
        manifest = {
            "schema": 1, "source": str(pdf), "sha256": fingerprint(pdf),
            "pages": selected, "stages": {},
        }
        if pdf.is_relative_to(workspace):
            # A self-contained example with a sibling PDF remains reopenable after moving.
            import os
            manifest["source_relative"] = os.path.relpath(pdf, directory)
        write_json(directory / "run.json", manifest)
        return cls(directory)

    @property
    def source_path(self):
        relative = self.manifest.get("source_relative")
        if relative:
            local = (self.directory / relative).resolve()
            if local.is_file():
                return local
        return Path(self.manifest["source"])

    def _reload(self):
        self.manifest = read_json(self.manifest_path)
        if not self.source_path.is_file():
            raise ValueError("The original PDF is unavailable. Restore it or start a new research run.")
        if fingerprint(self.source_path) != self.manifest["sha256"]:
            raise ValueError("The original PDF has changed. Start a new research run.")

    def artifact(self, stage):
        self._reload()
        entry = self.manifest["stages"].get(stage)
        if not entry:
            raise ValueError(f"Run the {stage} stage first.")
        return self.directory / entry["artifact"]

    def _revision(self, stage):
        path = self.directory / f"{STAGES.index(stage)+1:02d}-{stage}-{uuid.uuid4().hex[:12]}"
        path.mkdir()
        return path

    def _complete(self, stage, artifact, count):
        # Only commit after all outputs exist. Interrupted revisions never become current.
        previous = self.manifest["stages"]
        current = {s: previous[s] for s in STAGES[:STAGES.index(stage)] if s in previous}
        current[stage] = {
            "artifact": str(artifact.relative_to(self.directory)),
            "count": count, "completed": datetime.now(timezone.utc).isoformat(),
        }
        new = {**self.manifest, "stages": current}
        write_json(self.manifest_path, new)
        self.manifest = new
        print(f"{stage}: {count} item(s) · {artifact.name}")
        return artifact

    def extract(self):
        self._reload()
        source = self.source_path
        pages = ",".join(map(str, self.manifest["pages"]))
        blocks = [asdict(block) for block in read_pdf(source, pages)]
        output = self._revision("extract") / "blocks.json"
        write_json(output, {"source": source.name, "sha256": self.manifest["sha256"],
                            "pages": self.manifest["pages"], "blocks": blocks})
        return self._complete("extract", output, len(blocks))

    def visuals(self):
        extracted = read_json(self.artifact("extract"))
        folder = self._revision("visuals")
        source = self.source_path
        assets = []
        for page in extracted["pages"]:
            output = folder / f"page-{page:03}.png"
            output.write_bytes(render_page(source, page))
            assets.append({"kind": "Page", "page": page, "caption": f"Original PDF · p. {page}",
                           "path": str(output.relative_to(self.directory)), "box": None})
        for block in extracted["blocks"]:
            for i, candidate in enumerate(block["figures"], 1):
                location = candidate["pdf"]
                page, kind, box = location["page"], location["kind"], location["box"]
                output = folder / f"{block['id']}-{i:02}-{kind.lower()}.png"
                output.write_bytes(render_page(source, page, box))
                asset = {"kind": kind, "page": page, "box": box,
                         "caption": candidate["caption"], "source_id": block["id"],
                         "path": str(output.relative_to(self.directory)),
                         "review": "Verify region and notation against source" if kind == "Equation" else
                                   "Verify crop and caption against source"}
                if kind == "Equation":
                    with document(source) as doc:
                        asset["equation_text"] = display_pdf_text(doc[page-1].get_text(
                            "text", clip=engine().Rect(box)).strip())
                assets.append(asset)
        artifact = folder / "visuals.json"
        write_json(artifact, {"assets": assets})
        return self._complete("visuals", artifact, len(assets))

    def _math_assets(self):
        visuals = self.artifact("visuals")
        assets = {a["path"]: a for a in read_json(visuals)["assets"] if a["kind"] == "Equation"}
        record = visuals.parent / "math.json"
        state = read_json(record) if record.exists() else {"schema": 1, "equations": {}}
        if state.get("schema") != 1:
            raise ValueError("Unsupported math review format.")
        return visuals, assets, record, state

    def _math_crop(self, assets, path):
        asset = assets.get(path)
        if asset is None:
            raise ValueError("Select an equation crop from the active visuals revision.")
        crop = (self.directory / path).resolve()
        if not crop.is_relative_to(self.directory) or not crop.is_file():
            raise ValueError("Equation crop is unavailable.")
        return asset, crop, fingerprint(crop)

    def math_reviews(self):
        """Return only records matching the active crop bytes and source coordinates."""
        _, assets, _, state = self._math_assets()
        result = {}
        for path, item in state["equations"].items():
            if path in assets:
                asset, _, digest = self._math_crop(assets, path)
                if (item.get("crop_sha256") == digest and item.get("page") == asset["page"]
                        and item.get("box") == asset["box"]):
                    result[path] = item
        return result

    def recognize_math(self, path=None, backend="pdf", timeout=120, threads=4, retry=False):
        """Checkpoint each crop; never replace a reviewed equation with a prediction."""
        from b2s_math_ocr import native_candidate, image_candidate, PDF_RECOGNIZER_VERSION
        import time
        if backend not in ("pdf", "pix2tex"):
            raise ValueError("Choose pdf or pix2tex.")
        _, assets, record, state = self._math_assets()
        current = self.math_reviews()
        selected = [path] if path else list(assets)
        for key in selected:
            asset, crop, digest = self._math_crop(assets, key)
            old = current.get(key, {})
            if old.get("status") in ("approved", "rejected"):
                continue
            current_version = backend != "pdf" or old.get("recognizer_version") == PDF_RECOGNIZER_VERSION
            if not retry and current_version and old.get("backend") == backend and old.get("status") == "candidate":
                continue
            result = {"page": asset["page"], "box": asset["box"], "crop_sha256": digest,
                      "backend": backend, "status": "candidate", "latex": "", "error": ""}
            if backend == "pdf":
                result["recognizer_version"] = PDF_RECOGNIZER_VERSION
            start = time.monotonic()
            try:
                if backend == "pdf":
                    with document(self.source_path) as doc:
                        result["latex"] = native_candidate(doc[asset["page"]-1], asset["box"])
                else:
                    result["latex"] = image_candidate(crop, timeout=timeout, threads=threads)
            except (ValueError, RuntimeError, OSError) as exc:
                result.update(status="needs_review", error=str(exc))
            result["seconds"] = round(time.monotonic()-start, 3)
            state["equations"][key] = result
            write_json(record, state)
            print(f"Math OCR · p. {asset['page']} · {result['status']} · {result['seconds']}s")
        return record

    def review_equation(self, path, latex="", approve=True):
        """Explicit approval or rejection; original image is always retained."""
        from b2s_math_ocr import safe_latex
        _, assets, record, state = self._math_assets()
        asset, _, digest = self._math_crop(assets, path)
        old = self.math_reviews().get(path, {})
        value = safe_latex(latex) if approve else ""
        state["equations"][path] = {**old, "page": asset["page"], "box": asset["box"],
            "crop_sha256": digest, "backend": old.get("backend", "manual"), "status": "approved" if approve else "rejected",
            "candidate_latex": old.get("candidate_latex", old.get("latex", "")) if old.get("status") != "approved" else old.get("candidate_latex", ""),
            "latex": value, "error": "", "reviewed_at": datetime.now(timezone.utc).isoformat()}
        write_json(record, state)
        return record

    def add_equation_crop(self, page, box):
        """Add a human-selected region, including on an image-only page.

        Coordinates are unrotated PDF points with origin at the top left.
        Creates a new visuals revision; existing plan/export are not deleted.
        """
        import math
        visuals, _, _, _ = self._math_assets()
        existing = read_json(visuals)["assets"]
        reviews = self.math_reviews()
        if page not in self.manifest["pages"] or len(box) != 4 or not all(math.isfinite(float(x)) for x in box):
            raise ValueError("Choose a page in this run and four finite PDF coordinates.")
        with document(self.source_path) as doc:
            original = doc[page-1]
            bounds = original.rect * original.derotation_matrix
            rect = engine().Rect(box)
            if rect.is_empty or rect.width < 4 or rect.height < 4 or not bounds.contains(rect):
                raise ValueError("Crop must be inside the original page, at least 4 by 4 PDF points.")
        folder = self._revision("visuals")
        crop = folder / f"manual-equation-{page}-{uuid.uuid4().hex[:8]}.png"
        crop.write_bytes(render_page(self.source_path, page, list(rect)))
        asset = {"kind": "Equation", "page": page, "box": list(rect),
                 "caption": f"Manual equation · p. {page}", "path": str(crop.relative_to(self.directory)),
                 "review": "Verify manually selected region and notation against source"}
        output = folder / "visuals.json"
        write_json(output, {"assets": existing + [asset]})
        if reviews:
            write_json(folder / "math.json", {"schema": 1, "equations": reviews})
        return self._complete("visuals", output, len(existing)+1)

    def math_markdown(self):
        """Source-linked Markdown companion: approved math only, all other crops preserved."""
        import os
        from b2s_math_ocr import safe_latex
        visuals, assets, _, _ = self._math_assets()
        reviews = self.math_reviews()
        out = visuals.parent / "equations.md"
        lines = ["# Source equations", "", f"Source SHA-256: `{self.manifest['sha256']}`", ""]
        for index, (path, asset) in enumerate(assets.items(), 1):
            item = reviews.get(path, {})
            lines += [f"## Equation {index} · PDF page {asset['page']}", "",
                      f"PDF crop (points): `{asset['box']}`", ""]
            if item.get("status") == "approved":
                lines += ["$$", safe_latex(item["latex"]), "$$", ""]
            else:
                lines += ["Not approved — use the original source crop.", ""]
            rel = Path(os.path.relpath(self.directory / path, out.parent)).as_posix()
            lines += [f"![Source crop](<{rel}>)", ""]
        tmp = out.with_name(f".{out.name}.{uuid.uuid4().hex}.tmp")
        try:
            tmp.write_text("\n".join(lines), encoding="utf-8")
            tmp.replace(out)
        finally:
            tmp.unlink(missing_ok=True)
        return out

    def plan(self):
        extracted = read_json(self.artifact("extract"))
        assets = read_json(self.artifact("visuals"))["assets"]
        reviews = self.math_reviews()
        folder = self._revision("plan")
        slides = []
        for page in extracted["pages"]:
            blocks = [b for b in extracted["blocks"] if b["start"] == page]
            title = display_pdf_text(next((b["text"] for b in blocks if b["kind"] == "Header"), f"PDF page {page}"))
            body = next((b for b in blocks if b["kind"] == "PDFPage"), None)
            lines = display_pdf_text(body["text"]).splitlines() if body else []
            candidates = [a for a in assets if a["page"] == page and a["kind"] != "Page"]
            # These are reviewable source excerpts, not synthetic AI summaries.
            # Keep the title, captions and candidate equations separate from prose.
            exclude = {title, *(a["caption"] for a in candidates)}
            prose = [x.strip() for x in lines if x.strip() and x not in exclude
                     and len(x.split()) >= 7 and "=" not in x
                     and not x.lower().startswith(("figure ", "table ", "equation "))]
            excerpt = shorten(" ".join(prose[:2]), 205)
            if not excerpt:
                excerpt = "Review the original PDF page and its visual evidence."
            figures = [a for a in candidates if a["kind"] in ("Figure", "Table")]
            equations = [a for a in candidates if a["kind"] == "Equation"]
            groups = max(1, len(figures), len(equations))
            for i in range(groups):
                visual = figures[i] if i < len(figures) else None
                equation = equations[i] if i < len(equations) else None
                approved = reviews.get(equation["path"], {}) if equation else {}
                if approved.get("status") == "approved":
                    from b2s_math_ocr import safe_latex
                    equation = {**equation, "reviewed_latex": safe_latex(approved["latex"])}
                slides.append({"title": title if i == 0 else f"{title} ({i+1})",
                               "page": page, "source_id": body["id"] if body else "",
                               "body": excerpt, "figure": visual, "equation": equation,
                               "notes": f"Source: {extracted['source']}, PDF page {page}.\n"
                                        + "\n".join(lines) + "\nReview all automatically located regions."
                                        + ("\nReviewed LaTeX: " + equation["reviewed_latex"]
                                           if equation and "reviewed_latex" in equation else "")})
        artifact = folder / "slides.json"
        write_json(artifact, {"source": extracted["source"], "slides": slides})
        return self._complete("plan", artifact, len(slides))

    def revise_plan(self, slides):
        """Commit edited slide dictionaries as a new plan revision from the console."""
        previous = read_json(self.artifact("plan"))
        if not isinstance(slides, list) or not slides:
            raise ValueError("Provide a nonempty list of slide dictionaries.")
        known_assets = {a["path"]: a for a in read_json(self.artifact("visuals"))["assets"]}
        reviews = self.math_reviews()
        validated = []
        for item in slides:
            if not isinstance(item, dict) or not all(isinstance(item.get(key), str)
                   for key in ("title", "body", "notes", "source_id")):
                raise ValueError("Each slide needs title, body, notes and source_id strings.")
            if item.get("page") not in self.manifest["pages"]:
                raise ValueError("Slide page is outside this research run.")
            copy = dict(item)
            for key, kinds in (("figure", ("Figure", "Table")), ("equation", ("Equation",))):
                asset = item.get(key)
                if asset is not None:
                    asset = known_assets.get(asset.get("path")) if isinstance(asset, dict) else None
                    if not asset or asset["kind"] not in kinds or asset["page"] != item["page"]:
                        raise ValueError(f"Invalid {key} source asset.")
                if key == "equation":
                    old_latex = (item.get(key) or {}).get("reviewed_latex")
                    if old_latex:
                        copy["notes"] = copy["notes"].replace("\nReviewed LaTeX: " + old_latex, "")
                    review = reviews.get(asset["path"], {}) if asset else {}
                    if review.get("status") == "approved":
                        from b2s_math_ocr import safe_latex
                        asset = {**asset, "reviewed_latex": safe_latex(review["latex"])}
                        copy["notes"] += "\nReviewed LaTeX: " + asset["reviewed_latex"]
                copy[key] = asset
            validated.append(copy)
        artifact = self._revision("plan") / "slides.json"
        write_json(artifact, {**previous, "slides": validated})
        return self._complete("plan", artifact, len(validated))

    def export(self):
        from pptx import Presentation
        from pptx.dml.color import RGBColor
        from pptx.util import Inches, Pt
        from PIL import Image

        plan = read_json(self.artifact("plan"))
        folder = self._revision("export")
        pptx_path = folder / "lecture.pptx"
        presentation = Presentation()
        presentation.slide_width, presentation.slide_height = Inches(13.333), Inches(7.5)
        navy, teal, muted, white = "102B3C", "007F86", "516575", "FFFFFF"

        def rgb(value):
            return RGBColor.from_string(value)

        def text(slide, value, x, y, w, h, size=20, color=navy, bold=False):
            frame = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h)).text_frame
            frame.word_wrap = True
            frame.margin_left = frame.margin_right = Pt(0)
            frame.margin_top = frame.margin_bottom = Pt(0)
            p = frame.paragraphs[0]
            p.text = display_pdf_text(value)
            p.font.name = "DejaVu Sans"
            p.font.size = Pt(size)
            p.font.bold = bold
            p.font.color.rgb = rgb(color)
            return frame

        def picture(slide, asset, x, y, w, h):
            if asset is None:
                return
            path = self.directory / asset["path"]
            with Image.open(path) as img:
                iw, ih = img.size
            factor = min(w/iw, h/ih)
            sw, sh = iw*factor, ih*factor
            slide.shapes.add_picture(str(path), Inches(x+(w-sw)/2), Inches(y+(h-sh)/2),
                                     Inches(sw), Inches(sh))

        for index, item in enumerate(plan["slides"], 1):
            slide = presentation.slides.add_slide(presentation.slide_layouts[6])
            slide.background.fill.solid()
            slide.background.fill.fore_color.rgb = rgb(white)
            text(slide, "BOOK2SLIDES  /  RESEARCH DRAFT", .65, .36, 10, .3, 12, teal, True)
            title = shorten(item["title"], 100)
            title_size = 31 if len(title) < 65 else 24
            text(slide, title, .65, .9, 12.0, 1.05, title_size, navy, True)
            figure, equation = item["figure"], item["equation"]
            body = shorten(item["body"], 205 if figure else 330)
            text(slide, body, .65, 2.16, 4.0 if figure else 11.8,
                 2.75 if figure else 2.0, 18 if len(body) > 150 and figure else 22)
            if figure:
                picture(slide, figure, 5.05, 2.07, 7.55, 3.5 if equation else 4.02)
                text(slide, shorten(figure["caption"], 120), 5.05, 5.65 if equation else 6.16, 7.55, .5, 13, muted)
            if equation:
                picture(slide, equation, .65 if figure else 1.2, 5.05 if figure else 4.0,
                        4.0 if figure else 10.7, 1.05 if figure else 1.65)
                text(slide, "Equation crop · verify notation", .65 if figure else 1.2,
                     6.25 if figure else 5.9, 4.1 if figure else 10.7, .35, 12, muted)
            text(slide, f"Source: {plan['source']}  ·  PDF p. {item['page']}",
                 .65, 7.0, 11.5, .3, 12, muted)
            text(slide, str(index), 12.35, 7.0, .4, .3, 12, teal, True)
            slide.notes_slide.notes_text_frame.text = display_pdf_text(item["notes"] + "\n\nDraft title: " + item["title"] + "\nDraft excerpt: " + item["body"])

        presentation.save(str(pptx_path))
        report = folder / "report.json"
        write_json(report, {"slides": len(plan["slides"]), "source": plan["source"],
                            "pptx": str(pptx_path.relative_to(self.directory)),
                            "equations": sum(s["equation"] is not None for s in plan["slides"]),
                            "figures_or_tables": sum(s["figure"] is not None for s in plan["slides"]),
                            "status": "Draft — human review required"})
        return self._complete("export", pptx_path, len(plan["slides"]))


    def preview(self):
        """Optional actual PPTX rendering, using an isolated LibreOffice profile."""
        deck = self.artifact("export")
        lo = shutil.which("soffice") or shutil.which("libreoffice")
        if not lo:
            raise RuntimeError("Install LibreOffice Impress to render slide previews.")
        folder = self._revision("preview")
        with tempfile.TemporaryDirectory(prefix="b2s-preview-") as temp:
            profile = Path(temp) / "profile"
            result = subprocess.run([lo, f"-env:UserInstallation={profile.as_uri()}",
                                     "--headless", "--convert-to", "pdf", "--outdir",
                                     str(folder), str(deck)], capture_output=True, text=True, timeout=90)
        pdf = folder / "lecture.pdf"
        if result.returncode or not pdf.is_file():
            raise RuntimeError("Slide render failed: " + (result.stderr or result.stdout)[-1000:])
        assets = []
        with document(pdf) as doc:
            for index in range(1, len(doc)+1):
                path = folder / f"slide-{index:03}.png"
                path.write_bytes(render_page(pdf, index, width=1280))
                assets.append({"kind": "Slide", "page": index, "caption": f"Rendered slide {index}",
                               "path": str(path.relative_to(self.directory)), "box": None})
        artifact = folder / "preview.json"
        write_json(artifact, {"pdf": str(pdf.relative_to(self.directory)), "assets": assets})
        return self._complete("preview", artifact, len(assets))


def make_sample(destination):
    """Generate an original two-page miniature textbook with two real scientific plots."""
    import numpy as np
    from matplotlib.figure import Figure
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib.colors import HexColor

    folder = Path(destination)
    folder.mkdir(parents=True, exist_ok=True)
    pdf = folder / "signal-analysis.pdf"
    if pdf.exists():
        raise FileExistsError(pdf)
    sample_x = np.arange(8)
    signal = np.array([2, 8, 5, -2, -6, -3, 1, 4])
    # Page 2 uses the actual squared amplitudes of the same signal.
    lessons = [
        ("Sampled signals", "A discrete signal represents measurements made at regularly spaced times.",
         "The first three samples (2, 8, 5) form the analysis window.",
         "x[0] = 2, x[1] = 8, x[2] = 5", "Figure 1. Selected samples in a discrete-time signal.", signal),
        ("Energy in a signal window", "Signal energy is the sum of the squared sample amplitudes.",
         "The first three squared amplitudes contribute 4, 64 and 25 units.",
         "E = 4 + 64 + 25 = 93", "Figure 2. Squared amplitudes of the selected samples.", signal**2),
    ]
    c = Canvas(str(pdf), pagesize=(540, 680), invariant=True)
    c.setTitle("Signal analysis — an offline scientific example")
    for index, (title, lead, body, eq, caption, values) in enumerate(lessons, 1):
        fig = Figure(figsize=(7.0, 3.1), facecolor="white", layout="constrained")
        ax = fig.subplots()
        if index == 1:
            marker, stems, base = ax.stem(sample_x, values, basefmt="#a2aeb8")
            marker.set_color("#007f86")
            stems.set_color("#007f86")
            ax.axvspan(-.35, 2.35, color="#d9f0ee")
            ax.set_ylabel("Amplitude")
            ax.set_ylim(-8, 10)
        else:
            ax.bar(sample_x, values, color=["#007f86"]*3 + ["#b8c9d0"]*5, width=.65)
            ax.set_ylabel("Squared amplitude")
        ax.set_xlabel("Sample index n")
        ax.set_xticks(sample_x)
        ax.grid(axis="y", alpha=.2)
        ax.spines[["top", "right"]].set_visible(False)
        img = folder / f"signal-plot-{index}.png"
        fig.savefig(img, dpi=160)
        c.bookmarkPage(str(index))
        c.addOutlineEntry(title, str(index))
        c.setFillColor(HexColor("#007f86"))
        c.setFont("Helvetica-Bold", 11)
        c.drawString(40, 641, "SIGNAL ANALYSIS")
        c.setFillColor(HexColor("#102b3c"))
        c.setFont("Helvetica-Bold", 26)
        c.drawString(40, 593, title)
        c.setFont("Helvetica", 12)
        c.drawString(40, 548, lead)
        c.drawString(40, 528, body)
        c.drawImage(str(img), 40, 294, 460, 204)
        c.setFont("Helvetica", 11)
        c.drawString(40, 273, caption)
        c.setFont("Helvetica", 18)
        c.drawCentredString(270, 213, eq)
        c.setFont("Helvetica", 11)
        c.drawString(40, 172, f"Equation {index}. Source expression for review.")
        c.setFont("Helvetica", 10)
        c.drawString(40, 45, f"Book2Slides research example  /  {index}")
        c.showPage()
    c.save()
    return pdf


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sample = sub.add_parser("sample")
    sample.add_argument("directory", type=Path)
    create = sub.add_parser("create")
    create.add_argument("pdf", type=Path)
    create.add_argument("workspace", type=Path)
    create.add_argument("--pages", required=True)
    for stage in STAGES:
        sub.add_parser(stage).add_argument("run", type=Path)
    recognize = sub.add_parser("math-recognize", help="Checkpoint pending equation candidates")
    recognize.add_argument("run", type=Path)
    recognize.add_argument("--asset", help="Relative crop path; default all pending crops")
    recognize.add_argument("--backend", choices=("pdf", "pix2tex"), default="pdf")
    recognize.add_argument("--timeout", type=int, default=120)
    recognize.add_argument("--threads", type=int, default=4)
    recognize.add_argument("--retry", action="store_true")
    review = sub.add_parser("math-review")
    review.add_argument("run", type=Path)
    review.add_argument("asset")
    review.add_argument("--latex", default="")
    review.add_argument("--reject", action="store_true")
    crop = sub.add_parser("math-crop")
    crop.add_argument("run", type=Path)
    crop.add_argument("page", type=int)
    crop.add_argument("box", type=float, nargs=4)
    sub.add_parser("math-markdown").add_argument("run", type=Path)
    args = parser.parse_args(argv)
    if args.command == "sample":
        print(make_sample(args.directory))
    elif args.command == "create":
        print(ResearchRun.create(args.pdf, args.workspace, args.pages).directory)
    elif args.command == "math-recognize":
        print(ResearchRun(args.run).recognize_math(args.asset, args.backend, args.timeout, args.threads, args.retry))
    elif args.command == "math-review":
        print(ResearchRun(args.run).review_equation(args.asset, args.latex, not args.reject))
    elif args.command == "math-crop":
        print(ResearchRun(args.run).add_equation_crop(args.page, args.box))
    elif args.command == "math-markdown":
        print(ResearchRun(args.run).math_markdown())
    else:
        print(getattr(ResearchRun(args.run), args.command)())


if __name__ == "__main__":
    main()
