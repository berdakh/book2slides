"""PDF slides to an editable PowerPoint that looks the same, without a model. Text becomes text boxes; everything else stays a picture."""
from dataclasses import dataclass, field
from io import BytesIO
import re

import pymupdf
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Pt

from bookdeck.render import text_width

WIDTH = 960
BULLETS = {**{c: c for c in "•◦‣▪■□▶►●○∙–"}, "·": "•", "\uf0b7": "•", "\uf0a7": "▪", "\uf0d8": "➢", "\uf0fc": "✓"}
MATH = re.compile(r"CMMI|CMSY|CMEX|CMBSY|CMMIB|MSAM|MSBM|EUFM|Math|Symbol|MT-?Extra|rsfs", re.I)
FUNCTIONS = {"min", "max", "exp", "log", "sin", "cos", "tan", "tanh", "lim", "sup", "inf", "arg", "argmin", "argmax", "det", "sign", "diag", "var", "cov"}
VERSION = 2    # Goes up when the conversion gets better, so that slides opened earlier are converted again.


@dataclass
class Line:
    box: pymupdf.Rect
    spans: list
    block: int
    bullet: str = ""
    mark: float = 0    # where the bullet starts
    math: bool = False       # has characters that text cannot show
    formula: bool = False    # has stacked or raised parts that text would put in the wrong place
    glyph: dict = None       # the bullet itself

    @property
    def size(self):
        return max(s["size"] for s in self.spans)

    @property
    def text(self):
        return "".join(s["text"] for s in self.spans)

    @property
    def base(self):
        """Its baseline."""
        return max(self.spans, key=lambda s: s["size"])["origin"][1]

    @property
    def wordless(self):
        return not any(w.lower() not in FUNCTIONS for w in re.findall(r"[^\W\d_]{3,}", self.text))


@dataclass
class Paragraph:
    lines: list
    centred: bool = False

    @property
    def box(self):
        box = pymupdf.Rect(self.lines[0].box)
        for line in self.lines[1:]:
            box |= line.box
        return box

    @property
    def left(self):
        return self.lines[0].mark if self.lines[0].bullet else self.box.x0

    @property
    def text(self):
        """As it will read in PowerPoint."""
        text = ""
        for line in self.lines:
            text += (" " if text and not text.endswith((" ", "-")) else "")+re.sub(r"\s+", " ", line.text)
        return re.sub(r"\s+", " ", text).strip()


@dataclass
class Box:
    paragraphs: list = field(default_factory=list)


def lines_of(page):
    """Horizontal lines, each with the bullet in front of it. Lines that cannot be written as plain text are marked as math."""
    flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_LIGATURES & ~pymupdf.TEXT_PRESERVE_IMAGES
    found, marks = [], []
    for number, block in enumerate(page.get_text("dict", flags=flags)["blocks"]):
        for line in block.get("lines", ()):
            spans = [s for s in line["spans"] if s["text"]]
            while spans and not spans[-1]["text"].strip():
                spans.pop()
            if not spans or not "".join(s["text"] for s in spans).strip():
                continue
            if abs(line["dir"][0]-1) > .01:
                continue    # Turned text stays in the picture.
            first = spans[0]["text"].strip()
            if first in BULLETS:
                marks.append((pymupdf.Rect(spans[0]["bbox"]), BULLETS[first], spans[0]))
                spans = spans[1:]
                while spans and not spans[0]["text"].strip():
                    spans = spans[1:]
                if not spans:
                    continue
            text = spans[0]["text"].lstrip()
            box = pymupdf.Rect(spans[0]["bbox"])
            box.x0 += .25*spans[0]["size"]*(len(spans[0]["text"])-len(text))
            spans[0]["text"] = text
            for span in spans[1:]:
                box |= pymupdf.Rect(span["bbox"])
            text = "".join(s["text"] for s in spans)
            odd = any(MATH.search(s["font"]) for s in spans) or any(ord(c) == 0xfffd or 0xe000 <= ord(c) < 0xf900 or ord(c) < 32 for c in text)
            found.append(Line(box, spans, number, math=odd))
    for box, char, span in marks:
        beside = [l for l in found if not l.bullet and l.box.y0 < (box.y0+box.y1)/2 < l.box.y1 and -1 <= l.box.x0-box.x1 < 4*l.size]
        if beside:
            line = min(beside, key=lambda l: l.box.x0)
            line.bullet, line.mark, line.glyph = char, box.x0, span
    formulas(found)
    return found


