import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image
from pptx import Presentation

from b2s_layout import Canvas, fit, formula, LAYOUTS
from book2slides import export, verify


class LayoutTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = Path(__file__).parent / "examples/design.json"
        self.deck = self.root / "deck"

    def test_layouts(self):
        export(self.source, self.deck)
        rows = json.loads(self.source.read_text())
        path = self.deck / "lecture.pptx"
        verify(path, [r["notes"] for r in rows])
        report = (self.deck / "qa.md").read_text()
        self.assertEqual(json.loads((self.deck / "storyboard.json").read_text()), rows)
        slides = Presentation(path).slides
        self.assertEqual(len(slides), 6)
        for i, layout in enumerate(LAYOUTS):
            self.assertIn(f"Slide {i+1} · {layout}", report)
            shapes = {s.name: s for s in slides[i].shapes}
            for key in ("Title", "Body"):
                self.assertGreaterEqual(shapes[key].text_frame.paragraphs[0].runs[0].font.size.pt, 24)
        picture = next(s for s in slides[2].shapes if s.name == "Figure")
        self.assertEqual(picture.image.blob, (self.source.parent / "window.png").read_bytes())
        self.assertAlmostEqual(picture.width / picture.height, 1440/420, places=4)
        self.assertEqual(report.count("Equation PNG"), 2)
        if "Rendered with LibreOffice" in report:
            self.assertEqual(len(list((self.deck/"preview").glob("*.png"))), 6)
        if os.getenv("TEST_SLIDESTUDIO"):
            from slidestudio.tools import deck
            dest = self.root / "import"
            dest.mkdir()
            deck(dest, path, editable=True)
            imported = json.loads((dest/"manifest.json").read_text())["slides"]
            self.assertEqual([s["notes"] for s in imported], [r["notes"] for r in rows])

    def test_math(self):
        for expr in (r"\frac{1}{n}\sum_{i=1}^{n} x_i\tag{1}\label{eq:x}",
                     r"\mathrm{softmax}\left(\frac{QK^\top}{\sqrt{d_k}}\right)V"):
            image, w, h = formula(expr)
            with Image.open(io.BytesIO(image)) as img:
                self.assertEqual(img.size, (w*4, h*4))
                self.assertTrue(img.getbbox())
        for expr in (r"\input{file}", r"\unknown{x}", "$x$", "x"*520):
            with self.assertRaises(ValueError):
                formula(expr)

    def test_guards(self):
        canvas = Canvas(None, 1)
        canvas.region("first", 0,0,100,100)
        with self.assertRaises(ValueError):
            canvas.region("second", 50,50,50,50)
        with self.assertRaises(ValueError):
            canvas.region("outside", 800,0,250,50)
        size, lines = fit("A long explanation that needs another line.", 350, 110, [32,28,24], False)
        self.assertGreaterEqual(size, 24)
        self.assertGreater(len(lines), 1)

    def test_atomic_failure(self):
        source = self.root / "bad.json"
        for extra in ({"layout":"figure"}, {"body":"impossible "*100},
                      {"equation":r"\write18{test}"}, {"layout":"other"}):
            row = dict(title="Topic", body="Example", notes="Here is the example.")
            source.write_text(json.dumps([dict(row, **extra)]))
            with self.assertRaisesRegex(ValueError, "Slide 1"):
                export(source, self.deck)
            self.assertFalse(self.deck.exists())

    @patch("b2s_layout.shutil.which", return_value=None)
    def test_fallback(self, _):
        export(self.source, self.deck)
        self.assertIn("Preview unavailable", (self.deck/"qa.md").read_text())
        self.assertTrue((self.deck/"lecture.pptx").exists())
