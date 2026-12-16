"""Offline director tests for timing, grounding and narration checks."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from pptx import Presentation
import b2s_director as director
import b2s_evidence as evidence
from book2slides import export


class LectureDirector(unittest.TestCase):
    def test_question_and_match(self):
        lines=["Which share wins?","Start with logits.","Subtract the maximum.","Now exponentiate.","Divide by the sum."]
        times=[[800*a,800*b] for a,b in [(0,35),(35,69),(69,177),(177,232),(232,280)]]
        ticks=director.schedule(director.cues("derive",[]),lines,times,0,290)
        self.assertEqual(ticks,[35,69,177,232,280])
        self.assertEqual(director.phase(0,ticks),0)
        self.assertEqual(director.phase(69,ticks),.25)
        self.assertEqual(director.phase(289,ticks),1)
        phases=[director.phase(i,ticks) for i in range(290)]
        self.assertEqual(sorted(phases),phases)

    def test_sparse_narration(self):
        self.assertEqual(director.schedule(["a","b","c"],["Explain."],[[0,96000]],0,140),[0,40,80,120])
        self.assertEqual(director.schedule([],[],[],0,100),[])
        self.assertEqual(director.schedule(["a","b"],["a","b"],[[0,16000],[16000,48000]],9,92),[9,29,69])

    def test_backprop(self):
        s="Prediction is three. The derivative with respect to the prediction is two. The new weight is one point three."
        expected,issues=director.numeric_check("backprop",[2,1.5,.05],s)
        self.assertAlmostEqual(expected["new weight"],1.3)
        self.assertFalse(issues)
        self.assertEqual(len(director.numeric_check("backprop",[2,1.5,.05],"Gradient is five. Loss equals 7.")[1]),2)

    def test_matrix_and_percent(self):
        self.assertFalse(director.numeric_check("matmul",[2,3],"The top left is six. Bottom right is twelve.")[1])
        self.assertTrue(director.numeric_check("matmul",[2,3],"Bottom right is eleven.")[1])
        self.assertFalse(director.numeric_check("derive",[1,2,0],"The largest probability is about sixty six percent.")[1])
        self.assertTrue(director.numeric_check("derive",[1,2,0],"The largest probability is thirty-two percent.")[1])

    def test_native_illustration(self):
        options=list(evidence.inferred("Input vector → Neural network → Prediction"))
        spec=next(s for s in options if s["kind"]=="pipeline")
        with tempfile.TemporaryDirectory() as folder,patch("book2slides.previews",return_value=""):
            root=Path(folder)
            path=root/"slides.json"
            path.write_text(json.dumps([dict(title="Illustration",body="Follow the input.",notes="Watch the model.",science=spec)]))
            export(path,root/"published")
            page=Presentation(root/"published/lecture.pptx").slides[0]
            self.assertEqual([s.text for s in page.shapes if s.name.startswith("Node ")],spec["values"])
            self.assertEqual(director.report(page,"Watch the model.")["kind"],"Diagram")
            self.assertGreater(len(page.shapes),30)

    def test_timing_links_and_design(self):
        import hashlib
        try:
            from b2s_director_gui import review
        except ImportError as exc:
            if exc.name=="PySide6":
                self.skipTest("Desktop extra required")
            raise
        with tempfile.TemporaryDirectory() as folder,patch("book2slides.previews",return_value=""):
            root=Path(folder)
            source=root/"slides.json"
            source.write_text(json.dumps([dict(title="Try it",body="Check the answer.",notes="Is this correct?",equation="1 + 2 = 4")]))
            export(source,root/"a")
            export(source,root/"b")
            (root/"b/design.json").write_text(json.dumps(dict(theme="other")))
            items=[dict(path=str(root/k/"lecture.pptx")) for k in ("a","b")]
            report=root/"director.json"
            report.write_text('[{"title":"Try it","frames":90}]')
            def checksum(path):
                return hashlib.sha256(Path(path).read_bytes()).hexdigest()
            (root/"handoff.json").write_text(json.dumps(dict(deck_sha256=checksum(items[0]["path"]),
                   files={"director.json":checksum(report)})))
            rows,style=review(items,{0:root})
            self.assertIn("Mixed",style)
            self.assertTrue(rows[0]["issues"])
            self.assertEqual(rows[0]["timing"]["frames"],90)
            report.write_text("[{}]")
            self.assertNotIn("timing",review(items,{0:root})[0][0])
