"""16:9 lecture layouts in points. Content boxes never overlap by design."""
from functools import lru_cache
from io import BytesIO
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from PIL import Image, ImageFont
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE
from pptx.util import Pt

NAVY, INK, TEAL = "102D42", "183D50", "006D69"
MINT, PALE, GOLD, WHITE = "87E2C9", "E5F5F1", "FFB858", "FFFFFF"
LAYOUTS = ("title", "concept", "figure", "equation", "worked-example", "recap")


def formula(source):
    """Return a MathText PNG and nominal width and height in points."""
    from matplotlib.font_manager import FontProperties
    from matplotlib.mathtext import MathTextParser
    import numpy as np

    text = re.sub(r"\\label\{[\w:.-]+\}", "", source).strip()
    text = re.sub(r"\\tag\{([\w.-]+)\}", r"\\quad(\1)", text)
    if (not text or len(text) > 512 or "$" in text or
            re.search(r"\\(?:input|include|write|read|open|href|url|def|newcommand|rule|hspace|begin|end|verb|genfrac|special)", text)):
        raise ValueError("Unsupported equation. Use a single MathText expression.")
    depth = 0
    for c in text:
        depth += (c == "{") - (c == "}")
        if depth > 16:
            raise ValueError("Equation exceeds nesting limit")
    parser = MathTextParser("agg")
    try:
        expr = "$" + text.replace("\n", " ") + "$"
        prop = FontProperties(size=38, math_fontfamily="dejavusans")
        # Bound raster size before allocating at print resolution.
        size = MathTextParser("path").parse(expr, dpi=72, prop=prop)
        if not (0 < size.width <= 1200 and 0 < size.height <= 260):
            raise ValueError("Equation too large")
        parsed = parser.parse(expr, dpi=288, prop=prop)
    except (ValueError, RuntimeError, RecursionError, OverflowError) as exc:
        raise ValueError("Unsupported or oversized equation. Simplify or split it.") from exc
    alpha = Image.fromarray(np.asarray(parsed.image))
    if not alpha.getbbox():
        raise ValueError("Empty equation")
    image = Image.new("RGBA", alpha.size, "#" + NAVY)
    image.putalpha(alpha)
    buf = BytesIO()
    image.save(buf, "PNG")
    return buf.getvalue(), image.width/4, image.height/4


@lru_cache(maxsize=2)
def font(bold):
    try:
        return ImageFont.truetype("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf", 100)
    except OSError as exc:
        raise ValueError("Install DejaVu Sans regular and bold") from exc


def fit(text, width, height, sizes, bold):
    face = font(bold)
    for size in sizes:
        limit = width * 96 / size
        lines = []
        for paragraph in text.splitlines():
            current = ""
            for word in paragraph.split():
                candidate = (current + " " + word).strip()
                if current and face.getlength(candidate) > limit:
                    lines.append(current)
                    current = word
                else:
                    current = candidate
            lines.append(current)
        if (lines and len(lines)*size*1.28 <= height
                and all(face.getlength(line) <= limit for line in lines)):
            return size, lines
    raise ValueError("Text will not fit at readable size. Split the slide and its narration.")


class Canvas:
    def __init__(self, slide, number):
        self.slide, self.number = slide, number
        self.regions = []
        self.report = []

    def region(self, kind, x, y, w, h):
        if min(x, y, w, h) < 0 or x+w > 960.01 or y+h > 540.01:
            raise ValueError(f"Off-slide {kind}")
        for other, l, t, r, b in self.regions:
            if max(x, l) < min(x+w, r)-.1 and max(y, t) < min(y+h, b)-.1:
                raise ValueError(f"Overlapping {kind} and {other}")
        self.regions.append((kind, x, y, x+w, y+h))

    def shape(self, x, y, w, h, color, circle=False):
        kind = MSO_SHAPE.OVAL if circle else MSO_SHAPE.RECTANGLE
        obj = self.slide.shapes.add_shape(kind, *map(Pt, (x,y,w,h)))
        obj.fill.solid()
        obj.fill.fore_color.rgb = RGBColor.from_string(color)
        obj.line.fill.background()
        obj.shadow.inherit = False

    def text(self, name, value, rect, sizes, color=NAVY, bold=False):
        x, y, w, h = rect
        size, lines = fit(value, w, h, sizes, bold)
        height = len(lines)*size*1.28
        y += (h-height)/2
        self.region(name, x,y,w,height)
        shape = self.slide.shapes.add_textbox(*map(Pt, (x,y,w,height)))
        shape.name = name
        frame = shape.text_frame
        frame.auto_size = MSO_AUTO_SIZE.NONE
        frame.word_wrap = False
        frame.vertical_anchor = MSO_ANCHOR.MIDDLE
        frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
        frame.text = "\n".join(lines)
        for paragraph in frame.paragraphs:
            paragraph.space_before = paragraph.space_after = Pt(0)
            paragraph.line_spacing = Pt(size*1.24)
            for run in paragraph.runs:
                run.font.name = "DejaVu Sans"
                run.font.size, run.font.bold = Pt(size), bold
                run.font.color.rgb = RGBColor.from_string(color)
        if name in ("Title", "Body"):
            self.report.append(f"{name} {size} pt")

    def picture(self, data, dims, rect, equation=False):
        x,y,w,h = rect
        aw,ah = dims
        scale = min(w/aw, h/ah)
        if equation:
            scale = min(1.23, scale)
            if scale*38 < 24:
                raise ValueError("Equation too wide. Split it before export.")
        elif scale > .75:
            self.report.append("Check low-resolution figure labels")
        pw,ph = aw*scale, ah*scale
        left,top = x+(w-pw)/2,y+(h-ph)/2
        name = "Equation" if equation else "Figure"
        self.region(name, left,top,pw,ph)
        obj = self.slide.shapes.add_picture(BytesIO(data), *map(Pt, (left,top,pw,ph)))
        obj.name = name


