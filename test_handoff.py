import json
import os
import tempfile
import unittest
from pathlib import Path
from shutil import copytree
from pptx import Presentation
from book2slides import export, verify


class Handoff(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        copytree(Path(__file__).parent / "examples", root / "examples")
        self.source = root / "examples/storyboard.json"
        self.rows = json.loads(self.source.read_text())
        self.dest = root / "output"
        self.path = self.dest / "lecture.pptx"

    def build(self):
        self.source.write_text(json.dumps(self.rows))
        export(self.source, self.dest)
        return [r["notes"] for r in self.rows]

    def test_edit(self):
        self.rows[0]["notes"] += "\nA change of Δ."
        scripts = self.build()
        slides = Presentation(self.path).slides
        self.assertEqual([s.notes_slide.notes_text_frame.text for s in slides], scripts)
        self.assertIn(scripts[0], (self.dest / "speaker-notes.md").read_text())
        with self.assertRaises(FileExistsError):
            self.build()

    def test_bad_notes(self):
        self.rows[1]["notes"] = "  \n"
        with self.assertRaises(ValueError):
            self.build()
        self.assertFalse(self.dest.exists())

    def test_unsafe_path(self):
        self.rows[1]["figure"] = "../other.png"
        (self.dest.parent / "other.png").write_bytes((self.source.parent / "window.png").read_bytes())
        with self.assertRaises(ValueError):
            self.build()

    def test_mismatches(self):
        a, b, c = self.build()
        for expected in ([b,a,c], [a,a,c], [a,b,c[:-1]], [a,b]):
            with self.assertRaises(ValueError):
                verify(self.path, expected)

    @unittest.skipUnless(os.getenv("TEST_SLIDESTUDIO"), "Optional SlideStudio checkout")
    def test_import(self):
        from slidestudio.tools import deck
        expected = self.build()
        folder = self.dest / "import"
        folder.mkdir()
        deck(folder, self.path, editable=True)
        slides = json.loads((folder / "manifest.json").read_text())["slides"]
        self.assertEqual([s["notes"] for s in slides], expected)
