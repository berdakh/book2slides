"""Offline regression tests for the Professional workspace (no provider calls)."""
from pathlib import Path
import os, tempfile, unittest
from unittest.mock import patch
from copy import deepcopy

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")

from b2s_textbook import TextbookProject
from b2s_research_pipeline import make_sample
from b2s_pdf import fingerprint
from b2s_layout import compose, checked_boxes, manual_boxes
from b2s_agents import Team
from b2s_theme import Design
import test_agents

def scientific_fixture(root):
    """Instructor-written data for demonstrations, not an AI response or billed call."""
    root=Path(root)
    pdf=make_sample(root/"source")
    project=TextbookProject.create(pdf,root/"courses")
    plan=project.approve()
    titles=[("Select a signal window","Read the sample values","From samples to a window"),
            ("Square each amplitude","Calculate window energy","Summarize the operation")]
    bodies=[("Regularly spaced measurements form a discrete signal.",
             "Read the amplitudes inside the selected window.",
             "Select the relevant measurements for analysis."),
            ("Each sample contributes its squared amplitude.",
             "Add the squared values to obtain signal energy.",
             "Combine the contributions inside the selected window.")]
    notes=[("Imagine measuring a signal at equally spaced times. The shaded region marks our analysis window.",
            "Look at the selected samples. Each amplitude represents a measurement at a particular time.",
            "First identify the relevant measurements, then collect them for the analysis. Why does the selected window matter?"),
           ("Energy depends on squared amplitude, not the sign of the sample. This makes the contributions nonnegative.",
            "Add the contributions from the samples in the chosen window. The total tells us the energy over that window.",
            "The procedure is to select, square, and sum the samples. Try explaining why negative amplitudes still contribute positive energy.")]
    for n in (1,2):
        team=Team(project.root,plan,n); data=test_agents.sample()
        data["curriculum"]=dict(hook=titles[n-1][0]+"?",objectives=[bodies[n-1][0]],sequence=list(titles[n-1]),misconception="Ignore the selected window.")
        data["slides"]=dict(slides=[dict(title=t,body=b,sources=["p1","p2"]) for t,b in zip(titles[n-1],bodies[n-1])])
        data["notes"]=dict(notes=list(notes[n-1]))
        data["visuals"]=dict(diagrams=[dict(slide=1,kind="asset",ref="s1v1"),
            dict(slide=2,kind="asset",ref="s2v2"),dict(slide=3,kind="flow",values=["Select","Measure" if n==1 else "Square","Analyze" if n==1 else "Sum"],note="Follow the selected samples.")])
        data["practice"]["questions"]=[dict(q,source="p2") for q in data["practice"]["questions"]]
        data["practice"]["cards"]=[dict(c,source="p2") for c in data["practice"]["cards"]]
        if n==1:
            for r,v in data.items():team.store(r,v)
        else:
            # A deliberately unfinished second lecture demonstrates progress.
            for r in ("curriculum","slides"):team.store(r,data[r])
    return project


class ArrangementTests(unittest.TestCase):
    def test_native_layout_and_validation(self):
        from pptx import Presentation
        row=dict(title="Attention mechanism",body="Connect queries to relevant keys.",science=dict(kind="flow",values=["Query","Key","Output"],note="Compare representations."))
        row["element_boxes"]=manual_boxes(True)
        row["element_boxes"]["Title"]=[62,72,836,77]
        root=Path.cwd()
        geometry={}
        image=compose(None,row,1,2,root,Design(),geometry)
        self.assertEqual(image.size,(960,540))
        self.assertEqual(tuple(row["element_boxes"]["Title"]),geometry["Arrange Title"])
        deck=Presentation();slide=deck.slides.add_slide(deck.slide_layouts[6])
        compose(slide,row,1,2,root,Design())
        self.assertTrue(any(shape.name=="Scientific visual" for shape in slide.shapes))
        self.assertTrue(any(shape.has_text_frame and shape.text=="Attention mechanism" for shape in slide.shapes))
        bad=deepcopy(row["element_boxes"]);bad["Title"]=[52,160,856,80]
        with self.assertRaisesRegex(ValueError,"overlaps"):checked_boxes(bad,True)
        with self.assertRaises(ValueError):checked_boxes(dict(Title=[float("nan"),70,856,78],Body=[52,151,856,72]),False)

    def test_equation_position(self):
        row=dict(title="Energy",body="Sum the squared amplitudes.",equation=r"E=\sum_n x_n^2",element_boxes=manual_boxes(True))
        geom={}
        compose(None,row,1,2,Path.cwd(),Design(),geom)
        self.assertIn("Equation",geom)
        row["element_boxes"]["Visual"]=[100,244,760,230]
        geom2={};compose(None,row,1,2,Path.cwd(),Design(),geom2)
        self.assertNotEqual(geom["Equation"],geom2["Equation"])


