"""Find the pages to teach and the figures on them. No text extraction is sent to the model."""
from dataclasses import dataclass
from pathlib import Path
import re

import pymupdf

CAPTION = re.compile(r"^(?:Figure|Fig\.?|Table)\s+\d+(?:[.\-]\d+)*", re.I)


@dataclass
class Section:
    number: str     # "3", "3.8", or "" for unnumbered headings
    title: str
    level: int
    first: int      # physical pages, 1-based and inclusive
    last: int

    @property
    def name(self):
        return f"{self.number} {self.title}".strip()


@dataclass
class Figure:
    id: str
    page: int       # position inside the excerpt, 1-based
    path: Path
    caption: str


def open_pdf(path):
    try:
        doc = pymupdf.open(path)
    except (RuntimeError, OSError) as exc:
        raise ValueError(f"Cannot open {path}: {exc}") from exc
    if not doc.is_pdf or doc.needs_pass or not len(doc):
        raise ValueError(f"{path} is not a readable, unlocked PDF.")
    return doc


def sections(doc):
    """The book's own bookmarks, with page ranges."""
    toc = [(level, " ".join(title.split()), page) for level, title, page in doc.get_toc() if page > 0]
    found = []
    for i, (level, title, page) in enumerate(toc):
        after, peer = next(((p, l) for l, _, p in toc[i+1:] if l <= level), (len(doc)+1, 1))
        # A subsection may end halfway down the page where its sibling starts. Chapters start a new page.
        last = after if peer == level > 1 and "." in title.split()[0] else after-1
        match = re.match(r"(?:(?:chapter|appendix)\s+)?(\d+(?:\.\d+)*|[A-Z](?:\.\d+)*(?=[.:\s]))[.:]?\s+(.*)", title, re.I)
        numbered = match and (match[1][0].isdigit() or re.match(r"appendix\b", title, re.I))
        found.append(Section(match[1] if numbered else "", match[2] if numbered else title,
                             level, page, max(page, min(last, len(doc)))))
    return found


def page_range(text, count):
    match = re.fullmatch(r"(\d+)(?:-(\d+))?", text.strip())
    first, last = (int(match[1]), int(match[2] or match[1])) if match else (0, 0)
    if not 1 <= first <= last <= count:
        raise ValueError(f"Use PDF pages between 1 and {count}, for example 87-96.")
    return first, last


def select(doc, wanted):
    """'3', '3.8', part of a title, or 'pages:87-96'."""
    if wanted.startswith("pages:"):
        first, last = page_range(wanted[6:], len(doc))
        return Section("", f"Pages {first}-{last}", 1, first, last)
    known = sections(doc)
    if not known:
        raise ValueError("This PDF has no bookmarks. Give the pages instead, for example --pages 87-96.")
    hits = [s for s in known if s.number == wanted] or [s for s in known if wanted.casefold() == s.name.casefold()]
    hits = hits or [s for s in known if wanted.casefold() in s.name.casefold()]
    if not hits:
        raise ValueError(f"No chapter or section matches {wanted!r}. Run 'bookdeck chapters' to list them.")
    if len(hits) > 1 and not hits[0].number == wanted:
        raise ValueError("Several sections match: " + "; ".join(s.name for s in hits[:6]))
    return hits[0]


def excerpt(doc, section, path):
    """Copy the chosen pages unchanged. Return the page labels printed in the book."""
    part = pymupdf.open()
    part.insert_pdf(doc, from_page=section.first-1, to_page=section.last-1)
    part.save(path, garbage=3, deflate=True)
    part.close()
    return [doc[n].get_label() or str(n+1) for n in range(section.first-1, section.last)]


