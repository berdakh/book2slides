"""Local prose OCR regression: real PDF font damage, scans and revision preservation."""
from dataclasses import asdict
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import pymupdf as pdf
from b2s_pdf import (read_pdf, fingerprint, corrupt_text, text_recovery_reason,
                     recover_pdf_prose, ocr_prose)
from b2s_textbook import TextbookProject
from b2s_draft import approved
from b2s_plan import digest

LINES = ("A probability distribution describes possible outcomes.",
         "The cumulative distribution gives probabilities up to a threshold.",
         "Quantiles describe levels of the cumulative probability.")
FONT = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")


def fixture(path):
    with pdf.open() as doc:
        page=doc.new_page(width=612,height=792)
        for i,line in enumerate(LINES):
            page.insert_text((42,130+i*30),line,fontsize=14)
        # Corrupt ToUnicode only; the human-readable glyphs still render accurately.
        page=doc.new_page(width=612,height=792)
        page.insert_font(fontname="demo",fontfile=str(FONT))
        for i,line in enumerate(LINES):
            page.insert_text((42,130+i*30),line,fontname="demo",fontsize=14)
        font=page.get_fonts()[0][0]
        cmap=int(doc.xref_get_key(font,"ToUnicode")[1].split()[0])
        original=doc.xref_stream(cmap).decode()
        first=original.index("100 beginbfrange");end=original.rindex("endcmap")
        mapping="\n".join(f"<{i:04X}> <"+("0020" if i==3 else "FFFD")+">" for i in range(3,98))
        doc.update_stream(cmap,(original[:first]+"95 beginbfchar\n"+mapping+
                                       "\nendbfchar\n"+original[end:]).encode())
        # Raster-only scan of the healthy page, then an intentionally blank page.
        scan=doc[0].get_pixmap(matrix=pdf.Matrix(3,3))
        page=doc.new_page(width=612,height=792)
        page.insert_image(page.rect,pixmap=scan)
        doc.new_page(width=612,height=792)
        doc.save(path)


@unittest.skipUnless(FONT.is_file(),"DejaVu fixture font required")
class ProseOCR(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.path=self.root/"textbook.pdf"
        fixture(self.path)
        self.sha=fingerprint(self.path)

    def test_detect_damage_but_not_blank_or_healthy_math(self):
        blocks={b.start:b for b in read_pdf(self.path) if b.kind=="PDFPage"}
        with pdf.open(self.path) as doc:
            self.assertIsNone(text_recovery_reason(doc[0],blocks[1].text,blocks[1].warnings))
            self.assertEqual(text_recovery_reason(doc[1],blocks[2].text,blocks[2].warnings),"corrupted text")
            self.assertIn("scanned",text_recovery_reason(doc[2],blocks[3].text,blocks[3].warnings))
            self.assertIsNone(text_recovery_reason(doc[3],blocks[4].text,blocks[4].warnings))
        self.assertFalse(corrupt_text("The equation x² + y² = r² has one unreadable glyph �."))
        self.assertTrue(corrupt_text("�� � �� � ��� �"))

    @unittest.skipUnless(shutil.which("tesseract"),"Tesseract is required")
    def test_actual_ocr_only_for_damaged_selected_pages_and_reopen(self):
        native=read_pdf(self.path,"1-4")
        original=[asdict(b) for b in native]
        with patch("b2s_pdf.ocr_prose",wraps=ocr_prose) as run:
            project=TextbookProject.create(self.path,self.root/"courses",pages="1-4")
        self.assertEqual(run.call_count,2)
        results=project.outline["pdf_text_recovery"]["pages"]
        self.assertEqual([r["page"] for r in results],[2,3])
        self.assertTrue(all(r["status"]=="recovered" for r in results))
        self.assertTrue(all("cumulative distribution" in r["text"] for r in results))
        self.assertEqual([asdict(b) for b in read_pdf(self.path,"1-4")],original)
        self.assertEqual(fingerprint(self.path),self.sha)
        with patch("b2s_pdf.ocr_prose",side_effect=AssertionError("OCR repeated")):
            result=project.approve()
            reopened=TextbookProject(project.root)
            self.assertEqual(reopened.approved(True),result)
            self.assertEqual(approved(self.path,project.root/"approved.json"),result)
        self.assertEqual({b.start for b in project.blocks},{1,2,3,4})
        self.assertTrue(all("verify text and equations" in w for b in project.blocks if b.kind=="PDFPage" and b.start in (2,3) for w in b.warnings if w.startswith("Local prose OCR")))

    def test_unresolved_damaged_page_blocks_approval(self):
        with patch("b2s_pdf.ocr_prose",side_effect=ValueError("offline engine missing")):
            project=TextbookProject.create(self.path,self.root/"courses",pages="1-2")
        self.assertEqual(project.outline["pdf_text_recovery"]["pages"][0]["status"],"unresolved")
        with self.assertRaisesRegex(ValueError,"Unresolved PDF text on pages 2"):
            project.approve()
        self.assertFalse(project.is_approved())
        self.assertEqual(fingerprint(self.path),self.sha)

    @unittest.skipUnless(shutil.which("tesseract"),"Tesseract is required")
    def test_new_scope_does_not_read_unselected_page_and_detects_changed_pdf(self):
        with patch("b2s_pdf.ocr_prose",wraps=ocr_prose) as run:
            project=TextbookProject.create(self.path,self.root/"courses",pages="2")
        self.assertEqual(run.call_count,1)
        self.assertEqual([r["page"] for r in project.outline["pdf_text_recovery"]["pages"]],[2])
        project.approve()
        self.path.write_bytes(self.path.read_bytes()+b"\n")
        with self.assertRaisesRegex(ValueError,"changed"):
            project.approved(True)

    def test_healthy_source_keeps_legacy_native_revision(self):
        native=read_pdf(self.path,"1")
        with patch("b2s_pdf.ocr_prose",side_effect=AssertionError("healthy OCR")):
            project=TextbookProject.create(self.path,self.root/"courses",pages="1")
            self.assertNotIn("pdf_text_recovery",project.outline)
            self.assertEqual(project.outline["source_hash"],digest([asdict(b) for b in native]))
            approved_plan=project.approve()
            self.assertEqual(approved(self.path,project.root/"approved.json"),approved_plan)

if __name__=="__main__":
    unittest.main()
