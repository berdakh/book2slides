import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image
from pptx import Presentation

from b2s_layout import compose
from b2s_theme import Design, THEMES, MODES, load_logo
from book2slides import export, verify


class ThemeTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = Path(__file__).parent/"examples/design.json"
        self.rows = json.loads(self.source.read_text())

    def test_palette_modes(self):
        for name, palette in THEMES.items():
            for mode in MODES:
                design = Design(name,mode,"Science")
                for i,row in enumerate(self.rows,1):
                    preview = compose(None,row,i,len(self.rows),self.source.parent,design)
                    dark = mode=="dark" or (mode=="mixed" and i in (1,6))
                    expected = palette.night if dark else palette.paper
                    self.assertEqual(bytes(preview.getpixel((4,4))).hex().upper(),expected)

    @patch("b2s_layout.shutil.which", return_value=None)
    def test_branded_export(self, _):
        logo = self.root/"mark.png"
        Image.new("RGBA",(120,60),"#00bbee").save(logo)
        design = Design("folio","light","Engineering",load_logo(logo))
        out = self.root/"out"
        export(self.source,out,design)
        verify(out/"lecture.pptx",[row["notes"] for row in self.rows])
        self.assertEqual(json.loads((out/"design.json").read_text()),design.metadata)
        for slide in Presentation(out/"lecture.pptx").slides:
            shapes = {s.name:s for s in slide.shapes}
            self.assertEqual(shapes["Institution"].text,"Engineering")
            self.assertEqual(shapes["Logo"].image.blob, design.logo)
            self.assertEqual(shapes["Title"].text_frame.paragraphs[0].runs[0].font.name,"DejaVu Serif")

    def test_reject_bad_settings(self):
        with self.assertRaises(ValueError):
            load_logo(self.source)
        for settings in (dict(mode="custom"),dict(theme="fake"),dict(brand="x"*41)):
            with self.assertRaises(ValueError):
                Design(**settings)

    def test_portrait_and_wide_title(self):
        deck = Presentation()
        def build(row):
            return compose(deck.slides.add_slide(deck.slide_layouts[6]),row,1,2,self.root)
        Image.new("RGB",(420,760),"white").save(self.root/"vertical.png")
        self.assertIn("Side-by-side",build(dict(title="Test",body="Short caption",figure="vertical.png")))
        self.assertIn("Full-width",build(dict(title="Signal processing and estimation "*4, body="A subtitle")))