def figure_boxes(page):
    """Image and drawing clusters grown over their own labels. Framed prose is not a figure."""
    area = page.rect
    lines = [(pymupdf.Rect(l["bbox"]), "".join(s["text"] for s in l["spans"]).strip())
             for b in page.get_text("dict")["blocks"] if b["type"] == 0 for l in b["lines"]]

    def prose(box):
        return sum(len(t.split()) >= 7 for r, t in lines if r.intersects(box)) >= 3

    # Example boxes and shaded definitions are frames around text. Look inside them instead.
    drawings = [d for d in page.get_drawings() if not (d["rect"].get_area() > .02*area.get_area() and prose(d["rect"]))]
    boxes = [pymupdf.Rect(i["bbox"]) & area for i in page.get_image_info()]
    if drawings:
        boxes += [r & area for r in page.cluster_drawings(drawings=drawings, x_tolerance=8, y_tolerance=8)]
    boxes = [b for b in boxes if b.width >= 12 and b.height >= 12 and b.get_area() < .8*area.get_area()]
    # Join the parts of one figure. Side-by-side panels separated by a small gutter belong together.
    merged = True
    while merged:
        merged = False
        for i in range(len(boxes)):
            for j in range(i+1, len(boxes)):
                if (boxes[i]+(-16, -10, 16, 10)).intersects(boxes[j]):
                    boxes[i] |= boxes.pop(j)
                    merged = True
                    break
            if merged:
                break
    for box in boxes:
        if box.width < 60 or box.height < 45:
            continue
        if prose(box):
            continue
        grown = pymupdf.Rect(box)
        for rect, text in lines:
            running_head = rect.y1 <= box.y0 and rect.y0 < .13*area.height
            if not running_head and rect.intersects(box+(-14, -9, 14, 9)) and len(text) <= 24 and not CAPTION.match(text):
                grown |= rect
        yield (grown+(-4, -4, 4, 4)) & area


def nearest_caption(page, box):
    best = (90, "")
    for block in page.get_text("blocks"):
        text = " ".join(block[4].split())
        if block[6] == 0 and CAPTION.match(text):
            r = pymupdf.Rect(block[:4])
            dx = max(box.x0-r.x1, r.x0-box.x1, 0)
            dy = max(box.y0-r.y1, r.y0-box.y1, 0)
            best = min(best, (dx+dy, text))
    return best[1][:300]


def crop(page, box, path, width=1800):
    scale = min(width/box.width, 2200/box.height, 6)
    page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=box, alpha=False).save(path)


def figures(excerpt_path, folder):
    folder.mkdir(exist_ok=True)
    found = []
    with pymupdf.open(excerpt_path) as doc:
        for number, page in enumerate(doc, 1):
            for i, box in enumerate(sorted(figure_boxes(page), key=lambda b: (b.y0//60, b.x0)), 1):
                name = f"p{number}f{i}"
                crop(page, box, folder/f"{name}.png")
                found.append(Figure(name, number, folder/f"{name}.png", nearest_caption(page, box)))
    return found


CROP = re.compile(r"crop:(\d+):(\d+(?:\.\d+)?),(\d+(?:\.\d+)?),(\d+(?:\.\d+)?),(\d+(?:\.\d+)?)")


def figure_file(name, excerpt_path, folder):
    """Resolve a listed figure or a 'crop:PAGE:x0,y0,x1,y1' (percent of page) request."""
    if re.fullmatch(r"p\d+f\d+", name) and (folder/f"{name}.png").is_file():
        return folder/f"{name}.png"
    match = CROP.fullmatch(name.replace(" ", ""))
    if not match:
        raise ValueError(f"Unknown figure {name!r}")
    number, (x0, y0, x1, y1) = int(match[1]), map(float, match.groups()[1:])
    path = folder/("crop-" + "-".join(match.groups()) + ".png")
    with pymupdf.open(excerpt_path) as doc:
        if not (1 <= number <= len(doc) and 0 <= x0 < x1 <= 100 and 0 <= y0 < y1 <= 100):
            raise ValueError(f"Figure crop {name!r} is outside the excerpt")
        if not path.exists():
            w, h = doc[number-1].rect.width/100, doc[number-1].rect.height/100
            crop(doc[number-1], pymupdf.Rect(x0*w, y0*h, x1*w, y1*h), path)
    return path