def formulas(lines):
    """Mark the lines whose parts only stand right as they are drawn: a superscript over a subscript, and pieces around such a formula."""
    raised = lambda s, line: s["size"] < .85*line.size and s["text"].strip()

    def over(a, b):
        """Two small parts above each other."""
        (ax0, _, ax1, _), (bx0, _, bx1, _) = a["bbox"], b["bbox"]
        return abs(a["origin"][1]-b["origin"][1]) > .3*a["size"] and min(ax1, bx1)-max(ax0, bx0) > .2*min(ax1-ax0, bx1-bx0)

    def touch(a, b, reach):
        size = max(a.size, b.size)
        tall = min(a.box.y1, b.box.y1)-max(a.box.y0, b.box.y0)
        return tall > .3*min(a.box.height, b.box.height) and max(a.box.x0, b.box.x0)-min(a.box.x1, b.box.x1) < reach*size

    for line in lines:
        small = [s for s in line.spans if raised(s, line)]
        line.formula = bool(small) and (line.wordless or any(over(a, b) for a, b in zip(small, small[1:])))
    for i, a in enumerate(lines):
        for b in lines[i+1:]:
            sizes = [s["size"] for s in a.spans+b.spans if s["text"].strip()]
            if touch(a, b, .3) and min(sizes) < .85*max(sizes) and abs(a.spans[0]["origin"][1]-b.spans[0]["origin"][1]) > .05*max(sizes):
                a.formula = b.formula = True
    grown = True
    while grown:
        grown = False
        for a in lines:
            if not a.formula and a.wordless and any(b.formula and touch(a, b, .8) for b in lines):
                a.formula = grown = True


def paragraphs_of(lines):
    """Join wrapped lines. Pieces beside each other, such as table cells, stay apart."""
    found = []
    for line in sorted(lines, key=lambda l: (l.block, round(l.box.y0), l.box.x0)):
        last = found[-1] if found else None
        if last and line.block-last.lines[-1].block in (0, 1) and not line.bullet:
            before = last.lines[-1]
            near = 0 < line.box.y0-before.box.y0 < 1.9*line.size and abs(line.size-before.size) < .08*line.size
            middle = abs((line.box.x0+line.box.x1)-(before.box.x0+before.box.x1)) < line.size
            aligned = abs(line.box.x0-before.box.x0) < .4*line.size
            word = pymupdf.get_text_length(line.text.split()[0]+" ", fontsize=line.size)
            right = max(l.box.x1 for l in lines if abs(l.box.x0-line.box.x0) < .4*line.size and abs(l.size-line.size) < .08*line.size)
            if near and (aligned and before.box.x1+word > right-.5*line.size or middle and not aligned and not before.bullet):
                last.centred |= not aligned
                last.lines.append(line)
                continue
        found.append(Paragraph([line]))
    return found


def boxes_of(paragraphs, editable=()):
    """Paragraphs under each other share a text box, so the ones below move when one grows. One with math stays a picture and ends the box.
    A paragraph whose text is in editable becomes text even with stacked parts, because it is going to be changed."""
    found = []
    for paragraph in sorted(paragraphs, key=lambda p: (p.lines[0].block, p.box.y0)):
        if any(l.math for l in paragraph.lines) or any(l.formula for l in paragraph.lines) and paragraph.text not in editable:
            found.append(None)
            continue
        size, last = paragraph.lines[0].size, found[-1] if found else None
        if last and not paragraph.centred:
            above = last.paragraphs[-1]
            gap = paragraph.box.y0-above.box.y1
            inside = -.5*size < paragraph.left-last.paragraphs[0].left < 5*size
            if -.4*size < gap < 1.6*size and inside and not above.centred and abs(size-above.lines[0].size) < .3*size:
                last.paragraphs.append(paragraph)
                continue
        found.append(Box([paragraph]))
    return [b for b in found if b]


