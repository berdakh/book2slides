"""Desktop smoke tests using Qt's real offscreen platform and the CLI worker."""
import importlib.util
import os
from pathlib import Path
import shutil
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
if importlib.util.find_spec("PySide6"):
    import b2s_gui as gui
    from _legacy_wizard_fixture import Studio as HistoricalStudio
    from PySide6.QtCore import QSettings, QTimer
    from PySide6.QtWidgets import QApplication, QCheckBox, QPlainTextEdit
else:
    gui = None


@unittest.skipUnless(gui and shutil.which("pandoc"), "Install desktop dependencies and Pandoc")
class DesktopTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.errors = []
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.settings_path = str(Path(temp.name) / "settings.ini")
        self.w = HistoricalStudio(session_settings=QSettings(self.settings_path, QSettings.IniFormat))
        self.w.problem = lambda text:self.errors.append(str(text))
        self.w.parent_dir = Path(temp.name)
        self.w.resize(1024,720)
        self.w.show()
        self.addCleanup(self.w.close)
        self.w.inspect(gui.sample(),True)
        self.wait(0)

    def wait(self, stage):
        end = time.monotonic()+180
        while self.w.proc and time.monotonic()<end:
            self.app.processEvents()
            time.sleep(.02)
        self.app.processEvents()
        self.assertIsNone(self.w.proc)
        self.assertEqual(self.errors,[])
        self.assertEqual(self.w.stage,stage)
        self.assertTrue(self.w.next.isEnabled())

    def test_colab_chapter_exports_while_the_rest_of_the_book_is_blocked(self):
        import json
        from io import BytesIO
        from PIL import Image
        from b2s_reader import read
        from book2slides import export
        import pymupdf
        from zipfile import ZipFile
        from b2s_colab import configuration
        from b2s_prep_gui import Preparation

        pdf = self.w.parent_dir / "math.pdf"
        archive = pdf.with_suffix(".zip")
        with pymupdf.open() as doc:
            for _ in range(4):
                doc.new_page()
            doc.set_toc([[1, "Matrix multiplication", 2], [1, "Eigenvalues", 4]])
            doc.save(pdf)
        manifest = dict(configuration(pdf, 1, 4), pages=[
            dict(page=1, markdown=""),
            dict(page=2, markdown="Multiply the rows of the first matrix by the columns of the second."
                 "\n\n$$C_{ij}=\\sum_k A_{ik}B_{kj}$$",
                 figures=[dict(path="batch/matrix.png", caption="Matrix product")]),
            dict(page=3, markdown="The inner dimensions must agree."),
            dict(page=4, markdown="", figures=[dict(path="batch/eigenvalues.png")]),
        ])
        graphic = BytesIO()
        Image.new("RGB", (240, 160), "#24506d").save(graphic, format="PNG")
        with ZipFile(archive, "w") as bundle:
            bundle.writestr("manifest.json", json.dumps(manifest))
            bundle.writestr("batch/matrix.png", graphic.getvalue())
            bundle.writestr("batch/eigenvalues.png", b"out-of-scope fixture")
        dialog = Preparation(self.w, pdf)
        self.addCleanup(dialog.close)
        self.assertTrue(dialog.load_archive(archive))
        self.assertFalse(dialog.save.isEnabled())
        dialog.review_scope.setCurrentIndex(1)
        self.assertEqual(dialog.review_range(), (2, 3))
        self.assertTrue(dialog.save.isEnabled())
        target = pdf.with_suffix(".md")
        with patch.object(gui.QFileDialog, "getSaveFileName", return_value=(str(target), "")):
            dialog.save.click()
        output = target.read_text()
        self.assertTrue(output.startswith("# Matrix multiplication"))
        self.assertIn(r"C_{ij}=\sum_k A_{ik}B_{kj}", output)
        self.assertNotIn("PDF page 4", output)
        assets = next(target.parent.glob("prepared-assets-*"))
        self.assertTrue((assets / "batch/matrix.png").is_file())
        self.assertFalse((assets / "batch/eigenvalues.png").exists())
        blocks = read(target)
        equation, = [math["source"].strip() for block in blocks for math in block.math]
        figure, = [entry for block in blocks for entry in block.figures]
        storyboard = target.with_suffix(".json")
        storyboard.write_text(json.dumps([
            dict(title="Matrix multiplication", body="Multiply rows by columns.",
                 notes="Take a row from the left matrix and a column from the right matrix.",
                 equation=equation),
            dict(title="Matching dimensions", body="The inner dimensions must agree.",
                 notes="The number of columns on the left equals the number of rows on the right.",
                 figure=f"{assets.name}/batch/matrix.png"),
        ]), encoding="utf8")
        self.assertTrue(figure)
        deck = target.parent / "preview"
        export(storyboard, deck)
        self.assertTrue((deck / "lecture.pptx").is_file())
        self.assertIn("Equation PNG · source retained", (deck / "qa.md").read_text())

        self.w.inspect(target)
        self.wait(0)
        equation_block = next(block for block in self.w.blocks if block["math"])
        figure_block = next(block for block in self.w.blocks if block["figures"])
        source_folder = target.parent / "course" / "lecture"
        source_folder.mkdir(parents=True)
        (source_folder / "sources.json").write_text(json.dumps({
            block["id"]: block for block in (equation_block, figure_block)
        }))
        slide = dict(title="Compare", body="Compare with the PDF.", notes="Compare the source.",
                     source_ids=[equation_block["id"], figure_block["id"]])
        self.w.root = target.parent
        self.w.items = [(dict(number=1, folder="lecture"), None, dict(slides=[slide]), 0, target, None)]

        def compare(dialog):
            picker = dialog.findChildren(gui.QComboBox)[0]
            self.assertEqual(picker.count(), 1)
            self.assertEqual(picker.currentData(), 2)
            self.assertEqual(picker.currentText(), "Original PDF page 2")
            self.assertFalse(dialog.findChild(gui.Preview).image.isNull())
        with patch.object(gui.QDialog, "exec", new=compare):
            self.w.compare_pdf()

        target.write_text(output + "\nEdited after export.")
        self.w.compare_pdf()
        self.assertIn("prepared Markdown changed", self.errors[-1])

    def test_colab_auto_repair_and_bulk_approval_keep_unresolved_blockers(self):
        import json
        import pymupdf
        from zipfile import ZipFile
        from b2s_colab import configuration
        from b2s_prep_gui import Preparation

        pdf = self.w.parent_dir / "repair.pdf"
        archive = pdf.with_suffix(".zip")
        with pymupdf.open() as doc:
            doc.new_page().insert_text((20, 50), "Recovered original text")
            doc.new_page()
            doc.new_page().draw_rect(pymupdf.Rect(20, 40, 90, 120))
            doc.new_page().insert_text((20, 50), "Code and equations")
            doc.save(pdf)
        equations = [
            dict(id="code", latex='<button id="sort">Sort</button>', review=True),
            dict(id="valid", latex="x = y", review=True),
            dict(id="invalid", latex=r"\frac{", review=True),
        ]
        manifest = dict(configuration(pdf, 1, 4), pages=[
            dict(page=2, markdown=""),
            dict(page=3, markdown=""),
            dict(page=4, markdown="Code and equations", equations=equations),
        ])
        with ZipFile(archive, "w") as bundle:
            bundle.writestr("manifest.json", json.dumps(manifest))
        original = archive.read_bytes()
        dialog = Preparation(self.w, pdf)
        self.addCleanup(dialog.close)
        self.assertTrue(dialog.load_archive(archive))
        dialog.auto_repair.click()
        self.assertEqual(dialog.page_reviews, {1: "Recovered original text", 2: None})
        self.assertIsNone(dialog.equation_values()["code"])
        self.assertEqual(dialog.equation_values()["valid"], "x = y")
        with patch.object(gui.QMessageBox, "question", return_value=gui.QMessageBox.Yes):
            dialog.approve_all.click()
        report = dialog.review_report()
        self.assertEqual(report["blank"], [3])
        self.assertEqual(report["review_ids"], ["invalid"])
        self.assertEqual([row["id"] for row in report["invalid"]], ["invalid"])
        self.assertFalse(dialog.save.isEnabled())
        self.assertEqual(archive.read_bytes(), original)

    def test_developer_workspace_streams_saved_zip_check(self):
        import json
        import pymupdf
        from zipfile import ZipFile
        from b2s_colab import configuration
        from b2s_developer import DeveloperWorkspace

        pdf = self.w.parent_dir / "source.pdf"
        archive = pdf.with_suffix(".zip")
        with pymupdf.open() as doc:
            doc.new_page()
            doc.new_page()
            doc.save(pdf)
        manifest = dict(configuration(pdf, 1, 2), pages=[dict(page=1, markdown="")])
        with ZipFile(archive, "w") as bundle:
            bundle.writestr("manifest.json", json.dumps(manifest))
        self.w.last_colab_archive, self.w.last_colab_pdf = archive, pdf
        self.w.open_developer_workspace()
        workspace = self.w.findChild(DeveloperWorkspace)
        self.addCleanup(workspace.close)
        self.assertTrue(any("Executable" in pane.toPlainText()
                            for pane in workspace.findChildren(QPlainTextEdit)))
        workspace.run_button.click()
        end = time.monotonic() + 15
        while not workspace.run_button.isEnabled() and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(.02)
        self.assertEqual(workspace.process.state(), gui.QProcess.NotRunning)
        output = workspace.console.toPlainText()
        self.assertIn("PDF matched", output)
        self.assertIn("Missing pages  2", output)
        self.assertIn("Pages with empty extracted text  1", output)
        self.assertIn("Review needed · exit 1", output)
        self.assertTrue(workspace.run_button.isEnabled())

    def test_recent_projects_and_directories_survive_reopening(self):
        w = self.w
        location = w.parent_dir / "courses"
        location.mkdir()
        with patch.object(gui.QFileDialog, "getExistingDirectory", return_value=str(location)):
            w.choose_parent()
        source = gui.sample()
        with patch.object(gui.QFileDialog, "getOpenFileName", return_value=(str(source), "")), \
                patch.object(w, "inspect"):
            w.browse()
        downloads = location / "downloads"
        downloads.mkdir()
        with patch.object(gui.QFileDialog, "getOpenFileName",
                          side_effect=[(str(downloads / "results.zip"), ""), ("", "")]):
            w.import_colab_results()
        w.next.click()
        self.wait(1)
        project = w.root / "project.b2s"
        w.session_settings.sync()

        reopened = HistoricalStudio(session_settings=QSettings(self.settings_path, QSettings.IniFormat))
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.parent_dir, location)
        self.assertEqual(reopened.last_directory("source"), source.resolve().parent)
        self.assertEqual(reopened.last_directory("colab_results"), downloads)
        self.assertEqual(reopened.last_directory("project"), project.parent)
        reopened.refresh_recent_projects()
        reopened.recent_menu.actions()[0].trigger()
        self.assertEqual(reopened.root, project.parent)
        self.assertEqual(reopened.stage, 1)
        self.assertEqual(reopened.recent_projects(), [project])

    def test_outline_and_cloud_cancel(self):
        self.w.next.click()
        self.wait(1)
        title = self.w.topic.text()
        self.w.move(1)
        self.assertEqual(self.w.lessons.currentRow(),1)
        self.assertEqual(self.w.topic.text(),title)
        self.w.next.click()
        self.wait(2)
        self.w.provider.setCurrentIndex(1)
        self.w.model.setText("test-model")
        with patch.object(self.w,"confirm_cloud") as preview:
            self.w.next.click()
            self.wait(2)
            self.assertIn("test-model",preview.call_args.args[0])
            self.assertFalse((self.w.root/"course/settings.json").exists())

    def test_restored_passages(self):
        w = self.w
        w.next.click()
        self.wait(1)
        path = w.root/"outline.json"
        data = gui.load(path)
        lesson = data["lessons"][1]
        lesson["restored_ids"] = lesson["source_ids"][:1]
        gui.atomic(path,gui.encode(data))
        w.page(1)
        self.assertEqual(w.lessons.currentRow(),1)
        self.assertIn("Check sources",w.lessons.item(1).text())
        self.assertIn("AUTO-ASSIGNED",w.passages.toPlainText())
        w.move(-1)
        self.assertIn("AUTO-ASSIGNED",w.passages.toPlainText())
        w.next.click()
        self.wait(2)

    def test_correct_outline_numbers(self):
        w = self.w
        w.next.click()
        self.wait(1)
        w.lessons.setCurrentRow(1)
        w.review_notes.setPlainText("Check lesson 777")
        w.goals.setPlainText("Explain 98.42%")
        w.lessons.setCurrentRow(0)
        w.next.click()
        self.wait(1)
        self.assertEqual(w.lessons.currentRow(),1)
        self.assertTrue(w.number_warning.isVisible())
        self.assertIn("777",w.number_warning.toPlainText())
        self.assertIn("98.42%",w.number_warning.toPlainText())
        self.assertFalse((w.root/"approved.json").exists())
        w.review_notes.clear()
        w.goals.setPlainText("Explain the result")
        self.assertFalse(w.number_warning.isVisible())
        self.assertFalse(gui.load(w.root/"outline.json")["lessons"][1]["warnings"])
        w.next.click()
        self.wait(2)

    def test_teaching_tools(self):
        from b2s_agent_gui import Studio
        from b2s_teaching_gui import Brief,Narration
        from test_agents import sample
        for stage in (1,2):
            self.w.next.click()
            self.wait(stage)
        studio=Studio(self.w,gui.load(self.w.root/"approved.json"))
        self.addCleanup(studio.close)
        brief=Brief(studio)
        brief.controls["minutes"].setValue(3)
        brief.controls["wpm"].setValue(120)
        self.assertIn("360",brief.budget.text())
        brief.commit()
        for role,value in sample().items():
            studio.team.store(role,value)
        studio.refresh()
        self.assertTrue(studio.scripts.isEnabled())
        desk=Narration(studio)
        desk.text.setPlainText("Choose the first samples.")
        desk.list.setCurrentRow(1)
        self.assertIn("4 words",desk.list.item(0).text())
        desk.commit()
        self.assertEqual(studio.team.scripts()[0]["notes"],"Choose the first samples.")
        self.assertNotIn("review",studio.team.results)

    def test_agent_studio(self):
        from b2s_agent_gui import Studio
        from test_agents import sample
        w=self.w
        w.next.click()
        self.wait(1)
        w.next.click()
        self.wait(2)
        window=Studio(w,gui.load(w.root/"approved.json"))
        self.addCleanup(window.close)
        window.resize(1024,720)
        window.show()
        self.app.processEvents()
        self.assertFalse(window.export.isEnabled())
        window.api.setCurrentIndex(1)
        window.configure(True)
        window.limit.setValue(.01)
        window.run.click()
        self.assertIsNone(window.proc)
        self.assertIn("limit",window.notice.text())
        for role,value in sample().items():
            window.team.store(role,value)
        window.select("notes")
        self.assertTrue(window.export.isEnabled())
        self.assertIn("Which samples",window.output.toPlainText())
        self.assertTrue(window.canvas.isEnabled())
        rows=window.team.board()["slides"]
        rows[0]["notes"]="Can you identify the window?"
        window.team.edit(rows)
        window.select("notes")
        self.assertIn(rows[0]["notes"],window.output.toPlainText())
        self.assertFalse(window.export.isEnabled())
        window.lesson.setCurrentIndex(1)
        self.assertEqual(window.team.results,{})
        window.lesson.setCurrentIndex(0)
        self.assertEqual(window.team.board()["slides"],rows)

    def test_coverage(self):
        from b2s_studio import Editor
        from b2s_coverage import Coverage
        for stage in (1,2,3):
            self.w.next.click()
            self.wait(stage)
        board = self.w.items[0][2]
        e = Editor(self.w,board,0)
        e.show()
        self.app.processEvents()
        m = Coverage(e)
        self.assertFalse(m.ai.isEnabled())
        self.assertEqual(m.existing,2)
        self.assertEqual(m.plans[0]["science"]["kind"],"average")
        m.include.click()
        self.assertEqual(m.progress.value(),3)
        m.reject()
        self.assertEqual(e.session.rows,board["slides"])
        def approve():
            dialog = self.app.activeModalWidget()
            dialog.include.click()
            dialog.apply.click()
        QTimer.singleShot(50,approve)
        e.coverage()
        self.assertTrue(e.validate(),e.status.text())
        self.assertEqual(e.session.current["science"]["values"],[2,8,5])
        e.undo(False)
        self.assertEqual(e.session.rows,board["slides"])
        e.save()

    def test_scientific_editor(self):
        from b2s_studio import Editor
        from b2s_lab import Lab
        for stage in (1,2,3):
            self.w.next.click()
            self.wait(stage)
        board = self.w.items[0][2]
        editor = Editor(self.w,board,1)
        editor.show()
        self.app.processEvents()
        lab = Lab(editor)
        self.assertFalse(lab.ai.isEnabled())
        lab.list.setCurrentRow(3)
        lab.window.setValue(8)
        lab.refresh()
        self.assertFalse(lab.apply.isEnabled())
        lab.window.setValue(2)
        lab.refresh()
        self.assertTrue(lab.apply.isEnabled(),lab.status.text())
        lab.reject()
        self.assertEqual(editor.session.rows,board["slides"])
        def edit():
            dialog = self.app.activeModalWidget()
            dialog.list.setCurrentRow(1)
            dialog.apply.click()
        QTimer.singleShot(50,edit)
        editor.lab()
        self.assertTrue(editor.validate(),editor.status.text())
        self.assertEqual(editor.session.current["science"]["kind"],"map")
        self.assertIsNone(editor.session.current["visual"])
        editor.undo(False)
        self.assertEqual(editor.session.rows,board["slides"])
        editor.undo(True)
        editor.kind.setCurrentIndex(0)
        self.assertNotIn("science",editor.session.current)
        editor.save()

    def test_studio(self):
        from b2s_studio import Editor,Presenter
        for stage in (1,2,3):
            self.w.next.click()
            self.wait(stage)
        board = self.w.items[0][2]
        editor = Editor(self.w,board,0)
        editor.show()
        self.app.processEvents()
        self.assertTrue(editor.validate(),editor.status.text())
        editor.insert(True)
        self.assertFalse(editor.validate())
        editor.fields["notes"].setPlainText("Which samples stay in the window?")
        self.assertTrue(editor.validate(),editor.status.text())
        editor.delete()
        self.assertEqual(editor.session.rows,board["slides"])
        editor.list.model().moveRow(editor.list.rootIndex(),0,editor.list.rootIndex(),3)
        self.app.processEvents()
        self.assertEqual(editor.session.rows[-1]["title"],board["slides"][0]["title"])
        editor.undo(False)
        editor.list.setCurrentRow(0)
        from PySide6.QtTest import QTest
        from PySide6.QtCore import QPoint,Qt
        editor.list.setCurrentRow(1)
        editor.tabs.setCurrentIndex(1)
        self.app.processEvents()
        canvas = editor.canvas
        x,y,scale = canvas.frame()
        l,t,w,h = canvas.regions["Figure"]
        corner = QPoint(round(x+scale*(l+w-3)),round(y+scale*(t+h-3)))
        QTest.mousePress(canvas,Qt.LeftButton,pos=corner)
        QTest.mouseMove(canvas,corner-QPoint(40,0))
        QTest.mouseRelease(canvas,Qt.LeftButton,pos=corner-QPoint(40,0))
        self.assertLess(editor.scale.value(),100)
        self.assertLess(canvas.regions["Figure"][2],w)
        editor.undo(False)
        editor.list.setCurrentRow(0)
        editor.kind.setCurrentIndex(1)
        self.assertFalse(editor.validate())
        editor.expr.setPlainText(r"m=\frac{2+8+5}{3}")
        editor.refresh()
        self.assertIn("Equation",editor.canvas.regions)
        self.assertTrue(editor.validate(),editor.status.text())
        p = Presenter(editor,editor.session.rows,0,editor.render)
        p.step(1)
        self.assertEqual(p.notes.toPlainText(),board["slides"][1]["notes"])
        p.close()
        editor.save()
        self.assertTrue(editor.result())
        self.assertNotIn("equation_edit",board["slides"][0])

    def test_copy_diagnostics(self):
        self.w.planner.setCurrentIndex(2)
        self.w.outline_model.setText("invalid model")
        self.w.next.click()
        while self.w.proc:
            self.app.processEvents()
            time.sleep(.01)
        self.assertTrue(self.errors)
        run = self.w.run_info
        self.assertIn("Choose a local Ollama model tag",run.lines[-1])
        self.assertLess(run.percent,100)
        self.w.show_log()
        dialog = next(d for d in self.w.findChildren(gui.QDialog) if d.windowTitle()=="Book2Slides run log")
        next(b for b in dialog.findChildren(gui.QPushButton) if b.text()=="Copy log").click()
        self.assertEqual(self.app.clipboard().text(),"\n".join(run.lines))
        self.assertNotIn(str(self.w.parent_dir),self.app.clipboard().text())
        dialog.close()

    def test_stop(self):
        self.w.next.click()
        self.assertFalse(self.w.next.isEnabled())
        self.w.stop()
        self.wait(0)

    def test_edit_publish_and_restore(self):
        from book2slides import verify
        for stage in (1,2,3):
            self.w.next.click()
            self.wait(stage)
        self.assertEqual(len(self.w.items),6)
        self.w.slide_list.setCurrentItem(self.w.items[1][-1])
        script = "Which three samples do we include in the first window?"
        def edit():
            dialog = self.app.activeModalWidget()
            dialog.findChildren(QPlainTextEdit)[1].setPlainText(script)
            dialog.findChild(QCheckBox).setChecked(True)
            dialog.accept()
        QTimer.singleShot(20,edit)
        self.w.edit()
        self.wait(3)
        self.assertEqual(self.w.notes.toPlainText(),script)
        self.assertFalse(self.w.regen.isEnabled())
        self.w.next.click()
        self.wait(4)
        project = self.w.root/"project.b2s"
        self.w.reset()
        self.w.restore(project)
        self.wait(4)
        self.assertEqual(self.w.decks.count(),2)
        self.w.decks.setCurrentRow(1)
        self.app.processEvents()
        self.assertEqual(self.w.decks.currentRow(),1)
        for entry in self.w.course["lectures"]:
            root = self.w.root/"course"
            rows = gui.load(root/entry["draft"])["slides"]
            verify(root/entry["deck"],[r["notes"] for r in rows])

    def test_tex_selection(self):
        self.w.inspect(gui.textbook(), True)
        self.wait(0)
        self.assertEqual(self.w.chapters.count(),3)
        self.w.tick(False)
        self.assertFalse(self.w.next.isEnabled())
        self.w.tick(True)
        self.w.chapters.item(1).setCheckState(gui.Qt.Unchecked)
        self.assertIn("outside selection",self.w.details.toPlainText())
        self.w.next.click()
        self.wait(1)
        self.assertEqual(self.w.lessons.count(),2)
        self.assertFalse(any(b["file"]=="chapters/energy.tex" for b in self.w.outline["sources"]))

    def test_theme_dialog(self):
        d = gui.ThemeDialog(self.w,gui.Design())
        d.mode.setCurrentIndex(2)
        d.list.setCurrentRow(1)
        d.brand.setText("Physics")
        d.slide_type.setCurrentIndex(2)
        self.assertEqual(d.design,gui.Design("folio","dark","Physics"))
        self.assertFalse(d.preview.image.isNull())
        d.reject()
        self.assertEqual(self.w.design(),gui.Design())

    def test_figure_review(self):
        for stage in (1,2,3):
            self.w.next.click()
            self.wait(stage)
        revision = self.w.course["revision"]
        self.w.slide_list.setCurrentItem(self.w.items[1][-1])
        self.assertTrue(self.w.figure_button.isEnabled())
        def crop():
            dialog = self.app.activeModalWidget()
            dialog.edges[0].setValue(10)
            dialog.mode.setCurrentIndex(3)
            dialog.refresh()
            dialog.apply.click()
        QTimer.singleShot(50,crop)
        self.w.figure_button.click()
        self.wait(3)
        self.assertNotEqual(revision,self.w.course["revision"])
        self.assertEqual(self.w.items[1][2]["slides"][1]["figure_view"]["crop"],[10,0,0,0])
        self.w.slide_list.setCurrentItem(self.w.items[2][-1])
        self.assertFalse(self.w.figure_button.isEnabled())

    @unittest.skipUnless(importlib.util.find_spec("pymupdf") and importlib.util.find_spec("reportlab"),"Install PDF dependencies")
    def test_pdf_range(self):
        self.w.pdf_sample()
        self.wait(0)
        self.w.first.setValue(2)
        self.assertFalse(self.w.pdf_preview.image.isNull())
        self.w.next.click()
        self.wait(1)
        self.assertEqual(self.w.lessons.count(),2)
        self.assertEqual(self.w.outline["section"],"pages:2-3")
        self.assertEqual({b["start"] for b in self.w.outline["sources"]},{2,3})
        self.w.back.click()
        self.assertEqual(self.w.first.value(),2)

    @unittest.skipUnless(importlib.util.find_spec("pymupdf"), "Install PDF dependencies")
    def test_start_screen_imports_colab_zip_without_inspecting_pdf(self):
        import json
        from zipfile import ZipFile
        import pymupdf
        from b2s_colab import configuration
        from b2s_prep_gui import Preparation

        pdf = self.w.parent_dir / "source.pdf"
        archive = pdf.with_suffix(".zip")
        with pymupdf.open() as document:
            document.new_page()
            document.new_page()
            document.save(pdf)
        manifest = dict(configuration(pdf, 2, 2, 5, "pymupdf"),
                        pages=[dict(page=2, markdown="Reviewed text", equations=[])])
        with ZipFile(archive, "w") as bundle:
            bundle.writestr("manifest.json", json.dumps(manifest))

        def review(dialog):
            self.assertEqual(dialog.selected_range(), (2, 2))
            self.assertEqual(dialog.batch.value(), 5)
            self.assertEqual(dialog.backend.currentData(), "pymupdf")
            self.assertTrue(dialog.save.isEnabled())
            self.assertEqual(dialog.page_text.toPlainText(), "Reviewed text")
            dialog.prepared_source = pdf.with_suffix(".md")
            return True

        with patch.object(gui.QFileDialog, "getOpenFileName",
                          side_effect=[(str(archive), ""), (str(pdf), "")]), \
                patch.object(Preparation, "exec", new=review), \
                patch.object(self.w, "inspect") as inspect:
            self.w.import_colab_results()
            inspect.assert_called_once_with(pdf.with_suffix(".md"))

    def test_claude_preview_and_restore(self):
        from b2s_claude import DEFAULT,KEY
        from PySide6.QtWidgets import QLineEdit
        def enter_key():
            dialog = self.app.activeModalWidget()
            dialog.findChild(QLineEdit).setText("fake-session-key")
            dialog.accept()
        QTimer.singleShot(30,enter_key)
        self.w.configure_api(KEY)
        self.assertEqual(self.w.keys[KEY],"fake-session-key")
        self.w.planner.setCurrentIndex(3)
        self.assertEqual(self.w.outline_model.text(),DEFAULT)
        with patch.object(self.w,"confirm_cloud") as preview:
            self.w.next.click()
            self.wait(0)
            self.assertIn("--claude",preview.call_args.args[1])
            self.assertIn("api.anthropic.com",preview.call_args.args[0])
        self.w.planner.setCurrentIndex(0)
        for stage in (1,2):
            self.w.next.click()
            self.wait(stage)
        self.w.provider.setCurrentIndex(self.w.provider.findData("claude"))
        self.assertEqual(self.w.model.text(),DEFAULT)
        with patch.object(self.w,"confirm_cloud") as preview:
            self.w.next.click()
            self.wait(2)
            self.assertIn("--claude",preview.call_args.args[1])
            self.assertNotIn("fake-session-key",str(preview.call_args))
        project = self.w.root/"project.b2s"
        self.assertNotIn("fake-session-key",project.read_text())
        self.w.restore(project)
        self.assertEqual(self.w.provider.currentData(),"claude")
        self.assertEqual(self.w.model.text(),DEFAULT)
        self.w.provider.setCurrentIndex(1)
        self.assertNotEqual(self.w.model.text(),DEFAULT)
        process = gui.QProcess()
        gui.cloud_environment(process,self.w)
        self.assertFalse(process.processEnvironment().contains(KEY))
        gui.cloud_environment(process,self.w,KEY)
        self.assertEqual(process.processEnvironment().value(KEY),"fake-session-key")

    def test_local_provider_isolation(self):
        self.w.planner.setCurrentIndex(2)
        self.w.outline_model.setText("demo:3b")
        with patch.object(self.w,"command") as command:
            self.w.next.click()
            args = command.call_args.args[0]
            self.assertIn("--ollama",args)
            self.assertNotIn("--model",args)
        self.w.planner.setCurrentIndex(0)
        self.w.next.click()
        self.wait(1)
        self.w.next.click()
        self.wait(2)
        self.w.provider.setCurrentIndex(self.w.provider.findData("ollama"))
        self.w.model.setText("example:1b")
        with patch.object(self.w,"command") as command:
            self.w.next.click()
            args = command.call_args.args[0]
            self.assertIn("--ollama",args)
            self.assertNotIn("--model",args)
        self.w.provider.setCurrentIndex(1)
        self.assertNotEqual(self.w.model.text(),"example:1b")

    def test_authoring_and_quality(self):
        for stage in (1,2):
            self.w.next.click()
            self.wait(stage)
        self.assertFalse(self.w.example.isEnabled())
        self.w.provider.setCurrentIndex(1)
        self.assertTrue(self.w.example.isEnabled())
        self.w.provider.setCurrentIndex(0)
        self.w.next.click()
        self.wait(3)
        seen = []
        def read_report():
            dialog = self.app.activeModalWidget()
            seen.append(dialog.windowTitle())
            dialog.reject()
        QTimer.singleShot(60,read_report)
        self.w.quality_review()
        self.assertEqual(seen,["Lecture quality"])
        for entry in self.w.course["lectures"]:
            report = gui.load(self.w.root/"course"/entry["folder"]/"quality.json")
            self.assertEqual(report["findings"],entry["findings"])
