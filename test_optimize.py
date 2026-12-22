"""Offline consolidation, rendering, and preservation of source checkpoints."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import unittest
from b2s_edit import Session
from b2s_optimize import candidates,proposal,apply
from b2s_draft import check
from b2s_prose_preview import preview
from b2s_pdf import fingerprint
from test_pdf_prose_recovery import fixture, FONT, LINES
import shutil

def rows_fixture():
    titles=["Sample window","Sample window","Signal summary"]
    bodies=["Choose the relevant samples.","Move the window along the signal.","Compare the selected measurements."]
    notes=["Choose the measurements that matter for this question.","Next move the window and examine the new measurements.","Remember that our selection determines the result."]
    return [dict(id=f"s{i+1}",model="offline-fixture",prompt_version="v",locked=False,
                 source_ids=["a"],title=t,body=b,notes=n,visual=None,review=[f"Review {i+1}"])
            for i,(t,b,n) in enumerate(zip(titles,bodies,notes))]

BLOCKS={"a":dict(text="A sample window selects measurements along the signal.",file="synthetic.pdf",start=1)}

class OptimizeTests(unittest.TestCase):
    def test_consolidate_preserves_content_and_undo(self):
        rows=rows_fixture()
        check(rows,BLOCKS,{})
        self.assertEqual(set(candidates(rows,BLOCKS,{})),{0})
        s=Session(rows)
        apply(s,[0],BLOCKS,{})
        self.assertEqual(len(s.rows),2)
        self.assertEqual(s.rows[0]["notes"],rows[0]["notes"]+"\n\n"+rows[1]["notes"])
        self.assertEqual(s.rows[0]["body"],rows[0]["body"]+"\n"+rows[1]["body"])
        self.assertEqual(s.rows[0]["review"],rows[0]["review"]+rows[1]["review"])
        self.assertEqual(s.rows[0]["source_ids"],rows[0]["source_ids"])
        self.assertEqual(dict(s.rows[1],id="s3"),rows[2])
        s.undo(); self.assertEqual(s.rows,rows)

    def test_no_visual_locked_custom_or_different_sources_merges(self):
        for key,val in (("locked",True),("visual","figure"),("science",{}),("element_boxes",{}),
                        ("source_ids",["b"]),("model","changed"),("body","x"*53)):
            rows=rows_fixture(); rows[0][key]=val
            self.assertNotIn(0,candidates(rows,BLOCKS,{}),key)
        with self.assertRaises(ValueError):proposal(rows_fixture(),[0,1])

    @unittest.skipUnless(FONT.is_file() and shutil.which("tesseract"),"local OCR dependencies")
    def test_legacy_citation_preview_read_only(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"damaged.pdf"; fixture(path)
            before=path.read_bytes(); expected=fingerprint(path)
            result=preview(path,expected,2)
            for line in LINES:self.assertIn(line,result["text"])
            self.assertEqual(path.read_bytes(),before)
            with self.assertRaises(ValueError):preview(path,"wrong",2)

    @unittest.skipUnless(FONT.is_file() and shutil.which("tesseract"),"local OCR dependencies")
    def test_coverage_recovery_button_real_worker(self):
        import json,time
        from PySide6.QtWidgets import QApplication,QWidget
        from b2s_gui import STYLE
        from b2s_coverage import Coverage
        from b2s_layout import compose
        from b2s_studio import picture
        app=QApplication.instance() or QApplication([])
        app.setStyleSheet(STYLE)
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            path=root/"damaged.pdf"; fixture(path)
            manifest=root/"textbook.json"
            manifest.write_text(json.dumps({"pdf_sha256":fingerprint(path)}))
            class Host(QWidget):
                def __init__(self):
                    super().__init__()
                    self.host=self
                    self.root=root; self.source=path; self.lesson_title="Random variables"
                    self.session=Session(rows_fixture())
                    self.session.rows[0].update(title="Inverse CDF and quantiles",body="Read the CDF backwards.",equation_edit=r"F^{-1}(q)=\inf\{x:F(x)\geq q\}")
                    self.blocks={"a":dict(text="\ufffd"*36,file="damaged.pdf",start=2)}
                def render(self,i,override=None):
                    row=override or self.session.rows[i]
                    entry=dict(title=row["title"],body=row["body"])
                    if row.get("equation_edit"):entry["equation"]=row["equation_edit"]
                    return picture(compose(None,entry,i+1,len(self.session.rows),root))
            host=Host(); before=deepcopy(host.session.rows); data=manifest.read_bytes()
            dialog=Coverage(host);dialog.show();app.processEvents()
            self.assertTrue(dialog.ocr.isEnabled())
            dialog.ocr.click()
            deadline=time.monotonic()+15
            while dialog.ocr_proc and time.monotonic()<deadline:
                app.processEvents();time.sleep(.02)
            self.assertIsNone(dialog.ocr_proc)
            self.assertIn(LINES[0],dialog.sources.toPlainText())
            self.assertIn("READ-ONLY OCR PREVIEW",dialog.sources.toPlainText())
            self.assertEqual(host.session.rows,before)
            self.assertEqual(manifest.read_bytes(),data)
            shot=os.environ.get("B2S_OCR_SCREENSHOT")
            if shot:self.assertTrue(dialog.grab().save(shot))
            dialog.reject();dialog.deleteLater();host.deleteLater();app.processEvents()

    def test_quantile_template_recommendation_and_plot(self):
        import numpy as np
        from b2s_science import template,validate,series
        from b2s_recommend import recommend
        from b2s_vectors import svg
        from b2s_theme import THEMES
        from b2s_layout import compose
        from b2s_evidence import inferred
        spec=template("quantile")
        x,y,_=series(spec)
        np.testing.assert_allclose(y,np.clip(x,0,1))
        self.assertIn(b"Illustrative distribution",svg(spec,THEMES["atlas"]))
        for q in (0,1,-0.1,float("nan"),True):
            with self.assertRaises(ValueError):validate(dict(spec,values=[q]))
        row=dict(rows_fixture()[0],title="Inverse CDF and quantiles",body="Read probability across.")
        blocks={"a":{"text":"Quantiles are obtained from the inverse CDF."}}
        self.assertEqual(recommend(row,blocks)["science"],spec)
        self.assertEqual(recommend(dict(row,visual="existing"),blocks)["status"],"Existing visual")
        self.assertIn(spec,list(inferred(blocks["a"]["text"])))
        image=compose(None,dict(title=row["title"],body=row["body"],science=spec),1,1,Path.cwd())
        self.assertEqual(image.size,(960,540))

    def test_real_gui_preview_apply_and_undo(self):
        from PySide6.QtWidgets import QApplication,QWidget
        from b2s_optimize_gui import Optimize
        from b2s_studio import picture
        from b2s_layout import compose
        app=QApplication.instance() or QApplication([])
        from b2s_gui import STYLE
        app.setStyleSheet(STYLE)
        class Host(QWidget):
            def __init__(self):
                super().__init__()
                self.session=Session(rows_fixture())
                self.blocks=BLOCKS; self.visuals={}; self.wpm=135; self.target_words=30
            def render(self,i,override=None,count=None):
                row=override or self.session.rows[i]
                return picture(compose(None,dict(title=row["title"],body=row["body"]),i+1,count if count is not None else len(self.session.rows),Path.cwd()))
        host=Host(); dialog=Optimize(host); dialog.show(); app.processEvents()
        self.assertTrue(dialog.include.isEnabled())
        dialog.include.click(); app.processEvents()
        self.assertIn("3 → 2",dialog.count.text())
        shot=os.environ.get("B2S_OPTIMIZE_SCREENSHOT")
        if shot: self.assertTrue(dialog.grab().save(shot))
        dialog.confirm.click()
        self.assertEqual(len(host.session.rows),2)
        host.session.undo(); self.assertEqual(host.session.rows,rows_fixture())
        dialog.deleteLater();host.deleteLater(); app.processEvents()

if __name__=="__main__":unittest.main()
