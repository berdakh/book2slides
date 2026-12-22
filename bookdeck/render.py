"""Lay out a deck in points on a 960 x 540 canvas and write native, editable PowerPoint."""
from dataclasses import dataclass, field
from functools import lru_cache
from io import BytesIO
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

from PIL import Image, ImageFont
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Pt
import pymupdf

from bookdeck import mathtext
from bookdeck.source import figure_file

INK, ACCENT, SOFT, MUTED, PAPER = "17324D", "0B7A75", "E8F3F2", "5B6B7A", "FFFFFF"
LEFT, WIDTH, TOP, BOTTOM = 48, 864, 104, 496
BODY, SMALLEST, GAP, LINE = 24, 17, 18, 1.25
FONT = "Calibri"    # Also for inline math: its Greek italics render well in PowerPoint and LibreOffice.
CANDIDATES = {False: ("Carlito-Regular.ttf", "calibri.ttf", "Calibri.ttf", "LiberationSans-Regular.ttf", "DejaVuSans.ttf"),
              True: ("Carlito-Bold.ttf", "calibrib.ttf", "Calibri Bold.ttf", "LiberationSans-Bold.ttf", "DejaVuSans-Bold.ttf")}


@lru_cache
def face(bold):
    for name in CANDIDATES[bold]:
        try:
            return ImageFont.truetype(name, 100)
        except OSError:
            pass
    return ImageFont.load_default(100)


@lru_cache(maxsize=20000)
def text_width(text, bold):
    return face(bold).getlength(text)/100


def runs_of(text, issues):
    try:
        return mathtext.rich(text)
    except mathtext.Unsupported as exc:
        issues.append(f"inline math cannot be shown as text ({exc}); use a math block or simpler notation: {text[:90]}")
        return [mathtext.Run(text)]


def line_count(runs, width, size):
    """Greedy wrap over the same break points PowerPoint uses. Slightly pessimistic."""
    words, current = [], 0.
    for run in runs:
        scale = size*(.68 if run.script else 1)*(1.08 if run.math else 1.02)
        pieces = run.text.split(" ")
        for i, piece in enumerate(pieces):
            if i:
                words.append(current)
                current = 0.
            current += text_width(piece, run.bold)*scale
    words.append(current)
    space, lines, used = text_width(" ", False)*size, 1, 0.
    for word in words:
        if used and used+space+word > width:
            lines, used = lines+1, 0.
        used += word+(space if used else 0)
        while used > width:
            lines, used = lines+1, used-width
    return lines


@dataclass
class Piece:
    """One block at a known size. A flexible piece (figure) absorbs the remaining height."""
    height: float
    draw: object
    flexible: bool = False
    issues: list = field(default_factory=list)


