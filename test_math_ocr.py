"""CPU-only, no-model regression tests; TeX fixture uses original equations."""
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import unittest
from unittest.mock import patch

import pymupdf as pdf

from b2s_pdf import fingerprint, lines_on, regions
from b2s_math_ocr import safe_latex, native_candidate, image_candidate
from b2s_research_pipeline import ResearchRun, read_json


def normalize(latex):
    # Remove spaces, explicit thin space and braces around a single script token.
    return re.sub(r"([_^])\{([a-zA-Z0-9])\}", r"\1\2", re.sub(r"\s+", "", latex.replace(r"\,", "")))


class MathOCRTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "test.pdf"
        with pdf.open() as doc:
            p = doc.new_page(width=540, height=680)
            p.insert_text((40, 80), "The sample demonstrates mathematical relations.", fontsize=12)
            p.insert_text((105, 130), "The baseline value is x = 3 in this example.", fontsize=12)
            p.insert_text((230, 200), "y = mx + b", fontsize=18)
            doc.new_page(width=540, height=680)  # Simulates a page without a text layer.
            doc.save(self.source)
        self.run = ResearchRun.create(self.source, self.root/"runs", "1-2")
        self.run.extract()
        self.run.visuals()
        equations = [a for a in read_json(self.run.artifact("visuals"))["assets"] if a["kind"] == "Equation"]
        self.assertEqual(len(equations), 1, "Inline prose is not a display equation")
        self.asset = equations[0]
        self.path = self.asset["path"]

    def test_reviews_checkpoint_and_approved_only_export(self):
        before = fingerprint(self.source)
        self.run.recognize_math()
        item = self.run.math_reviews()[self.path]
        self.assertEqual(item["latex"], "y=mx+b")
        self.assertEqual(item["status"], "candidate")
        # No unapproved LaTeX enters the source Markdown or the slide plan.
        md = self.run.math_markdown().read_text()
        self.assertNotIn("$$", md)
        self.assertIn("Source crop", md)
        plan = self.run.plan()
        self.assertNotIn("reviewed_latex", read_json(plan)["slides"][0]["equation"])
        self.run.review_equation(self.path, "y=mx+b")
        self.assertEqual(self.run.artifact("plan"), plan)
        self.run.recognize_math(backend="pix2tex", retry=True)
        self.assertEqual(self.run.math_reviews()[self.path]["status"], "approved")
        self.assertIn("$$\ny=mx+b\n$$", self.run.math_markdown().read_text())
        new_plan = self.run.plan()
        slide = read_json(new_plan)["slides"][0]
        self.assertEqual(slide["equation"]["reviewed_latex"], "y=mx+b")
        self.assertIn("Reviewed LaTeX: y=mx+b", slide["notes"])
        self.assertTrue(plan.exists())
        self.assertEqual(fingerprint(self.source), before)

    def test_markdown_studio_import_approved_math_only(self):
        from b2s_markdown import import_research, build
        self.run.recognize_math()
        self.run.plan()
        unapproved = import_research(self.run, self.root/"md")
        self.assertIn("Review the equation crop", unapproved.read_text())
        self.assertNotIn("$$", unapproved.read_text())
        self.run.review_equation(self.path, "y=mx+b")
        self.run.plan()
        approved = import_research(self.run, self.root/"md")
        self.assertIn("$$\ny=mx+b\n$$", approved.read_text())
        self.assertTrue((approved.parent/"figures/001-equation.png").is_file())
        self.assertNotIn("Review the equation crop", approved.read_text())
        if shutil.which("pandoc"):
            from zipfile import ZipFile
            report = build(approved, self.root/"exports", preview=False)
            with ZipFile(report.parent/read_json(report)["artifact"]) as doc:
                self.assertTrue(any(b"oMath" in doc.read(n) for n in doc.namelist()
                                    if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)))
        self.run.review_equation(self.path, approve=False)
        rejected = import_research(self.run, self.root/"md")
        self.assertNotIn("$$", rejected.read_text())
        self.assertNotIn("Reviewed LaTeX:", rejected.read_text())
        self.assertIn("Review the equation crop", rejected.read_text())

    def test_native_recognizer_version_refreshes_only_unreviewed(self):
        from b2s_math_ocr import PDF_RECOGNIZER_VERSION
        from b2s_research_pipeline import write_json
        self.run.recognize_math()
        record = self.run.recognize_math()
        state = read_json(record)
        item = state["equations"][self.path]
        self.assertEqual(item["recognizer_version"], PDF_RECOGNIZER_VERSION)
        item.pop("recognizer_version")
        item["latex"] = "old"
        write_json(record, state)
        self.run.recognize_math()
        self.assertEqual(self.run.math_reviews()[self.path]["latex"], "y=mx+b")
        self.run.review_equation(self.path, "y=mx+b")
        state = read_json(record)
        state["equations"][self.path].pop("recognizer_version")
        write_json(record, state)
        self.run.recognize_math(retry=True)
        approved = self.run.math_reviews()[self.path]
        self.assertEqual(approved["status"], "approved")
        self.assertNotIn("recognizer_version", approved)

    def test_manual_region_and_reopen(self):
        self.run.review_equation(self.path, "y=mx+b")
        old = self.run.artifact("visuals")
        self.run.add_equation_crop(2, [100, 120, 400, 200])
        self.assertTrue(old.exists())
        reopened = ResearchRun(self.run.directory)
        self.assertEqual(reopened.math_reviews()[self.path]["status"], "approved")
        assets = read_json(reopened.artifact("visuals"))["assets"]
        new = next(a for a in assets if a["kind"] == "Equation" and a["page"] == 2)
        reopened.recognize_math(new["path"])
        self.assertEqual(reopened.math_reviews()[new["path"]]["status"], "needs_review")
        reopened.review_equation(new["path"], approve=False)
        self.assertEqual(reopened.math_reviews()[new["path"]]["status"], "rejected")
        for box in ([10, 10, 0, 0], [-3, 0, 100, 100], [0, 0, float("nan"), 10]):
            with self.assertRaises(ValueError):
                reopened.add_equation_crop(2, box)

    def test_stale_crop_and_source_do_not_reuse_reviews(self):
        self.run.review_equation(self.path, "y=mx+b")
        crop = self.run.directory/self.path
        crop.write_bytes(crop.read_bytes()+b"changed")
        self.assertNotIn(self.path, self.run.math_reviews())
        self.assertNotIn("$$", self.run.math_markdown().read_text())
        self.source.write_bytes(self.source.read_bytes()+b"\n")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.run.math_reviews()

    def test_failed_worker_preserves_crop(self):
        with patch.dict(os.environ, {"B2S_MATH_PYTHON": "", "B2S_MATH_WEIGHTS": ""}):
            self.run.recognize_math(self.path, backend="pix2tex")
        record = self.run.math_reviews()[self.path]
        self.assertEqual(record["status"], "needs_review")
        self.assertIn("Configure", record["error"])
        self.assertTrue((self.run.directory/self.path).is_file())

    def test_code_blocks_and_styled_vectors(self):
        from b2s_math_ocr import equation_regions
        with pdf.open() as d:
            page = d.new_page(width=600, height=800)
            page.insert_text((200, 80), "shape = X.shape", fontname="cour", fontsize=12)
            page.insert_text((240, 150), "y = x", fontname="hebo", fontsize=12)
            candidates = list(equation_regions(page, []))
            self.assertEqual(len(candidates), 1)
            with self.assertRaisesRegex(ValueError, "Styled mathematical"):
                native_candidate(page, candidates[0][0])

    def test_standalone_math_operator_and_numbered_multiline(self):
        from b2s_math_ocr import equation_regions
        with pdf.open() as d:
            page = d.new_page(width=600, height=800)
            page.insert_text((220, 100), "softmax", fontsize=12)
            page.insert_text((267, 104), "(x) = y", fontsize=12)
            for i in range(8):
                page.insert_text((250, 220 + i*19), "= x + y", fontsize=12)
            page.insert_text((510, 290), "(10.6.3)", fontsize=12)
            candidates = list(equation_regions(page, []))
            self.assertEqual(len(candidates), 2)
            top, tall = sorted(candidates, key=lambda item: item[0].y0)
            self.assertLess(top[0].x0, 222)
            self.assertIn("softmax", top[1])
            self.assertGreater(tall[0].height, 130)
            self.assertLess(tall[0].x1, 510)

    def test_math_only(self):
        for formula in (r"\frac{a}{a+b}", r"A=\begin{pmatrix}1&2\\3&4\end{pmatrix}",
                        r"\sigma_{i}^{2}=\alpha_i+\beta_i"):
            self.assertEqual(safe_latex(formula), formula)
        for formula in (r"\input{secret}", r"\write18{a}", r"\begin{document}x\end{document}",
                        "$x$", r"\frac{a", ""):
            with self.assertRaises(ValueError):
                safe_latex(formula)