def compose(slide, row, i, count, root):
    visual = next((k for k in ("figure","equation") if k in row), None)
    layout = row.get("layout", visual or ("title" if i == 1 else "recap" if i == count else "concept"))
    if layout not in LAYOUTS or (layout in ("equation","figure") and layout != visual):
        raise ValueError("Unknown layout or missing matching visual")
    if visual and layout not in (visual, "worked-example"):
        raise ValueError("Visual requires its matching layout or worked-example")
    c = Canvas(slide, i)
    dark = layout in ("title","recap")
    if dark:
        c.shape(0,0,960,540,NAVY)
    accent = MINT if dark else TEAL
    c.shape(52,41,24,5,GOLD if dark else TEAL)
    label = {"title":"OPENING", "worked-example":"WORKED EXAMPLE",
             "figure":"FIGURE", "equation":"EQUATION", "concept":"CONCEPT", "recap":"RECAP"}[layout]
    c.text("Section",label,(88,28,420,30),[14],accent,True)
    c.text("Page",f"{i:02} / {count:02}",(814,28,100,30),[14],accent,True)
    c.shape(52,504,856,3,"345368" if dark else "D6E8E6")
    c.shape(52,504,856*i/count,3,GOLD if dark else TEAL)
    title,body = row["title"],row["body"]
    if dark:
        for d,color in [(258,"17445A"),(196,"1B6171"),(132,"27867E"),(70,MINT)]:
            c.shape(788-d/2,262-d/2,d,d,color,True)
        c.shape(772,246,32,32,GOLD,True)
        c.text("Title",title,(52,87,580,201),[48,44,40,36,32],WHITE,True)
        c.text("Body",body,(54,301,570,161),[28,26,24],MINT)
    elif visual:
        c.text("Title",title,(52,72,856,102),[38,36,34,30],NAVY,True)
        c.text("Body",body,(52,176,856,80),[28,26,24],INK)
        if visual == "figure":
            path = (root / row["figure"]).resolve()
            if not path.is_relative_to(root) or not path.is_file():
                raise ValueError("Missing or unsafe local figure")
            data = path.read_bytes()
            with Image.open(BytesIO(data)) as img:
                dims = img.size
            c.picture(data,dims,(52,263,856,222))
            c.report.append("Inspect figure labels at presentation size")
        else:
            c.shape(52,272,856,197,PALE)
            c.shape(52,272,6,197,TEAL)
            eq = row["equation"]
            if re.fullmatch(r"[a-zA-Z0-9 +*/().,=\-]+",eq) and len(eq) <= 32:
                c.text("Formula",eq,(88,295,790,150),[38,34,30,26,24],TEAL,True)
                c.report.append("Editable equation")
            else:
                data,w,h = formula(eq)
                c.picture(data,(w,h),(78,286,804,170),True)
                c.report.append("Equation PNG · source retained")
    else:
        c.shape(52,98,856,1,"BBD8D4")
        c.text("Title",title,(52,116,856,134),[42,38,34,30],NAVY,True)
        c.shape(52,270,856,197,PALE if layout == "concept" else "FFF2DC")
        c.shape(52,270,6,197,TEAL if layout == "concept" else GOLD)
        c.text("Body",body,(82,285,795,168),[32,30,28,26,24],INK)
    return f"Slide {i} · {layout} · " + " · ".join(c.report)


def previews(folder, count):
    office = shutil.which("soffice") or shutil.which("libreoffice")
    raster = shutil.which("pdftoppm")
    if not office or not raster:
        return "Preview unavailable. Install LibreOffice Impress and poppler-utils."
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        commands = [
            [office, "-env:UserInstallation="+(root/"profile").as_uri(),
             "--headless", "--convert-to", "pdf", "--outdir", tmp,
             str((folder/"lecture.pptx").resolve())],
            [raster, "-scale-to", "1280", "-png", str(root/"lecture.pdf"), str(root/"slide")]]
        try:
            for cmd in commands:
                subprocess.run(cmd, timeout=120, capture_output=True, check=True)
        except (OSError, subprocess.SubprocessError):
            return "Preview failed. Inspect the exported deck manually."
        files = sorted(root.glob("slide-*.png"), key=lambda f: int(f.stem.split("-")[-1]))
        if len(files) != count:
            raise ValueError("Rendered page count changed")
        (folder/"preview").mkdir()
        for i, path in enumerate(files, 1):
            shutil.copyfile(path, folder/"preview"/f"{i:03}.png")
    return "Rendered with LibreOffice. Inspect all slides before delivery."
