from pathlib import Path
from tempfile import TemporaryDirectory
import json
import shutil
import unittest

from PIL import Image
from b2s_beamer import compile_pdf, export_source


class BeamerTests(unittest.TestCase):
    def test_published_lecture_reuses_equation_figure_and_notes(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp) / "published"
            visuals = folder / "visuals"
            visuals.mkdir(parents=True)
            (visuals / "slide-001.tex").write_text(r"C_{ij}=\sum_k A_{ik}B_{kj}")
            slides = [
                dict(id="a", title="Matrix & product", body="Multiply rows by columns.",
                     notes="Take a row from the first matrix.", visual="equation"),
                dict(id="b", title="Original figure", body="Compare the two dimensions.",
                     notes="Now compare the figure with the equation.", visual="figure"),
            ]
            (folder / "storyboard.json").write_text(json.dumps(dict(status="approved", slides=slides)))
            Image.new("RGB", (64, 40), "red").save(folder / "figure.png")
            (folder / "figures.json").write_text(json.dumps([
                dict(slide="b", visual="figure", path="page.png", caption="Original PDF figure")]))
            target = Path(temp) / "beamer"
            export_source(folder, target)
            tex = (target / "lecture.tex").read_text()
            self.assertIn(r"Matrix \& product", tex)
            self.assertIn(r"C_{ij}=\sum_k A_{ik}B_{kj}", tex)
            self.assertIn(r"\note{Take a row from the first matrix.}", tex)
            self.assertIn(slides[1]["notes"], (target / "narration.md").read_text())
            self.assertTrue((target / "assets/slide-002.png").is_file())
            if shutil.which("pdflatex") and shutil.which("kpsewhich"):
                import subprocess
                import pymupdf

                if subprocess.run(["kpsewhich", "beamer.cls"], capture_output=True).returncode == 0:
                    try:
                        compile_pdf(target)
                    except ValueError as exc:
                        self.fail(f"{exc}\n{(target / 'build.log').read_text()[-2500:]}")
                    with pymupdf.open(target / "lecture.pdf") as pdf:
                        self.assertEqual(len(pdf), 2)
                        self.assertIn("Original figure", pdf[1].get_text())
