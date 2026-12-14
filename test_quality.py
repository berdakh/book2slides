from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import b2s_quality as quality
import b2s_draft as draft


class LectureQuality(unittest.TestCase):
    def setUp(self):
        self.blocks = {"a":dict(text="A window advances by one sample. Add two and three to get five.",math=[])}
        self.rows = [dict(id="s1",title="Sample window",body="How does a window advance?",
                          notes="It advances by one sample.",source_ids=["a"],visual=None,locked=False),
                     dict(id="s2",title="Total",body="Add the values.",
                          notes="Two plus three equals five.",source_ids=["a"],visual=None,locked=False)]
        self.board = dict(slides=self.rows,target_words=100)

    def test_support(self):
        self.rows[0]["notes"]="It smooths short-term fluctuations and highlights long-term trends or cycles."
        self.rows[1]["notes"]="Two plus three equals nine."
        before=deepcopy(self.board)
        report=quality.audit(self.board,self.blocks,135)
        self.assertIn("Source check",[f["kind"] for f in report["slides"][0]["flags"]])
        self.assertIn("Arithmetic",[f["kind"] for f in report["slides"][1]["flags"]])
        self.assertIn("Numbers",[f["kind"] for f in report["slides"][1]["flags"]])
        self.assertEqual(self.board,before)

    def test_math(self):
        self.assertIsNone(quality.arithmetic("Twelve divided by three is four."))
        self.assertIsNone(quality.arithmetic("0.1 + 0.2 = 0.3"))
        self.assertIn("undefined",quality.arithmetic("Three divided by zero equals nine."))
        self.assertIn("divided by 3",quality.spoken_calculations("The mean is (2 + 8 + 5) / 3 = 5."))
        self.assertEqual(quality.spoken_calculations("2 + 3 = 5"),"2 plus 3 equals 5")
        for text in ["2 + 3 = 8","(2+8+5)/3=6","1 / 0 = 5","0.1 + 3 = 4"]:
            self.assertEqual(quality.spoken_calculations(text),text)

    def test_review(self):
        self.rows[0]["notes"]="The window advances by one sample every time the window moves forward."
        self.rows[1]["notes"]=self.rows[0]["notes"]+" Again."
        self.board["teaching"] = dict(questions=True,worked_example=True)
        report=quality.audit(self.board,self.blocks,120)
        self.assertTrue(report["alerts"])
        self.assertEqual(report["target_seconds"],50)
        self.assertIn("Repetition",quality.text_report(report))
        self.assertIn("Question",quality.text_report(report))

    def test_profile(self):
        args=SimpleNamespace(model="demo",style="professor",level="graduate",worked_example=True,questions=True)
        profile=quality.preferences(args)["teaching"]
        prompt=quality.instructions(profile)
        for word in ["professor","assumptions","calculation","comprehension"]:
            self.assertIn(word,prompt)
        args.model=None
        with self.assertRaises(ValueError):
            quality.preferences(args)
        quality.prepare(self.rows[0],profile,0,2)
        self.assertTrue(self.rows[0]["notes"].startswith("How does"))

    def test_guided_revision(self):
        args=SimpleNamespace(model="ollama/test",consent=None,improve=True)
        self.board["glossary"]={}
        for row in self.rows:
            row.update(prompt_version="slides-1",model=args.model,review=[])
        self.rows[1]["locked"]=True
        unchanged=deepcopy(self.rows[1])
        new=dict(title="Other",body="Other",source_ids=["a"],visual=None,review=[],
                 notes="We move the window forward by one sample every time we calculate a new value.")
        lesson=dict(title="Lecture",objectives=[],prerequisites=[])
        with patch("b2s_ollama.generate",return_value=dict(slides=[new])) as gen:
            draft.generate(args,self.board,dict(audience="Students",wpm=135),lesson,self.blocks,{},0)
        self.assertEqual(self.rows[1],unchanged)
        self.assertEqual(self.rows[0]["title"],"Sample window")
        self.assertTrue(gen.call_args.args[2]["revision_goals"])
