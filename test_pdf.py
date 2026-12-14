"""PDF parsing, ranges, provenance, approval and PowerPoint tests."""
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import asdict
from importlib.util import find_spec
import io
import json
from pathlib import Path
import tempfile
import unittest

from pptx import Presentation
import b2s_plan
import b2s_draft
from b2s_figures import catalog, checked_path
from b2s_pdf import engine, page_numbers, render_page
from b2s_pdf_sample import sample_pdf
from b2s_reader import read, scoped


@unittest.skipUnless(find_spec("pymupdf") and find_spec("reportlab"),"Install desktop extras")
class PDFTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pdf = self.root/"Signal.pdf"
        sample_pdf(self.pdf,Path(__file__).parent/"examples/window.png")

    def test_pages(self):
        self.assertEqual(page_numbers("3,1-2,2",3),[1,2,3])
        for bad in ["","0","4","1-4","3-2","1,","1-","1.5","-1"]:
            with self.assertRaises(ValueError):
                page_numbers(bad,3)
        pages = scoped(self.pdf,"pages:1,3")
        self.assertEqual([b.start for b in pages if not b.level],[1,3])
        self.assertEqual([b.id for b in read(self.pdf) if b.start!=2],[b.id for b in pages])

    def test_extract(self):
        with redirect_stdout(io.StringIO()) as output:
            b2s_plan.run(["inspect",str(self.pdf),"--json"])
        blocks = json.loads(output.getvalue())
        items = list(catalog({b["id"]:b for b in blocks}).values())
        self.assertEqual([f["pdf"]["kind"] for f in items],["Figure","Table","Equation"])
        for i,item in enumerate(items,1):
            self.assertIn(f"p. {i}",item["reference"])
            self.assertTrue(checked_path(self.root,item)[1].startswith(b"\x89PNG"))
        self.assertEqual(list(self.root.iterdir()),[self.pdf])
        self.pdf.write_bytes(self.pdf.read_bytes()+b"\n")
        with self.assertRaises(ValueError):
            checked_path(self.root,items[0])

    def test_fallback_and_scan(self):
        path = self.root/"scan.pdf"
        with engine().open() as doc:
            page = doc.new_page()
            page.insert_text((40,80),"Sampling theory",fontsize=24)
            page.insert_text((40,120),"Read the values of a sampled signal before computing its energy.",fontsize=11)
            doc.new_page()
            doc.save(path)
        self.assertEqual(read(path)[0].title,"Sampling theory")
        self.assertIn("OCR",read(path)[-1].warnings[0])
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            b2s_plan.run(["plan",str(path),str(self.root/"outline"),"--pages","2","--audience","Students"])

    def test_captioned_vector(self):
        path = self.root/"chart.pdf"
        with engine().open() as doc:
            page = doc.new_page()
            page.draw_rect((70,100,330,250))
            page.draw_line((70,100),(330,250))
            page.insert_text((70,270),"Figure 2. A ramp.")
            doc.save(path)
        self.assertEqual(read(path)[-1].figures[0]["caption"],"Figure 2. A ramp.")

    def test_encrypted(self):
        path = self.root/"locked.pdf"
        pdf = engine()
        with pdf.open(self.pdf) as doc:
            doc.save(path,encryption=pdf.PDF_ENCRYPT_AES_256,owner_pw="owner",user_pw="reader")
        with self.assertRaisesRegex(ValueError,"unlocked"):
            read(path)

    def test_course_source(self):
        draft,approved,board,out = [self.root/n for n in ("draft","approved","board","out")]
        with redirect_stdout(io.StringIO()):
            b2s_plan.run(["plan",str(self.pdf),str(draft),"--pages","2","--audience","Students"])
            b2s_plan.run(["approve",str(self.pdf),str(draft),str(approved)])
            b2s_draft.run(["draft",str(self.pdf),str(approved),str(board),"--fixture"])
        plan = b2s_draft.approved(self.pdf,approved)
        self.assertEqual({b["start"] for b in plan["sources"]},{2})
        b2s_draft.render(self.pdf,b2s_draft.load(board),plan,*b2s_draft.lesson_data(plan,1),out,True,quiet=True)
        deck = Presentation(out/"lecture.pptx")
        for slide in deck.slides:
            self.assertIn("p. 2"," ".join(s.text for s in slide.shapes if s.has_text_frame))
        self.assertEqual(b2s_draft.load(out/"figures.json")[0]["pdf"]["kind"],"Table")
        self.pdf.write_bytes(self.pdf.read_bytes()+b"\n")
        with self.assertRaisesRegex(ValueError,"changed"):
            b2s_draft.approved(self.pdf,approved)
