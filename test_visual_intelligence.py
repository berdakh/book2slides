"""Visual source boundaries, mathematical checks and presentation handoff."""
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import numpy as np
from pptx import Presentation
from b2s_evidence import arithmetic,inferred
from b2s_science import template,validate,series
from b2s_vectors import svg
from b2s_theme import THEMES
from book2slides import export
import test_agents


class Visuals(unittest.TestCase):
    def test_math(self):
        self.assertIn("checked",arithmetic(r"m=\frac{2+8+5}{3}=5"))
        self.assertIn("unequal",arithmetic("0.1+0.2=0.4"))
        self.assertIn("checked",arithmetic("0.1+0.2=0.3"))
        self.assertIn("zero",arithmetic("3/0=0"))
        for eq in ("a+b=c","__import__('os')=1","2**500=0","3//2=1"):
            self.assertIn("manually",arithmetic(eq))

    def test_layers(self):
        choices=list(inferred("A dense network 3 → 5 → 2 uses sigmoid and tanh."))
        self.assertIn([3,5,2],[s["values"] for s in choices])
        self.assertIn(["sigmoid","tanh"],[s["values"] for s in choices])
        for widths in ([1,0],[2,100],[1,True],[3.1,4],[2]*7):
            with self.assertRaises(ValueError):
                validate(dict(template("network"),values=widths))
        x,y,_=series(template("activation"))
        np.testing.assert_allclose(y[:,200],[.5,0,0])
        np.testing.assert_allclose(y[2],np.maximum(x,0))
        self.assertEqual(y.shape,(3,401))

    def test_exports(self):
        with TemporaryDirectory() as tmp,patch("b2s_layout.shutil.which",return_value=None):
            folder=Path(tmp)
            rows=[dict(title=k,body="Inspect the layers.",notes=f"Discuss {k}.",science=template(k))
                  for k in ("network","lstm","activation","average")]
            rows.append(dict(title="Compute",body="Find the mean.",notes="Now divide.",equation=r"\frac{15}{3}=5"))
            (folder/"slides.json").write_text(json.dumps(rows))
            target=folder/"ready"
            export(folder/"slides.json",target)
            deck=Presentation(target/"lecture.pptx")
            self.assertEqual([s.notes_slide.notes_text_frame.text for s in deck.slides],[r["notes"] for r in rows])
            self.assertEqual(sum(s.name=="Connection" for s in deck.slides[0].shapes),43)
            self.assertEqual(sum(s.name.startswith("Gate ") for s in deck.slides[1].shapes if s.name!="Gate inputs"),4)
            dest=target/"visuals"
            self.assertEqual(len(list(dest.glob("*.svg"))),5)
            for f in dest.glob("*.svg"):
                self.assertTrue(ET.parse(f).getroot().tag.endswith("svg"))
            with (dest/"slide-003.csv").open() as f:
                self.assertEqual(len(list(csv.reader(f))),402)
            self.assertEqual((dest/"slide-005.tex").read_text(),rows[-1]["equation"])
            self.assertIn("checked",(dest/"index.json").read_text())

    def test_label_escaping(self):
        spec=dict(template("blocks"),values=["A & B","<group>"])
        root=ET.fromstring(svg(spec,THEMES["atlas"]))
        self.assertIn("<group>",list(root.itertext()))


class AgentAssets(unittest.TestCase):
    setUp=test_agents.Agents.setUp

    def test_visual_guidance_and_coverage(self):
        team=self.team
        sample=test_agents.sample()
        team.store("curriculum",sample["curriculum"])
        job=team.job("slides")
        self.assertIn("up to three meaningful lines",job["prompt"])
        assets=job["payload"]["source_visuals"]
        figure=next(item for item in assets if item["kind"]=="figure")
        self.assertEqual(set(figure),{"kind","description","passage"})
        self.assertIn(figure["passage"],sample["slides"]["slides"][1]["sources"])
        team.store("slides",sample["slides"])
        self.assertIn("every slide",team.job("visuals")["prompt"])
        team.store("visuals",sample["visuals"])
        from b2s_lesson import visual_summary
        self.assertIn("1 of 2",visual_summary(team.scripts()))
        for role in ("notes","practice"):
            team.store(role,sample[role])
        rows=team.board()["slides"]
        rows[0]["body"]="• A short label\n• Another short label"
        rows[0]["equation_edit"]="x=y"
        rows[1]["body"]="We can use fewer words to make this clear."
        team.edit(rows)
        report=team.job("review")["payload"]["visual_coverage"]
        self.assertEqual(report,dict(total=2,with_visual=2,text_only=[],over_twenty_four_words=[]))
        self.assertEqual([r["notes"] for r in team.scripts()],sample["notes"]["notes"])

    def test_boundaries(self):
        team=self.team
        for k in ("curriculum","slides","notes"):
            team.store(k,test_agents.sample()[k])
        choices=team.job("visuals")["payload"]["visual_choices"]
        figure=next(k for k,v in choices.items() if v["kind"]=="Textbook figure")
        equation=next(k for k,v in choices.items() if v["kind"]=="Equation")
        for ref in (figure,"../../other","fake"):
            with self.assertRaises(ValueError):
                team.store("visuals",dict(diagrams=[dict(slide=1,kind="asset",ref=ref)]))
        for ref in (figure,equation):
            team.store("visuals",dict(diagrams=[dict(slide=2,kind="asset",ref=ref)]))
            row=team.board()["slides"][1]
            self.assertIn(team.visuals[row["visual"]]["source"],row["source_ids"])
            self.assertEqual(row["notes"],test_agents.sample()["notes"]["notes"][1])
        team.store("practice",test_agents.sample()["practice"])
        self.assertIn(row["visual"],team.job("review")["payload"]["selected_assets"])
