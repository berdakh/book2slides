"""Numerics, native export, input checks, and provider boundaries."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from pptx import Presentation
from b2s_science import series,template,validate,suggest,TEMPLATES
from b2s_layout import compose
from b2s_theme import Design
from book2slides import export


class ScienceTests(unittest.TestCase):
    def test_means(self):
        x,y,m = series(template("average"))
        np.testing.assert_allclose(m,[5,5])
        np.testing.assert_allclose(x[-len(m):],[3,4])
        np.testing.assert_allclose(series(dict(template("average"),window=4))[2],[4.25])

    def test_fft_and_time(self):
        t,y,_ = series(template("wave"))
        self.assertEqual(len(t),256)
        self.assertAlmostEqual(t[1],1/256)
        f,a,_ = series(template("spectrum"))
        np.testing.assert_allclose(f[a>.00001],[10,22])
        np.testing.assert_allclose(a[a>.00001],[1,1])
        np.testing.assert_allclose(np.abs(np.fft.rfft(y))/128,a)

    def test_polynomial(self):
        x,y,_ = series(template("quadratic"))
        np.testing.assert_allclose(y,x*x-1)

    def test_invalid(self):
        for spec in [None,{},dict(template("wave"),values=[float("nan")]),
                     dict(template("spectrum"),values=[0,128]),dict(template("wave"),values=[10,10]),
                     dict(template("average"),window=5),dict(template("average"),window=True),
                     dict(template("quadratic"),values=[0,1,1]),dict(template("map"),values=["a","b"]),
                     dict(template("flow"),note="bad\nlabel"),dict(template("flow"),code="print()")]:
            with self.subTest(spec=spec),self.assertRaises(ValueError):
                validate(spec)

    def test_render_templates(self):
        for k in TEMPLATES:
            with self.subTest(kind=k):
                row = dict(title="Example",body="Study the visual.",science=template(k))
                img = compose(None,row,1,1,Path("."),Design(mode="dark"))
                self.assertEqual(img.size,(960,540))

    def test_native_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = [dict(title=k,body="Explain the diagram.",notes="Discuss "+k+".",science=template(k))
                    for k in ("flow","map","average")]
            source = root/"slides.json"
            source.write_text(json.dumps(rows))
            export(source,root/"ready")
            slides = Presentation(root/"ready/lecture.pptx").slides
            for i in (0,1):
                nodes = [s.text for s in slides[i].shapes if s.name.startswith("Node ")]
                self.assertEqual(nodes,rows[i]["science"]["values"])
                self.assertEqual(sum(s.name=="Direction" for s in slides[i].shapes),len(nodes)-1)
            self.assertTrue(any(s.name=="Figure" for s in slides[2].shapes))
            rows[0]["equation"]="x"
            source.write_text(json.dumps(rows))
            with self.assertRaises(ValueError):
                export(source,root/"bad")

    def test_suggestion(self):
        job = dict(kind="flow",model="ollama/local",title="Signal",sources=["A passage"],notes="unrelated notes")
        with patch("b2s_ollama.chat",return_value=dict(labels=["Input","Filter","Output"],note="Check the output.")) as chat:
            self.assertEqual(suggest(job)["science"]["values"][1],"Filter")
            self.assertNotIn("unrelated",str(chat.call_args))
            chat.return_value = dict(labels=["A","A","B"],note="Duplicate")
            with self.assertRaises(ValueError):
                suggest(job)
        job["model"]="cloud"
        with patch("b2s_plan.post") as post:
            proposal = suggest(job)
            job["sources"]=["Changed"]
            with self.assertRaisesRegex(ValueError,"Request changed"):
                suggest(job,proposal["code"])
            post.assert_not_called()
