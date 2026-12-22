"""16:9 lecture layouts in points. Content boxes never overlap by design."""
from functools import lru_cache
from io import BytesIO
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from PIL import Image, ImageFont, ImageDraw
from b2s_figures import settings
from b2s_theme import Design, THEMES
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE
from pptx.util import Pt

NAVY, INK, TEAL = "102D42", "183D50", "006D69"
MINT, PALE, GOLD, WHITE = "87E2C9", "E5F5F1", "FFB858", "FFFFFF"
LAYOUTS = ("title", "concept", "figure", "equation", "worked-example", "recap")


def expression(source):
    text = re.sub(r"\\label\{[\w:.-]+\}", "", source).strip()
    text = re.sub(r"\\tag\{([\w.-]+)\}", r"\\quad(\1)", text)
    if (not text or len(text)>512 or "$" in text or
            re.search(r"\\(?:input|include|write|read|open|href|url|def|newcommand|rule|hspace|begin|end|verb|genfrac|special)",text)):
        raise ValueError("Unsupported equation. Use a single MathText expression.")
    return text


def formula(source):
    """Return a MathText PNG and nominal width and height in points."""
    from matplotlib.font_manager import FontProperties
    from matplotlib.mathtext import MathTextParser
    import numpy as np

    text = expression(source)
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


@lru_cache(maxsize=4)
def font(bold, serif=False):
    try:
        family = "DejaVuSerif" if serif else "DejaVuSans"
        name = family + ("-Bold" if bold else "") + ".ttf"
        try:
            return ImageFont.truetype(name, 100)
        except OSError:
            from matplotlib import get_data_path
            return ImageFont.truetype(str(Path(get_data_path()) / "fonts" / "ttf" / name), 100)
    except OSError as exc:
        raise ValueError("Install DejaVu Sans and Serif regular and bold") from exc


def fit(text, width, height, sizes, bold, serif=False):
    face = font(bold, serif)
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
        self.serif = False
        self.text_style={}
        self.text_bg={}
        self.preview = None if slide is not None else Image.new("RGB",(960,540),"white")

    def region(self, kind, x, y, w, h):
        if min(x, y, w, h) < 0 or x+w > 960.01 or y+h > 540.01:
            raise ValueError(f"Off-slide {kind}")
        for other, l, t, r, b in self.regions:
            if max(x, l) < min(x+w, r)-.1 and max(y, t) < min(y+h, b)-.1:
                raise ValueError(f"Overlapping {kind} and {other}")
        self.regions.append((kind, x, y, x+w, y+h))

    def shape(self, x, y, w, h, color, circle=False):
        if self.preview is not None:
            draw = ImageDraw.Draw(self.preview)
            (draw.ellipse if circle else draw.rectangle)((x,y,x+w,y+h), fill="#"+color)
            return
        kind = MSO_SHAPE.OVAL if circle else MSO_SHAPE.RECTANGLE
        obj = self.slide.shapes.add_shape(kind, *map(Pt, (x,y,w,h)))
        obj.fill.solid()
        obj.fill.fore_color.rgb = RGBColor.from_string(color)
        obj.line.fill.background()
        obj.shadow.inherit = False

    def text(self, name, value, rect, sizes, color=NAVY, bold=False):
        x, y, w, h = rect
        serif = self.serif and name == "Title"
        if name in ("Title","Body") and self.text_style:
            style=self.text_style
            if style.get("font","auto")!="auto":serif=style["font"]=="serif"
            prefix=name.lower()
            maximum=style.get(prefix+"_size")
            if maximum:
                floor=26 if name=="Title" else 18
                sizes=sorted(set([maximum,floor]+list(range(floor,maximum+1,2))),reverse=True)
            chosen=style.get(prefix+"_color")
            if chosen:
                if contrast(chosen,self.text_bg.get(name,"FFFFFF"))<3:
                    raise ValueError(name+" text color has insufficient contrast. Choose automatic or a contrasting color.")
                color=chosen
        size, lines = fit(value, w, h, sizes, bold, serif)
        height = len(lines)*size*1.28
        y += (h-height)/2
        self.region(name, x,y,w,height)
        if self.preview is not None:
            draw = ImageDraw.Draw(self.preview)
            face = font(bold,serif).font_variant(size=size)
            for i, line in enumerate(lines):
                draw.text((x,y+(i+.5)*size*1.28),line,fill="#"+color,font=face,anchor="lm")
            return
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
                run.font.name = "DejaVu Serif" if serif else "DejaVu Sans"
                run.font.size, run.font.bold = Pt(size), bold
                run.font.color.rgb = RGBColor.from_string(color)
        if name in ("Title", "Body"):
            self.report.append(f"{name} {size} pt")

    def picture(self, data, dims, rect, equation=False, logo=False, view=None):
        x,y,w,h = rect
        aw,ah = dims
        scale = min(w/aw, h/ah)
        if equation:
            scale = min(1.23, scale)
            if scale*38 < 24:
                raise ValueError("Equation too wide. Split it before export.")
        elif scale > .75 and not logo:
            self.report.append("Check low-resolution figure labels")
        if view:
            scale *= view["scale"]/100
        pw,ph = aw*scale, ah*scale
        left,top = x+(w-pw)/2,y+(h-ph)/2
        if view:
            left,top = x+(w-pw)*view["x"]/100,y+(h-ph)*view["y"]/100
            self.frame = (x,y,w,h)
        name = "Logo" if logo else "Equation" if equation else "Figure"
        self.region(name, left,top,pw,ph)
        if self.preview is not None:
            image = Image.open(BytesIO(data)).convert("RGBA").resize((max(1,round(pw)),max(1,round(ph))))
            self.preview.paste(image,(round(left),round(top)),image)
            return
        obj = self.slide.shapes.add_picture(BytesIO(data), *map(Pt, (left,top,pw,ph)))
        obj.name = name


