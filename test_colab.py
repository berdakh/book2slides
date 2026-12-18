"""Offline tests for portable math-aware PDF preparation jobs."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile
import json

import b2s_colab as colab


def processing_code(notebook):
    return "\n".join("".join(cell["source"]) for cell in notebook["cells"][6::2])


class ColabPreparation(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.pdf = self.root / "textbook.pdf"
        self.pdf.write_bytes(b"synthetic-pdf-fixture")

    def manifest(self):
        config = colab.configuration(self.pdf, 2, 3, 20, "marker")
        return dict(config, pages=[
            dict(page=2, markdown="Energy is $E$.", equations=[
                dict(id="p2-eq1", latex="E=mc^2", confidence=.4, review=True)],
                 figures=[dict(path="batch-0002-0003/figure.png", caption="Energy diagram")],
                 tables=[], warnings=[]),
            dict(page=3, markdown="Mass and energy.", equations=[], figures=[],
                 tables=[dict(id="p3-table1", rows=[["Term","Value"],["mass","m"]])], warnings=[]),
        ])

    def archive(self, manifest=None):
        path = self.root / "result.zip"
        with ZipFile(path, "w") as archive:
            archive.writestr("manifest.json", json.dumps(manifest or self.manifest()))
            archive.writestr("batch-0002-0003/figure.png", b"png")
        return path

    def test_notebook_and_sidecar(self):
        path, job = colab.export_job(self.pdf, self.root/"job.ipynb", 2, 3, 20, "marker")
        data = json.loads(path.read_text())
        self.assertEqual(data["nbformat"], 4)
        self.assertEqual(data["metadata"]["accelerator"], "GPU")
        self.assertEqual([cell["cell_type"] for cell in data["cells"]], ["markdown"] + ["markdown", "code"] * 5)
        code = processing_code(data)
        self.assertIn("from google.colab import files", "".join(data["cells"][2]["source"]))
        self.assertIn("Path('/content/Book2Slides')", code)
        self.assertNotIn("drive.mount", json.dumps(data))
        compile(code, "generated-colab-runner", "exec")
        config_line = next(line for line in code.splitlines() if line.startswith("CONFIG ="))
        namespace = {"json": json}
        exec(config_line, namespace)
        self.assertEqual(namespace["CONFIG"]["first_page"], 2)
        self.assertIn("checkpoint.exists()", code)
        self.assertIn("files.download", code)
        self.assertIn("marker_single", code)
        self.assertEqual(json.loads(job.read_text())["source_sha256"], colab.digest(self.pdf))
        state=json.loads(job.read_text())
        self.assertTrue(state["stages"]["notebook_generated"])
        self.assertFalse(state["stages"]["colab_opened"])
        updated=colab.update_job(job,"colab_opened")
        self.assertTrue(updated["stages"]["colab_opened"])

    def test_archive_identity_and_import(self):
        path = self.archive()
        manifest = colab.inspect_archive(path, self.pdf)
        self.assertEqual([p["page"] for p in manifest["pages"]], [2,3])
        dest = self.root/"assets"
        colab.import_archive(path, self.pdf, dest)
        self.assertTrue((dest/"batch-0002-0003/figure.png").is_file())
        other = self.root/"other.pdf"; other.write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "another PDF"):
            colab.inspect_archive(path, other)

    def test_reviewed_markdown(self):
        text = colab.prepared_markdown(self.manifest(), {"p2-eq1": r"E=m c^2"})
        self.assertIn("## PDF page 2", text)
        self.assertIn(r"$$E=m c^2$$", text)
        self.assertIn("prepared-assets/batch-0002-0003/figure.png", text)
        self.assertIn("| Term | Value |", text)

    def test_dismissed_candidate_preserves_text_and_clears_blocker(self):
        manifest = self.manifest()
        original = "See https://example.org/?isbn=123 for details."
        manifest["pages"][0]["markdown"] = original
        manifest["pages"][0]["equations"][0]["latex"] = r"\frac{"
        self.assertFalse(colab.quality(manifest)["ready"])
        values = {"p2-eq1": None}
        self.assertTrue(colab.quality(manifest, values)["ready"])
        text = colab.prepared_markdown(manifest, values)
        self.assertIn(original, text)
        self.assertNotIn("$$", text)

    def test_rejects_traversal_and_missing_page(self):
        unsafe = self.root/"unsafe.zip"
        with ZipFile(unsafe,"w") as archive:
            archive.writestr("manifest.json",json.dumps(self.manifest()))
            archive.writestr("../escape",b"x")
        with self.assertRaisesRegex(ValueError,"Unsafe"):
            colab.inspect_archive(unsafe,self.pdf)
        missing = self.manifest(); missing["pages"].pop()
        with self.assertRaisesRegex(ValueError,"missing or reordered"):
            colab.inspect_archive(self.archive(missing),self.pdf)

    def test_marker_pages_and_pilot(self):
        text="\n\n0\n"+"-"*48+"\n\nFirst page\n\n1\n"+"-"*48+"\n\nSecond page"
        self.assertEqual(colab.marker_pages(text,2),["First page","Second page"])
        self.assertEqual(colab.marker_pages("No boundaries",2),[])
        self.assertEqual(colab.pilot_range(1,100,[1,18,40],20),(1,17))
        self.assertEqual(colab.pilot_range(7,100,[],20),(7,26))

    def test_generated_notebook_isolates_converter_and_preserves_page_math(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        try:
            import pymupdf
        except ImportError:
            self.skipTest("PDF extra is unavailable")
        with pymupdf.open() as doc:
            for number in (1, 2):
                doc.new_page().insert_text((72, 72), f"Page {number}")
            doc.save(self.pdf)
        outputs = []
        files = SimpleNamespace(upload=lambda: {self.pdf.stem + " (1).pdf": self.pdf.read_bytes()},
                                download=lambda path: outputs.append(Path(path)))

        def run(backend):
            config = colab.configuration(self.pdf, 1, 2, 5, backend)
            code = processing_code(colab.notebook(config))
            code = code.replace("Path('/content/Book2Slides')", f"Path({str(self.root)!r})")
            exec(compile(code, "synthetic-colab", "exec"), {"files": files})

        def marker(args, **kwargs):
            dest = Path(args[args.index("--output_dir") + 1])
            (dest / "output.md").write_text("0\n" + "-"*48 + "\n\nFirst $$x=1$$\n\n"
                                           "1\n" + "-"*48 + "\n\nSecond $$\ny=2\n$$")
            return SimpleNamespace(returncode=0)

        with patch("subprocess.run", side_effect=marker) as converter:
            run("pymupdf")
            run("marker")
            run("marker")
            converter.assert_called_once()
        self.assertNotEqual(outputs[0], outputs[1])
        self.assertEqual(outputs[1], outputs[2])
        result = colab.inspect_archive(outputs[-1], self.pdf, (1, 2))
        self.assertEqual([p["equations"][0]["latex"] for p in result["pages"]], ["x=1", "y=2"])
        markdown = colab.prepared_markdown(result, {"p2-marker-eq1": "y=3"})
        first, second = markdown.split("## PDF page 2")
        self.assertNotIn("y=3", first)
        self.assertEqual(second.count("$$y=3$$"), 1)
        self.assertEqual(second.count("$$"), 2)
        self.assertNotIn("y=2", second)

    def test_reviewed_exports_keep_prior_assets_and_enforce_range(self):
        source = self.archive()
        first = self.root / "first.md"
        second = self.root / "second.md"
        with self.assertRaisesRegex(ValueError, "selected page range"):
            colab.export_reviewed(source, self.pdf, first, {}, (1, 2))
        for output in (first, second):
            colab.export_reviewed(source, self.pdf, output, {}, (2, 3))
        assets = sorted(self.root.glob("prepared-assets-*"))
        self.assertEqual(len(assets), 2)
        for directory in assets:
            self.assertTrue((directory / "batch-0002-0003/figure.png").is_file())
        self.assertNotEqual(first.read_text(), second.read_text())

    def test_repairs_existing_archive_without_reconverting(self):
        manifest = self.manifest()
        manifest.update(last_page=4)
        page = manifest["pages"][0]
        code = "<button id='sort'>Sort</button>"
        page["markdown"] = f"Before the example.\n\n$${code}$$"
        page["equations"][0].update(latex=code, math_index=0)
        manifest["pages"][1]["markdown"] = ""
        archive = self.archive(manifest)
        original = archive.read_bytes()
        target = self.root / "repaired.md"
        equations = {"p2-eq1": None}
        with self.assertRaisesRegex(ValueError, "Resolve missing pages"):
            colab.export_reviewed(archive, self.pdf, target, equations, (2, 4))
        colab.export_reviewed(archive, self.pdf, target, equations, (2, 4),
                              page_reviews={3: None, 4: "Recovered text."})
        output = target.read_text()
        self.assertIn(code, output)
        self.assertNotIn(f"$${code}$$", output)
        self.assertIn("## PDF page 3\n\n*Accepted as blank.*", output)
        self.assertIn("## PDF page 4\n\nRecovered text.", output)
        self.assertIn("| mass | m |", output)
        self.assertEqual(archive.read_bytes(), original)

    def test_generated_notebook_resumes_after_interrupted_batch(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        try:
            import pymupdf
        except ImportError:
            self.skipTest("PDF extra is unavailable")
        with pymupdf.open() as doc:
            for number in range(1, 11):
                doc.new_page().insert_text((72, 72), f"Chapter example, page {number}")
            doc.save(self.pdf)
        config = colab.configuration(self.pdf, 1, 10, 5, "pymupdf")
        code = processing_code(colab.notebook(config))
        code = code.replace("Path('/content/Book2Slides')", f"Path({str(self.root)!r})")
        outputs = []
        files = SimpleNamespace(upload=lambda: {self.pdf.name: self.pdf.read_bytes()},
                                download=lambda path: outputs.append(Path(path)))
        original = pymupdf.open

        def interrupt(*args, **kwargs):
            if list(self.root.glob("prep-v2-*/batch-0001-0005.json")):
                raise InterruptedError("Synthetic disconnect after first batch")
            return original(*args, **kwargs)

        with patch("fitz.open", side_effect=interrupt):
            with self.assertRaises(InterruptedError):
                exec(code, {"files": files})
        checkpoint, = self.root.glob("prep-v2-*/batch-0001-0005.json")
        before = checkpoint.stat().st_mtime_ns
        exec(code, {"files": files})
        self.assertEqual(checkpoint.stat().st_mtime_ns, before)
        result = colab.inspect_archive(outputs[0], self.pdf, (1, 10))
        self.assertEqual([page["page"] for page in result["pages"]], list(range(1, 11)))

    def test_upload_cell_can_retry_and_download_requires_completed_conversion(self):
        from types import SimpleNamespace
        config = colab.configuration(self.pdf, 1, 1, 5, "pymupdf")
        cells = colab.notebook(config)["cells"]
        upload = "".join(cells[6]["source"]).replace(
            "Path('/content/Book2Slides')", f"Path({str(self.root)!r})")
        files = SimpleNamespace(upload=lambda: {self.pdf.name: b"wrong PDF"})
        namespace = {"files": files}
        with self.assertRaisesRegex(RuntimeError, "No upload matches"):
            exec(upload, namespace)
        self.assertFalse(namespace["SOURCE"].exists())
        files.upload = lambda: {"renamed (1).pdf": self.pdf.read_bytes()}
        exec(upload, namespace)
        self.assertEqual(namespace["SOURCE"].read_bytes(), self.pdf.read_bytes())
        with self.assertRaisesRegex(RuntimeError, "Complete step 4"):
            exec("".join(cells[10]["source"]), namespace)

    def test_latex_render_and_quality_gate(self):
        self.assertTrue(colab.latex_check(r"E=m c^2")["valid"])
        self.assertGreater(len(colab.render_latex(r"E=m c^2")),100)
        self.assertFalse(colab.latex_check(r"\frac{")["valid"])
        good=colab.quality(self.manifest(),{"p2-eq1":r"E=m c^2"})
        self.assertTrue(good["ready"])
        self.assertEqual(good["review"],1)
        bad=self.manifest()
        bad["pages"][0]["markdown"]=""
        blocked=colab.quality(bad,{"p2-eq1":r"\frac{"})
        self.assertFalse(blocked["ready"])
        self.assertEqual(blocked["blockers"],2)
