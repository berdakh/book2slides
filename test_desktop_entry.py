"""Offline tests of the new default workspace and legacy compatibility."""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtCore import QSettings, QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox
    from b2s_gui import Studio, create_desktop_window
    from b2s_developer import DeveloperWorkspace
    from b2s_connection import PROVIDERS, OPENAI
    from b2s_claude import KEY
    from test_professional import scientific_fixture
except ImportError:
    QApplication = None


@unittest.skipUnless(QApplication, "Qt desktop unavailable")
class DesktopEntryTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.settings = QSettings(str(self.root / "session.ini"), QSettings.IniFormat)
        self.patch = patch("b2s_research_gui.QSettings", return_value=self.settings)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.windows = []
        self.addCleanup(self.close_all)

    def close_all(self):
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Discard):
            for w in self.windows:
                if w.isVisible():
                    if isinstance(w, DeveloperWorkspace): w.confirm_on_close=False
                    w.close()
        self.app.processEvents()

    def launch(self, legacy=False):
        w = create_desktop_window(legacy=legacy)
        self.windows.append(w)
        w.show()
        self.app.processEvents()
        return w

    def test_default_is_single_workspace_with_all_six_steps(self):
        with patch("b2s_gui.Studio", side_effect=AssertionError("Old wizard instantiated")):
            w = self.launch()
        self.assertIsInstance(w, DeveloperWorkspace)
        self.assertIsNone(w.parentWidget())
        self.assertEqual(w.professional.recommended_step(), 1)
        self.assertEqual(list(w.professional.steps), [1, 2, 3, 4, 5, 6])
        self.assertIs(w.course_panel.keys, w.keys)
        self.assertIsNotNone(w.diagnostics_dock)
        self.assertEqual(w.diagnostics.studio, w)
        self.assertTrue(w.isVisible())

    def test_settings_key_restore_shared_by_production(self):
        w = self.launch()
        # Same keyring identity and callback contract as the legacy GUI.
        def lookup(owner, provider, action, callback):
            self.assertIs(owner, w)
            self.assertEqual(action, "lookup")
            callback(True, "fixture-" + provider)
        with patch("b2s_connection.keyring", side_effect=lookup):
            w.restore_keys()
        self.assertEqual(w.saved_keys, set(PROVIDERS))
        self.assertFalse(w.loading_keys)
        self.assertTrue(w.course_panel.ensure_key(KEY))
        self.assertTrue(w.course_panel.ensure_key(OPENAI))
        self.assertEqual(w.course_panel.keys[KEY], "fixture-" + KEY)
        self.assertEqual(w.course_panel.keys[OPENAI], "fixture-" + OPENAI)
        menus = [a.menu() for a in w.menuBar().actions() if a.menu()]
        self.assertTrue(any(a.text() == "Claude API…" for m in menus for a in m.actions()))
        self.assertTrue(any(a.text() == "OpenAI API…" for m in menus for a in m.actions()))

    def test_reopen_recent_course_preserves_checkpoints(self):
        project = scientific_fixture(self.root)
        def hashes():
            return {str(p.relative_to(project.root)): hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in project.root.rglob("*") if p.is_file() and not p.name.endswith(".lock")}
        before = hashes()
        w = self.launch()
        w.course_panel.load(project.root)
        self.assertEqual(w.recent_courses(), [project.root])
        w.refresh_recent_courses()
        self.assertEqual(len(w.recent_menu.actions()), 1)
        with patch.object(QMessageBox,"question",return_value=QMessageBox.Yes):
            self.assertTrue(w.close())
        # Remove closed C++ window reference before processing deferred deletion.
        self.windows.remove(w)
        self.app.processEvents()
        w = self.launch()
        w.refresh_recent_courses()
        w.recent_menu.actions()[0].trigger()
        self.assertEqual(w.course_panel.project.root, project.root)
        self.assertEqual(hashes(), before)

    def test_legacy_factory_available_only_on_explicit_request(self):
        w = self.launch(legacy=True)
        self.assertIsInstance(w, Studio)
        self.assertEqual(w.stage, 0)
        self.assertFalse(any(isinstance(child, DeveloperWorkspace)
                             for child in w.findChildren(DeveloperWorkspace)))


if __name__ == "__main__":
    unittest.main()
