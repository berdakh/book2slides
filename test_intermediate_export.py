"""Local draft export, scope restoration and safe close integration."""
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")

from b2s_batch import Course
from b2s_theme import Design
from b2s_draft import load
from test_professional import scientific_fixture
from pptx import Presentation


class IntermediateExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project=scientific_fixture(self.tmp.name)
        self.course=Course(self.project.root,self.project.approved())

    def test_snapshot_includes_saved_drafts_and_preserves_checkpoints(self):
        c=self.course
        before=c.snapshot()
        receipts=c.ledger.summary()
        saved={t.file:t.file.read_bytes() for t in c.teams}
        folder=c.release_intermediate(self.project.source,Design())
        manifest=load(folder/"intermediate.json")
        self.assertEqual(manifest["status"],"Intermediate")
        self.assertEqual([e["number"] for e in manifest["lectures"]],[1,2])
        self.assertEqual(manifest["lectures"][1]["missing"],["notes","visuals","practice","review"])
        self.assertTrue(manifest["lectures"][0]["complete"])
        self.assertEqual(load(folder/"lecture-002"/"storyboard.json")["status"],"draft")
        self.assertFalse((folder/"course.json").exists())
        self.assertIsNone(c.latest(Design()))
        for row in manifest["lectures"]:
            deck=Presentation(folder/row["deck"])
            self.assertEqual(len(deck.slides),3)
            self.assertEqual(deck.slides[0].notes_slide.notes_text_frame.text,
                             c.teams[row["number"]-1].board(intermediate=True)["slides"][0]["notes"])
        for row in manifest["chapters"]:
            self.assertEqual(len(Presentation(folder/row["deck"]).slides),row["slides"])
        recovered=Course(c.root,c.plan)
        self.assertEqual(recovered.snapshot(),before)
        self.assertEqual(recovered.ledger.summary(),receipts)
        self.assertEqual({p:p.read_bytes() for p in saved},saved)
        self.assertEqual(recovered.latest_intermediate(),folder)
        self.assertEqual(recovered.next_call()[0].number,2)
        self.assertEqual(recovered.next_call()[1]["role"],"notes")
        # A later snapshot must retain the previous artifact and never publish a final course.
        next_folder=recovered.release_intermediate(self.project.source,Design(),[2])
        self.assertNotEqual(folder,next_folder)
        self.assertTrue((folder/"lecture-001"/"lecture.pptx").is_file())
        self.assertEqual([r["number"] for r in load(next_folder/"intermediate.json")["lectures"]],[2])
        self.assertEqual(recovered.latest_intermediate(),next_folder)

    def test_skip_empty_and_cancel_preserve_prior_snapshot(self):
        c=self.course
        prior=c.release_intermediate(self.project.source,Design(),[1])
        c.teams[1].regenerate()
        with self.assertRaisesRegex(ValueError,"No saved slides"):
            c.release_intermediate(self.project.source,Design(),[2])
        self.assertEqual(c.latest_intermediate(),prior)
        before=c.snapshot()
        def interrupted(_):raise InterruptedError("simulated cancellation")
        with self.assertRaises(InterruptedError):
            c.release_intermediate(self.project.source,Design(),progress=interrupted)
        self.assertEqual(c.latest_intermediate(),prior)
        self.assertEqual(c.snapshot(),before)
        self.assertEqual(len(list(c.base.glob("intermediate-*"))),1)
        folder=c.release_intermediate(self.project.source,Design())
        self.assertEqual(load(folder/"intermediate.json")["skipped"],[2])
        self.assertFalse((folder/"lecture-002").exists())


try:
    from PySide6.QtCore import QProcess, QSettings
    from PySide6.QtWidgets import QApplication,QDialog,QMessageBox,QPushButton,QLabel
    from b2s_gui import create_desktop_window
except ImportError:
    QApplication=None


