"""Offline tests using real PDFs, Qt widgets and the local outline worker."""
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtCore import Qt, QTimer, QSettings
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox
from b2s_professional import PDFViewer, PDFWindow, PDFPageSelection, open_pdf_preview
from b2s_developer import DeveloperWorkspace
from b2s_textbook import TextbookProject
from test_professional import scientific_fixture
from test_pdf_viewer import create_pdf, digest


def hashes(root):
    return {str(p.relative_to(root)):digest(p) for p in root.rglob("*") if p.is_file()}


class SelectionSupport(unittest.TestCase):
    def setUp(self):
        self.app=QApplication.instance() or QApplication([])
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.pdf=self.root/"book.pdf";create_pdf(self.pdf)
        self.original=digest(self.pdf)
        self.errors=[]
        self.owner=PDFViewer()
        self.owner.show()
        self.addCleanup(self.owner.close)

    def modal(self,action,open_dialog):
        """Use actual controls in a nested Qt event loop, not mock return values."""
        def run():
            d=self.app.activeModalWidget()
            try:
                self.assertIsInstance(d,PDFWindow)
                self.assertEqual(d.windowType(),Qt.Window)
                self.assertIsNone(d.parentWidget())
                picker=d.findChild(PDFPageSelection)
                self.assertIsNotNone(picker)
                action(d,picker,picker.viewer)
            except BaseException as exc:
                self.errors.append(exc)
                if d:d.reject()
        QTimer.singleShot(60,run)
        result=open_dialog()
        if self.errors:raise self.errors.pop(0)
        self.assertEqual(digest(self.pdf),self.original)
        return result



class SelectionTests(SelectionSupport):
    def test_select_disjoint_pages_ranges_and_search(self):
        def choose(d,p,v):
            self.assertFalse(p.use.isEnabled())
            self.assertEqual(p.list.count(),5)
            self.assertTrue(d.windowFlags() & Qt.WindowMaximizeButtonHint)
            v.maximize_btn.click();self.app.processEvents()
            self.assertTrue(d.isMaximized())
            v.view.setFocus()
            QTest.keyClick(v.view,Qt.Key_F11);self.app.processEvents()
            self.assertFalse(d.isMaximized())
            p.list.setCurrentRow(1);self.assertEqual(v.page.value(),2)
            p.current.click();self.assertEqual(p.selected,{2})
            v.view.setFocus();QTest.keyClick(v.view,Qt.Key_Right)
            self.assertEqual(v.page.value(),3);self.assertEqual(p.list.currentRow(),2)
            p.start_btn.click()
            v.page.setValue(4);p.end_btn.click()
            self.assertEqual(p.selected,{2,3,4})
            p.list.item(2).setCheckState(Qt.Unchecked)
            p.range.setText(" 1, 4-5 ");p.add_btn.click()
            self.assertEqual(p.selected,{1,2,4,5})
            self.assertTrue(p.list.item(4).checkState()==Qt.Checked)
            self.assertIn("1-2,4-5",p.summary.text())
            v.search.setText("Attention");v.find()
            deadline=time.monotonic()+5
            while v._search_doc is not None and time.monotonic()<deadline:
                self.app.processEvents();QTest.qWait(10)
            self.assertTrue(v._search_complete)
            self.assertEqual(p.list.currentRow(),v.page.value()-1)
            p.use.click()
        result=self.modal(choose,lambda:open_pdf_preview(self.owner,self.pdf,selection="all"))
        self.assertEqual(result,"1-2,4-5")

    def test_preselection_invalid_range_clear_reverse_and_cancel(self):
        def choose(d,p,v):
            self.assertEqual(p.selected,{1,3,4})
            for value in ("0","6","4-2","abc","1,,2",""):
                p.range.setText(value);p.add_btn.click()
                self.assertIn("PDF pages",p.error.text())
                self.assertEqual(p.selected,{1,3,4})
            p.all_btn.click();self.assertEqual(p.selected,set(range(1,6)))
            p.clear_btn.click();self.assertFalse(p.use.isEnabled())
            v.page.setValue(5);p.start_btn.click()
            v.page.setValue(3);p.end_btn.click()
            self.assertEqual(p.selected,{3,4,5})
            p.cancel.click()
        self.assertIsNone(self.modal(choose,lambda:open_pdf_preview(self.owner,self.pdf,selection="1,3-4")))

    def test_large_book_selection_does_not_render_every_page(self):
        import pymupdf
        book=self.root/"long.pdf"
        with pymupdf.open() as doc:
            for n in range(1,297):
                doc.new_page().insert_text((40,80),f"Reading page {n}")
            doc.save(book)
        original=digest(book)
        def choose(d,p,v):
            self.assertEqual(p.list.count(),296)
            with patch.object(v,"render",wraps=v.render) as render:
                p.range.setText("20-50,150-199,296");p.add_btn.click()
                self.assertEqual(len(p.selected),82)
                self.assertEqual(render.call_count,0)
                self.assertEqual(v.page.value(),1)
            p.list.setCurrentRow(295)
            self.assertEqual(v.page.value(),296)
            self.assertTrue(p.current.isChecked())
            self.assertFalse(p.list.item(149-1).checkState()==Qt.Checked)
            self.assertTrue(p.list.item(150-1).checkState()==Qt.Checked)
            p.use.click()
        result=self.modal(choose,lambda:open_pdf_preview(self.owner,book,selection="all"))
        self.assertEqual(result,"20-50,150-199,296")
        self.assertEqual(digest(book),original)

    def test_changed_pdf_prevents_applying_old_selection(self):
        d=PDFWindow(self.owner)
        v=PDFViewer(d,standalone=True);v.set_source(self.pdf)
        p=PDFPageSelection(v,"2")
        self.addCleanup(d.deleteLater)
        self.pdf.write_bytes(self.pdf.read_bytes()+b"\n")
        p.apply()
        self.assertIsNone(p.result)
        self.assertFalse(p.use.isEnabled())
        self.assertIn("changed",p.error.text())

    def test_manual_maximize_fallback_preserves_restore_geometry(self):
        d=PDFWindow(self.owner)
        d.resize(420,320);d.show();self.app.processEvents()
        self.addCleanup(d.deleteLater)
        old=d.geometry()
        # Simulate a window manager that refuses the actual maximize request.
        with patch.object(d,"showMaximized"):
            d.toggle_maximize()
            QTest.qWait(400)
        self.assertEqual(d._manual_restore,old)
        self.assertGreaterEqual(d.frameGeometry().width(),d.screen().availableGeometry().width()-32)
        self.assertGreaterEqual(d.frameGeometry().height(),d.screen().availableGeometry().height()-32)
        d.toggle_maximize()
        self.assertIsNone(d._manual_restore)
        self.assertEqual(d.geometry(),old)
        d.close()