def motif(c, theme, t, bg, accent, pop):
    """Editable cover marks, all contained in the right-hand column."""
    if theme == "atlas":
        for d,color in [(244,accent),(228,bg),(172,accent),(152,bg),(96,accent),(46,pop)]:
            c.shape(788-d/2,263-d/2,d,d,color,True)
    elif theme == "folio":
        for j in range(3):
            x,y = 676+23*j,134+21*j
            c.shape(x,y,165,210,accent)
            c.shape(x+3,y+3,159,204,bg)
        c.shape(742,178,5,204,pop)
        for i,w in enumerate([95,68,95,81,53]):
            c.shape(766,217+i*19,w,4,accent)
    elif theme == "signal":
        for i,h in enumerate([36,74,126,206,112,54,88,164,234,134,72,36]):
            c.shape(660+i*21,265-h/2,11,h,pop if i in (3,8) else accent)
    else:
        for j in range(3):
            for i in range(3):
                x,y = 662+i*84,142+j*84
                c.shape(x,y,73,73,pop if i==j else accent,True)
                if i!=j:
                    c.shape(x+10,y+10,53,53,bg,True)


def local_picture(root,name):
    path = (root / name).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError("Missing or unsafe local figure")
    return path.read_bytes()


def draw_figure(c, row, root, ink, accent, full=False):
    view = settings(row.get("figure_view", {}))
    if "_pdf_bytes" in row:
        data = row["_pdf_bytes"]
    else:
        data = local_picture(root,row["figure"])
    with Image.open(BytesIO(data)) as img:
        dims = img.size
        if any(view["crop"]):
            c.report.append("Check that the crop still matches the caption")
            left, top, right, bottom = view["crop"]
            w, h = dims
            box = (int(w*left/100), int(h*top/100), w-int(w*right/100), h-int(h*bottom/100))
            part = img.crop(box).convert("RGBA")
            dims = part.size
            buf = BytesIO()
            part.save(buf, "PNG")
            data = buf.getvalue()
    caption = " ".join(row.get("caption", "").split())
    reference = " ".join(row.get("reference", "").split())
    description = " · ".join(filter(None,(caption, reference)))
    if description:
        for name, text, x, width, color in [
                ("Caption",caption,52,606,ink), ("Reference",reference,672,236,accent)]:
            if not text:
                continue
            shown = text
            while True:
                try:
                    fit(shown,width,39,[14,13,12],False)
                    break
                except ValueError:
                    shown = shown[:min(150,len(shown)-2)].rstrip()+"…"
            if shown != text:
                c.report.append(name+" shortened on slide. See image description for full text.")
            c.text(name,shown,(x,458 if not full else 493,width,39),[14,13,12],color)
    end = 450 if description else 485
    placement = view["placement"]
    if placement == "auto":
        placement = "side" if dims[0]/dims[1] < 1.65 else "wide"
    if full:
        frame = (0,0,960,487 if description else 540)
        c.report.append("Full-screen figure · slide text retained in storyboard")
    elif placement == "side":
        c.text("Body",row["body"],(52,180,355,end-180),[28,26,24],ink)
        frame = (430,180,478,end-180)
        c.report.append("Side-by-side figure")
    else:
        c.text("Body",row["body"],(52,176,856,80),[28,26,24,22,20,18],ink)
        frame = (52,263,856,end-263)
    x,y,w,h = frame
    c.shape(*frame,WHITE)
    c.picture(data,dims,frame,view=view)
    if c.slide is not None and description:
        c.slide.shapes[-1]._element.nvPicPr.cNvPr.set("descr",description)
    c.report.append("Inspect figure labels at presentation size")


