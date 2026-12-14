import io
import json
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from b2s_reader import read, select
from b2s_plan import run, Cloud, Offline, validate


class Planning(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        copytree(Path(__file__).parent / "examples", self.root / "examples")
        self.path = self.root / "examples/sections.md"
        self.blocks = read(self.path)
        self.output = self.root / "draft.json"
        self.plan = ["plan", str(self.path), str(self.output), "--audience", "students"]

    def test_structure(self):
        b = self.blocks
        self.assertEqual(read(self.path), b)
        self.assertEqual(len({x.id for x in b}), 8)
        self.assertEqual(b[1].title, b[5].title)
        self.assertEqual(select(b, b[1].id), b[1:5])
        self.assertEqual(select(b, b[0].id), b)
        self.assertEqual(b[2].math[0]["kind"], "InlineMath")
        self.assertEqual(b[3].figures[0]["caption"], "The first window")
        self.assertIn(r"\tag{1}", b[4].math[0]["source"])
        self.assertEqual((b[6].kind, b[6].end), ("BulletList", 17))
        self.assertEqual((b[7].kind, b[7].start, b[7].end), ("CodeBlock", 19, 22))
        self.assertFalse(any(x.warnings for x in b))

    def test_multirange_positions(self):
        self.path.write_text("Test\n====\n\na | b\n---|---\n1|2\n")
        header, table = read(self.path)
        self.assertEqual((header.start, header.end), (1, 2))
        self.assertEqual((table.start, table.end), (4, 6))
        self.assertTrue(table.warnings)

    def test_diagnostics(self):
        (self.root / "external").touch()
        (self.path.parent / "link").symlink_to(self.root / "external")
        self.path.write_text(r"""# Topic

![A](missing.png)

![B](https://example.org/a)

![C](link)

See @eq:missing and \ref{eq:x}.

$$x\label{eq:x}$$

$$y\label{eq:x}$$
""")
        b = read(self.path)
        self.assertEqual(b[1].start, 3)
        self.assertIn("Missing figure", b[1].warnings[0])
        for item in b[2:4]:
            self.assertIn("Blocked", item.warnings[0])
        self.assertEqual(b[4].warnings, ["Ambiguous label eq:x", "Unresolved reference eq:missing"])

    @patch("b2s_plan.post", side_effect=AssertionError)
    def test_review(self, post):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            run(self.plan)
            draft = json.loads(self.output.read_text())
            draft["lessons"].reverse()
            draft["lessons"][0]["title"] = "Advance the window"
            self.output.write_text(json.dumps(draft))
            dest = self.root / "approved.json"
            args = ["approve", str(self.path), str(self.output), str(dest)]
            run(args)
            approved = json.loads(dest.read_text())
            self.assertEqual(approved["lessons"][0]["title"], "Advance the window")
            self.assertEqual(approved["status"], "approved")
            with self.assertRaises(SystemExit):
                run(args)
            self.path.write_text("# Changed")
            with self.assertRaises(SystemExit):
                run(args[:-1] + [str(self.root / "new")])
        post.assert_not_called()

    @patch.dict("os.environ", ANTHROPIC_API_KEY="dummy")
    @patch("b2s_claude.post")
    def test_repair_claude_outline_locally(self, post):
        fixture = Offline().outline(self.blocks, "students", None)
        lesson = fixture["lessons"][0]
        lesson["objectives"] = ["Explain a 99.7% gain"]
        lesson["review"] = ["See lesson 888"]
        post.return_value = json.dumps(dict(stop_reason="end_turn",content=[
            dict(type="text",text=json.dumps(fixture))]))
        args = self.plan + ["--claude","claude-test"]
        with redirect_stdout(io.StringIO()) as preview:
            run(args)
        with redirect_stdout(io.StringIO()) as log:
            run(args + ["--consent",preview.getvalue().split()[-1]])
        self.assertIn("Objective 1 · 99.7%",log.getvalue())
        self.assertIn("Review note 1 · 888",log.getvalue())
        draft = json.loads(self.output.read_text())
        self.assertEqual(draft["status"],"draft")
        lesson = draft["lessons"][0]
        self.assertTrue(lesson["warnings"])
        dest = self.root / "approved.json"
        approve = ["approve",str(self.path),str(self.output),str(dest)]
        lesson["warnings"] = []
        self.output.write_text(json.dumps(draft))
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            run(approve)
        self.assertFalse(dest.exists())
        lesson.update(objectives=["Explain the window"],review=[])
        self.output.write_text(json.dumps(draft))
        with redirect_stdout(io.StringIO()):
            run(approve)
        self.assertEqual(json.loads(dest.read_text())["status"],"approved")
        post.assert_called_once()

    def test_restore_only_valid_drafts(self):
        for ids in ([],["unknown"],[self.blocks[0].id]*2):
            obj = Offline().outline(self.blocks,"students",None)
            obj["lessons"][0]["source_ids"] = ids
            with self.assertRaises(ValueError):
                validate(obj,self.blocks,135,draft=True)
        with self.assertRaises(ValueError):
            validate({"lessons":[]},self.blocks,135,draft=True)
        obj = Offline().outline(self.blocks,"students",None)
        missing = obj["lessons"][0]["source_ids"].pop(0)
        with self.assertRaisesRegex(ValueError,"cover all"):
            validate(obj,self.blocks,135)
        lessons = validate(obj,self.blocks,135,draft=True)
        self.assertEqual(lessons[0]["restored_ids"],[missing])
        self.assertEqual(lessons[0]["source_ids"][0],missing)

    def test_reject(self):
        for key, value in [("source_ids", ["wrong"]), ("title", "99 samples"),
                           ("objectives", []), ("asset", "bogus")]:
            obj = Offline().outline(self.blocks, "students", None)
            obj["lessons"][0][key] = value
            with self.assertRaises(ValueError):
                validate(obj, self.blocks, 135)

    @patch.dict("os.environ", OPENAI_API_KEY="dummy")
    @patch("b2s_plan.time.sleep")
    @patch("b2s_plan.post")
    def test_scope(self, post, sleep):
        provider = Cloud("test")
        b = self.blocks[1:5]
        with redirect_stdout(io.StringIO()) as log:
            self.assertIsNone(provider.outline(b, "students", None))
        code = log.getvalue().split()[-1]
        with self.assertRaises(ValueError):
            provider.outline(self.blocks, "students", code)
        post.assert_not_called()
        fixture = Offline().outline(b, "students", None)
        post.side_effect = [TimeoutError(), json.dumps({"choices": [
            {"message": {"content": json.dumps(fixture)}}]})]
        self.assertEqual(provider.outline(b, "students", code), fixture)
        body = post.call_args.args[0]
        self.assertIn(b"The first window", body)
        for excluded in (b"print(sum", b"dummy", b"sha256", b"PNG"):
            self.assertNotIn(excluded, body)
        post.side_effect = TimeoutError
        with self.assertRaises(ValueError):
            provider.outline(b, "students", code)
        self.assertEqual(post.call_count, 5)
