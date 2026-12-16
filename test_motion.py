"""Scientific animation regression checks with offline agent fixtures."""
import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from pptx import Presentation
import b2s_motion as m
import b2s_science as science
import book2slides
import test_agents


class Motion(unittest.TestCase):
    def test_gradient(self):
        path=m.trajectory("descent",[.1,-3,8])
        self.assertAlmostEqual(path[1][0],-2.4)
        self.assertAlmostEqual(path[1][2],5.76)
        self.assertTrue(all(a[2]>b[2] for a,b in zip(path,path[1:])))
        self.assertEqual([a[2] for a in m.trajectory("descent",[1,-3,6])],[9]*7)

    def test_valley(self):
        path=m.trajectory("valley",[.85,5,10])
        self.assertEqual(len(path),11)
        for (x,y,l),(u,v,q) in zip(path,path[1:]):
            self.assertAlmostEqual(l,x*x/5+y*y)
            self.assertLess(q,l)
            self.assertLess(y*v,0)
            self.assertGreater(x*u,0)

    def test_parameters(self):
        for v in ([True,1,5],[float("nan"),1,4],[.101,1,5],[.1,0,21],[.2,2,4.3],[.1,1]):
            with self.assertRaises(ValueError):
                science.validate(dict(science.template("descent"),values=v))
        for name in ("unknown",m.PREFIX+'["code",[]]',m.PREFIX+'["descent",[1,0,999]]'):
            with self.assertRaises(ValueError):
                m.parse(name)

    def test_frames(self):
        for kind in m.SCENES:
            v=m.defaults(kind)
            a=m.frame(kind,v,0)
            b=m.frame(kind,v,.37)
            self.assertEqual(a.size,m.SIZE)
            self.assertNotEqual(a.tobytes(),b.tobytes())
            self.assertEqual(b.tobytes(),m.frame(kind,v,.37).tobytes())

    def test_deck(self):
        with tempfile.TemporaryDirectory() as tmp,patch("book2slides.previews",return_value=""):
            folder=Path(tmp)
            src=folder/"source.json"
            src.write_text(json.dumps([dict(title=k,body="Inspect the changes.",notes="Observe.",science=science.template(k)) for k in m.SCENES]))
            book2slides.export(src,folder/"deck")
            slides=Presentation(folder/"deck/lecture.pptx").slides
            for page,k in zip(slides,m.SCENES,strict=True):
                marker=next(o.name for o in page.shapes if o.name.startswith(m.PREFIX))
                self.assertEqual(m.parse(marker),(k,m.defaults(k)))
                self.assertEqual(page.notes_slide.notes_text_frame.text,"Observe.")
            with (folder/"deck/visuals/slide-001.csv").open() as data:
                self.assertEqual(len(list(csv.reader(data))),10)

    def test_agent(self):
        fixture=test_agents.Agents()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        team=fixture.team
        team.blocks[team.ids["p1"]]["text"]="Compare gradient descent learning rates."
        data=test_agents.sample()
        for role in ("curriculum","slides","notes"):
            team.store(role,data[role])
        items=team.job("visuals")["payload"]["visual_choices"]
        ref=next(k for k,v in items.items() if v.get("science",{}).get("kind")=="descent")
        self.assertEqual(len(items[ref]["simulation_fields"]),3)
        def submit(i,v):
            team.store("visuals",dict(diagrams=[dict(kind="simulation",ref=ref,slide=i,values=v)]))
        with self.assertRaises(ValueError):
            submit(2,[.5,1,3])
        with self.assertRaises(ValueError):
            submit(1,[2,1,3])
        submit(1,[.85,-3,8])
        self.assertEqual(team.board()["slides"][0]["science"]["values"],[.85,-3,8])
