"""Desktop adapter tests. The optional real render needs a configured SlideStudio."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from pptx import Presentation
import b2s_video_worker as worker

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
if importlib.util.find_spec("PySide6"):
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QProcess
    import b2s_video as video
else:
    video=None


@unittest.skipUnless(video,"Requires PySide6")
class VideoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.path=self.root/"lesson.pptx"
        d=Presentation()
        s=d.slides.add_slide(d.slide_layouts[6])
        t=s.shapes.add_textbox(10,10,1500,1500)
        t.name="Title"
        t.text="Change in\nspeed"
        s.notes_slide.notes_text_frame.text="Imagine you are riding a bicycle.\nWhat happens when you stop?"
        d.save(self.path)
        self.course=dict(status="Published",lectures=[dict(deck="lesson.pptx",folder=".",number=1,title="Speed",slides=1)])

    def test_runtime_and_secrets(self):
        py=self.root/"slidestudio/app-2.2.0/bin/python"
        py.parent.mkdir(parents=True)
        py.symlink_to(shutil.which("python3"))
        with patch.dict(os.environ,dict(XDG_DATA_HOME=str(self.root),BOOK2SLIDES_SLIDESTUDIO_PYTHON="",
                                        ANTHROPIC_API_KEY="dummy",OPENAI_API_KEY="dummy")):
            self.assertEqual(video.runtime(),str(py))
            proc=video.process(None,str(py))
            self.assertIn("-I",proc.arguments())
            for key in ("ANTHROPIC_API_KEY","OPENAI_API_KEY","PYTHONPATH"):
                self.assertFalse(proc.processEnvironment().contains(key))

    def test_published_only(self):
        items=video.course_items(self.root,self.course)
        self.assertEqual(items[0]["id"],"lecture-001")
        self.assertEqual(items[0]["path"],str(self.path))
        with self.assertRaises(ValueError):
            video.course_items(self.root,dict(self.course,status="Review"))
        self.course["lectures"][0]["deck"]="../outside.pptx"
        with self.assertRaises(ValueError):
            video.course_items(self.root,self.course)

    def test_no_runtime(self):
        with patch.object(video,"runtime",return_value=""):
            d=video.Video(None,video.course_items(self.root,self.course),self.root/"videos")
            self.assertFalse(d.single.isEnabled())
            self.assertTrue(d.locate.isEnabled())
            d.reject()

    @unittest.skipUnless(os.getenv("TEST_SLIDESTUDIO"),"Requires SlideStudio importer")
    def test_title_and_notes(self):
        titles,notes=worker.describe(self.path)
        self.assertEqual(titles,["Change in speed"])
        self.assertEqual(notes,["Imagine you are riding a bicycle.\nWhat happens when you stop?"])
        d=Presentation(self.path)
        d.slides[0].notes_slide.notes_text_frame.text=""
        d.save(self.path)
        with self.assertRaisesRegex(ValueError,"no speaker notes"):
            worker.describe(self.path)

    @unittest.skipUnless(os.getenv("B2S_TEST_VIDEO"),"Set B2S_TEST_VIDEO=1 for real local production")
    def test_real_video_and_reuse(self):
        app=QApplication.instance()
        from PySide6.QtTest import QTest
        def wait():
            for _ in range(6000):
                if d.proc is None:
                    return
                QTest.qWait(50)
            d.stop()
            self.fail("Timed out")
        before=self.path.read_bytes()
        d=video.Video(None,video.course_items(self.root,self.course),self.root/"videos")
        self.addCleanup(d.close)
        wait()
        self.assertTrue(d.ready,d.status.text())
        d.encoder.setCurrentIndex(1)
        d.size.setCurrentIndex(1)
        d.focus.setChecked(False)
        d.single.click()
        wait()
        self.assertIn(0,d.results,d.log.toPlainText())
        folder=d.results[0]
        worker.verify_movie(folder/"lecture.mp4")
        self.assertIn("Change in speed",(folder/"chapters.txt").read_text())
        self.assertIn("riding a bicycle",(folder/"transcript.txt").read_text())
        d.single.click()
        wait()
        self.assertEqual(d.states,["Reused"])
        self.assertEqual(folder,d.results[0])
        self.assertEqual(before,self.path.read_bytes())