class Page:
    def __init__(self, slide, figure):
        self.slide, self.figure = slide, figure

    def box(self, x, y, w, h, fill):
        shape = self.slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, *map(Pt, (x, y, w, h)))
        shape.fill.solid()
        shape.fill.fore_color.rgb = RGBColor.from_string(fill)
        shape.line.fill.background()
        style = shape._element.find(qn("p:style"))    # The theme style adds a drop shadow.
        if style is not None:
            shape._element.remove(style)
        return shape

    def write(self, paragraph, runs, size, color, bold=False):
        for item in runs:
            run = paragraph.add_run()
            run.text = item.text
            run.font.size = Pt(size)
            run.font.bold = bold or item.bold
            run.font.italic = item.italic
            run.font.color.rgb = RGBColor.from_string(color)
            run.font.name = FONT
            if item.script:
                run._r.get_or_add_rPr().set("baseline", "30000" if item.script > 0 else "-25000")

    def text(self, x, y, w, h, paragraphs, size, color=INK, bold=False, align=None, bullet=False, space=0,
             anchor=MSO_ANCHOR.TOP, name="Text"):
        shape = self.slide.shapes.add_textbox(*map(Pt, (x, y, w, h)))
        shape.name = name
        frame = shape.text_frame
        frame.word_wrap, frame.vertical_anchor = True, anchor
        frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
        for i, runs in enumerate(paragraphs):
            paragraph = frame.paragraphs[0] if not i else frame.add_paragraph()
            paragraph.line_spacing = 1.0
            paragraph.space_before = Pt(space if i else 0)
            if align:
                paragraph.alignment = align
            if bullet:
                props = paragraph._p.get_or_add_pPr()
                props.set("marL", str(int(Pt(20))))
                props.set("indent", str(-int(Pt(20))))
                mark = props.makeelement(qn("a:buClr"), {})
                mark.append(mark.makeelement(qn("a:srgbClr"), {"val": ACCENT}))
                props.append(mark)
                props.append(props.makeelement(qn("a:buChar"), {"char": "•"}))
            self.write(paragraph, runs, size, color, bold)
        return shape

    def picture(self, data, x, y, w, h, name, description):
        shape = self.slide.shapes.add_picture(data if isinstance(data, str) else BytesIO(data), *map(Pt, (x, y, w, h)))
        shape.name = name
        shape._element.nvPicPr.cNvPr.set("descr", description)
        return shape


def equation(latex, width, size, issues):
    """PNG and dimensions at the text size, reduced only as far as stays readable."""
    try:
        data, w, h = mathtext.display(latex, "#"+INK)
    except mathtext.Unsupported as exc:
        issues.append(f"equation does not render ({exc}): {latex[:120]}")
        return None, 0, size*2
    scale = size*1.1/28
    if w*scale > width:
        scale = width/w
        if scale*28 < 15:
            issues.append(f"equation is too wide to read; split it over lines with aligned: {latex[:90]}")
    return data, w*scale, h*scale