@unittest.skipUnless(QApplication,"Qt desktop needed")
class IntermediateGuiTests(unittest.TestCase):
    def setUp(self):
        self.app=QApplication.instance() or QApplication([])
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.project=scientific_fixture(self.tmp.name)
        self.windows=[]
        self.addCleanup(self.cleanup)
        settings=QSettings(str(Path(self.tmp.name)/"settings.ini"),QSettings.IniFormat)
        self.settings_patch=patch("b2s_research_gui.QSettings",return_value=settings)
        self.settings_patch.start();self.addCleanup(self.settings_patch.stop)
        self.w=self.open_workspace()

    def cleanup(self):
        for w in self.windows:
            if w.isVisible():
                w.confirm_on_close=False
                with patch.object(QMessageBox,"question",return_value=QMessageBox.Discard):
                    w.close()
        self.app.processEvents()

    def wait(self,predicate,seconds=40):
        end=time.monotonic()+seconds
        while not predicate() and time.monotonic()<end:
            self.app.processEvents();time.sleep(.01)
        self.app.processEvents()
        self.assertTrue(predicate())

    def open_workspace(self):
        w=create_desktop_window();self.windows.append(w);w.resize(1600,1000);w.show()
        w.professional.tips_action.setChecked(False)
        w.course_panel.load(self.project.root)
        w.course_panel.show_production(self.project.root)
        w.professional.set_mode("production")
        self.app.processEvents()
        return w

    def test_export_from_step_six_real_worker(self):
        p=self.w.course_panel.production
        self.assertTrue(p.partial.isEnabled())
        self.assertFalse(p.publish.isEnabled())
        before=p.course.snapshot()
        guide=self.w.professional.show_guide(6)
        button=next(b for b in guide.findChildren(QPushButton) if b.property("workflowContinue"))
        self.assertEqual(button.text(),"Export available slides")
        def confirm(d):
            self.assertEqual(d.windowTitle(),"Export available slides")
            d.accept()
            return d.result()
        with patch.object(QDialog,"exec",confirm):
            button.click()
        self.wait(lambda:p.proc is None)
        self.assertIsNotNone(p.intermediate_destination,p.status.text())
        self.assertTrue(p.partial_files.isEnabled())
        self.assertFalse(p.video.isEnabled())
        self.assertEqual(p.course.snapshot(),before)
        self.assertEqual(len(load(p.intermediate_destination/"intermediate.json")["lectures"]),2)

    def test_idle_close_confirmation(self):
        with patch.object(QMessageBox,"question",return_value=QMessageBox.No) as question:
            self.assertFalse(self.w.close())
            self.assertIn("Are you sure you want to close the app?",question.call_args.args[2])
        self.assertTrue(self.w.isVisible())
        with patch.object(QMessageBox,"question",return_value=QMessageBox.Yes):
            self.assertTrue(self.w.close())
        self.windows.remove(self.w)
        self.app.processEvents()

    def test_pause_close_and_resume_scope_without_duplicate_requests(self):
        p=self.w.course_panel.production
        p.scope.setCurrentIndex(0)
        p.choose_lecture(2)
        task=p.course.next_call(scope=[2])
        team,job=task
        self.assertEqual(job["role"],"notes")
        p.course.reserve(team,job)
        # Simulate one in-flight, already-authorized request (no network).
        p.task=task
        p.proc=QProcess(p)
        p.active_scope=(2,)
        with patch.object(QMessageBox,"question",return_value=QMessageBox.No):
            self.assertFalse(self.w.close())
        self.assertFalse(p.pause_requested)
        with patch.object(QMessageBox,"question",return_value=QMessageBox.Yes):
            self.assertFalse(self.w.close())  # deferred until the current request returns
        self.assertTrue(p.pause_requested)
        self.assertTrue(self.w._close_after_pause)
        p.course.record(team,job,dict(result={"notes":[
            "Energy depends on squared amplitude, not the sign of the sample.",
            "Add the contributions in the chosen window to compute the total.",
            "Try explaining why negative amplitudes contribute positive energy."]},tokens=[10,20]))
        p.proc=None
        before=p.course.snapshot();ledger=p.course.ledger.summary()
        with patch.object(p.course,"next_call",side_effect=AssertionError("Another request after pause")):
            p.advance()
        # Close is scheduled; avoid accessing the deleted Qt object by tracking a signal.
        closed=[]
        self.w.destroyed.connect(lambda:closed.append(True))
        self.wait(lambda:bool(closed))
        self.windows.remove(self.w)
        reopened=self.open_workspace()
        resumed=reopened.course_panel.production
        self.assertEqual(resumed.selected,2)
        self.assertEqual(resumed.scope.currentIndex(),0)
        self.assertEqual(resumed.course.snapshot(),before)
        self.assertEqual(resumed.course.ledger.summary(),ledger)
        self.assertEqual(resumed.course.next_call(scope=resumed.scope_numbers())[1]["role"],"visuals")


if __name__=="__main__":unittest.main()
