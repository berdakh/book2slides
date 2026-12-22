"""Read-only recovery of cited pages for already-approved projects."""
import json
import sys
from pathlib import Path
from b2s_pdf import document, fingerprint, ocr_prose

def preview(path,expected,page):
    path=Path(path)
    if not expected or fingerprint(path)!=expected:
        raise ValueError("The original PDF cannot be verified against this project's saved checksum.")
    with document(path) as doc:
        if not 1<=page<=doc.page_count:
            raise ValueError("Invalid cited page.")
        text,score=ocr_prose(doc[page-1])
    if fingerprint(path)!=expected:
        raise ValueError("The PDF changed during OCR.")
    return dict(text=text,confidence=score,page=page)

if __name__=="__main__":
    try:
        print(json.dumps(preview(sys.argv[1],sys.argv[2],int(sys.argv[3])),ensure_ascii=False))
    except (ValueError,OSError,IndexError) as exc:
        sys.exit(str(exc))