def measure(page, block, width, size):
    issues = []
    line = size*LINE
    if block.type == "bullets":
        items = [runs_of(t, issues) for t in block.items]
        space = size*.42
        height = sum(line_count(r, width-20, size) for r in items)*line + space*(len(items)-1)
        return Piece(height, lambda x, y, h: page.text(x, y, width, height, items, size, bullet=True, space=space), issues=issues)
    if block.type == "text":
        runs = runs_of(block.text, issues)
        height = line_count(runs, width, size)*line
        return Piece(height, lambda x, y, h: page.text(x, y, width, height, [runs], size), issues=issues)
    if block.type == "callout":
        runs, small = runs_of(block.text, issues), max(13, size*.62)
        inner = line_count(runs, width-36, size)*line
        height = inner+small*LINE+24

        def draw(x, y, h):
            page.box(x, y, width, height, SOFT).name = "Callout"
            page.box(x, y, 5, height, ACCENT)
            page.text(x+20, y+9, width-36, small*LINE, [[mathtext.Run(block.label.upper())]], small, ACCENT, True)
            page.text(x+20, y+13+small*LINE, width-36, inner, [runs], size)
        return Piece(height, draw, issues=issues)
    if block.type == "math":
        data, w, h = equation(block.latex, width-8, size*1.1, issues)
        label, small = runs_of(block.label, issues) if block.label.strip() else [], max(14, size*.72)
        extra = line_count(label, width, small)*small*LINE+4 if label else 0

        def draw(x, y, _):
            if data:
                page.picture(data, x+(width-w)/2, y+4, w, h, "Equation", block.latex)
            if label:
                page.text(x, y+h+10, width, extra, [label], small, MUTED, align=PP_ALIGN.CENTER)
        return Piece(h+8+extra, draw, issues=issues)
    if block.type == "steps":
        rows, space, badge = [], size*.5, size*1.25
        # Put the working beside the words when there is room, otherwise underneath.
        for step in block.items:
            runs, inner = runs_of(step.text, issues), width-badge-12
            if not step.latex.strip():
                rows.append((line_count(runs, inner, size)*line, runs, inner, None))
                continue
            beside = inner*.5 if width > 560 else 0
            data, w, h = equation(step.latex, inner-beside, size, issues)
            text = line_count(runs, (beside or inner)-16, size)*line
            rows.append((max(text, h) if beside else text+h+6, runs, (beside or inner)-16, (data, w, h, beside, text)))
        height = sum(r[0] for r in rows)+space*(len(rows)-1)

        def draw(x, y, _):
            for i, (tall, runs, inner, math) in enumerate(rows, 1):
                offset = max(0, (tall-line)/2) if math and math[3] and math[4] <= line*1.1 else 0
                dot = page.box(x, y+offset, badge, badge, ACCENT)
                dot.name = f"Step {i}"
                frame = dot.text_frame
                frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
                frame.vertical_anchor = MSO_ANCHOR.MIDDLE
                frame.paragraphs[0].alignment = PP_ALIGN.CENTER
                page.write(frame.paragraphs[0], [mathtext.Run(str(i))], size*.75, PAPER, True)
                left = x+badge+12
                page.text(left, y+offset, inner, tall-offset if not math else math[4], [runs], size)
                if math and math[0]:
                    data, w, h, beside, text = math
                    page.picture(data, left+beside, y+((tall-h)/2 if beside else text+6), w, h, "Equation", block.items[i-1].latex)
                y += tall+space
        return Piece(height, draw, issues=issues)
    if block.type == "table":
        columns = len(block.header)
        if not columns or any(len(r) != columns for r in block.rows):
            return Piece(0, lambda *_: None, issues=["table rows do not match its header"])
        small = max(14, size*.8)
        cells = [[runs_of(c, issues) for c in row] for row in [block.header, *block.rows]]
        weight = [max(4, min(34, max(len(row[c]) for row in [block.header, *block.rows]))) for c in range(columns)]
        widths = [width*w/sum(weight) for w in weight]
        heights = [max(line_count(c, w-16, small*1.03) for c, w in zip(row, widths))*small*LINE+10 for row in cells]

        def draw(x, y, _):
            shape = page.slide.shapes.add_table(len(cells), columns, *map(Pt, (x, y, width, sum(heights))))
            shape.name = "Table"
            for column, w in zip(shape.table.columns, widths):
                column.width = Pt(w)
            for i, (row, h) in enumerate(zip(cells, heights)):
                shape.table.rows[i].height = Pt(h)
                for j, runs in enumerate(row):
                    cell = shape.table.cell(i, j)
                    cell.margin_left = cell.margin_right = Pt(8)
                    cell.margin_top = cell.margin_bottom = Pt(4)
                    cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = RGBColor.from_string(ACCENT if not i else SOFT if i % 2 == 0 else PAPER)
                    page.write(cell.text_frame.paragraphs[0], runs, small, PAPER if not i else INK, not i)
        return Piece(sum(heights), draw, issues=issues)
    try:
        path = page.figure(block.id)
    except ValueError as exc:
        return Piece(100, lambda *_: None, issues=[str(exc)])
    with Image.open(path) as image:
        ratio = image.width/image.height
    caption, small = runs_of(block.caption, issues) if block.caption.strip() else [], 14
    extra = line_count(caption, width, small)*small*LINE+6 if caption else 0

    def draw(x, y, room):
        h = min(room-extra, width/ratio)
        w = h*ratio
        page.picture(str(path), x+(width-w)/2, y, w, h, "Figure", block.caption or block.id)
        if caption:
            page.text(x, y+h+6, width, extra, [caption], small, MUTED, align=PP_ALIGN.CENTER)
    natural = width/ratio+extra
    return Piece(min(natural, 150+extra), draw, True, issues), natural