def preview_result(c,geometry):
    if geometry is not None:
        geometry.update({key:(x,y,r-x,b-y) for key,x,y,r,b in c.regions})
        if hasattr(c,"frame"):
            geometry["frame"] = c.frame
    return c.preview


def contrast(a,b):
    def luminance(color):
        rgb=[int(color[i:i+2],16)/255 for i in (0,2,4)]
        r,g,b=[v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4 for v in rgb]
        return .2126*r+.7152*g+.0722*b
    x,y=sorted((luminance(a),luminance(b)))
    return (y+.05)/(x+.05)


def checked_text_style(value):
    keys={"font","title_size","body_size","title_color","body_color"}
    if not isinstance(value,dict) or set(value)-keys:
        raise ValueError("Invalid slide text properties.")
    if value.get("font","auto") not in ("auto","sans","serif"):
        raise ValueError("Choose an available font family.")
    for field,lo,hi in (("title_size",26,54),("body_size",18,36)):
        if field in value and (type(value[field]) is not int or not lo<=value[field]<=hi):
            raise ValueError("Choose a readable font size.")
    for field in ("title_color","body_color"):
        if field in value and (not isinstance(value[field],str) or not re.fullmatch("[0-9A-F]{6}",value[field])):
            raise ValueError("Invalid text color.")
    return value


def manual_boxes(visual):
    """Default instructor-arranged content frames in slide points."""
    if visual:
        return {"Title":[52,70,856,78],"Body":[52,151,856,72],"Visual":[52,232,856,260]}
    return {"Title":[52,104,856,142],"Body":[52,260,856,224]}


def checked_boxes(boxes, visual=None):
    """Reject overlaps, non-finite values and boxes outside the teaching area."""
    import math
    required={"Title","Body"} | ({"Visual"} if visual else set())
    if not isinstance(boxes,dict) or set(boxes)!=required:
        raise ValueError("Arrange all slide elements or reset to automatic layout.")
    result={}
    for key,rect in boxes.items():
        if not isinstance(rect,list) or len(rect)!=4 or any(type(v) not in (int,float) or not math.isfinite(v) for v in rect):
            raise ValueError("Invalid element geometry.")
        x,y,w,h=rect
        if x<32 or y<68 or w<100 or h<40 or x+w>928.01 or y+h>498.01:
            raise ValueError("Keep elements inside the slide teaching area.")
        for other,(a,b,c,d) in result.items():
            if max(x,a)<min(x+w,a+c)-.1 and max(y,b)<min(y+h,b+d)-.1:
                raise ValueError(f"{key} overlaps {other}.")
        result[key]=rect
    return result


