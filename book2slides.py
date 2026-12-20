"""Small offline PowerPoint handoff for reviewed storyboards."""
import argparse
import sys
import json
import tempfile
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile
from posixpath import normpath, dirname, basename, join

from pptx import Presentation
from b2s_layout import compose, previews
from b2s_theme import Design, options
from pptx.util import Inches


def related(z, part, kind, rid=None):
    rels = join(dirname(part), "_rels", basename(part) + ".rels")
    links = [r for r in ET.fromstring(z.read(rels))
             if r.get("Type").endswith("/" + kind)
             and (rid is None or r.get("Id") == rid)]
    if len(links) != 1:
        raise ValueError(f"Expected one {kind} link from {part}")
    return normpath(join(dirname(part), links[0].get("Target"))).lstrip("/")


def verify(path, scripts):
    """Follow actual presentation order and read only the native body placeholder."""
    with ZipFile(path) as z:
        root = "ppt/presentation.xml"
        ids = ET.fromstring(z.read(root)).findall("./{*}sldIdLst/{*}sldId")
        seen = set()
        for i, (item, script) in enumerate(zip(ids, scripts, strict=True), 1):
            rid = next(v for k, v in item.attrib.items() if k.endswith("}id"))
            slide = related(z, root, "slide", rid)
            note = related(z, slide, "notesSlide")
            if note in seen or related(z, note, "slide") != slide:
                raise ValueError(f"Invalid notes relationship on slide {i}")
            seen.add(note)
            body, = [s for s in ET.fromstring(z.read(note)).iterfind(".//{*}sp")
                     if s.find(".//{*}ph[@type='body']") is not None]
            actual = "\n".join("".join(t.text or "" for t in p.findall(".//{*}t"))
                               for p in body.findall("./{*}txBody/{*}p"))
            if not actual.strip() or actual.strip() != script.strip():
                raise ValueError(f"Script mismatch on slide {i}")


def export(source, dest, design=Design()):
    source, dest = Path(source).resolve(), Path(dest)
    if dest.exists():
        raise FileExistsError("Choose a new output directory to preserve existing edits")
    rows = json.loads(source.read_text(encoding="utf8"))
    if not isinstance(rows, list) or not rows:
        raise ValueError("Expected a nonempty slide list")
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(40 / 3), Inches(7.5)
    scripts, report = [], [f"Theme · {design.theme} / {design.mode}"]
    for i, row in enumerate(rows, 1):
        if (not isinstance(row, dict) or set(row) - {"title","body","notes","figure","equation","layout","figure_view","caption","reference","citation","visual_kind","science","element_boxes","text_style"}
                or any(not isinstance(row.get(k), str) or not row[k].strip()
                       for k in {"title","body","notes"} | (set(row)-{"figure_view","science","element_boxes","text_style"}))
                or ("figure" not in row and set(row) & {"figure_view","caption","reference","visual_kind"})
                or row.get("visual_kind","Figure") not in ("Figure","Table","Equation")
                or len(set(row) & {"science","figure","equation"})>1):
            raise ValueError(f"Invalid slide {i}. Check title, body, notes and visual.")
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        try:
            report.append(compose(slide, row, i, len(rows), source.parent, design))
        except ValueError as exc:
            raise ValueError(f"Slide {i} · {exc}") from exc
        script = row["notes"].replace("\r\n", "\n").replace("\r", "\n").strip()
        slide.notes_slide.notes_text_frame.text = script
        scripts.append(script)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as stage:
        folder = Path(stage)
        path = folder / "lecture.pptx"
        deck.save(path)
        verify(path, scripts)
        from b2s_vectors import export_assets
        export_assets(folder,rows,design)
        notes = "\n\n".join(f"## Slide {i}\n\n{s}" for i,s in enumerate(scripts, 1))
        (folder / "speaker-notes.md").write_text(notes + "\n", encoding="utf8")
        (folder / "storyboard.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf8")
        (folder / "design.json").write_text(json.dumps(design.metadata, indent=2), encoding="utf8")
        if design.logo:
            (folder / "brand.png").write_bytes(design.logo)
        report.append(previews(folder, len(rows)))
        (folder / "qa.md").write_text("\n\n".join(report), encoding="utf8")
        folder.rename(dest)


def main():
    if sys.argv[1:2] == ["markdown"]:
        from b2s_markdown import main as markdown_main
        raise SystemExit(markdown_main(sys.argv[2:]))
    if sys.argv[1:2] == ["video"]:
        from b2s_native_video import run
        return run(sys.argv[2:])
    if sys.argv[1:2] == ["models"]:
        from b2s_ollama import run
        return run(sys.argv[2:])
    if sys.argv[1:2] == ["course"]:
        from b2s_course import run
        return run(sys.argv[2:])
    if sys.argv[1:2] and sys.argv[1] in ("draft", "regenerate", "review", "publish"):
        from b2s_draft import run
        return run(sys.argv[1:])
    if sys.argv[1:2] and sys.argv[1] in ("inspect", "plan", "approve"):
        from b2s_plan import run
        return run(sys.argv[1:])
    parser = argparse.ArgumentParser(description=__doc__, epilog="Also available: inspect, plan, approve, course, draft, regenerate, review, publish, markdown. Use COMMAND --help.")
    parser.add_argument("storyboard", type=Path)
    parser.add_argument("output", type=Path)
    options(parser)
    args = parser.parse_args()
    try:
        export(args.storyboard, args.output, Design.from_args(args))
    except (OSError,ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