def column(page, blocks, x, width, top=TOP, bottom=BOTTOM):
    """Choose the largest text size at which everything fits, then draw. Returns problems."""
    room = bottom-top
    for size in range(BODY, SMALLEST-1, -1):
        measured = [measure(page, b, width, size) for b in blocks]
        pieces = [m[0] if isinstance(m, tuple) else m for m in measured]
        need = sum(p.height for p in pieces)+GAP*(len(pieces)-1)
        if need <= room:
            break
    problems = [i for p in pieces for i in p.issues]
    if need > room:
        problems.append(f"content is {round(100*(need/room-1))}% too tall at the smallest readable size; cut or split the slide")
    spare = max(0, room-need)
    flexible = [i for i, p in enumerate(pieces) if p.flexible]
    heights = [p.height for p in pieces]
    for n, i in enumerate(flexible):
        grow = min(spare/(len(flexible)-n), max(0, measured[i][1]-heights[i]))
        heights[i] += grow
        spare -= grow
    # A short column sits slightly above centre instead of clinging to the title.
    y = top+min(spare*.3, 44)
    for piece, height in zip(pieces, heights):
        piece.draw(x, y, height)
        y += height+GAP
    return problems


def side_width(blocks, figure):
    if len(blocks) == 1 and blocks[0].type == "figure":
        try:
            with Image.open(figure(blocks[0].id)) as image:
                ratio = image.width/image.height
        except ValueError:
            ratio = 1
        return max(300, min(450, (BOTTOM-TOP-30)*ratio))
    return (WIDTH-32)/2


def base_presentation():
    """The stock template, resized to 16:9 with a real title placeholder we control."""
    deck = Presentation()
    deck.slide_width, deck.slide_height = Pt(960), Pt(540)
    layout = deck.slide_layouts[5]
    for owner in (deck.slide_master, layout):
        for shape in list(owner.placeholders):
            if shape.placeholder_format.type == 1:    # TITLE
                shape.left, shape.top, shape.width, shape.height = map(Pt, (LEFT, 26, WIDTH, 60))
            else:
                shape._element.getparent().remove(shape._element)
    return deck, layout


def title(page, slide, x, y, w, h, sizes, color, anchor):
    issues = []
    runs = runs_of(slide.title, issues)
    for run in runs:
        run.bold = True
    for size in sizes:
        if line_count(runs, w, size)*size*LINE <= h:
            break
    else:
        issues.append("title is too long")
    shape = page.slide.shapes.title
    shape.left, shape.top, shape.width, shape.height = map(Pt, (x, y, w, h))
    frame = shape.text_frame
    frame.word_wrap, frame.vertical_anchor = True, anchor
    frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
    paragraph = frame.paragraphs[0]
    paragraph.alignment, paragraph.line_spacing = PP_ALIGN.LEFT, .95
    page.write(paragraph, runs, size, color, True)
    return issues