def arranged(c,row,boxes,visual,root,t,ink,accent,bg):
    """Draw the same explicit content frames in preview and native PPTX."""
    c.text("Title",row["title"],boxes["Title"],[42,38,34,30,26],ink,True)
    c.text("Body",row["body"],boxes["Body"],[30,28,26,24,22,20,18],ink)
    if not visual:
        return
    x,y,w,h=boxes["Visual"]
    if visual=="figure":
        view=settings(row.get("figure_view",{}))
        data=row["_pdf_bytes"] if "_pdf_bytes" in row else local_picture(root,row["figure"])
        with Image.open(BytesIO(data)) as img:
            if any(view["crop"]):
                c.report.append("Check that the crop still matches the caption")
                a,b,d,e=view["crop"]
                iw,ih=img.size
                img=img.crop((int(iw*a/100),int(ih*b/100),iw-int(iw*d/100),ih-int(ih*e/100)))
                buf=BytesIO(); img.save(buf,"PNG"); data=buf.getvalue()
            dims=img.size
        desc=" ".join(filter(None,[row.get("caption",""),row.get("reference","")])).strip()
        reserve=36 if desc else 0
        if h-reserve<40:
            raise ValueError("Leave room for the figure and its source caption.")
        c.shape(x,y,w,h-reserve,WHITE)
        c.picture(data,dims,(x,y,w,h-reserve),view=view)
        if desc:
            shown=desc
            while shown:
                try:
                    fit(shown,w,reserve,[14,13,12],False); break
                except ValueError:
                    shown=shown[:-5].rstrip("…")+"…" if len(shown)>6 else ""
            if not shown:
                raise ValueError("Expand the figure to show its source caption.")
            c.text("Caption",shown,(x,y+h-reserve,w,reserve),[14,13,12],ink)
            if c.slide is not None:
                # The figure remains an editable picture; preserve complete caption as alt text.
                for obj in c.slide.shapes:
                    if obj.name=="Figure":
                        obj._element.nvPicPr.cNvPr.set("descr",desc)
    elif visual=="equation":
        eq=row["equation"]
        if re.fullmatch(r"[a-zA-Z0-9 +*/().,=\-]+",eq) and len(eq)<=32:
            c.text("Formula",eq,(x,y,w,h),[38,34,30,26,24],accent,True)
        else:
            data,a,b=formula(eq); c.picture(data,(a,b),(x,y,w,h),True)
    else:
        from b2s_science import draw
        from b2s_motion import SCENES
        from b2s_story import STEPS
        spec=row["science"]
        if spec["kind"] in SCENES or spec["kind"] in STEPS:
            raise ValueError("Animated sequences retain their automatic layout.")
        # Preserve the authored scientific specification. Native drawing stays
        # editable inside a group; animated posters keep their existing marker.
        scale=min(w/896,h/288)
        if scale<.65:
            raise ValueError("Keep scientific diagrams large enough to read.")
        dw,dh=896*scale,288*scale
        left,top=x+(w-dw)/2,y+(h-dh)/2
        c.region("Scientific visual",left,top,dw,dh)
        if c.preview is not None:
            temp=Canvas(None,c.number)
            temp.shape(0,0,960,540,bg)
            draw(temp,spec,t,ink,accent)
            pic=temp.preview.crop((32,210,928,498)).resize((round(dw),round(dh)),Image.Resampling.LANCZOS)
            c.preview.paste(pic,(round(left),round(top)))
        else:
            from types import SimpleNamespace
            group=c.slide.shapes.add_group_shape()
            temp=Canvas(SimpleNamespace(shapes=group.shapes),c.number)
            temp.shape(32,210,896,288,bg)
            draw(temp,spec,t,ink,accent)
            group.left,group.top,group.width,group.height=map(Pt,(left,top,dw,dh))
            group.name="Scientific visual"
    c.report.append("Instructor-arranged elements")


