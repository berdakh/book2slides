"""Book2Slides 3.0 offline scale, spend, recovery and chapter deck regression."""
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from pptx import Presentation
from b2s_reader import Block
from b2s_plan import validate, digest, encode, run
from b2s_course import atomic
from b2s_theme import Design
from book2slides import verify
import b2s_book as book
import b2s_batch as batch
import test_agents


class Book30(TestCase):
    def test_500_page_scale(self):
        blocks=[]
        for page in range(1,501):
            if page%25==1:
                blocks.append(Block(f"h{page}","llm.pdf",page,page,"Header",f"Chapter {page}",1,f"Chapter {page}"))
            blocks.append(Block(f"p{page}","llm.pdf",page,page,"PDFPage","Attention tokens and model training. "*100))
        outline=book.Book().outline(blocks,"University students",None)
        lessons=validate(outline,blocks,135)
        self.assertEqual([k for l in lessons for k in l["source_ids"]],[b.id for b in blocks])
        self.assertEqual(len(book.hierarchy(dict(sources=[vars(b) for b in blocks],lessons=lessons))),20)
        self.assertTrue(all(sum(len(b.text.split()) for b in g)<=book.MAX_WORDS for _,g in book.segments(blocks)))
        self.assertGreater(len(lessons),100)

    def test_actual_500_page_pdf_import(self):
        try:
            import fitz
        except ImportError:
            self.skipTest("PDF extra is not installed")
        from b2s_reader import read
        with TemporaryDirectory() as tmp:
            pdf=Path(tmp)/"synthetic.pdf"
            doc=fitz.open()
            for n in range(500):
                page=doc.new_page()
                page.insert_text((50,60),"Attention teaches token relationships.")
            doc.set_toc([[1,f"Chapter {n+1}",n*25+1] for n in range(20)])
            doc.save(pdf)
            doc.close()
            blocks=read(pdf)
            self.assertEqual(sum(b.kind=="PDFPage" for b in blocks),500)
            lessons=validate(book.Book().outline(blocks,"Students",None),blocks,135)
            self.assertEqual(len(book.hierarchy(dict(sources=[vars(b) for b in blocks],lessons=lessons))),20)
            self.assertEqual({k for l in lessons for k in l["source_ids"]},{b.id for b in blocks})

    def setup_course(self):
        fixture=test_agents.Agents()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        return fixture,batch.Course(fixture.root,fixture.plan)

    def test_budget_persistence_and_failed_response(self):
        f,c=self.setup_course()
        c.ledger.set_limit(2)
        t,job=c.next_call()
        c.reserve(t,job)
        reserved=c.spent
        self.assertGreater(reserved,0)
        c=batch.Course(f.root,f.plan)
        self.assertEqual(c.spent,reserved)
        self.assertEqual(c.ledger.limit,2)
        self.assertEqual(c.ledger.summary()["uncertain"],1)
        c.ledger.set_limit(reserved/2)
        with self.assertRaisesRegex(ValueError,"Paused"):
            c.next_call()
        c.ledger.set_limit(2)
        t,job=c.next_call()
        c.reserve(t,job)
        with self.assertRaisesRegex(ValueError,"invalid"):
            c.record(t,job,dict(error="invalid",tokens=[100,50]))
        self.assertGreater(c.spent,reserved)
        self.assertEqual(batch.Course(f.root,f.plan).spent,c.spent)

    def test_replay_completed_response(self):
        f,c=self.setup_course()
        t,job=c.next_call()
        c.reserve(t,job)
        info=job["recovery"]
        atomic(Path(info["path"]),encode(dict(job=job,lecture=t.number,state=info["state"],
                   reply=dict(tokens=[100,50],result=test_agents.sample()["curriculum"]))))
        resumed=batch.Course(f.root,f.plan)
        self.assertIn("curriculum",resumed.teams[0].results)
        self.assertEqual(resumed.next_call()[1]["role"],"slides")
        self.assertFalse(Path(info["path"]).exists())
        self.assertEqual(resumed.ledger.summary()["uncertain"],0)
        self.assertEqual(batch.Course(f.root,f.plan).spent,resumed.spent)

    def test_dashboard_budget_reload(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
        try:
            from PySide6.QtWidgets import QApplication,QDialog
        except ImportError:
            self.skipTest("Desktop extra is not installed")
        from b2s_batch_gui import Production
        app=QApplication.instance() or QApplication([])
        f,c=self.setup_course()
        host=QDialog()
        host.root=f.root
        host.design=lambda:Design()
        host.design_text=lambda:"Atlas"
        ui=Production(host,f.plan)
        self.assertEqual(ui.metrics[0].text(),"2")
        ui.limit.setValue(3.5)
        ui.provider.setCurrentIndex(2)
        ui.smart.setChecked(True)
        self.assertEqual(ui.course.ledger.limit,3.5)
        self.assertTrue(ui.course.smart)
        self.assertIn("passages cited",ui.findings.text())
        ui.close()
        second=Production(host,f.plan)
        self.assertEqual(second.limit.value(),3.5)
        second.close()
        host.close()

    def test_smart_and_global_knowledge(self):
        f,c=self.setup_course()
        c.model="anthropic/claude-sonnet-4-6"
        c.smart=True
        models={role:e.model for _,role,e in c.forecast()}
        self.assertEqual(models["curriculum"],"anthropic/claude-haiku-4-5")
        self.assertEqual(models["notes"],c.model)
        t=c.teams[0]
        for role in ("curriculum","slides"):
            t.store(role,test_agents.sample()[role])
        self.assertEqual(book.knowledge(c.teams,c.teams[1])[0]["number"],1)
        status=book.coverage(c.plan,c.teams)
        self.assertEqual(status["covered"],5)
        self.assertEqual(status["total"],8)
        self.assertEqual(len(status["missing"]),3)

    def test_combined_deck_exceeds_batch_cap_and_preserves_notes(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            source=root/"book.txt"
            source.write_text("\n\n".join(("Attention and learning methods use tokens. "*150) for _ in range(6)))
            with redirect_stdout(io.StringIO()):
                run(["plan",str(source),str(root/"outline.json"),"--audience","Students","--book"])
                run(["approve",str(source),str(root/"outline.json"),str(root/"approved.json")])
            plan=batch.agents.draft.approved(source,root/"approved.json")
            c=batch.Course(root,plan)
            self.assertEqual(len(c.teams),6)
            notes=[]
            for t in c.teams:
                data=test_agents.sample()
                data["slides"]["slides"]=[dict(title="Attention",body="Tokens guide learning.",sources=list(t.ids)),
                                           dict(title="Learning",body="Apply the method.",sources=list(t.ids))]
                data["notes"]["notes"]=[f"Explain attention and learning in this unit of the text.",
                                       f"Now consider these tokens from the text."]
                notes.extend(data["notes"]["notes"])
                for q in data["practice"]["questions"]+data["practice"]["cards"]:
                    q["source"]="p1"
                for role,value in data.items():
                    t.store(role,value)
            with patch("b2s_layout.shutil.which",return_value=None):
                result=c.release(source,Design())
            manifest=json.loads((result/"course.json").read_text())
            chapter=manifest["chapters"][0]
            self.assertEqual(chapter["slides"],12)
            deck=result/chapter["deck"]
            verify(deck,notes)
            self.assertEqual(len(Presentation(deck).slides),12)
            self.assertEqual(json.loads((result/"batch-quality.json").read_text())["coverage"]["missing"],[])
