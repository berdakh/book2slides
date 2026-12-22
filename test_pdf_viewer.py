"""Offline Qt regressions for source-PDF navigation and maximizable review windows."""
import os
import tempfile
import importlib.util
import time
import unittest
from pathlib import Path
from hashlib import sha256

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
desktop = importlib.util.find_spec("PySide6") and importlib.util.find_spec("pymupdf")
if desktop:
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog
    import pymupdf as pdf
    from b2s_professional import PDFViewer
    from b2s_textbook_gui import enable_dialog_maximize


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def create_pdf(path):
    with pdf.open() as doc:
        for text in ("Introduction and source.", "Attention mechanism. Attention weights.",
                     "No relevant text here.", "Attention improves contextual modeling.", ""):
            page=doc.new_page(width=500,height=700)
            if text:page.insert_text((50,100),text,fontsize=14)
            if len(doc)==4:page.set_rotation(90)
        doc.save(path)


@unittest.skipUnless(desktop,"Desktop and PDF dependencies required")
class ViewerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.pdf=self.root/"original.pdf";create_pdf(self.pdf)
        self.original=digest(self.pdf)
        self.viewer=PDFViewer()
        self.viewer.resize(900,700);self.viewer.show();self.viewer.activateWindow()
        self.viewer.set_source(self.pdf,1)
        self.viewer.view.setFocus()
        self.app.processEvents()
        self.addCleanup(self.viewer.deleteLater)
        self.addCleanup(self.viewer.close)

    def wait(self,predicate,timeout=5):
        end=time.monotonic()+timeout
        while not predicate() and time.monotonic()<end:
            self.app.processEvents();time.sleep(.01)
        self.assertTrue(predicate(),self.viewer.search_status.text())

    def search(self,query):
        v=self.viewer
        v.search.setText(query);v.search_btn.click()
        self.wait(lambda:v._search_doc is None)

    def test_arrow_keys_and_zoom_scroll(self):
        v=self.viewer
        for key,expected in ((Qt.Key_Right,2),(Qt.Key_Down,3),(Qt.Key_Up,2),
                             (Qt.Key_Left,1),(Qt.Key_Left,1),(Qt.Key_End,5),
                             (Qt.Key_PageUp,4),(Qt.Key_Home,1),
                             (Qt.Key_PageDown,2)):
            QTest.keyClick(v.view,key)
            self.assertEqual(v.page.value(),expected)
        v.zoom.setCurrentText("200%");self.app.processEvents()
        scroll=v.view.verticalScrollBar()
        self.assertGreater(scroll.maximum(),0)
        scroll.setValue(scroll.minimum())
        QTest.keyClick(v.view,Qt.Key_Down)
        self.assertEqual(v.page.value(),2)
        self.assertGreater(scroll.value(),scroll.minimum())
        scroll.setValue(scroll.maximum())
        QTest.keyClick(v.view,Qt.Key_Down)
        self.assertEqual(v.page.value(),3)
        self.assertEqual(v.view.verticalScrollBar().value(),v.view.verticalScrollBar().minimum())
        QTest.keyClick(v.view,Qt.Key_Up)
        self.assertEqual(v.page.value(),2)
        self.assertEqual(v.view.verticalScrollBar().value(),v.view.verticalScrollBar().maximum())
        v.search.setFocus()
        v.search.setText("attention");v.search.setCursorPosition(5)
        QTest.keyClick(v.search,Qt.Key_Left)
        self.assertEqual(v.search.cursorPosition(),4)
        self.assertEqual(v.page.value(),2)
        self.assertEqual(digest(self.pdf),self.original)

    def test_full_document_search_wrap_rotation_and_shortcuts(self):
        v=self.viewer
        QTest.keyClick(v.view,Qt.Key_F,Qt.ControlModifier)
        self.assertTrue(v.search.hasFocus())
        v.search.setText("ATTENTION")
        QTest.keyClick(v.search,Qt.Key_Return)
        self.wait(lambda:v._search_complete)
        self.assertEqual(len(v._results),3)
        self.assertEqual([p for p,_ in v._results],[2,2,4])
        self.assertEqual(v.page.value(),2)
        self.assertIn("Match 1 / 3",v.search_status.text())
        self.assertEqual(len(v.region_items),2)
        self.assertTrue(v.previous_hit.isEnabled())
        QTest.keyClick(v.view,Qt.Key_F3)
        self.assertIn("Match 2 / 3",v.search_status.text())
        v.next_hit.click()
        self.assertEqual(v.page.value(),4)
        self.assertIn("Match 3 / 3",v.search_status.text())
        self.assertEqual(len(v.region_items),1)
        # Rotated source coordinates must still be inside the rendered page.
        self.assertTrue(v.scene.sceneRect().contains(v.region_items[0].sceneBoundingRect()))
        v.next_hit.click()
        self.assertEqual(v.page.value(),2)
        QTest.keyClick(v.view,Qt.Key_F3,Qt.ShiftModifier)
        self.assertEqual(v.page.value(),4)
        v.page.setValue(3)
        v.previous_hit.click()
        self.assertEqual(v.page.value(),2)
        self.assertIn("Match 2 / 3",v.search_status.text())
        self.assertEqual(digest(self.pdf),self.original)

    def test_no_matches_cancel_edit_source_change_limit_and_hide(self):
        v=self.viewer
        self.search("does not exist")
        self.assertTrue(v._search_complete)
        self.assertIn("No matches",v.search_status.text())
        self.assertFalse(v.next_hit.isEnabled())
        v.search.setText("attention")
        v.find();self.assertIsNotNone(v._search_doc)
        v.find()
        self.assertIsNone(v._search_doc)
        self.assertIn("stopped",v.search_status.text())
        self.assertFalse(v._search_timer.isActive())
        v.SEARCH_LIMIT=2
        self.search("attention")
        self.assertEqual(len(v._results),2)
        self.assertTrue(v._truncated)
        self.assertIn("refine search",v.search_status.text())
        v.search.setText("context")
        self.assertFalse(v._search_complete)
        self.assertFalse(v.next_hit.isEnabled())
        self.assertEqual(v.region_items,[])
        v.find();v.hide();self.app.processEvents()
        self.assertIsNone(v._search_doc)
        self.assertFalse(v._search_timer.isActive())
        v.show()
        other=self.root/"other.pdf"
        with pdf.open() as doc:
            doc.new_page().insert_text((50,100),"Different file")
            doc.save(other)
        v.set_source(other)
        self.assertEqual(v.search.text(),"")
        self.assertEqual(v.page.maximum(),1)
        self.assertFalse(v.next_hit.isEnabled())
        v.set_source(None)
        self.assertFalse(v.search_btn.isEnabled())
        self.assertFalse(v.open_btn.isEnabled())

    def test_large_pdf_search_is_incremental(self):
        v=self.viewer
        path=self.root/"long-textbook.pdf"
        with pdf.open() as doc:
            for n in range(1,297):
                page=doc.new_page(width=480,height=640)
                page.insert_text((40,80),f"Reading page {n}" +
                                 (" · transformer attention" if n in (20,149,296) else ""))
            doc.save(path)
        original=digest(path)
        v.set_source(path,100)
        v.search.setText("transformer attention")
        v.find()
        self.assertTrue(v._search_timer.isActive())
        # One slice processes at most eight pages; the main event loop can still run.
        v._scan_search()
        self.assertLessEqual(v._scan_page,8)
        self.assertIsNotNone(v._search_doc)
        self.wait(lambda:v._search_complete)
        self.assertEqual([p for p,_ in v._results],[20,149,296])
        self.assertEqual(v.page.value(),149)  # Start at the current reading position.
        v.next_hit.click();self.assertEqual(v.page.value(),296)
        v.next_hit.click();self.assertEqual(v.page.value(),20)
        self.assertEqual(digest(path),original)

    def test_source_change_invalidates_cached_hits(self):
        v=self.viewer
        self.search("attention")
        self.pdf.write_bytes(self.pdf.read_bytes()+b"\n")
        v.next_hit.click()
        self.assertFalse(v._search_complete)
        self.assertFalse(v.next_hit.isEnabled())
        self.assertIn("changed",v.search_status.text())

    def test_standalone_open_current_page_maximize_restore(self):
        v=self.viewer;v.page.setValue(3);v.zoom.setCurrentText("Fit width")
        v.search.setText("attention")
        errors=[]
        def inspect():
            dialog=self.app.activeModalWidget()
            try:
                self.assertIsInstance(dialog,QDialog)
                self.assertEqual(dialog.windowTitle(),"Original PDF")
                self.assertEqual(dialog.windowType(),Qt.Window)
                self.assertIsNone(dialog.parentWidget())
                self.assertTrue(dialog.windowFlags() & Qt.WindowMaximizeButtonHint)
                self.assertTrue(dialog.isSizeGripEnabled())
                child=dialog.findChild(PDFViewer)
                self.assertEqual(child.page.value(),3)
                self.assertEqual(child.zoom.currentText(),"Fit width")
                self.assertEqual(child.search.text(),"attention")
                self.assertIsNone(child.open_btn)
                child.maximize_btn.click();self.app.processEvents()
                self.assertTrue(dialog.isMaximized())
                child.view.setFocus()
                QTest.keyClick(child.view,Qt.Key_F11)
                self.app.processEvents()
                self.assertFalse(dialog.isMaximized())
                QTest.keyClick(child.view,Qt.Key_Right)
                self.assertEqual(child.page.value(),4)
            except BaseException as error:errors.append(error)
            finally:
                if dialog:dialog.reject()
        QTimer.singleShot(50,inspect)
        v.open_btn.click()
        if errors:raise errors[0]
        self.assertEqual(v.page.value(),3)
        self.assertEqual(digest(self.pdf),self.original)

    def test_maximize_helper_preserves_dialog_type(self):
        dialog=enable_dialog_maximize(QDialog(self.viewer))
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.windowType(),Qt.Dialog)
        self.assertTrue(dialog.windowFlags() & Qt.WindowMaximizeButtonHint)
        self.assertTrue(dialog.windowFlags() & Qt.WindowCloseButtonHint)
        self.assertTrue(dialog.isSizeGripEnabled())


if __name__=="__main__":
    unittest.main()