def compose(slide, row, i, count, root, design=Design(),geometry=None):
    visual = next((k for k in ("figure","equation","science") if k in row), None)
    layout = row.get("layout", visual or ("title" if i == 1 else "recap" if i == count else "concept"))
    if layout not in LAYOUTS+("science",) or (layout in ("equation","figure","science") and layout != visual):
        raise ValueError("Unknown layout or missing matching visual")
    if visual and layout not in (visual, "worked-example"):
        raise ValueError("Visual requires its matching layout or worked-example")
    c = Canvas(slide, i)
    t = THEMES[design.theme]
    c.serif = t.serif
    cover = layout in ("title","recap")
    dark = design.mode == "dark" or (cover and design.mode == "mixed")
    bg, ink, accent = (t.night,WHITE,t.glow) if dark else (t.paper,t.ink,t.accent)
    pop = t.highlight if dark else t.ink
    c.text_style=checked_text_style(row.get("text_style",{}))
    c.text_bg={"Title":bg,"Body":t.tint if not visual and not cover and "element_boxes" not in row else bg}
    c.shape(0,0,960,540,bg)
    if "citation" in row and visual!="figure":
        citation = row["citation"]
        if len(citation)>94:
            citation = "…"+citation[-93:]
        c.text("PDF source",citation,(52,509,856,29),[12,11,10],ink)
    if "element_boxes" in row:
        boxes=checked_boxes(row["element_boxes"],visual)
        if design.logo:
            with Image.open(BytesIO(design.logo)) as logo:
                c.shape(324,19,98,48,WHITE)
                c.picture(design.logo,logo.size,(329,22,88,42),logo=True)
        if design.brand:
            c.text("Institution",design.brand,(436 if design.logo else 318,26,
                   357 if design.logo else 475,34),[15,14,13,12],ink,True)
        c.text("Page",f"{i:02} / {count:02}",(814,28,110,30),[14],accent,True)
        c.shape(52,504,856,3,accent)
        arranged(c,row,boxes,visual,root,t,ink,accent,bg)
        if slide is None:
            image=preview_result(c,geometry)
            if geometry is not None:
                geometry.update({"Arrange "+k:tuple(v) for k,v in boxes.items()})
            return image
        return f"Slide {i} · instructor-arranged · " + " · ".join(c.report)
    if visual == "figure" and settings(row.get("figure_view", {}))["placement"] == "full":
        draw_figure(c,row,root,ink,accent,full=True)
        if slide is None:
            return preview_result(c,geometry)
        return f"Slide {i} · {layout} · " + " · ".join(c.report)
    c.shape(52,41,24,5,pop if dark else accent)
    label = {"title":"OPENING", "worked-example":"WORKED EXAMPLE",
             "science":"SCIENTIFIC VISUAL", "figure":"FIGURE", "equation":"EQUATION", "concept":"CONCEPT", "recap":"RECAP"}[layout]
    if visual=="science":
        from b2s_science import TEMPLATES,validate
        label = TEMPLATES[validate(row["science"])["kind"]][0].upper()
    if layout=="figure":
        label = row.get("visual_kind","Figure").upper()
    c.text("Section",label,(88,28,215,30),[14],accent,True)
    if design.logo:
        with Image.open(BytesIO(design.logo)) as logo:
            c.shape(324,19,98,48,WHITE)
            c.picture(design.logo,logo.size,(329,22,88,42),logo=True)
    if design.brand:
        c.text("Institution",design.brand,(436 if design.logo else 318,26,
                                          357 if design.logo else 475,34),[15,14,13,12],ink,True)
    c.text("Page",f"{i:02} / {count:02}",(814,28,110,30),[14],accent,True)
    c.shape(52,504,856,3,"51647A" if dark else "D8DEE5")
    c.shape(52,504,856*i/count,3,pop if dark else accent)
    title,body = row["title"],row["body"]
    if cover:
        try:
            fit(title,580,201,[48,44,40,36,32],True,c.serif)
            fit(body,570,161,[28,26,24],False)
        except ValueError:
            c.text("Title",title,(52,80,856,188),[44,40,36,32,28],ink,True)
            c.text("Body",body,(54,277,850,190),[30,28,26,24],accent)
            c.report.append("Full-width opening")
        else:
            motif(c,design.theme,t,bg,accent,pop)
            c.text("Title",title,(52,87,580,201),[48,44,40,36,32],ink,True)
            c.text("Body",body,(54,301,570,161),[28,26,24],accent)
    elif visual=="science":
        from b2s_science import draw
        c.text("Title",title,(52,70,856,76),[36,32,29,26],ink,True)
        c.text("Body",body,(52,147,856,72),[24,22,20,18],ink)
        draw(c,row["science"],t,ink,accent)
    elif visual:
        c.text("Title",title,(52,72,856,102),[38,36,34,30],ink,True)
        if visual == "figure":
            draw_figure(c,row,root,ink,accent)
        else:
            c.text("Body",body,(52,176,856,80),[28,26,24,22,20,18],ink)
            c.shape(52,272,856,197,t.tint)
            c.shape(52,272,6,197,t.accent)
            eq = row["equation"]
            if re.fullmatch(r"[a-zA-Z0-9 +*/().,=\-]+",eq) and len(eq) <= 32:
                c.text("Formula",eq,(88,295,790,150),[38,34,30,26,24],t.accent,True)
                c.report.append("Editable equation")
            else:
                data,w,h = formula(eq)
                c.picture(data,(w,h),(78,286,804,170),True)
                c.report.append("Equation PNG · source retained")
    else:
        c.shape(52,98,856,1,accent)
        c.text("Title",title,(52,116,856,134),[42,38,34,30],ink,True)
        c.shape(52,270,856,197,t.tint)
        c.shape(52,270,6,197,t.accent if layout == "concept" else t.highlight)
        c.text("Body",body,(82,285,795,168),[32,30,28,26,24],t.ink)
    if slide is None:
        return preview_result(c,geometry)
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
