"""Offline course production and packaging checks."""
import json
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile
from unittest.mock import patch

import b2s_batch as batch
from b2s_theme import Design
import test_agents


class Production(unittest.TestCase):
    def setUp(self):
        self.f=f=test_agents.Agents()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.c=batch.Course(f.root,f.plan)

    def complete(self):
        while (task:=self.c.next_call()):
            t,job=task
            data=test_agents.sample()
            if t.number==2:
                data["slides"]["slides"][0]["sources"]=["p1","p2"]
                data["slides"]["slides"][1]["sources"]=["p3"]
                self.assertIn("Equal weights",job["payload"]["course_sequence"]["neighbors"][0]["taught"])
            self.c.record(t,job,dict(result=data[job["role"]],tokens=[10,20]))

    def test_resume(self):
        c=self.c
        self.assertEqual(len(c.forecast()),12)
        with self.assertRaisesRegex(ValueError,"Paused"):
            c.next_call(.0000001)
        t,j=c.next_call()
        c.record(t,j,dict(result=test_agents.sample()["curriculum"],tokens=[10,20]))
        self.assertGreater(c.spent,0)
        t,j=c.next_call()
        with self.assertRaisesRegex(ValueError,"timeout"):
            c.record(t,j,dict(error="timeout"))
        self.c=batch.Course(self.f.root,self.f.plan)
        self.assertEqual(len(self.c.forecast()),11)
        self.assertEqual(self.c.next_call()[1]["role"],"slides")
        self.complete()
        self.assertFalse(self.c.pending())

    def test_audit(self):
        for t in self.c.teams:
            t.results["notes"]=dict(notes=["Compare the window length with the number of available samples."])
        self.c.teams[1].lesson["prerequisites"]=["Laplace transforms"]
        issues=batch.audit(self.c.teams)[2]
        self.assertTrue(any("resembles lecture 1" in x for x in issues))
        self.assertTrue(any("Laplace" in x for x in issues))

    def test_publish(self):
        c=self.c
        design=Design()
        with self.assertRaisesRegex(ValueError,"Finish"):
            c.release(self.f.chapter,design)
        self.complete()
        def stop(i):
            if i==1:
                raise InterruptedError
        with self.assertRaises(InterruptedError):
            c.release(self.f.chapter,design,stop)
        self.assertIsNone(c.latest(design))
        with patch.object(c.teams[0],"export",side_effect=AssertionError("lost checkpoint")):
            root=c.release(self.f.chapter,design)
        self.assertEqual(c.latest(design),root)
        quiz=ET.parse(root/"moodle-questions.xml")
        questions=quiz.findall("question[@type='multichoice']")
        self.assertEqual(len(questions),4)
        for q in questions:
            self.assertEqual(len(q.findall("answer[@fraction='100']")),1)
        rows=json.loads((root/"course.json").read_text())["lectures"]
        videos=[]
        for row in rows:
            folder=root/row["folder"]
            videos.append(folder)
            files={}
            for file in ["lecture.mp4","lecture.srt"]:
                (folder/file).write_bytes(b"fixture")
                files[file]=batch.checksum(folder/file)
            (folder/"handoff.json").write_text(json.dumps(dict(files=files,deck_sha256=batch.checksum(folder/"lecture.pptx"))))
        with ZipFile(batch.student_pack(root,rows,videos)) as archive:
            manifest=ET.fromstring(archive.read("imsmanifest.xml"))
            self.assertEqual({f.get("href") for f in manifest.findall(".//{*}file")},set(archive.namelist())-{"imsmanifest.xml"})
            self.assertEqual(len(archive.namelist()),14)
            self.assertIn("lecture-002/lecture.mp4",archive.namelist())
            self.assertNotIn("moodle-questions.xml",archive.namelist())
        (videos[0]/"lecture.srt").write_text("changed")
        with self.assertRaisesRegex(ValueError,"captions changed"):
            batch.student_pack(root,rows,videos)

    def test_provider_override_and_context_consent(self):
        import os
        a=batch.agents
        c=self.c
        data=test_agents.sample()["curriculum"]
        reply=json.dumps(dict(stop_reason="end_turn",content=[dict(type="text",text=json.dumps(data))],
                              choices=[dict(message=dict(content=json.dumps(data)))]))
        before=c.snapshot()
        for model,transport,key in [("gpt-4o-mini","b2s_plan.post",a.OPENAI),
                                    (a.claude.PREFIX+a.claude.DEFAULT,"b2s_claude.post",a.claude.KEY)]:
            c.model=model
            self.assertTrue(all(e.model==model for _,_,e in c.forecast()))
            t,job=c.next_call()
            self.assertEqual(c.snapshot(),before)
            with patch.dict(os.environ,{key:"offline"},clear=True),patch(transport,return_value=reply) as send:
                self.assertEqual(a.call(job)["result"],data)
                self.assertIn(b"course_sequence",send.call_args.args[0])
                job["payload"]["course_sequence"]["neighbors"].clear()
                with self.assertRaisesRegex(ValueError,"Request changed"):
                    a.call(job)
                send.assert_called_once()
