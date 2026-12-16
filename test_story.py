"""Numerical integrity, evidence scope, editor transactions and narration cues."""
import csv
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from pptx import Presentation
from b2s_story import compute, STEPS, EXAMPLE, from_text
from b2s_science import template
from b2s_evidence import options
from b2s_video_worker import cue_indices
from book2slides import export


class Stories(unittest.TestCase):
    def test_calculation(self):
        _,_,_,_,weights,out=compute(EXAMPLE)
        self.assertAlmostEqual(weights[-1][1],.6652409558)
        self.assertAlmostEqual(out[-1],3.2404513,places=5)
        for row in weights:
            self.assertAlmostEqual(sum(row),1)
        shifted=EXAMPLE[:2]+["mice,97,99,98,2"]
        self.assertEqual(compute(shifted)[4:],(weights,out))

    def test_reject_bad_tables(self):
        for entry in ("Cats,1,2,3,4","mice,1,2,3","mice,nan,0,1,1","mice,0,0,0,inf",
                      "=cmd,0,2,4,6","mice,0,2,100,1",None):
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                compute(EXAMPLE[:2]+[entry])

    def test_citation_scope(self):
        text="Attention table ["+"; ".join(EXAMPLE)+"]"
        blocks={"a":{"text":text},"b":{"text":"An attention heatmap."}}
        self.assertEqual([c["science"]["kind"] for c in options(["a"],blocks,{})],list(STEPS))
        self.assertEqual(options(["b"],blocks,{}),[])
        self.assertFalse(list(from_text(text+" "+text)))
        self.assertFalse(list(from_text(text.replace("mice","Cats"))))

    @unittest.skipUnless(importlib.util.find_spec("PySide6"),"Desktop extra")
    def test_transaction(self):
        from b2s_story_gui import sequence
        rows=[dict(title="Test",notes="Speak",visual="image",source_ids=["a"]) for _ in STEPS]
        with self.assertRaises(ValueError):
            sequence(rows[:3],EXAMPLE)
        rows[-1]["locked"]=True
        with self.assertRaises(ValueError):
            sequence(rows,EXAMPLE)
        self.assertTrue(all(r["visual"]=="image" for r in rows))
        rows[-1]["locked"]=False
        new=sequence(rows,EXAMPLE)
        self.assertEqual([r["science"]["kind"] for r in new],list(STEPS))
        self.assertTrue(all(r["notes"]=="Speak" and not r["visual"] for r in new))
        new[0]["science"]["values"].clear()
        self.assertEqual(new[1]["science"]["values"],EXAMPLE)

    def test_timing(self):
        lines=["Think of a sentence.","Cats are first.","Now chase.","And mice.","Sum it."]
        self.assertEqual(cue_indices(["Cats","chase","mice","3.24"],lines),[0,2,3,4,5])
        self.assertEqual(cue_indices(["cats","mice"],lines[:1]),[])

    def test_export(self):
        rows=[dict(title=k,body="Look at the example.",notes="Listen.",science=template(k)) for k in STEPS]
        with tempfile.TemporaryDirectory() as tmp, patch("book2slides.previews",return_value=""):
            root=Path(tmp)
            source=root/"story.json"
            source.write_text(json.dumps(rows))
            export(source,root/"out")
            slides=Presentation(root/"out/lecture.pptx").slides
            for i,slide in enumerate(slides,1):
                self.assertGreaterEqual(sum(s.name.startswith("Story ") for s in slide.shapes),3)
                base=root/"out/visuals"/f"slide-{i:03}"
                self.assertIn("mice",base.with_suffix(".svg").read_text())
                with base.with_suffix(".csv").open() as stream:
                    table=list(csv.reader(stream))
                self.assertEqual(table[0],["query","Cats","chase","mice","output"])
                self.assertAlmostEqual(float(table[-1][-1]),compute(EXAMPLE)[-1][-1])
