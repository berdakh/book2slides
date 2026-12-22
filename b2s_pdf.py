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


# Prose OCR is deliberately separate from the native math-region recognizer.
# Old read_pdf() output and source IDs must remain byte-for-byte compatible.
def corrupt_text(text):
    """Detect substantial decoding damage, not an occasional scientific glyph."""
    import unicodedata
    chars = [c for c in text if not c.isspace()]
    bad = sum(c == "\ufffd" or unicodedata.category(c) in ("Co", "Cc", "Cs") for c in chars)
    return bad >= 3 and bad / max(1, len(chars)) >= .08


def text_recovery_reason(page, text, warnings=()):
    if corrupt_text(text):
        return "corrupted text"
    # MuPDF may substitute raw CIDs for unknown characters. Those can look
    # deceptively printable (e.g. a shifted alphabet). Diagnose without that
    # fallback, but leave the legacy native source extraction unchanged.
    pdf = engine()
    diagnostic = page.get_text("text", flags=pdf.TEXTFLAGS_TEXT & ~pdf.TEXT_USE_CID_FOR_UNKNOWN_UNICODE)
    if corrupt_text(diagnostic):
        return "corrupted text"
    # Distinguish an image-only scan from an intentionally blank or diagram-only page.
    little_text = sum(c.isalpha() for c in text) < 12 or any(
        w.startswith("No text detected") for w in warnings)
    if little_text:
        bounds = page.rect * page.derotation_matrix
        if any((engine().Rect(im["bbox"]) & bounds).get_area() >= .45 * bounds.get_area()
               for im in page.get_image_info()):
            return "image-only or sparse scanned page"
    return None


def ocr_prose(page):
    """Bounded local English OCR; return a conservative candidate, not math truth."""
    import csv
    import io
    import os
    import shutil
    import subprocess
    executable = shutil.which("tesseract")
    if not executable:
        raise ValueError("Tesseract is not installed (on Ubuntu: tesseract-ocr and tesseract-ocr-eng).")
    # Up to roughly 10 MP, one page at a time; never write a modified PDF.
    scale = min(300 / 72, 3300 / max(page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=engine().Matrix(scale, scale), colorspace=engine().csGRAY, alpha=False, annots=False)
    env = dict(os.environ, OMP_THREAD_LIMIT="2")
    try:
        result = subprocess.run([executable, "stdin", "stdout", "-l", "eng", "--psm", "3", "tsv"],
                                input=pix.tobytes("png"), stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, timeout=60, env=env, check=True)
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise ValueError("Local OCR failed or timed out. Inspect the source page.") from exc
    lines, confidence = {}, []
    for row in csv.DictReader(io.StringIO(result.stdout.decode("utf8", "replace")), delimiter="\t"):
        word = display_pdf_text(row.get("text") or "").strip()
        try:
            score = float(row["conf"])
        except (KeyError, ValueError, TypeError):
            continue
        if row.get("level") == "5" and word and 0 <= score <= 100:
            key = tuple(row[k] for k in ("block_num", "par_num", "line_num"))
            lines.setdefault(key, []).append(word)
            confidence.append(score)
    text = "\n".join(" ".join(words) for words in lines.values())
    mean = round(sum(confidence) / max(1, len(confidence)), 1)
    if (len(confidence) < 4 or sum(c.isalpha() for c in text) < 20
            or mean < 70 or corrupt_text(text)):
        raise ValueError("OCR result is too short or uncertain (manual review required).")
    return text, mean


def text_hash(text):
    return sha256(text.encode("utf8")).hexdigest()


def apply_pdf_recovery(native, records):
    """Reconstruct the exact reviewed OCR snapshot from unchanged native blocks."""
    from copy import deepcopy
    pages = {b.start:b for b in native if b.kind=="PDFPage"}
    by_page = {}
    for record in records:
        number = record["page"]
        block = pages.get(number)
        if (block is None or number in by_page or block.id != record["source_id"]
                or text_hash(block.text) != record["native_text_sha256"]
                or record["reason"] not in ("corrupted text","image-only or sparse scanned page")
                or record["status"] not in ("recovered","unresolved")):
            raise ValueError("Invalid OCR source snapshot. Reimport the PDF.")
        if record["status"] == "recovered":
            text, confidence = record["text"], record["confidence"]
            if (not isinstance(text,str) or not text.strip() or corrupt_text(text)
                    or display_pdf_text(text)!=text or type(confidence) not in (int,float)
                    or not 70 <= confidence <= 100):
                raise ValueError("Invalid recovered text snapshot.")
        by_page[number] = record
    blocks = deepcopy(native)
    for block in blocks:
        record = by_page.get(block.start)
        if not record:
            continue
        if block.kind == "PDFPage":
            if record["status"] == "recovered":
                block.text = record["text"]
                block.warnings[:] = [w for w in block.warnings if not w.startswith(
                    ("No text detected","Check unreadable characters"))]
                block.warnings.append(f"Local prose OCR ({record['confidence']:g}% mean word confidence); verify text and equations against the PDF.")
            else:
                block.warnings.append("Unresolved PDF text: "+record["reason"]+". Inspect the page or install local OCR and rebuild a separate course.")
        elif block.kind == "Header" and corrupt_text(block.text) and record["status"] == "recovered":
            # Don't guess a heading from noise. The physical page and ID remain stable.
            block.title = block.text = f"Page {block.start}"
    return blocks


def recover_pdf_prose(path, native, notify=lambda _:None):
    """Use OCR only on damaged selected pages. Persist evidence, never reread OCR on reopen."""
    from dataclasses import asdict
    from b2s_plan import digest
    records = []
    with document(path) as doc:
        for block in native:
            if block.kind != "PDFPage":
                continue
            page = doc[block.start-1]
            reason = text_recovery_reason(page,block.text,block.warnings)
            if not reason:
                continue
            notify(f"PDF page {block.start}: {reason}; attempting local prose OCR…")
            record = dict(page=block.start,source_id=block.id,native_text_sha256=text_hash(block.text),
                          reason=reason,status="unresolved")
            try:
                text,confidence=ocr_prose(page)
                if reason=="corrupted text" and len(text.split()) < max(4,len(block.text.split())*.35):
                    raise ValueError("OCR recovered too little of the damaged passage; review manually.")
                record.update(status="recovered",text=text,confidence=confidence)
                notify(f"PDF page {block.start}: recovered text ({confidence:g}% mean word confidence); review equations.")
            except ValueError as error:
                record["message"]=str(error)
                notify(f"PDF page {block.start}: {error}")
            records.append(record)
    if not records:
        return native,None
    snapshot=dict(schema=1,engine="tesseract-eng",pdf_sha256=fingerprint(path),
                  native_source_hash=digest([asdict(b) for b in native]),pages=records)
    return apply_pdf_recovery(native,records),snapshot


def verified_pdf_recovery(path, section, snapshot, native):
    """Verify original bytes and native extraction; use saved OCR text without rerunning it."""
    from dataclasses import asdict
    from b2s_plan import digest
    if (path.suffix.lower()!=".pdf" or not section or not section.startswith("pages:")
            or snapshot.get("schema")!=1 or snapshot.get("engine")!="tesseract-eng"
            or fingerprint(path)!=snapshot.get("pdf_sha256")
            or digest([asdict(b) for b in native])!=snapshot.get("native_source_hash")
            or not isinstance(snapshot.get("pages"),list) or not snapshot["pages"]):
        raise ValueError("The PDF or OCR source snapshot changed. Reimport the textbook.")
    return apply_pdf_recovery(native,snapshot["pages"])
