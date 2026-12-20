"""Offline research regression tests, including the real Qt subprocess workspace."""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

from b2s_research_pipeline import ResearchRun, STAGES, make_sample, read_json
from b2s_pdf import fingerprint

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class ResearchPipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.pdf = make_sample(self.root / "source")
        self.original = fingerprint(self.pdf)
        self.research = ResearchRun.create(self.pdf, self.root / "runs", "1-2")

    def cli(self, stage):
        return subprocess.run([sys.executable, "-m", "b2s_research_pipeline", stage,
                               str(self.research.directory)], capture_output=True, text=True, check=True)

    def test_independent_stages_and_source_provenance(self):
        from pptx import Presentation
        with self.assertRaisesRegex(ValueError, "extract"):
            self.research.visuals()
        for stage in STAGES[:4]:
            self.cli(stage)
        blocks = read_json(self.research.artifact("extract"))["blocks"]
        self.assertEqual({b["start"] for b in blocks}, {1, 2})
        assets = read_json(self.research.artifact("visuals"))["assets"]
        self.assertEqual([a["kind"] for a in assets].count("Figure"), 2)
        equations = [a for a in assets if a["kind"] == "Equation"]
        self.assertEqual(len(equations), 2)
        self.assertIn("E = 4 + 64 + 25 = 93", equations[1]["equation_text"])
        self.assertTrue(all((self.research.directory / a["path"]).is_file() for a in assets))
        deck = Presentation(self.research.artifact("export"))
        self.assertEqual(len(deck.slides), 2)
        for i, slide in enumerate(deck.slides, 1):
            self.assertIn(f"PDF page {i}", slide.notes_slide.notes_text_frame.text)
            pictures = [shape for shape in slide.shapes if shape.shape_type == 13]
            self.assertEqual(len(pictures), 2)
        self.assertEqual(fingerprint(self.pdf), self.original)

    def test_revisions_and_manual_plan_edits(self):
        from pptx import Presentation
        for stage in STAGES[:4]:
            getattr(self.research, stage)()
        old_plan = self.research.artifact("plan")
        old_deck = self.research.artifact("export")
        slides = read_json(old_plan)["slides"]
        slides[0]["title"] = "Reviewed discrete-time signal"
        revised = self.research.revise_plan(slides)
        self.assertNotEqual(revised, old_plan)
        self.assertTrue(old_plan.exists())
        self.assertTrue(old_deck.exists())
        with self.assertRaisesRegex(ValueError, "export"):
            self.research.artifact("export")
        new_deck = self.research.export()
        self.assertIn("Reviewed discrete-time signal",
                      [s.text for s in Presentation(new_deck).slides[0].shapes if s.has_text_frame])
        self.research.extract()
        self.assertEqual(list(read_json(self.research.manifest_path)["stages"]), ["extract"])
        self.assertTrue(new_deck.exists())

    def test_bad_inputs_and_changed_source(self):
        with self.assertRaises(ValueError):
            ResearchRun.create(self.pdf, self.root / "other", "0")
        self.research.extract()
        with self.pdf.open("ab") as stream:
            stream.write(b"\n% changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.research.visuals()
        self.assertEqual(list(read_json(self.research.manifest_path)["stages"]), ["extract"])

    def test_portable_run_with_pdf_inside_workspace(self):
        workspace = self.root / "portable"
        workspace.mkdir()
        copied_pdf = workspace / "source.pdf"
        shutil.copy2(self.pdf, copied_pdf)
        research = ResearchRun.create(copied_pdf, workspace, "1")
        research.extract()
        moved = self.root / "moved"
        workspace.rename(moved)
        restored = ResearchRun(moved / research.directory.name)
        self.assertEqual(restored.source_path, moved / "source.pdf")
        restored.visuals()
        self.assertTrue(restored.artifact("visuals").is_file())

    @unittest.skipUnless(shutil.which("soffice") or shutil.which("libreoffice"), "LibreOffice needed")
    def test_real_rendered_slide_preview(self):
        for stage in STAGES:
            getattr(self.research, stage)()
        data = read_json(self.research.artifact("preview"))
        self.assertEqual(len(data["assets"]), 2)
        self.assertTrue((self.research.directory / data["pdf"]).is_file())
        self.assertTrue(all((self.research.directory / a["path"]).stat().st_size > 1000 for a in data["assets"]))


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "PySide6 needed")
class ResearchGuiTests(unittest.TestCase):
    def setUp(self):
        from PySide6.QtWidgets import QApplication
        from b2s_research_gui import ResearchWindow
        self.app = QApplication.instance() or QApplication([])
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.pdf = make_sample(self.root / "source")
        self.w = ResearchWindow(source=self.pdf, workspace=self.root)
        self.w.show()
        self.addCleanup(self.close_window)
        self.wait(lambda: self.w.ready)
        self.assertTrue(self.w.ready)

    def close_window(self):
        for i in range(self.w.editors.count()):
            self.w.editors.widget(i).document().setModified(False)
        self.w.close()
        self.app.processEvents()

    def wait(self, predicate, timeout=35):
        end = time.monotonic() + timeout
        while not predicate() and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(.01)
        self.app.processEvents()
        self.assertTrue(predicate(), self.w.console_output.toPlainText()[-2000:])

    def command(self, command):
        self.w.command.setText(command)
        self.w.run_command()
        self.wait(lambda: not self.w.busy)

    def variable(self, name):
        for row in range(self.w.variable_table.rowCount()):
            if self.w.variable_table.item(row, 0).text() == name:
                return self.w.variable_table.item(row, 3).text()
        return None

    def test_math_ocr_review_actions_and_crop_selector(self):
        from PySide6.QtCore import Qt, QPoint, QTimer
        from PySide6.QtGui import QPixmap
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QDialog, QPushButton
        from b2s_research_gui import EquationSelector
        self.w.pages.setText("1")
        self.w.create_run()
        self.wait(lambda: not self.w.busy and self.w.run_dir is not None)
        for stage in ("extract", "visuals"):
            self.w.run_stage(stage)
            self.wait(lambda: not self.w.busy)
        self.assertTrue(self.w.math_button.isEnabled())
        top = self.w.result_tree.topLevelItem(1)
        equation = next(top.child(i) for i in range(top.childCount())
                        if top.child(i).data(0, Qt.UserRole+1)["kind"] == "Equation")
        self.w.result_tree.setCurrentItem(equation)
        path = equation.data(0, Qt.UserRole+1)["path"]
        self.w.math_recognize("pdf")
        self.wait(lambda: not self.w.busy)
        run = ResearchRun(self.w.run_dir)
        self.assertEqual(run.math_reviews()[path]["status"], "candidate")
        def approve_dialog():
            dialog = self.app.activeModalWidget()
            if isinstance(dialog, QDialog):
                next(b for b in dialog.findChildren(QPushButton) if b.text() == "Approve LaTeX").click()
        QTimer.singleShot(100, approve_dialog)
        self.w.math_review()
        self.wait(lambda: not self.w.busy)
        self.assertEqual(run.math_reviews()[path]["status"], "approved")
        self.w.math_export()
        self.wait(lambda: not self.w.busy)
        self.assertTrue((run.artifact("visuals").parent/"equations.md").is_file())
        selector = EquationSelector(QPixmap(200, 100))
        selector.show()
        QTest.mousePress(selector, Qt.LeftButton, pos=QPoint(20, 15))
        QTest.mouseMove(selector, QPoint(130, 75))
        QTest.mouseRelease(selector, Qt.LeftButton, pos=QPoint(130, 75))
        self.assertGreater(selector.selection.width(), 100)
        self.assertGreater(selector.selection.height(), 50)
        selector.close()

    def test_editor_console_cell_and_recovery(self):
        from PySide6.QtGui import QTextCursor
        self.command("n = 7")
        edit = self.w.add_editor("experiment.py", "# %% first\nresult = n * 3\n# %% second\nresult += 10\n", None)
        cursor = edit.textCursor()
        cursor.movePosition(QTextCursor.Start)
        edit.setTextCursor(cursor)
        self.w.run_cell()
        self.wait(lambda: not self.w.busy)
        self.assertEqual(self.variable("result"), "21")
        self.command("result")
        self.assertIn("21", self.w.console_output.toPlainText())
        self.command("1 / 0")
        self.assertIn("ZeroDivisionError", self.w.console_output.toPlainText())
        self.command("result += 1")
        self.assertEqual(self.variable("result"), "22")
        self.w.restart_kernel()
        self.wait(lambda: self.w.ready)
        self.assertIsNone(self.variable("result"))

    def test_pipeline_buttons_docks_stop_and_reopen(self):
        self.w.create_run()
        self.wait(lambda: not self.w.busy)
        self.assertTrue(self.w.run_dir.is_dir())
        self.assertFalse(self.w.stage_buttons["export"].isEnabled())
        for stage in STAGES[:4]:
            self.assertTrue(self.w.stage_buttons[stage].isEnabled())
            self.w.stage_buttons[stage].click()
            self.wait(lambda: not self.w.busy)
        active = self.w.run_dir
        self.assertEqual(self.variable("slides")[:1], "[")
        tree = self.w.result_tree
        self.assertEqual(tree.topLevelItemCount(), 4)
        figure = tree.topLevelItem(1).child(2)
        tree.setCurrentItem(figure)
        self.app.processEvents()
        self.assertFalse(self.w.preview_image.pixmap().isNull())
        self.w.results_dock.setFloating(True)
        self.app.processEvents()
        self.assertTrue(self.w.results_dock.isFloating())
        self.w.reset_layout()
        self.assertFalse(self.w.results_dock.isFloating())
        self.w.execute("import time; time.sleep(30)")
        self.app.processEvents()
        self.w.stop_kernel()
        self.wait(lambda: not self.w.ready)
        self.assertTrue(ResearchRun(active).artifact("export").is_file())
        self.w.restart_kernel()
        self.wait(lambda: self.w.ready and not self.w.busy)
        self.assertIsNotNone(self.variable("run"))
        self.w.load_run(active)
        self.wait(lambda: not self.w.busy)
        self.assertEqual(tree.topLevelItemCount(), 4)


if __name__ == "__main__":
    unittest.main()
