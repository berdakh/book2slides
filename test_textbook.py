"""Unified textbook studio: offline planning, scoped production and native Qt integration."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import b2s_agents as agents
from b2s_batch import Course
from b2s_pdf import fingerprint
from b2s_research_pipeline import ResearchRun, make_sample, read_json
from b2s_textbook import TextbookProject
import test_agents
import test_research


class TextbookTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.source=self.root/"book.md"
        text=("Model representations interact with context. Explain the mechanism in an example. "
              "The example connects representations, outputs and evaluation. ")*35
        self.source.write_text("# Foundations\n\n"+text+"\n\n## Representation\n\n"+text+
                               "\n\n## Context\n\n"+text+"\n\n# Evaluation\n\n"+text,
                               encoding="utf-8")

    def test_edit_boundary_revision_and_source_coverage(self):
        project=TextbookProject.create(self.source,self.root)
        ids=[b.id for b in project.blocks]
        n=len(project.targets)
        before=project.approve()
        self.assertTrue(project.is_approved())
        team=agents.Team(project.root,before,1)
        team.store("curriculum",test_agents.sample()["curriculum"])
        old=team.file
        # Find a lecture with an internal valid block boundary.
        number=next(i for i in range(1,n+1) if project.boundary_choices(i))
        boundary=project.boundary_choices(number)[0][0]
        self.assertTrue(project.repartition(number,boundary))
        self.assertEqual(len(project.targets),n+1)
        self.assertFalse(project.is_approved())
        self.assertTrue(old.exists())
        self.assertTrue(project.merge_next(number))
        p=TextbookProject(project.root)
        self.assertEqual([k for l in p.outline["lessons"] for k in l["source_ids"]],ids)
        self.assertEqual(len(p.targets),n)
        p.edit(1,"Foundations of model representations",["Explain model representations"],[],4,12)
        result=p.approve()
        self.assertNotEqual(before["revision"],result["revision"])
        self.assertEqual(agents.Team(p.root,p.approved(True),1).brief["slides"],4)
        self.assertEqual(agents.Team(p.root,result,1).brief["minutes"],12)
        self.assertTrue(old.exists())
        self.assertTrue((p.root/"revisions"/("approved-"+before["revision"]+".json")).exists())
        end=p.chapter_info()[0]["lectures"][-1]
        with self.assertRaisesRegex(ValueError,"one chapter"):
            p.merge_next(end)
        with self.assertRaises(ValueError):
            p.edit(1,"Invalid",["Explain"],[],1,12)

    def test_outline_exclusion_preserves_source_and_previous_revision(self):
        project = TextbookProject.create(self.source, self.root)
        old = project.approve()
        first = set(old["lessons"][0]["source_ids"])
        project.edit(1, "Brief contents", ["Review the contents"], [], 0, 0)
        self.assertIn((1, True, ["Possible front matter"]), list(project.outline_review()))
        with self.assertRaisesRegex(ValueError, "at least one"):
            project.exclude_lectures(range(1, len(project.targets) + 1))
        self.assertTrue(project.exclude_lectures([1]))
        project = TextbookProject(project.root)
        self.assertFalse(project.is_approved())
        project.approve()
        approved = project.approved(True)
        self.assertEqual(old["sources"], approved["sources"])
        self.assertTrue(first.isdisjoint(key for lesson in approved["lessons"] for key in lesson["source_ids"]))
        course = Course(project.root, approved)
        self.assertEqual(len(course.teams), len(old["lessons"]) - 1)
        self.assertTrue(first.isdisjoint(course.teams[0].lesson["source_ids"]))
        self.assertTrue((project.root / "revisions" / f"approved-{old['revision']}.json").exists())

    def test_pdf_reuse_and_fingerprint(self):
        pdf=make_sample(self.root/"source")
        original=fingerprint(pdf)
        run=ResearchRun.create(pdf,self.root,"1-2")
        run.extract()
        with patch("b2s_textbook.scoped",side_effect=AssertionError("did not reuse extraction")):
            p=TextbookProject.create(pdf,self.root,research=run.directory)
        self.assertEqual(p.stats()["pages"],2)
        self.assertEqual(p.lecture_pages(1),"1")
        self.assertEqual(p.outline["sources"],read_json(run.artifact("extract"))["blocks"])
        p.approve()
        self.assertEqual(fingerprint(pdf),original)
        with pdf.open("ab") as stream:
            stream.write(b"\n% modified")
        with self.assertRaisesRegex(ValueError,"changed"):
            p.approve()
        with self.assertRaisesRegex(ValueError,"changed"):
            p.approved(True)


    def test_scientific_course_complete_export(self):
        from pptx import Presentation
        from b2s_theme import Design
        pdf=make_sample(self.root/"source")
        p=TextbookProject.create(pdf,self.root)
        c=Course(p.root,p.approve())
        # Instructor-authored response fixtures, no network or model calls.
        titles=[("Sample a signal","Select a window"),("Square each amplitude","Sum the squares")]
        bodies=[("Regularly spaced measurements form a discrete signal.","Choose the samples in the analysis window."),
                ("Each sample contributes its squared amplitude.","Add the contributions to obtain signal energy.")]
        for n in (1,2):
            while (pending:=c.next_call(scope=[n])):
                team,job=pending
                t=titles[n-1];b=bodies[n-1]
                sample=test_agents.sample()
                sample["curriculum"]=dict(hook=t[0]+"?",objectives=[b[0]],sequence=list(t),misconception="Ignore the selected window.")
                sample["slides"]=dict(slides=[dict(title=title,body=body,sources=["p1","p2"]) for title,body in zip(t,b)])
                sample["notes"]=dict(notes=list(b))
                sample["visuals"]=dict(diagrams=[dict(slide=1,kind="asset",ref="s1v1"),dict(slide=2,kind="asset",ref="s2v2")])
                for q in sample["practice"]["questions"]:
                    q["source"]="p2"
                for card in sample["practice"]["cards"]:
                    card["source"]="p2"
                c.record(team,job,dict(result=sample[job["role"]],tokens=[0,0]))
        self.assertFalse(c.pending())
        dest=c.release(pdf,Design())
        self.assertEqual(read_json(dest/"batch-quality.json")["coverage"]["covered"],len(p.blocks))
        for n in (1,2):
            deck=Presentation(dest/f"lecture-{n:03}"/"lecture.pptx")
            self.assertEqual(len(deck.slides),2)
            self.assertEqual(deck.slides[0].notes_slide.notes_text_frame.text,bodies[n-1][0])
            self.assertTrue(any(shape.shape_type==13 for shape in deck.slides[0].shapes))
            self.assertTrue((dest/f"chapter-{n:03}"/"lecture.pptx").is_file())
        self.assertTrue((dest/"knowledge-index.json").is_file())
        self.assertTrue((dest/"moodle-questions.xml").is_file())


class ScopedProductionTests(unittest.TestCase):
    def setUp(self):
        fixture=test_agents.Agents()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.f=fixture
        self.course=Course(fixture.root,fixture.plan)

    def test_selected_lecture_budget_resume_regenerate(self):
        c=self.course
        self.assertEqual(len(c.forecast([2])),6)
        self.assertEqual({t.number for t,_ in c.pending([2])},{2})
        with self.assertRaises(ValueError):
            c.pending([0])
        with self.assertRaisesRegex(ValueError,"Paused"):
            c.next_call(.00000001,[2])
        team,job=c.next_call(scope=[2])
        self.assertEqual(team.number,2)
        c.reserve(team,job)
        c.record(team,job,dict(result=test_agents.sample()["curriculum"],tokens=[100,200]))
        budget=c.spent
        c=Course(self.f.root,self.f.plan)
        self.assertEqual(c.next_call(scope=[2])[1]["role"],"slides")
        self.assertEqual(len(c.forecast([2])),5)
        self.assertFalse(c.teams[0].results)
        backup=c.teams[1].regenerate()
        self.assertTrue(backup.exists())
        self.assertIn("curriculum",read_json(backup)["results"])
        self.assertEqual(c.spent,budget)
        self.assertEqual(c.next_call(scope=[2])[1]["role"],"curriculum")
        self.assertEqual(c.pending([1])[0][0].number,1)


@unittest.skipUnless(test_research.importlib.util.find_spec("PySide6"), "PySide6 needed")
class UnifiedGuiTests(unittest.TestCase):
    setUp=test_research.ResearchGuiTests.setUp
    close_window=test_research.ResearchGuiTests.close_window
    wait=test_research.ResearchGuiTests.wait
    def test_interactive_workflow_assistant(self):
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QPushButton, QLabel
        panel=self.w.course_panel
        controller=self.w.professional
        controller.tips_action.setChecked(True)
        self.assertEqual(list(controller.steps),list(range(1,7)))
        self.assertTrue(controller.steps[2].isChecked())  # Source supplied at startup.
        self.assertFalse(controller.steps[3].isEnabled())
        self.assertFalse(controller.steps[4].isEnabled())
        def guide_title(text):
            dialog=controller.guide_dialog
            self.assertIsNotNone(dialog)
            self.assertTrue(dialog.isVisible())
            self.assertIn(text,[widget.text() for widget in dialog.findChildren(QLabel)])
            return next(widget for widget in dialog.findChildren(QPushButton)
                        if widget.property("workflowContinue"))
        with patch("b2s_textbook_gui.QFileDialog.getOpenFileName",return_value=(str(self.pdf),"PDF")):
            panel.choose_source()
        self.assertTrue(controller.steps[2].isChecked())
        from PySide6.QtCore import QTimer
        from b2s_professional import PDFPageSelection, PDFWindow
        errors=[]
        def select_pdf():
            dialog=self.app.activeModalWidget()
            try:
                self.assertIsInstance(dialog,PDFWindow)
                picker=dialog.findChild(PDFPageSelection)
                self.assertIsNotNone(picker)
                picker.all_btn.click()
                picker.use.click()
            except BaseException as exc:
                errors.append(exc)
                if dialog:dialog.reject()
        QTimer.singleShot(60,select_pdf)
        guide_title("Plan your course").click()
        if errors:raise errors[0]
        self.assertEqual(panel.pages.text(),"1-2")
        self.assertIsNone(controller.guide_dialog)
        self.assertIsNone(panel.worker)  # Setup is not an automatic build.
        panel.build()
        self.wait(lambda:not panel.worker)
        self.assertIsNotNone(panel.project,panel.status.text())
        self.assertTrue(controller.steps[3].isChecked())
        self.assertFalse(controller.steps[4].isEnabled())
        def approve_dialog(dialog):
            controls=dialog.findChild(QDialogButtonBox)
            next(b for b in controls.buttons() if controls.buttonRole(b)==QDialogButtonBox.AcceptRole).click()
            return dialog.result()
        with patch.object(QDialog,"exec",approve_dialog):
            guide_title("Review the course outline").click()
        self.wait(lambda:not panel.worker)
        self.assertTrue(panel.approved_now,panel.status.text())
        self.assertTrue(controller.steps[4].isEnabled())
        with patch("b2s_batch_gui.Production.begin",side_effect=AssertionError("AI dispatch")):
            guide_title("Generate slides by chapter").click()
            self.wait(lambda:not panel.worker)
        self.assertIsNotNone(panel.production)
        self.assertTrue(controller.steps[4].isChecked())
        self.assertEqual(panel.production.scope.currentText(),"Selected chapter")
        self.assertEqual(len(panel.production.course.pending()),12)
        controller.tips_action.setChecked(False)
        controller.workflow_notice(5)
        self.assertIsNone(controller.guide_dialog)
        controller.show_guide()
        guide_title("Generate slides by chapter")
        controller.dismiss_guide()
        controller.tips_action.setChecked(True)

    def test_course_import_approve_scope_and_research(self):
        from PySide6.QtWidgets import QDialog, QDialogButtonBox
        panel=self.w.course_panel
        panel.build()
        self.wait(lambda: not panel.worker)
        self.assertIsNotNone(panel.project,panel.status.text())
        self.assertEqual(panel.tree.topLevelItemCount(),2)
        panel.slides.setCurrentIndex(panel.slides.findData(4))
        panel.minutes.setValue(12)
        panel.save_edit()
        def approve_dialog(dialog):
            controls = dialog.findChild(QDialogButtonBox)
            next(b for b in controls.buttons() if controls.buttonRole(b) == QDialogButtonBox.AcceptRole).click()
            return dialog.result()

        with patch.object(QDialog, "exec", approve_dialog):
            panel.approve()
        self.wait(lambda:not panel.worker)
        self.assertTrue(panel.approved_now,panel.status.text())
        panel.open_production()
        self.wait(lambda:not panel.worker)
        self.assertIsNotNone(panel.production,panel.status.text())
        production=panel.production
        self.assertEqual(production.scope.currentText(), "Selected chapter")
        production.scope.setCurrentIndex(0)
        self.assertEqual(production.scope_numbers(),(1,))
        self.assertEqual(len(production.estimates),6)
        panel.tree.setCurrentItem(panel.items[2])
        self.assertEqual(production.scope_numbers(),(2,))
        self.assertEqual(len(production.estimates),6)
        production.scope.setCurrentIndex(2)
        self.assertEqual(len(production.estimates),12)
        # Confirm the pause boundary itself does not dispatch another call.
        production.pause_requested=True
        with patch.object(production,"start",side_effect=AssertionError("unexpected dispatch")):
            production.advance()
        self.assertIn("Paused",production.status.text())
        panel.tabs.setCurrentWidget(panel.editor)
        panel.inspect_research()
        self.wait(lambda:not self.w.busy)
        self.assertTrue(self.w.run_dir)
        run=ResearchRun(self.w.run_dir)
        self.assertEqual(run.manifest["pages"],[2])
        assets=read_json(run.artifact("visuals"))["assets"]
        self.assertTrue(any(a["kind"]=="Equation" for a in assets))
        self.assertTrue(any(a["kind"]=="Figure" for a in assets))
        self.assertEqual(self.w.workspace_tabs.currentWidget(),self.w.editors)
        self.assertEqual(fingerprint(self.pdf),run.manifest["sha256"])


if __name__=="__main__":
    unittest.main()
