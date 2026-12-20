"""Read text and locate visuals without writing into the textbook directory."""
from contextlib import redirect_stdout
import sys
from collections import Counter
from hashlib import sha256
import re

from b2s_reader import Block


def engine():
    try:
        import pymupdf as pdf
    except ImportError:
        raise ValueError("Install Book2Slides with the pdf extra to import PDF files.") from None
    return pdf


def fingerprint(path):
    checksum = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda:stream.read(1024*1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def document(path):
    try:
        doc = engine().open(path)
    except RuntimeError as exc:
        raise ValueError("Cannot open PDF. Check the document.") from exc
    if doc.needs_pass or not doc.is_pdf or not doc.page_count:
        doc.close()
        raise ValueError("Choose an unlocked PDF with at least one page.")
    return doc


def page_numbers(expression, count):
    if not expression:
        raise ValueError("Choose PDF pages such as 2-6,9")
    pages = set()
    for part in expression.split(","):
        if not re.fullmatch(r"[0-9]+(?:-[0-9]+)?",part):
            raise ValueError("Choose PDF pages such as 2-6,9")
        a, b = int(part.split("-")[0]), int(part.split("-")[-1])
        if not 1 <= a <= b <= count:
            raise ValueError(f"Select PDF pages between 1 and {count} in ascending ranges")
        pages.update(range(a,b+1))
    return sorted(pages)


def render_page(path, number, box=None, width=1150):
    pdf = engine()
    with redirect_stdout(sys.stderr), document(path) as doc:
        if not 1 <= number <= doc.page_count:
            raise ValueError("PDF page unavailable")
        page = doc[number-1]
        clip = (pdf.Rect(box)*page.rotation_matrix & page.rect) if box else page.rect
        if clip.is_empty or clip.is_infinite:
            raise ValueError("Invalid PDF crop")
        scale = min(width/clip.width, 2100/clip.height, 5)
        return page.get_pixmap(matrix=pdf.Matrix(scale,scale),clip=clip,annots=False).tobytes("png")


def display_pdf_text(value):
    """Replace non-text glyph codes forbidden in XML, leaving the raw PDF intact.

    In particular, legacy math-extension fonts may expose C0 control codes for
    visible delimiters. Keep their original geometry for math recognition, but
    mark them as unreadable in plain extracted prose and slide notes.
    """
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "\ufffd", value)


def lines_on(page):
    pdf = engine()
    info = page.get_text("dict",flags=pdf.TEXTFLAGS_DICT & ~pdf.TEXT_PRESERVE_IMAGES,sort=True)
    lines = []
    for block in info["blocks"]:
        for line in block.get("lines",[]):
            text = display_pdf_text("".join(span["text"] for span in line["spans"])).strip()
            if text:
                size = max(span["size"] for span in line["spans"])
                lines.append((text,size,pdf.Rect(line["bbox"])))
    return lines


def regions(page, lines, warnings):
    pdf = engine()
    areas = []
    bounds = page.rect*page.derotation_matrix
    drawings = page.get_drawings()
    if drawings:
        try:
            for table in page.find_tables(strategy="lines_strict").tables:
                if table.row_count>=2 and table.col_count>=2:
                    areas.append(("Table",pdf.Rect(table.bbox), ""))
        except (ValueError,RuntimeError,IndexError):
            warnings.append("Check table boundaries manually.")
    for image in page.get_image_info():
        box = pdf.Rect(image["bbox"]) & bounds
        if box.width >= 48 and box.height >= 32 and box.get_area()<bounds.get_area()*.9:
            if not any((box & r).get_area() > .8*box.get_area() for _,r,_ in areas):
                areas.append(("Figure",box,""))
    if drawings:
        for box in page.cluster_drawings(drawings=drawings):
            if box.width < 60 or box.height < 40 or box.get_area() > .85*bounds.get_area():
                continue
            if any(box.intersects(r) for _,r,_ in areas):
                continue
            if any(re.match(r"^fig(?:ure)?\.?\s*\d",t,re.I) and abs(r.y0-box.y1)<48
                   and r.x1>box.x0 and r.x0<box.x1 for t,_,r in lines):
                areas.append(("Figure",box,""))
    from b2s_math_ocr import equation_regions
    for box, caption in equation_regions(page, [r for _,r,_ in areas]):
        areas.append(("Equation",box,caption))
    for kind, box, caption in sorted(areas,key=lambda area:area[1].y0):
        if not caption or kind=="Equation":
            pattern = {"Figure":r"^(?:fig(?:ure)?\.?|ill(?:ustration)?\.?)\s*\d",
                       "Table":r"^table\s*\d","Equation":r"^equation\s*\d"}[kind]
            near = [(min(abs(rect.y0-box.y1),abs(rect.y1-box.y0)),t) for t,_,rect in lines
                    if re.match(pattern,t,re.I) and rect.x1>box.x0 and rect.x0<box.x1]
            if near and min(near)[0] < 55:
                caption = min(near)[1]
        yield kind, list((box+(-3,-3,3,3)) & bounds), display_pdf_text(caption)


def read_pdf(path, expression=None):
    signature = fingerprint(path)
    blocks = []
    with redirect_stdout(sys.stderr), document(path) as doc:
        pages = page_numbers(expression,len(doc)) if expression is not None else range(1,len(doc)+1)
        toc = {}
        for level,title,number in doc.get_toc():
            if number>0 and title.strip():
                toc.setdefault(number,[]).append((level,display_pdf_text(title.strip())))
        previous = 0
        structured = bool(toc)
        for number in pages:
            page = doc[number-1]
            lines = lines_on(page)
            count = Counter()
            for text,size,_ in lines:
                count[round(size)] += len(text)
            body = count.most_common(1)[0][0] if count else 12
            headings = list(toc.get(number,[]))
            if not headings:
                for text,size,rect in lines:
                    if (len(text)<110 and len(text)>2 and not re.search(r"[=≈]",text)
                            and (re.match(r"^(chapter|part|section)\s+\w+",text,re.I)
                                 or size>=max(15,body*1.32))):
                        headings.append((1 if size>body*1.65 else 2,text))
                        break
            structured = structured or bool(headings)
            if not headings and (not blocks or previous!=number-1 or not structured):
                headings = [(1,f"Page {number}")]
            previous = number
            offset = len(blocks)
            def add(kind,text,level=0):
                uid = sha256(f"{signature}:{number}:{len(blocks)-offset}:{text}".encode()).hexdigest()[:12]
                block = Block(f"b-{uid}-1",path.name,number,number,kind,text,level,text if level else "")
                blocks.append(block)
                return block
            for level,title in headings:
                add("Header",title,level)
            content = "\n".join(t for t,_,_ in lines)
            block = add("PDFPage",content or f"Page {number}")
            if not content:
                block.warnings.append("No text detected. Run OCR before drafting from this page.")
            if "\ufffd" in content:
                block.warnings.append("Check unreadable characters in the extracted text.")
            for i,(kind,box,caption) in enumerate(regions(page,lines,block.warnings),1):
                label = f"{kind} · p. {number}"
                block.figures.append(dict(path=f"page-{number}-{kind.lower()}-{i}.png",
                    caption=caption or label,alt=label,label="",sha256=signature,
                    pdf=dict(file=path.name,page=number,box=box,kind=kind)))
    return blocks
