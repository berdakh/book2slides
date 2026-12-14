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
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt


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


def label(slide, text, y, height, size, color="142C46", bold=False):
    box = slide.shapes.add_textbox(Inches(.85), Inches(y), Inches(11.65), Inches(height))
    frame = box.text_frame
    frame.auto_size = None
    frame.word_wrap = True
    frame.text = text
    for paragraph in frame.paragraphs:
        font = paragraph.font
        font.name, font.size, font.bold = "DejaVu Sans", Pt(size), bold
        font.color.rgb = RGBColor.from_string(color)


def export(source, dest):
    source, dest = Path(source).resolve(), Path(dest)
    if dest.exists():
        raise FileExistsError("Choose a new output directory to preserve existing edits")
    rows = json.loads(source.read_text(encoding="utf8"))
    if not isinstance(rows, list) or not rows:
        raise ValueError("Expected a nonempty slide list")
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(40 / 3), Inches(7.5)
    scripts = []
    for i, row in enumerate(rows, 1):
        if (not isinstance(row, dict) or set(row) - {"title","body","notes","figure","equation"}
                or any(not isinstance(row.get(k), str) or not row[k].strip()
                       for k in {"title","body","notes"} | set(row))
                or ("figure" in row and "equation" in row)):
            raise ValueError(f"Invalid slide {i}. Check title, body, notes and visual.")
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        label(slide, f"LECTURE     /     {i:02} OF {len(rows):02}", .52, .5, 16, "007864", True)
        label(slide, row["title"], 1.24, 1, 36, bold=True)
        label(slide, row["body"], 2.55, 1.2, 26)
        if "figure" in row:
            asset = (source.parent / row["figure"]).resolve()
            if not asset.is_relative_to(source.parent) or not asset.is_file():
                raise ValueError(f"Missing or unsafe local figure on slide {i}")
            pic = slide.shapes.add_picture(str(asset), 0, Inches(3.9), height=Inches(3))
            if pic.width > Inches(11.65):
                pic.height = int(pic.height * Inches(11.65) / pic.width)
                pic.width = Inches(11.65)
            pic.left = (deck.slide_width - pic.width) // 2
        if "equation" in row:
            label(slide, row["equation"], 4.1, 1.5, 40, "007864", True)
        script = row["notes"].replace("\r\n", "\n").replace("\r", "\n").strip()
        slide.notes_slide.notes_text_frame.text = script
        scripts.append(script)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as stage:
        folder = Path(stage)
        path = folder / "lecture.pptx"
        deck.save(path)
        verify(path, scripts)
        notes = "\n\n".join(f"## Slide {i}\n\n{s}" for i,s in enumerate(scripts, 1))
        (folder / "speaker-notes.md").write_text(notes + "\n", encoding="utf8")
        (folder / "storyboard.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf8")
        folder.rename(dest)


def main():
    if sys.argv[1:2] and sys.argv[1] in ("draft", "regenerate", "review", "publish"):
        from b2s_draft import run
        return run(sys.argv[1:])
    if sys.argv[1:2] and sys.argv[1] in ("inspect", "plan", "approve"):
        from b2s_plan import run
        return run(sys.argv[1:])
    parser = argparse.ArgumentParser(description=__doc__, epilog="Also available: inspect, plan, approve, draft, regenerate, review, publish. Use COMMAND --help.")
    parser.add_argument("storyboard", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    export(args.storyboard, args.output)


if __name__ == "__main__":
    main()