@unittest.skipUnless(shutil.which("pdflatex"), "TeX Live pdflatex needed for original math fixture")
class ScientificFixtureTests(unittest.TestCase):
    def test_crop_coverage_and_conservative_latex_accuracy(self):
        from math_ocr_fixture import main
        with tempfile.TemporaryDirectory() as temp:
            main(temp)
            root = Path(temp)
            truth = json.loads((root/"truth.json").read_text())["formulas"]
            good = exact = attempted = 0
            with pdf.open(root/"digital.pdf") as doc:
                for i, page in enumerate(doc, 1):
                    crops = [pdf.Rect(b) for k, b, _ in regions(page, lines_on(page), []) if k == "Equation"]
                    self.assertEqual(len(crops), 3, "No duplicate or unrelated regions")
                    for item in (t for t in truth if t["page"] == i):
                        target = pdf.Rect(item["box"])
                        crop = max(crops, key=lambda r: (r & target).get_area())
                        coverage = (crop & target).get_area()/target.get_area()
                        good += coverage >= .9 and crop.get_area() <= 2*target.get_area()
                        try:
                            latex = native_candidate(page, crop)
                        except ValueError:
                            continue
                        attempted += 1
                        exact += normalize(latex) == normalize(item["latex"])
            self.assertEqual(good, 12)
            self.assertGreaterEqual(exact, 4)
            self.assertEqual(attempted, exact, "Unsupported structures must abstain, not invent LaTeX")
            with pdf.open(root/"scan.pdf") as doc:
                for page in doc:
                    self.assertFalse([b for k,b,_ in regions(page, lines_on(page), []) if k == "Equation"])

    def test_matrix_sum_integral_and_ambiguous_structures(self):
        from benchmark_math_ocr_v3 import generate, measure
        with tempfile.TemporaryDirectory() as temp:
            result=measure(generate(Path(temp)/"v3"))
            self.assertEqual(result["groups"]["all"]["wrong"],0)
            self.assertEqual(result["groups"]["development"]["exact"],12)
            self.assertGreaterEqual(result["groups"]["challenge"]["exact"],6)
            rows={row["id"]:row for row in result["rows"]}
            for name in ("limit","cases","binomial","four_rows","double_integral","determinant"):
                self.assertIsNone(rows[name]["candidate"],name)

    def test_advanced_reconstruction_and_attention_workflow(self):
        from benchmark_math_ocr_v2 import generate, measure, normalize
        from b2s_markdown import import_research, build
        from zipfile import ZipFile
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            fixture=generate(root/"advanced")
            result=measure(fixture)
            group=result["groups"]["all"]
            self.assertEqual(group["usable_crops"],25)
            self.assertGreaterEqual(group["exact"],17)
            self.assertEqual(group["wrong"],0,"Uncertain math must abstain")
            rows={row["id"]:row for row in result["rows"]}
            for name in ("scaled_dot_product","multihead","nested_scripts","attention_variant"):
                self.assertTrue(rows[name]["exact"],name)
            # Real pipeline using the digitally authored scaled-dot-product page.
            target=rows["scaled_dot_product"]
            run=ResearchRun.create(fixture/"advanced.pdf",root/"runs",str(target["page"]))
            run.extract(); run.visuals(); run.recognize_math()
            assets=[asset for asset in read_json(run.artifact("visuals"))["assets"]
                    if asset["kind"]=="Equation"]
            self.assertEqual(len(assets),1)
            path=assets[0]["path"]
            item=run.math_reviews()[path]
            self.assertEqual(item["status"],"candidate")
            self.assertEqual(normalize(item["latex"]),normalize(target["latex"]))
            self.assertTrue((run.directory/path).is_file())
            run.plan()
            pending=import_research(run,root/"markdown")
            self.assertNotIn("$$",pending.read_text())
            run.review_equation(path,item["latex"])
            run.plan()
            approved=import_research(run,root/"markdown")
            self.assertIn(item["latex"],approved.read_text())
            self.assertNotRegex(approved.read_text(), r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
            # The research draft also exports its preserved image without XML
            # failures from legacy PDF font codes in titles and speaker notes.
            research_deck=run.export()
            self.assertTrue(research_deck.is_file())
            if shutil.which("pandoc"):
                manifest=build(approved,root/"exports",preview=False)
                with ZipFile(manifest.parent/read_json(manifest)["artifact"]) as pptx:
                    self.assertTrue(any(b"oMath" in pptx.read(n) for n in pptx.namelist()
                                        if re.fullmatch(r"ppt/slides/slide\d+\.xml",n)))


if __name__ == "__main__":
    unittest.main()