def typeface(span):
    """A font every computer has, and the size at which it is as wide as the original."""
    name, text, size = span["font"].split("+")[-1].lower(), span["text"].strip(), span["size"]
    bold, italic = bool(span["flags"] & 16) or "bold" in name, bool(span["flags"] & 2) or "italic" in name or "oblique" in name
    base = {True: "hebo", False: "helv"}[bold], {True: "tibo", False: "tiro"}[bold]
    sans, serif = (pymupdf.Font(b).text_length(text, fontsize=size) for b in base)
    options = {"Arial": sans, "Calibri": text_width(text, bold)*size}
    if any(word in name for word in ("times", "cmr", "sfrm", "serif", "roman", "georgia", "garamond", "cambria", "minion", "palatino")) and "sans" not in name:
        options = {"Times New Roman": serif}
    elif "calibri" in name or "carlito" in name:
        options.pop("Arial")
    elif any(word in name for word in ("arial", "helvetica", "liberation")):
        options.pop("Calibri")
    wide = pymupdf.Rect(span["bbox"]).width
    face = min(options, key=lambda n: abs(options[n]-wide))
    ratio = wide/options[face] if len(text) > 3 and options[face] else 1
    return face, size*min(1, max(.8, ratio)), bold, italic


def room(box, page, others):
    """How far a one-line text may grow to the right before it meets something."""
    area = box.paragraphs[0].box
    for paragraph in box.paragraphs[1:]:
        area |= paragraph.box
    limit = page.rect.width-min(area.x0, .06*page.rect.width)
    for other in others:
        if other.x0 >= area.x1-1 and other.y0 < area.y1 and other.y1 > area.y0:
            limit = min(limit, other.x0-3)
    return max(limit, area.x1+2)


def write(slide, box, scale, right):
    area = box.paragraphs[0].box
    for paragraph in box.paragraphs[1:]:
        area |= paragraph.box
    left = min(p.left for p in box.paragraphs)
    centred = box.paragraphs[0].centred
    several = any(len(p.lines) > 1 for p in box.paragraphs)
    width = area.x1*1.0+.04*area.width if several else right
    if centred:
        slack = .04*area.width
        left, width = left-slack, area.x1+slack
    # With exact line spacing the baseline is at 80 % of a line, whatever the font. So every baseline can be where it was, and words stay
    # level with the formulas beside them.
    pitches = [(p.lines[-1].base-p.lines[0].base)/(len(p.lines)-1) if len(p.lines) > 1 else 1.2*p.lines[0].size for p in box.paragraphs]
    top = box.paragraphs[0].lines[0].base-.8*pitches[0]
    shape = slide.shapes.add_textbox(*(Pt(v*scale) for v in (left, top, width-left, area.height)))
    frame = shape.text_frame
    frame.word_wrap, frame.vertical_anchor = True, MSO_ANCHOR.TOP
    frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
    before = None
    for number, paragraph in enumerate(box.paragraphs):
        target = frame.paragraphs[0] if not number else frame.add_paragraph()
        target.alignment = PP_ALIGN.CENTER if paragraph.centred else PP_ALIGN.LEFT
        lines = paragraph.lines
        pitch = pitches[number]
        target.line_spacing = Pt(round(pitch*scale, 1))
        if before is not None:
            target.space_before = Pt(max(0, round((lines[0].base-before-.2*pitches[number-1]-.8*pitch)*scale, 1)))
        before = lines[-1].base
        properties = target._p.get_or_add_pPr()
        hang = lines[0].box.x0-paragraph.left if lines[0].bullet else 0
        properties.set("marL", str(Pt((paragraph.left-left+hang)*scale if not centred else 0)))
        properties.set("indent", str(-Pt(hang*scale)))
        if lines[0].bullet:
            properties.append(properties.makeelement(qn("a:buChar"), {"char": lines[0].bullet}))
        else:
            properties.append(properties.makeelement(qn("a:buNone"), {}))
        last = style = None
        for index, line in enumerate(lines):
            for position, span in enumerate(line.spans):
                text = re.sub(r"\s+", " ", span["text"])
                if index and not position and last is not None and not last.text.endswith((" ", "-")):
                    last.text += " "
                face, size, bold, italic = typeface(span)
                look = (face, round(size*scale*2)/2, bold, italic, span["color"])
                if last is not None and look == style:
                    last.text += text
                    continue
                last, style = target.add_run(), look
                last.text = text
                last.font.name, last.font.size, last.font.bold, last.font.italic = face, Pt(look[1]), bold, italic
                last.font.color.rgb = RGBColor.from_string(f"{span['color']:06X}")


