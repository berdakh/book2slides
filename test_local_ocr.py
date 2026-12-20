"""Synthetic PDF and mocked OCR integration checks (not neural-model accuracy)."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from importlib.util import find_spec
from zipfile import ZipFile
import hashlib

import b2s_colab as colab
import b2s_local_ocr as local


def fixture(path, count=1, *, repeated=False, image_only=False):
    import pymupdf
    from PIL import Image, ImageDraw
    with pymupdf.open() as doc:
        for _ in range(count):
            page = doc.new_page(width=600, height=800)
            page.insert_text((45, 60), "Chapter 1: A technical example", fontsize=22)
            if not image_only:
                page.insert_text((45, 110), "The energy relationship is described below.", fontsize=12)
                page.insert_text((260, 160), "E = mc^2", fontsize=14)
                if repeated:
                    page.insert_text((260, 205), "E = mc^2", fontsize=14)
            image = Image.new("RGB", (300, 100), "white")
            ImageDraw.Draw(image).text((70, 30), "x / y = z", fill="black")
            buf = BytesIO()
            image.save(buf, format="PNG")
            page.insert_image(pymupdf.Rect(150, 280, 450, 380), stream=buf.getvalue())
        doc.save(path)


@skipUnless(find_spec("pymupdf"), "Install PDF dependencies.")
class LocalOCRTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.pdf = self.root / "textbook.pdf"
        fixture(self.pdf)
        self.zip = self.root / "prepared.zip"

    def test_extraction_provenance_and_source_preservation(self):
        before = hashlib.sha256(self.pdf.read_bytes()).hexdigest()
        manifest = local.prepare(self.pdf, self.zip, 1, 1)
        self.assertEqual(manifest["equation_ocr"], "extract-only")
        self.assertEqual(manifest["source_sha256"], before)
        self.assertEqual(hashlib.sha256(self.pdf.read_bytes()).hexdigest(), before)
        self.assertEqual(manifest, colab.inspect_archive(self.zip, self.pdf))
        page = manifest["pages"][0]
        self.assertIn("E = mc^2", page["markdown"])
        self.assertEqual(len(page["equations"]), 1)
        self.assertTrue(page["equations"][0]["review"])
        self.assertNotIn("suggested_latex", page["equations"][0])
        self.assertGreaterEqual(len(page["figures"]), 1)
        with ZipFile(self.zip) as archive:
            for path in (page["preview"], page["equations"][0]["crop"], page["figures"][0]["path"]):
                self.assertTrue(archive.read(path).startswith(b"\x89PNG"))
        self.assertTrue(any("image-only" in w for w in page["warnings"]))

    def test_mock_recognition_and_reviewed_source(self):
        calls = []
        def fake(png):
            calls.append(png)
            return r"E=m c^{2}"
        manifest = local.prepare(self.pdf, self.zip, 1, 1, recognize=fake)
        eq = manifest["pages"][0]["equations"][0]
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].startswith(b"\x89PNG"))
        self.assertEqual(eq["latex"], "E = mc^2")
        self.assertEqual(colab.initial_equation_value(eq), r"E=m c^{2}")
        self.assertEqual(colab.quality(manifest)["review"], 1)
        target = self.root / "reviewed.md"
        colab.export_reviewed(self.zip, self.pdf, target,
                              {eq["id"]: colab.initial_equation_value(eq)}, (1, 1))
        text = target.read_text()
        self.assertIn("$$E=m c^{2}$$", text)
        self.assertNotIn("E = mc^2", text)
        self.assertIn("Chapter 1", text)
        # Dismissal preserves the original text.
        dismissed = colab.prepared_markdown(manifest, {eq["id"]: None})
        self.assertIn("E = mc^2", dismissed)
        self.assertNotIn("$$", dismissed)

    def test_invalid_prediction_and_failure_are_flagged(self):
        for i, fake in enumerate((lambda _: r"\frac{", lambda _: 1 / 0)):
            output = self.root / f"failure-{i}.zip"
            page = local.prepare(self.pdf, output, 1, 1, recognize=fake)["pages"][0]
            eq = page["equations"][0]
            self.assertNotIn("suggested_latex", eq)
            self.assertEqual(colab.initial_equation_value(eq), "E = mc^2")
            self.assertTrue(any("OCR failed" in w for w in page["warnings"]))

    def test_ambiguous_mapping_preserves_image_not_guessed(self):
        repeated = self.root / "repeated.pdf"
        fixture(repeated, repeated=True)
        def fail_if_called(_):
            self.fail("An ambiguous line must not be recognized as a unique equation.")
        page = local.prepare(repeated, self.zip, 1, 1, recognize=fail_if_called)["pages"][0]
        self.assertEqual(page["markdown"].count("E = mc^2"), 2)
        self.assertFalse(page["equations"])
        self.assertTrue(any("cannot be mapped" in w for w in page["warnings"]))

    def test_image_only_equation_is_preserved_and_limitation_reported(self):
        image_only = self.root / "image.pdf"
        fixture(image_only, image_only=True)
        page = local.prepare(image_only, self.zip, 1, 1)["pages"][0]
        self.assertFalse(page["equations"])
        self.assertTrue(page["figures"])
        self.assertTrue(any("image-only" in w for w in page["warnings"]))

    def test_rejects_invalid_range_and_preserves_existing_output(self):
        with self.assertRaises(ValueError):
            local.prepare(self.pdf, self.zip, 1, 2)
        self.assertFalse(self.zip.exists())
        with self.assertRaises(ValueError):
            local.prepare(self.pdf, self.zip, 1, 21)
        self.zip.write_bytes(b"keep")
        with self.assertRaises(ValueError):
            local.prepare(self.pdf, self.zip, 1, 1)
        self.assertEqual(self.zip.read_bytes(), b"keep")

    def test_partial_failure_leaves_no_zip(self):
        def interrupted(*_):
            raise RuntimeError("interrupted")
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            local.prepare(self.pdf, self.zip, 1, 1, progress=interrupted)
        self.assertFalse(self.zip.exists())
