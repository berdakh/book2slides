"""Lecture coverage, numerical extraction, and transactional approval."""
import unittest
from pathlib import Path
from b2s_recommend import averages,tones,quadratic,diagram,recommend,apply_batch
from b2s_edit import Session
from b2s_science import template,series


class Recommendations(unittest.TestCase):
    def setUp(self):
        self.row = dict(title="Calculate the moving average",body="Choose samples.",notes="Ask a question.",
                        visual=None,locked=False,source_ids=["a"])
        self.blocks = {"a":dict(text="A three-sample moving average. Samples are 2, 8, 5 and 2.")}

    def test_window(self):
        p = recommend(self.row,self.blocks)
        self.assertEqual(p["science"]["window"],3)
        self.assertEqual(series(p["science"])[2].tolist(),[5,5])
        self.assertNotIn("kind",p)
        result = averages("Moving average with window size 2. Values: -2.5, 4, 1.")
        self.assertEqual(result["values"],[-2.5,4,1])

    def test_ambiguous(self):
        for s in ["Samples are 1, 2, 3.","Three-sample moving average.",
                  "Three-sample moving average. Samples are 1, 2, 3. Values are 4, 5, 6.",
                  "Moving average with window size 2. Values: 4, 7e3, 0.",
                  "Moving average with window size 2. Values: 4, 7, 0. Window size 3."]:
            self.assertIsNone(averages(s))
        self.blocks["a"]["text"]="A five-sample moving average. Samples are 2, 4, 6."
        self.assertEqual(recommend(self.row,self.blocks)["status"],"Check inputs")

    def test_frequency(self):
        t = (Path(__file__).parent/"examples/tones.md").read_text()
        for title,kind in [("Time domain","wave"),("FFT peaks","spectrum")]:
            plan = recommend(dict(self.row,title=title),{"a":{"text":t}})
            self.assertEqual(plan["science"]["kind"],kind)
            self.assertEqual(plan["science"]["values"],[10,22])
        self.assertIsNone(tones(t.replace("256 Hz","512 Hz"),"wave"))
        self.assertIsNone(tones("A signal at 10 Hz","wave"))

    def test_math(self):
        self.assertEqual(quadratic("f(x) = -2x^{2} + x - 1.")["values"],[-2,1,-1])
        self.assertEqual(quadratic("y = x² - 4x + 7")["values"],[1,-4,7])
        self.assertIsNone(quadratic("y = x² - 4x + 7x"))
        self.assertIsNone(quadratic("y = x² - 4x + 7 + 8"))

    def test_diagrams(self):
        self.assertEqual(diagram("Input → Filter → Output.")["values"],["Input","Filter","Output"])
        self.assertEqual(diagram("A lecture includes notes, slides and questions.")["kind"],"map")
        self.assertEqual(recommend(self.row,{"a":{"text":"No numbers here."}})["status"],"Text only")

    def test_only_cited(self):
        self.blocks["b"]=dict(text="Some unrelated text.")
        self.assertNotIn("science",recommend(dict(self.row,source_ids=["b"]),self.blocks))
        self.assertNotIn("kind",recommend(dict(self.row,source_ids=[]),self.blocks))

    def test_guards(self):
        for change in [dict(locked=True),dict(visual="figure"),dict(equation_edit="m"),dict(science=template("flow"))]:
            other = dict(self.row,**change)
            self.assertNotIn("kind",recommend(other,self.blocks))
            s = Session([self.row,other])
            with self.assertRaises(ValueError):
                apply_batch(s,{0:template("flow"),1:template("map")})
            self.assertEqual(s.rows,[self.row,other])
            self.assertFalse(s.past)

    def test_batch_undo(self):
        s = Session([self.row,dict(self.row,layout="title")])
        original = s.snapshot()
        apply_batch(s,{0:template("flow"),1:template("map")})
        self.assertNotIn("layout",s.rows[1])
        self.assertEqual(s.rows[0]["notes"],self.row["notes"])
        s.undo()
        self.assertEqual(s.snapshot(),original)
        s.undo(True)
        self.assertEqual(s.rows[1]["science"]["kind"],"map")
