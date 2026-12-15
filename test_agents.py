"""Agent Studio regression tests with offline provider fixtures."""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from pptx import Presentation
import b2s_agents as a
from b2s_theme import Design


def sample():
    return dict(
        curriculum=dict(hook="How does a window move?",objectives=["Average samples"],
                        sequence=["Choose a window","Compute the mean"],misconception="Include every value"),
        slides=dict(slides=[dict(title="Choose a window",body="Take the first samples.",sources=["p1","p2","p3"]),
                            dict(title="Equal weights",body="Compute the mean.",sources=["p4","p5"])]),
        notes=dict(notes=["Which samples belong in the window?","Add their values.\nNow divide by the sample count."]),
        visuals=dict(diagrams=[dict(slide=2,kind="flow",values=["Select","Sum","Divide"],note="Repeat.")]),
        practice=dict(guide="Select and average.",questions=[
            dict(question=f"Find {name}",choices=["two","three","five","eight"],answer=i,
                 source="p3",explanation="Use the first window.")
            for i,name in [(2,"the size"),(3,"the mean")]],
            cards=[dict(front=term,back=meaning,source="p3") for term,meaning in
                   [("Window","Group of samples"),("Size","Sample count"),("Mean","Average")]]),
        review=dict(summary="Check the sources.",issues=[]))