class StudioTests(unittest.TestCase):
    def setUp(self):
        from PySide6.QtWidgets import QApplication
        from b2s_research_gui import ResearchWindow
        self.app=QApplication.instance() or QApplication([])
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.project=scientific_fixture(self.tmp.name)
        self.w=ResearchWindow(source=self.project.source,workspace=self.project.root.parent)
        self.w.resize(1600,1000);self.w.show();self.app.processEvents()
        self.w.course_panel.load(self.project.root)
        self.p=self.w.professional
        self.app.processEvents()
        self.addCleanup(self.cleanup)
    def cleanup(self):
        from PySide6.QtWidgets import QMessageBox
        with patch.object(QMessageBox,"question",return_value=QMessageBox.Discard):
            self.w.close()
        self.app.processEvents()
    def test_explorer_pdf_and_presets(self):
        from PySide6.QtCore import Qt
        panel=self.w.course_panel
        self.assertEqual(panel.items[1].childCount(),3)
        panel.search.setText("Square each")
        self.assertTrue(panel.items[1].isHidden())
        self.assertFalse(panel.items[2].isHidden())
        panel.search.clear()
        self.assertEqual(self.p.pdf.page.maximum(),2)
        self.p.pdf.page.setValue(2)
        self.assertEqual(self.p.pdf.page.value(),2)
        self.p.pdf.page.setValue(1)
        self.p.pdf.search.setText("signal");self.p.pdf.highlight()
        self.assertTrue(self.p.pdf.region_items)
        self.assertGreater(self.p.pdf.asset.count(),1)
        self.p.pdf.asset.setCurrentIndex(1);self.assertTrue(self.p.pdf.crop_btn.isEnabled())
        original=fingerprint(self.project.source)
        with patch("b2s_professional.QFileDialog.getSaveFileName",return_value=(str(Path(self.tmp.name)/"clip.png"),"PNG")):
            self.p.pdf.save_crop()
        self.assertTrue((Path(self.tmp.name)/"clip.png").is_file())
        self.assertEqual(fingerprint(self.project.source),original)
        with patch("b2s_professional.QFileDialog.getSaveFileName",return_value=(str(self.project.source),"PNG")):
            self.p.pdf.save_crop()
        self.assertEqual(fingerprint(self.project.source),original)
        self.assertIn("never overwrite",self.p.pdf.message.text())
        self.p.set_mode("research");self.assertEqual(self.w.workspace_tabs.currentWidget(),self.w.editors)
        self.p.set_mode("planning");self.assertTrue(self.p.pdf_dock.isVisible())
        panel.tree.setCurrentItem(panel.items[1].child(1))
        self.assertEqual(self.p.mode,"authoring");self.assertEqual(self.p.editor.session.index,1)
        self.p.theme("light");self.assertIn("#f2f5f8",self.w.styleSheet())
        self.p.theme("dark")
    def test_outline_review_and_original_pdf_are_maximizable(self):
        from PySide6.QtCore import Qt, QTimer
        from PySide6.QtWidgets import QDialog, QPushButton
        from b2s_professional import PDFViewer
        panel=self.w.course_panel
        original=fingerprint(self.project.source)
        errors=[]
        def inspect_pdf():
            dialog=self.app.activeModalWidget()
            try:
                self.assertEqual(dialog.windowTitle(),"Original PDF")
                self.assertTrue(dialog.windowFlags() & Qt.WindowMaximizeButtonHint)
                viewer=dialog.findChild(PDFViewer)
                self.assertEqual(viewer.page.value(),1)
                self.assertEqual(viewer.path,self.project.source)
                dialog.showMaximized();self.app.processEvents()
                self.assertTrue(dialog.isMaximized())
                dialog.showNormal();self.app.processEvents()
                self.assertFalse(dialog.isMaximized())
            except BaseException as error:errors.append(error)
            finally:
                if dialog:dialog.reject()
        def inspect_outline():
            dialog=self.app.activeModalWidget()
            try:
                self.assertIsInstance(dialog,QDialog)
                self.assertEqual(dialog.windowTitle(),"Review course outline")
                self.assertTrue(dialog.windowFlags() & Qt.WindowMaximizeButtonHint)
                dialog.showMaximized();self.app.processEvents()
                self.assertTrue(dialog.isMaximized())
                dialog.showNormal();self.app.processEvents()
                self.assertFalse(dialog.isMaximized())
                QTimer.singleShot(70,inspect_pdf)
                next(b for b in dialog.findChildren(QPushButton)
                     if b.text()=="View source PDF").click()
            except BaseException as error:errors.append(error)
            finally:
                if dialog:dialog.reject()
        QTimer.singleShot(70,inspect_outline)
        panel.approve()
        if errors:raise errors[0]
        self.assertEqual(fingerprint(self.project.source),original)
        self.assertTrue(panel.approved_now)

    def test_authoring_save_reorder_arrange_and_review(self):
        from PySide6.QtCore import Qt, QPoint
        from PySide6.QtTest import QTest
        self.p.set_mode("authoring");self.app.processEvents()
        e=self.p.editor
        self.assertIsNotNone(e,self.p.placeholder.text())
        e.arrange.setChecked(True);self.assertIn("element_boxes",e.session.current)
        original=deepcopy(e.session.current["element_boxes"]["Title"])
        # Drag the title within the slide; the non-overlap guard rejects illegal frames.
        x,y,scale=e.canvas.frame()
        a,b,w,h=original
        start=QPoint(round(x+(a+w-3)*scale),round(y+(b+h-3)*scale))
        end=QPoint(round(start.x()-28*scale),start.y())
        QTest.mousePress(e.canvas,Qt.LeftButton,Qt.NoModifier,start)
        QTest.mouseMove(e.canvas,end)
        QTest.mouseRelease(e.canvas,Qt.LeftButton,Qt.NoModifier,end)
        self.assertLess(e.session.current["element_boxes"]["Title"][2],original[2])
        self.assertFalse(e.move_element("Title",[52,180,856,100]))
        e.undo(False);self.assertEqual(e.session.current["element_boxes"]["Title"],original)
        e.undo(True)
        e.style_sizes["title"].setValue(34)
        e.style_colors["title"].setCurrentIndex(e.style_colors["title"].findData("006D69"))
        e.fields["notes"].setPlainText("Describe how selected measurements form a window before proceeding.")
        e.session.move(0,1);e.populate();e.session.move(1,0);e.populate()
        e.insert(True);self.assertEqual(len(e.session.rows),4)
        e.delete();self.assertEqual(len(e.session.rows),3)
        e.save()
        team=Team(self.project.root,self.project.approved(),1)
        self.assertIn("edited",team.state,e.status.text())
        self.assertIn("element_boxes",team.state["edited"][0])
        self.assertNotIn("review",team.results)
        self.assertIn("selected measurements",team.state["edited"][0]["notes"])
        self.assertEqual(e.session.rows,e.original)
        self.assertEqual(self.w.course_panel.items[1].childCount(),3)
        self.assertEqual(team.state["edited"][0]["text_style"]["title_size"],34)
        team.store("review",test_agents.sample()["review"])
        target=team.export(self.project.source,Design(),verified_plan=self.project.approved())
        from pptx import Presentation
        deck=Presentation(target/"lecture.pptx")
        self.assertEqual(len(deck.slides),3)
        title=next(s for s in deck.slides[0].shapes if s.name=="Title")
        self.assertEqual(str(title.text_frame.paragraphs[0].runs[0].font.color.rgb),"006D69")
        self.assertIn("selected measurements",deck.slides[0].notes_slide.notes_text_frame.text)

    def test_production_starts_focused_and_tools_remain_available(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QWidget
        self.w.diagnostics_dock = self.w.dock("Colab diagnostics", QWidget(), Qt.BottomDockWidgetArea)
        self.w.diagnostics_dock.show()
        panel = self.w.course_panel
        panel.show_production(panel.root)
        self.p.set_mode("production")
        self.app.processEvents()
        prod = panel.production
        self.assertFalse(self.w.diagnostics_dock.isVisible())
        self.assertFalse(self.p.dashboard_dock.isVisible())
        self.assertTrue(prod.list.isVisible())
        self.assertTrue(prod.scope.isVisible())
        self.assertTrue(prod.run.isVisible())
        self.assertIn("font-size:15px", self.w.styleSheet())
        self.assertTrue(prod.provider.isVisible())
        self.assertEqual(prod.provider.currentText(),"Claude AI API")
        self.assertFalse(prod.stages[0].isVisible())
        prod.more_controls.setChecked(True)
        self.assertTrue(prod.provider.isVisible())
        self.assertTrue(prod.limit.isVisible())
        self.assertTrue(prod.stages[0].isVisible())
        self.p.dashboard_dock.toggleViewAction().trigger()
        self.assertTrue(self.p.dashboard_dock.isVisible())

    def test_search_does_not_change_production_scope(self):
        panel = self.w.course_panel
        panel.show_production(panel.root)
        prod = panel.production
        self.assertEqual(prod.scope_numbers(), (1,))
        self.assertIn("No pending calls", prod.scope_summary.text())
        prod.lecture_search.setText("energy window")
        self.assertTrue(prod.list.item(0).isHidden())
        self.assertFalse(prod.list.item(1).isHidden())
        self.assertEqual(prod.scope_numbers(), (1,))
        prod.list.setCurrentRow(1)
        self.assertEqual(prod.scope_numbers(), (2,))
        self.assertIn("4 pending calls", prod.scope_summary.text())
        prod.refresh()
        self.assertTrue(prod.list.item(0).isHidden())
        prod.scope.setCurrentIndex(2)
        self.assertIsNone(prod.scope_numbers())
        self.assertIn("2 lectures", prod.scope_summary.text())

    def test_provider_switch_is_visible_persisted_and_checkpoint_safe(self):
        from b2s_claude import DEFAULT, PREFIX
        panel=self.w.course_panel
        panel.show_production(panel.root)
        prod=panel.production
        prod.scope.setCurrentIndex(0)
        prod.choose_lecture(2)
        saved=deepcopy(prod.course.teams[0].state)
        self.assertTrue(prod.provider.isVisible())
        self.assertEqual(prod.provider.currentText(),"Claude AI API")
        self.assertEqual(prod.model.text(),DEFAULT)
        self.assertEqual(prod.course.model,PREFIX+DEFAULT)
        self.assertTrue(all(e.model==PREFIX+DEFAULT for _,_,e in prod.estimates))
        with patch.object(prod,"start",side_effect=AssertionError("unexpected dispatch")):
            prod.provider.setCurrentIndex(prod.provider.findText("OpenAI API"))
            self.assertEqual(prod.course.model,"gpt-4o-mini")
            self.assertTrue(all(e.model=="gpt-4o-mini" for _,_,e in prod.estimates))
            self.assertEqual(prod.course.teams[0].state,saved)
            # Reject a mismatched provider/model without replacing the saved preference.
            prod.model.setText(PREFIX+DEFAULT)
            prod.commit_model()
            self.assertIsNone(prod.estimates)
            self.assertFalse(prod.run.isEnabled())
            self.assertEqual(prod.saved_provider(),(1,"gpt-4o-mini"))
        panel.remove_production()
        panel.show_production(panel.root)
        reopened=panel.production
        self.assertEqual(reopened.provider.currentText(),"OpenAI API")
        self.assertEqual(reopened.course.model,"gpt-4o-mini")
        self.assertEqual(reopened.course.teams[0].state,saved)
        reopened.provider.setCurrentIndex(reopened.provider.findText("Claude AI API"))
        self.assertEqual(reopened.course.model,PREFIX+DEFAULT)

    def test_workflow_resumes_and_routes_review_export(self):
        from PySide6.QtWidgets import QPushButton, QLabel
        panel=self.w.course_panel
        controller=self.p
        controller.tips_action.setChecked(True)
        self.assertIsNone(controller.guide_dialog)  # Reopening a project is not an import.
        self.assertTrue(controller.steps[3].isChecked())
        panel.show_production(panel.root)
        prod=panel.production
        prod.active_scope=(1,)
        with patch.object(prod,"start",side_effect=AssertionError("unexpected dispatch")):
            prod.advance()
        guide=controller.guide_dialog
        self.assertIsNotNone(guide)
        self.assertIn("Review your generated slides",[w.text() for w in guide.findChildren(QLabel)])
        next(w for w in guide.findChildren(QPushButton) if w.property("workflowContinue")).click()
        self.assertEqual(controller.mode,"authoring")
        self.assertTrue(controller.steps[5].isChecked())
        self.assertIsNotNone(controller.editor)
        self.assertEqual(controller.recommended_step(),4)  # The second lecture remains unfinished.
        controller.steps[6].trigger()
        guide=controller.guide_dialog
        self.assertIn("Export slides and optional video",[w.text() for w in guide.findChildren(QLabel)])
        from PySide6.QtWidgets import QDialog
        action=next(w for w in guide.findChildren(QPushButton) if w.property("workflowContinue"))
        self.assertEqual(action.text(),"Export available slides")
        with patch.object(QDialog,"exec",return_value=0),patch.object(prod,"start") as start:
            action.click()
            start.assert_not_called()  # Cancel the new intermediate-export confirmation.
        self.assertEqual(controller.mode,"production")
        self.assertTrue(controller.steps[6].isChecked())
        self.assertFalse(prod.publish.isEnabled())

    def test_budgeted_single_agent_and_selection(self):
        from PySide6.QtWidgets import QDialog
        panel=self.w.course_panel
        panel.show_production(panel.root)
        self.app.processEvents()
        prod=panel.production
        self.assertIsNotNone(prod)
        prod.choose_lecture(2)
        self.assertEqual(panel.selected,2)
        prod.show_agent("review")
        self.assertFalse(prod.retry_btn.isEnabled())
        prod.show_agent("curriculum")
        self.assertTrue(prod.retry_btn.isEnabled())
        team=prod.course.teams[1]
        with self.assertRaisesRegex(ValueError,"Paused"):
            prod.course.prepare_call(team,"curriculum",.00000001)
        with patch.object(QDialog,"exec",return_value=0),patch.object(prod,"start") as start:
            prod.run_agent()
            start.assert_not_called()
        with patch.object(QDialog,"exec",return_value=1),patch.object(panel,"ensure_key",return_value=True),patch.object(prod,"start") as start:
            prod.run_agent()
            start.assert_called_once()
            job,task=start.call_args.args
            self.assertTrue(job["retry"])
            self.assertTrue(prod.single_stage)
            self.assertEqual(task[0].number,2)
            self.assertEqual(job["role"],"curriculum")
            self.assertTrue(job["reservation"])
            self.assertTrue(list(team.folder.glob("retry-*.json")))
            prod.course.abandon(job)
        self.assertIn("curriculum",team.results)


if __name__=="__main__":unittest.main()