def build_ups(doc):
    """Pages that only lead up to the next one, as Beamer makes for \\pause. Their content is all on the page that follows."""
    looks = []
    for page in doc:
        words = [w[4] for w in page.get_text("words")]
        looks.append((words, page.get_label(), len(page.get_drawings()), len(page.get_images())))
    skip = set()
    for i, (now, after) in enumerate(zip(looks, looks[1:])):
        words, label, drawings, images = now
        rest = list(after[0])
        try:
            for word in words:
                rest.remove(word)
        except ValueError:
            continue
        same = label and label == after[1] or len(words) > 2 and words[:3] == after[0][:3]
        if words and rest and same and drawings <= after[2] and images <= after[3]:
            skip.add(i)
    return skip


def convert(source, target, kept, editable=None):
    """editable: {slide number: texts that must stay text}. Write target (.pptx) and kept (the PDF pages it was made from). Returns the number of slides and of skipped build-up pages."""
    with pymupdf.open(source) as doc:
        if doc.needs_pass or not len(doc):
            raise ValueError(f"{source} is not a readable, unlocked PDF.")
        skip = build_ups(doc)
        doc.select([i for i in range(len(doc)) if i not in skip])
        doc.save(kept, garbage=3, deflate=True)
    presentation = Presentation()
    with pymupdf.open(kept) as doc:
        scale = WIDTH/doc[0].rect.width
        presentation.slide_width, presentation.slide_height = Pt(WIDTH), Pt(doc[0].rect.height*scale)
        for number, page in enumerate(doc, 1):
            page.remove_rotation()
            scale = min(WIDTH/page.rect.width, presentation.slide_height.pt/page.rect.height)
            slide = presentation.slides.add_slide(presentation.slide_layouts[6])
            lines = lines_of(page)
            boxes = boxes_of(paragraphs_of(lines), (editable or {}).get(number, ()))
            written = [l for b in boxes for p in b.paragraphs for l in p.lines]
            taken = [s for l in written for s in l.spans]+[l.glyph for l in written if l.glyph]
            solid = [l.box for l in lines]+[pymupdf.Rect(i["bbox"]) for i in page.get_image_info() if pymupdf.Rect(i["bbox"]).width < .8*page.rect.width]
            solid += [r for r in page.cluster_drawings() if r.width < .8*page.rect.width]
            rights = [room(b, page, solid) for b in boxes]
            for span in taken:
                x0, y0, x1, y1 = span["bbox"]
                page.add_redact_annot(pymupdf.Rect(x0+.2, y0+.45*(y1-y0), x1-.2, y0+.6*(y1-y0)), fill=False)
            page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
            picture = page.get_pixmap(matrix=pymupdf.Matrix(3*scale, 3*scale))
            slide.shapes.add_picture(BytesIO(picture.tobytes("png")), 0, 0, Pt(page.rect.width*scale), Pt(page.rect.height*scale))
            for box, right in zip(boxes, rights):
                write(slide, box, scale, right)
        presentation.save(target)
        return len(doc), len(skip)