def build(deck, path, labels, excerpt, figures, cite="Book p. "):
    """Write the PPTX. Return {slide number: [problems]} for the review step."""
    presentation, layout = base_presentation()
    presentation.core_properties.title = deck.title
    problems = {}

    def figure(name):
        return figure_file(name, excerpt, figures)

    for number, slide in enumerate(deck.slides, 1):
        target = presentation.slides.add_slide(layout)
        page, found = Page(target, figure), []
        if slide.kind == "content":
            found += title(page, slide, LEFT, 24, WIDTH, 62, (32, 30, 28, 26, 24), INK, MSO_ANCHOR.MIDDLE)
            page.box(LEFT, 90, 56, 3, ACCENT)
            if not slide.main and not slide.side:
                found.append("slide has no content")
            if slide.side and slide.main:
                right = side_width(slide.side, figure)
                found += column(page, slide.main, LEFT, WIDTH-right-32)
                found += column(page, slide.side, LEFT+WIDTH-right, right)
            elif slide.main or slide.side:
                found += column(page, slide.main or slide.side, LEFT, WIDTH)
        else:
            background = target.background.fill
            background.solid()
            background.fore_color.rgb = RGBColor.from_string(INK)
            opening = slide.kind == "title"
            page.box(LEFT, 150 if opening else 190, 72, 5, "5CC8BE")
            found += title(page, slide, LEFT, 168 if opening else 208, WIDTH-60, 120, (48, 44, 40, 36, 32), PAPER, MSO_ANCHOR.TOP)
            under = [b.text for b in slide.main if b.type == "text"] or ([deck.subtitle] if opening else [])
            if under and under[0].strip():
                page.text(LEFT, 306 if opening else 340, WIDTH-120, 90, [runs_of(under[0], found)], 24, "BFE3DF")
            if len(slide.main) > 1 or slide.side or any(b.type != "text" for b in slide.main):
                found.append(f"a {slide.kind} slide shows only its title and one text block; move the rest to a content slide")
        if not slide.notes.strip():
            found.append("speaker notes are missing")
        cited = [p for p in slide.pages if 1 <= p <= len(labels)]
        if len(cited) != len(slide.pages):
            found.append("cites a page outside the excerpt")
        footer = PAPER if slide.kind != "content" else MUTED
        if cited and cite and slide.kind == "content":
            page.text(LEFT, 508, 600, 16, [[mathtext.Run(cite+", ".join(labels[p-1] for p in sorted(set(cited))))]], 12, footer, name="Source")
        page.text(LEFT+WIDTH-80, 508, 80, 16, [[mathtext.Run(str(number))]], 12, footer, align=PP_ALIGN.RIGHT, name="Page number")
        target.notes_slide.notes_text_frame.text = slide.notes.strip()
        if found:
            problems[number] = found
    path = Path(path)
    draft = path.with_name(path.name+".part")
    presentation.save(draft)
    os.replace(draft, path)
    return problems


def previews(pptx, folder, width=1280):
    """Render with LibreOffice so the review sees what a viewer sees."""
    office = shutil.which("soffice") or shutil.which("libreoffice")
    if not office:
        raise ValueError("LibreOffice is needed to render and check the slides (sudo apt install libreoffice-impress).")
    with tempfile.TemporaryDirectory() as tmp:
        try:
            subprocess.run([office, f"-env:UserInstallation={(Path(tmp)/'profile').as_uri()}", "--headless", "--convert-to",
                            "pdf", "--outdir", tmp, str(pptx)], check=True, capture_output=True, timeout=240)
        except (subprocess.SubprocessError, OSError) as exc:
            raise ValueError(f"LibreOffice could not render the deck: {exc}") from exc
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        files = []
        with pymupdf.open(Path(tmp)/(Path(pptx).stem+".pdf")) as doc:
            for i, page in enumerate(doc, 1):
                scale = width/page.rect.width
                files.append(folder/f"{i:03}.png")
                page.get_pixmap(matrix=pymupdf.Matrix(scale, scale)).save(files[-1])
    return files


def contact_sheets(items, folder, stem, columns=2, rows=3, cell=(760, 428)):
    """Grids of labelled images: [(label, path)]. Fewer, larger images are cheaper to read."""
    from PIL import ImageDraw
    sheets = []
    font = face(True).font_variant(size=24)
    for start in range(0, len(items), columns*rows):
        group = items[start:start+columns*rows]
        used = -(-len(group)//columns)
        sheet = Image.new("RGB", (columns*(cell[0]+12)+12, used*(cell[1]+46)), "#8A949E")
        for i, (label, path) in enumerate(group):
            x, y = 12+(i % columns)*(cell[0]+12), (i//columns)*(cell[1]+46)+36
            ImageDraw.Draw(sheet).text((x, y-31), label, font=font, fill="black")
            with Image.open(path) as image:
                image = image.convert("RGB")
                image.thumbnail(cell)
                sheet.paste(image, (x, y))
        sheets.append(folder/f"{stem}-{len(sheets)+1}.png")
        sheet.save(sheets[-1])
    return sheets
