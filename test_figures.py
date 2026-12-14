from dataclasses import asdict
from pathlib import Path
import unittest

from pptx import Presentation

from b2s_figures import catalog, match, settings, checked_path, figure_entry
from b2s_reader import read
from b2s_layout import compose


class Figures(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parent/"examples/textbook"
        self.blocks = {b.id:asdict(b) for b in read(self.root/"book.tex")}
        self.key, self.item = next(iter(catalog(self.blocks).items()))
        self.ref = next(k for k,b in self.blocks.items() if "fig:window" in b["refs"])
        self.row = dict(title="Read the signal", body="Choose a window.",
                        source_ids=[self.ref], visual=None, review=[])

    def test_reference(self):
        rows = [self.row]
        match(rows,self.blocks)
        self.assertEqual(rows[0]["visual"],self.key)
        self.assertIn(self.item["source"],rows[0]["source_ids"])
        self.assertTrue(rows[0]["review"])

    def test_unmatched_and_ambiguous(self):
        rows = [self.row,self.row.copy(),dict(self.row,visual="equation")]
        match(rows,self.blocks)
        self.assertEqual([x["visual"] for x in rows],[None,None,"equation"])
        rows = [dict(self.row,source_ids=[next(iter(self.blocks))],title="Unrelated")]
        match(rows,self.blocks)
        self.assertIsNone(rows[0]["visual"])
        rows[0]["title"] = "Three green points"
        match(rows,self.blocks)
        self.assertEqual(rows[0]["visual"],self.key)

    def test_blocked_url(self):
        self.blocks[self.item["source"]]["figures"].append({"path":"https://[broken"})
        self.assertEqual(list(catalog(self.blocks)),[self.key])

    def test_guards(self):
        for value in [None,{"crop":[90,0,8,0]}, {"crop":[True,1,1,1]},
                      {"scale":0},{"placement":"other"},{"file":"hidden"}]:
            with self.assertRaises(ValueError):
                settings(value)
        for changes in [dict(sha256="bad"),dict(path="../window.png")]:
            with self.assertRaises(ValueError):
                checked_path(self.root,dict(self.item,**changes))

    def test_layouts_and_original(self):
        path, data = checked_path(self.root,self.item)
        deck = Presentation()
        for mode in ["auto","wide","side","full"]:
            slide = deck.slides.add_slide(deck.slide_layouts[6])
            row = dict(self.row,figure_view=dict(placement=mode,crop=[25,0,0,0],scale=75))
            row.update(figure_entry(row,self.item))
            compose(slide,row,1,2,self.root)
            shapes = {s.name:s for s in slide.shapes}
            self.assertEqual(shapes["Figure"].image.size,(1080,420))
            self.assertEqual(shapes["Caption"].text,self.item["caption"])
            self.assertIn("samples.tex",shapes["Reference"].text)
            self.assertEqual("Body" in shapes,mode!="full")
        self.assertEqual(path.read_bytes(),data)
