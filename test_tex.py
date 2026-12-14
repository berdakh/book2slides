import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from b2s_draft import approved
from b2s_plan import run
from b2s_reader import read, select


class TexTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root/"book"
        shutil.copytree(Path(__file__).parent/"examples/textbook", self.folder)
        self.main = self.folder/"book.tex"

    def test_book(self):
        with patch("subprocess.run", side_effect=AssertionError):
            blocks = read(self.main)
        self.assertEqual(read(self.main),blocks)
        self.assertEqual([b.title for b in blocks if b.level==2],
                         ["Reading a sampled signal","Signal energy","Root mean square"])
        self.assertEqual(blocks[3].figures[0]["path"],"window.png")
        self.assertIn("green",blocks[3].figures[0]["caption"])
        self.assertEqual((blocks[-1].file,blocks[-1].start,blocks[-1].end),("chapters/rms.tex",5,8))
        self.assertIn(r"\frac",blocks[-1].math[0]["source"])
        self.assertFalse(any(b.warnings for b in blocks))

    def test_subset(self):
        b = read(self.main)
        chosen = select(b,",".join([b[8].id,b[1].id,b[0].id]))
        self.assertEqual([x.id for x in chosen],[x.id for x in b[:4]+b[8:]])
        self.assertIn("Reference outside selection eq:energy",chosen[-2].warnings)
        self.assertFalse(b[-2].warnings)
        with self.assertRaises(ValueError):
            select(b,b[1].id+",")

    def test_folder(self):
        folder = self.root/"chapters"
        folder.mkdir()
        (folder/"02.tex").write_text(r"\chapter{Second} See \ref{sec:first}.")
        (folder/"01.md").write_text("# First {#sec:first}\n\nFirst paragraph")
        blocks = read(folder)
        self.assertEqual([b.title for b in blocks if b.level==1],["First","Second"])
        self.assertEqual(blocks[-1].warnings,[])
        self.assertEqual(len(select(blocks,blocks[0].id)),2)

    def test_inputs(self):
        (self.root/"other.tex").write_text("outside")
        (self.folder/"link.tex").symlink_to(self.root/"other.tex")
        for target in ["../other","link","bad.pdf","no-such-file",str(self.root/"other.tex")]:
            self.main.write_text("\\chapter{Intro}\n\\input{"+target+"}")
            with self.assertRaisesRegex(ValueError,r"book.tex:2"):
                read(self.main)
        self.main.write_text(r"\input{book}")
        with self.assertRaisesRegex(ValueError,"cycle"):
            read(self.main)
        self.main.write_text("\\input{chapters/rms}\n"*257)
        with self.assertRaisesRegex(ValueError,"limit"):
            read(self.main)

    def test_verbatim_and_macros(self):
        self.main.write_text(r"""\documentclass{article}
\newcommand{\myformula}{x}
\begin{document}
\section[Short]{Some \emph{signals}}
Use $x$ and \(\myformula\) at 25\%. % \input{secret}
\begin{verbatim}
x = 5 % 2
\input{missing}
\end{verbatim}
\begin{align*}
x &= 1 \\
y &= 2
\end{align*}
\write18{do-nothing}
\end{document}""")
        with patch("subprocess.run",side_effect=AssertionError):
            b = read(self.main)
        self.assertEqual(b[0].title,"Some signals")
        self.assertEqual(len(b[1].math),2)
        self.assertIn(r"Unexpanded math command \myformula",b[1].warnings)
        self.assertNotIn("secret",b[1].text)
        self.assertIn("5 % 2",b[2].text)
        self.assertTrue(b[3].warnings)
        self.assertTrue(b[4].warnings)

    def test_figure_locations(self):
        local = self.folder/"chapters"
        shutil.copyfile(self.folder/"window.png",local/"sample.png")
        self.main.write_text(r"\input{chapters/one}")
        (local/"one.tex").write_text(r"""\chapter{Figures}
\includegraphics{sample}
\includegraphics{../missing}
\includegraphics{https://example.org/remote.png}""")
        block = read(self.main)[1]
        self.assertEqual(block.figures[0]["path"],"chapters/sample.png")
        self.assertIn("sha256",block.figures[0])
        self.assertEqual(len(block.warnings),2)

    def test_diagnostics(self):
        self.main.write_text(r"""\chapter{One}\label{x}
\section{Two}\label{x}
See \eqref{missing}. \[y=1\]""")
        b = read(self.main)
        self.assertIn("Ambiguous label x",b[0].warnings)
        self.assertIn("Unresolved reference missing",b[2].warnings)
        self.assertEqual(b[3].math[0]["source"],"y=1")
        self.main.write_text(r"\begin{equation} y=1")
        with self.assertRaisesRegex(ValueError,"Unclosed"):
            read(self.main)

    def test_nested_source_invalidates_approval(self):
        plan, final = self.root/"plan.json", self.root/"approved.json"
        with redirect_stdout(io.StringIO()):
            run(["plan",str(self.main),str(plan),"--audience","Students"])
            run(["approve",str(self.main),str(plan),str(final)])
        self.assertEqual(len(approved(self.main,final)["lessons"]),3)
        (self.folder/"chapters/energy.tex").write_text("Changed")
        with self.assertRaises(ValueError):
            approved(self.main,final)
