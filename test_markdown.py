"""Markdown Studio regressions. Renderer tests are local; no provider calls."""
import json
from pathlib import Path
from hashlib import sha256
import re
import shutil
import tempfile
import unittest
from zipfile import ZipFile

import b2s_markdown as md
from b2s_pptx_math import M,A14,linear
from lxml import etree


class MarkdownTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.file=self.root/"lecture.md"
        self.source='---\ntitle: Lecture\n---\n\n## Attention\n\n$$\\frac{x}{\\sqrt{y}}$$\n\n::: notes\nExplain relevance.\n:::\n'
        self.file.write_text(self.source)

    def test_private_pandoc_from_venv(self):
        from unittest.mock import patch
        private=(self.root/"Scripts"/"pandoc.exe" if md.os.name=="nt" else self.root/"bin"/"pandoc")
        private.parent.mkdir()
        private.write_text("test")
        private.chmod(0o755)
        with patch.object(md.sys,"prefix",str(self.root)):
            self.assertEqual(md.engine_path("pandoc"),str(private))

    def test_atomic_save_and_external_edit(self):
        digest=sha256(self.file.read_bytes()).hexdigest()
        md.atomic_text(self.file,self.source+"\n",expected=digest)
        with self.assertRaisesRegex(ValueError,"changed on disk"):
            md.atomic_text(self.file,"overwrite",expected=digest)
        self.assertNotEqual(self.file.read_text(),"overwrite")
        with self.assertRaises(FileExistsError):
            md.atomic_text(self.file,"overwrite",new=True)

    @unittest.skipUnless(shutil.which("pandoc"),"Pandoc not installed")
    def test_structure_and_blocked_resources(self):
        ast,assets,report=md.inspect(self.file)
        self.assertEqual(report["headings"],["Attention"])
        self.assertEqual(report["equations"],1)
        self.assertEqual(report["notes"],1)
        self.assertFalse(assets)
        for uri in ("https://example.test/figure.png","../outside.png","/tmp/secret.png"):
            with self.assertRaises(ValueError):
                md.inspect(self.file,self.source+f"\n![]({uri})")
        with self.assertRaisesRegex(ValueError,"TeX command"):
            md.inspect(self.file,"## Math\n\n$\\input{secret}$\n")
        _,_,info=md.inspect(self.file,"---\ntitle: Test\nfilters: [untrusted.lua]\n---\n\n## One\n\nText")
        self.assertIn("filters",info["ignored_metadata"])

    @unittest.skipUnless(shutil.which("pandoc"),"Pandoc not installed")
    def test_pptx_native_math_notes_fallback_and_revisions(self):
        first=md.build(self.file,self.root/"exports",preview=False)
        second=md.build(self.file,self.root/"exports",preview=False)
        self.assertNotEqual(first.parent,second.parent)
        data=json.loads(first.read_text())
        self.assertEqual(data["statistics"]["linear_math_fallbacks"],1)
        self.assertEqual(data["statistics"]["unsupported_math_fallbacks"],0)
        with ZipFile(first.parent/data["artifact"]) as z:
            self.assertIsNone(z.testzip())
            slide=z.read("ppt/slides/slide2.xml").decode()
            self.assertIn("oMath",slide)
            self.assertIn("Fallback",slide)
            self.assertIn("√(y)",slide)
            notes=" ".join(z.read(n).decode() for n in z.namelist() if re.fullmatch(r"ppt/notesSlides/notesSlide\d+\.xml",n))
            self.assertIn("Explain relevance",notes)
        self.assertEqual(self.file.read_text(),self.source)

    @unittest.skipUnless(shutil.which("pandoc") and shutil.which("pdflatex"),"Pandoc and TeX required")
    def test_libreoffice_typeset_display_math_and_notes(self):
        self.file.write_text("## Matrix\n\n$$\n"+r"A=\begin{pmatrix}1&2\\3&4\end{pmatrix}"+"\n$$\n\n::: notes\nExplain the matrix.\n:::\n")
        original=self.file.read_bytes()
        report=md.build(self.file,self.root/"exports",format="pptx-libreoffice",preview=False)
        data=json.loads(report.read_text())
        self.assertEqual(data["statistics"]["typeset_display_equations"],1)
        self.assertEqual(data["statistics"]["remaining_math_expressions"],0)
        with ZipFile(report.parent/data["artifact"]) as z:
            self.assertIsNone(z.testzip())
            self.assertTrue(any(n.startswith("ppt/media/") and n.endswith(".png") for n in z.namelist()))
            slides=[z.read(n) for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml",n)]
            self.assertTrue(any(b"<p:pic>" in slide for slide in slides))
            self.assertFalse(any(b"oMath" in slide for slide in slides))
            self.assertTrue(any(b"Explain the matrix." in z.read(n) for n in z.namelist()
                                if re.fullmatch(r"ppt/notesSlides/notesSlide\d+\.xml",n)))
        self.assertEqual(self.file.read_bytes(),original)
        native=md.build(self.file,self.root/"exports",preview=False)
        with ZipFile(native.parent/json.loads(native.read_text())["artifact"]) as z:
            self.assertTrue(any(b"oMath" in z.read(n) for n in z.namelist()
                                if re.fullmatch(r"ppt/slides/slide\d+\.xml",n)))
        from b2s_typeset_math import _checked_math
        for invalid in (r"\input{secret}",r"\begin {document}x\end {document}"):
            with self.assertRaises(ValueError): _checked_math(invalid)

    def test_complicated_math_not_silently_flattened(self):
        expr=etree.fromstring(f'<a14:m xmlns:a14="{A14}" xmlns:m="{M}"><m:oMath><m:f><m:num><m:r><m:t>Q</m:t></m:r></m:num><m:den><m:rad><m:e><m:r><m:t>d</m:t></m:r></m:e></m:rad></m:den></m:f></m:oMath></a14:m>')
        self.assertEqual(linear(expr),"(Q) / (√(d))")
        with self.assertRaises(ValueError):
            linear(etree.fromstring(f'<m:unknown xmlns:m="{M}"/>'))

    @unittest.skipUnless(shutil.which("pandoc") and shutil.which("quarto"),"Quarto not installed")
    def test_quarto_never_executes_source_code(self):
        marker=self.root/"executed"
        code='\n## Code\n\n```{python}\nfrom pathlib import Path\nPath("'+str(marker)+'").write_text("bad")\n```\n'
        self.file.write_text(self.source+code)
        manifest=md.build(self.file,self.root/"exports",engine="quarto",format="pptx",preview=False)
        self.assertTrue(manifest.is_file())
        self.assertFalse(marker.exists())


if __name__=="__main__":unittest.main()
