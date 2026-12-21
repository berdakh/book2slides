"""One-GUI compatibility tests: real old-format data, no cloud requests."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import os
import json
from hashlib import sha256

from b2s_textbook import LegacyProject, TextbookProject
from b2s_research_pipeline import make_sample, write_json
from b2s_agents import Team
from b2s_batch import Course
from b2s_draft import load
from b2s_plan import digest
from test_professional import scientific_fixture


def hashes(root):
    return {str(p.relative_to(root)): sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file() and not p.is_symlink()}


def old_fixture(root):
    """Real saved plans and agent data, shaped as the retired wizard's manifest."""
    p=scientific_fixture(root)
    original=p.approved()
    # Old wizard did not add studio targets. Preserve the original legacy
    # approval hash and move its records to that exact revision.
    old_draft=dict(p.outline)
    old_draft.pop("studio_targets")
    old_approved=dict(original)
    old_approved.pop("studio_targets")
    old_approved.pop("revision")
    old_approved["revision"]=digest(old_approved)
    old_dir=p.root/"agents"/original["revision"]
    old_dir.rename(old_dir.with_name(old_approved["revision"]))
    write_json(p.root/"outline.json",old_draft)
    write_json(p.root/"approved.json",old_approved)
    write_json(p.root/"project.b2s",dict(stage=2,source=str(p.source),name="Saved signal processing course",
                                        audience=old_draft["audience"],section=old_draft["section"]))
    # The old wizard used a separate direct-draft pipeline. Its prior
    # exports must be visible, not confused with agent progress.
    course=p.root/"course";course.mkdir()
    (course/"lecture-001").mkdir()
    write_json(course/"lecture-001"/"draft.json",dict(slides=[dict(title="Archived draft",notes="Saved narration")]))
    from pptx import Presentation
    deck=Presentation();deck.slides.add_slide(deck.slide_layouts[6])
    deck.save(course/"lecture-001"/"lecture.pptx")
    (p.root/"textbook.json").unlink()
    (p.root/"approval.json").unlink()
    return p.root/"project.b2s", old_approved


class LegacyTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.manifest,self.approved=old_fixture(self.root)
        self.archive=LegacyProject(self.manifest)

    def test_read_only_and_missing_source(self):
        original=hashes(self.archive.root)
        files=list(self.archive.artifacts())
        self.assertIn(self.archive.root/"course"/"lecture-001"/"lecture.pptx",files)
        self.assertIn(self.manifest,files)
        self.assertEqual(hashes(self.archive.root),original)
        self.archive.source.rename(self.archive.source.with_suffix(".moved"))
        self.assertFalse(self.archive.can_copy())
        self.assertIn(self.manifest,list(self.archive.artifacts()))
        with self.assertRaisesRegex(ValueError,"source"):
            self.archive.editable_copy(self.root/"copies")
        self.assertEqual(hashes(self.archive.root),original)

    def test_editable_copy_preserves_exact_approval_teams_and_spend(self):
        from b2s_budget import Ledger
        ledger=Ledger(self.archive.root)
        ledger.set_limit(19.0)
        old=hashes(self.archive.root)
        agent=Team(self.archive.root,self.approved,1)
        team_before=agent.file.read_bytes()
        copy=self.archive.editable_copy(self.root/"copies")
        self.assertNotEqual(copy.root,self.archive.root)
        self.assertTrue(copy.is_approved())
        self.assertEqual(copy.approved(True),self.approved)
        self.assertEqual(Team(copy.root,copy.approved(),1).file.read_bytes(),team_before)
        course=Course(copy.root,copy.approved())
        self.assertEqual([(t.number,len(t.results)) for t in course.teams],[(1,6),(2,2)])
        self.assertEqual(course.next_call()[0].number,2)
        self.assertEqual(course.next_call()[1]["role"],"notes")
        self.assertEqual(course.ledger.limit,19.0)
        self.assertNotIn("course", [p.name for p in copy.root.iterdir()])
        self.assertEqual(hashes(self.archive.root),old)
        # Future edits are possible in the separate copy, old revision preserved.
        copy.edit(1,"Signal window analysis",["Explain the window"],[],4,5)
        self.assertFalse(copy.is_approved())
        self.assertTrue((copy.root/"agents"/self.approved["revision"]).is_dir())
        new_revision=copy.approve()["revision"]
        self.assertNotEqual(new_revision,self.approved["revision"])
        self.assertEqual(load(copy.root/"revisions"/("approved-"+self.approved["revision"]+".json")),self.approved)
        self.assertEqual(hashes(self.archive.root),old)

    def test_incompatible_copy_does_not_change_original(self):
        before=hashes(self.archive.root)
        with self.assertRaisesRegex(ValueError,"outside"):
            self.archive.editable_copy(self.archive.root/"new")
        self.assertEqual(hashes(self.archive.root),before)
        receipts=self.archive.root/"production"/self.approved["revision"]/"responses"
        receipts.mkdir(parents=True)
        write_json(receipts/"unfinished.json",{"result":"preserve"})
        before=hashes(self.archive.root)
        with self.assertRaisesRegex(ValueError,"receipts"):
            self.archive.editable_copy(self.root/"copies")
        self.assertEqual(hashes(self.archive.root),before)
        self.assertEqual(list((self.root/"copies").iterdir()),[])


try:
    from PySide6.QtCore import QSettings,QTimer
    from PySide6.QtWidgets import QApplication,QMessageBox
    from b2s_gui import create_desktop_window
    from b2s_textbook_gui import LegacyProjectDialog
except ImportError:
    QApplication=None


@unittest.skipUnless(QApplication,"Qt desktop needed")
class LegacyGuiTests(unittest.TestCase):
    def test_legacy_recent_and_archive_in_unified_workspace(self):
        app=QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            manifest,_=old_fixture(root)
            before=hashes(manifest.parent)
            settings=QSettings(str(root/"settings.ini"),QSettings.IniFormat)
            settings.setValue("projects/recent",[str(manifest)])
            with patch("b2s_research_gui.QSettings",return_value=settings):
                w=create_desktop_window(legacy=True)
                try:
                    w.resize(1600,1000);w.show();app.processEvents()
                    w.professional.tips_action.setChecked(False)
                    w.refresh_recent_courses()
                    action=next(a for a in w.recent_menu.actions() if "older project" in a.text())
                    self.assertTrue(action.isEnabled())
                    captured=[]
                    def inspect():
                        d=app.activeModalWidget()
                        try:
                            self.assertIsInstance(d,LegacyProjectDialog)
                            self.assertTrue(d.preview.isReadOnly())
                            self.assertTrue(d.copy.isEnabled())
                            for i,path in enumerate(d.paths):
                                if path.name=="draft.json":
                                    d.files.setCurrentRow(i)
                                    break
                            self.assertIn("Saved narration",d.preview.toPlainText())
                            out=os.environ.get("B2S_LEGACY_SCREENSHOT")
                            if out:self.assertTrue(d.grab().save(out))
                            captured.append(True)
                        finally:
                            if d:d.reject()
                    QTimer.singleShot(50,inspect)
                    action.trigger()
                    self.assertEqual(captured,[True])
                    self.assertIsNone(w.course_panel.project)
                    self.assertEqual(hashes(manifest.parent),before)
                    out=os.environ.get("B2S_MAIN_SCREENSHOT")
                    if out:self.assertTrue(w.grab().save(out))
                finally:
                    w.confirm_on_close=False
                    with patch.object(QMessageBox,"question",return_value=QMessageBox.Discard):
                        w.close()
                    app.processEvents()


if __name__=="__main__":
    unittest.main()