class WorkspaceScopeTests(SelectionSupport):
    def launch(self):
        settings=QSettings(str(self.root/"app.ini"),QSettings.IniFormat)
        patcher=patch("b2s_research_gui.QSettings",return_value=settings)
        patcher.start();self.addCleanup(patcher.stop)
        w=DeveloperWorkspace(source=self.pdf,workspace=self.root/"courses")
        w.confirm_on_close=False;w.professional.tips_action.setChecked(False)
        w.show();self.app.processEvents()
        self.addCleanup(w.close)
        return w

    def test_build_exact_selection_and_reopen_without_touching_existing_project(self):
        old=scientific_fixture(self.root/"saved")
        before=hashes(old.root)
        w=self.launch();panel=w.course_panel
        panel.load(old.root)
        with patch("b2s_textbook_gui.QFileDialog.getOpenFileName",return_value=(str(self.pdf),"PDF")):
            panel.choose_source()
        self.assertEqual(w.professional.pdf.path,self.pdf)
        self.assertEqual(panel.pages.text(),"all")
        def choose(d,p,v):
            p.range.setText("1,4");p.add_btn.click();p.use.click()
        self.modal(choose,panel.select_pdf_btn.click)
        self.assertEqual(panel.pages.text(),"1,4")
        self.assertEqual(panel.project.root,old.root)
        self.assertEqual(hashes(old.root),before)
        self.assertEqual(w.professional.recommended_step(),2)
        # Cancel a second selection through the existing dock's Open PDF button.
        def cancel(d,p,v):
            self.assertEqual(p.selected,{1,4})
            p.clear_btn.click();p.cancel.click()
        self.modal(cancel,w.professional.pdf.open_btn.click)
        self.assertEqual(panel.pages.text(),"1,4")
        with patch.object(QMessageBox,"question",return_value=QMessageBox.No):
            panel.build()
        self.assertIsNone(panel.worker)
        self.assertEqual(hashes(old.root),before)
        with patch.object(QMessageBox,"question",return_value=QMessageBox.Yes):
            panel.build()
        end=time.monotonic()+45
        while panel.worker is not None and time.monotonic()<end:
            self.app.processEvents();QTest.qWait(20)
        self.assertIsNone(panel.worker,panel.status.text())
        self.assertNotEqual(panel.project.root,old.root,panel.status.text())
        new=TextbookProject(panel.project.root)
        self.assertEqual(new.manifest["pages"],[1,4])
        self.assertEqual(new.outline["section"],"pages:1,4")
        self.assertEqual({b.start for b in new.blocks},{1,4})
        approved=new.approve()
        self.assertEqual({b["start"] for b in approved["sources"]},{1,4})
        self.assertEqual(hashes(old.root),before)
        panel.load(old.root)
        self.assertEqual(hashes(old.root),before)
        panel.load(new.root)
        self.assertEqual(panel.pages.text(),"1,4")
        self.assertEqual(new.manifest["pdf_sha256"],self.original)
        self.assertEqual(digest(self.pdf),self.original)

    def test_pdf_changed_between_apply_and_build(self):
        w=self.launch();panel=w.course_panel
        def choose(d,p,v):
            p.current.click();p.use.click()
        self.modal(choose,panel.select_pdf_btn.click)
        self.pdf.write_bytes(self.pdf.read_bytes()+b"\n")
        panel.build()
        self.assertIsNone(panel.worker)
        self.assertIn("changed",panel.status.text())
        self.assertIsNone(panel.project)

if __name__=="__main__":
    unittest.main()