class Agents(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.chapter=Path(__file__).parent/"examples/course.md"
        with redirect_stdout(io.StringIO()):
            a.plan.run(["plan",str(self.chapter),str(self.root/"plan"),"--audience","Students"])
            a.plan.run(["approve",str(self.chapter),str(self.root/"plan"),str(self.root/"approved.json")])
        self.plan=a.draft.approved(self.chapter,self.root/"approved.json")
        self.team=a.Team(self.root,self.plan,1)

    def complete(self):
        for k,v in sample().items():
            self.team.store(k,v)

    def test_resume_and_dependencies(self):
        self.complete()
        team=a.Team(self.root,self.plan,1)
        self.assertEqual(team.results,sample())
        team.store("notes",dict(notes=["What happens next?","Check the result."]))
        self.assertEqual(set(team.results),set(a.ROLES[:-1]))
        team.store("slides",dict(slides=list(reversed(sample()["slides"]["slides"]))))
        self.assertEqual(set(team.results),{"curriculum","slides"})
        self.assertFalse(a.Team(self.root,self.plan,2).results)

    def test_routing_and_consent(self):
        for model,transport,key in [("gpt-4o-mini","b2s_plan.post",a.OPENAI),
                                     ("anthropic/"+a.claude.DEFAULT,"b2s_claude.post",a.claude.KEY)]:
            self.team.state["routes"]["curriculum"]=dict(model=model,instruction="Explain clearly")
            job=self.team.job("curriculum")
            data=sample()["curriculum"]
            response=dict(stop_reason="end_turn",content=[dict(type="text",text=json.dumps(data))],
                          choices=[dict(message=dict(content=json.dumps(data)))])
            with patch.dict(os.environ,{key:"fake-token"},clear=True),patch(transport,return_value=json.dumps(response)) as send:
                self.assertEqual(a.call(job)["result"],data)
                self.assertNotIn(b"fake-token",send.call_args.args[0])
                self.assertNotIn(b"Slide the window forward",send.call_args.args[0])
                job["payload"]["lecture"]="Changed"
                with self.assertRaises(ValueError):
                    a.call(job)
                send.assert_called_once()

    def test_invalid_output(self):
        self.complete()
        for key,bad in [("notes",dict(notes=["missing"])),("slides",dict(slides=[])),
                        ("practice",dict(cards=[],questions=[])),("review",dict(summary="",issues=[])),
                        ("visuals",dict(diagrams=[dict(slide=5,kind="flow",values=["A","B"],note="No")]))]:
            with self.assertRaises(ValueError):
                self.team.store(key,bad)
        self.assertEqual(self.team.results,sample())

    def test_review_handoff(self):
        self.complete()
        self.team.store("review",dict(summary="Revise",issues=[dict(agent="notes",problem="Too short",fix="Explain the sum.")]))
        self.assertIn("review_feedback",self.team.job("notes")["payload"])
        self.assertNotIn("review_feedback",self.team.job("slides")["payload"])
        slides=self.team.board()["slides"]
        slides[1]["notes"]="Use equal weights for all samples."
        self.team.edit(slides)
        self.assertNotIn("review",self.team.results)
        self.assertEqual(self.team.job("review")["payload"]["final_slides"],slides)

    def test_native_notes_and_qti(self):
        self.complete()
        with patch("b2s_layout.shutil.which",return_value=None):
            folder=self.team.export(self.chapter,Design())
        deck=Presentation(folder/"lecture.pptx")
        self.assertEqual([s.notes_slide.notes_text_frame.text for s in deck.slides],sample()["notes"]["notes"])
        with ZipFile(folder/"canvas-quiz.zip") as quiz:
            manifest=ET.fromstring(quiz.read("imsmanifest.xml"))
            xml=ET.fromstring(quiz.read(manifest.find(".//{*}resource").get("href")))
            self.assertEqual([node.text for node in xml.findall(".//{*}varequal")],["a2","a3"])
        self.assertEqual(len((folder/"flashcards.csv").read_text().splitlines()),3)
        self.assertTrue((folder/"study-guide.html").is_file())

    def test_approval_required(self):
        with self.assertRaises(ValueError):
            self.team.export(self.chapter,Design())
        with self.assertRaises(ValueError):
            self.team.job("notes")
        self.complete()
        approved=self.root/"approved.json"
        approved.write_text(approved.read_text().replace("Students","Other"))
        with self.assertRaises(ValueError):
            self.team.export(self.chapter,Design())

    def test_text_only_design(self):
        data=sample()
        data["slides"]["slides"][0]["body"]=["Select the samples","Give each equal weight"]
        for role in ("curriculum","slides","notes"):
            self.team.store(role,data[role])
        job=self.team.job("notes")
        self.assertGreaterEqual(sum(job["payload"]["word_targets"]),240)
        self.assertIn("intuitive example",job["prompt"])
        def equation(expr):
            self.team.store("visuals",dict(diagrams=[dict(slide=2,kind="equation",
                expression=expr,note="Divide the sum by the sample count.")]))
        for expr in [r"\input{bad}","x=97342"]:
            with self.assertRaises(ValueError):
                equation(expr)
        equation(r"m=\frac{S}{n}")
        first,second=self.team.board()["slides"]
        self.assertTrue(first["body"].startswith("• "))
        self.assertEqual(second["equation_edit"],r"m=\frac{S}{n}")
        self.assertTrue(second["review"])
        self.assertEqual(second["notes"],data["notes"]["notes"][1])

    def test_classroom_narration(self):
        data=sample()
        for row,purpose in zip(data["slides"]["slides"],["opening","example"]):
            row.update(purpose=purpose,objectives=[1])
        for role in ("curriculum","slides"):
            self.team.store(role,data[role])
        for model in ("gpt-4o-mini",a.claude.PREFIX+a.claude.DEFAULT):
            self.team.state["routes"]["notes"]=dict(model=model,instruction="")
            job=self.team.job("notes")
            self.assertIn("continuous classroom lecture",job["prompt"])
            self.assertIn("professor",job["payload"]["teaching_brief"]["instructions"])
            self.assertEqual(job["payload"]["delivery_cues"],[a.teaching.DELIVERY[k] for k in ("opening","example")])
        self.assertIn("spoken rewrite",a.PROMPTS["review"])

    def test_read_aloud_coach(self):
        check=a.teaching.quality.read_aloud
        self.assertTrue(list(check("On this slide we see the mean.","The mean")))
        self.assertIn("why",next(check("Add the values.","Add the values."))[1])
        self.assertEqual(next(check("word "*36,"The mean"))[0],"Pacing")
        self.assertFalse(list(check("Why divide by three? We have three samples, and each gets the same weight.","Find the mean.")))

    def test_teaching_brief(self):
        team=self.team
        values=dict(team.brief,slides=2,minutes=4,wpm=125,level="graduate",style="seminar")
        team.set_brief(values)
        data=sample()
        for row,purpose in zip(data["slides"]["slides"],["opening","example"]):
            row.update(purpose=purpose,objectives=[1])
        for role in a.ROLES:
            job=team.job(role)
            self.assertEqual(job["payload"]["teaching_brief"]["word_target"],500)
            if role=="notes":
                first,last=job["payload"]["word_targets"]
                self.assertEqual(first+last,500)
                self.assertGreater(last,first)
            if role=="review":
                self.assertEqual(job["payload"]["teaching_report"]["coverage"][0]["slides"],[1,2])
            team.store(role,data[role])
        team.set_brief(dict(values,minutes=3))
        self.assertFalse(team.results)
        team.restore_brief()
        self.assertEqual(team.brief,values)
        self.assertEqual(team.results,data)
        self.assertEqual(team.board()["target_words"],500)
        with self.assertRaises(ValueError):
            team.set_brief(dict(values,slides=11))
        self.assertEqual(team.results,data)

    def test_narration_edit_preserves_canvas(self):
        self.complete()
        rows=self.team.scripts()
        rows[1]["locked"]=True
        rows[0]["title"]="Pick samples"
        self.team.edit(rows)
        with self.assertRaisesRegex(ValueError,"Unlock"):
            self.team.save_scripts(["First speech.","Changed locked speech."])
        self.team.save_scripts(["Which values do we add?",rows[1]["notes"]])
        self.assertEqual(self.team.board()["slides"][0]["title"],"Pick samples")
        self.assertEqual(self.team.board()["slides"][0]["notes"],"Which values do we add?")
        self.assertNotIn("review",self.team.results)
        self.team.store("review",sample()["review"])
        with patch("b2s_layout.shutil.which",return_value=None):
            folder=self.team.export(self.chapter,Design())
        deck=Presentation(folder/"lecture.pptx")
        self.assertEqual(deck.slides[0].notes_slide.notes_text_frame.text,"Which values do we add?")
        self.assertIn("Which values do we add?",(folder/"teaching-plan.html").read_text())

    def test_objective_bounds_and_legacy(self):
        self.complete()
        data=sample()["slides"]
        data["slides"][0].update(purpose="concept",objectives=[999])
        with self.assertRaisesRegex(ValueError,"Objective index"):
            self.team.store("slides",data)
        info=a.teaching.report(self.team,self.team.scripts())
        self.assertEqual(info["coverage"][0]["slides"],[])
        self.assertEqual(sum(i["target"] for i in info["slides"]),info["target"])
