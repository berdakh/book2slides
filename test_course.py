"""Course recovery and privacy with real exports and a simulated cloud."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import b2s_course as course
import b2s_draft as draft
import b2s_plan as plan
from book2slides import verify


class CourseTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        copytree(Path(__file__).parent / "examples", self.root / "examples")
        self.chapter = self.root / "examples/course.md"
        self.path = self.root / "approved.json"
        self.out = self.root / "course"
        outline = self.root / "outline.json"
        with redirect_stdout(StringIO()):
            plan.run(["plan", str(self.chapter), str(outline), "--audience", "Students"])
            plan.run(["approve", str(self.chapter), str(outline), str(self.path)])
        self.plan = draft.load(self.path)
        mock = patch("b2s_layout.shutil.which", return_value=None)
        mock.start()
        self.addCleanup(mock.stop)

    def cli(self, *args):
        with redirect_stdout(StringIO()) as log, redirect_stderr(StringIO()):
            course.run([str(self.chapter), str(self.path), str(self.out), *args])
        return log.getvalue().split()[-1]

    def manifest(self):
        return draft.load(self.out / "course.json")

    def test_chapter_export_preserves_slide_order_and_native_notes(self):
        token = self.cli("--fixture")
        self.cli("--fixture", "--approve", token)
        manifest = self.manifest()
        out = self.root / "chapters"
        result = course.export_chapters(self.chapter, self.plan, self.out, out, course.Design())
        self.assertEqual([n for group in result for n in group["lectures"]], [1, 2])
        for group in result:
            notes = [row["notes"] for n in group["lectures"]
                     for row in draft.load(self.out/manifest["lectures"][n-1]["draft"])["slides"]]
            self.assertEqual(group["slides"], len(notes))
            verify(out/group["deck"], notes)
        with self.assertRaisesRegex(ValueError, "new folder"):
            course.export_chapters(self.chapter, self.plan, self.out, out, course.Design())

    @patch.dict("os.environ", OPENAI_API_KEY="test")
    @patch("b2s_plan.post")
    def test_repair_rejected_response_without_provider_call(self, post):
        args = ["--model", "gpt-4o-mini"]
        consent = self.cli(*args)
        rows = draft.fixture(self.plan["lessons"][0]["source_ids"])
        invalid = [dict(rows[0], notes="[pause]"), *rows[1:]]
        post.return_value = json.dumps({"choices": [{"message": {
            "content": json.dumps({"slides": invalid})}}]})
        with self.assertRaises(SystemExit):
            self.cli(*args, "--consent", consent)
        rejected = draft.load(self.out / "rejected/lecture-001.json")
        self.assertEqual(rejected["response"]["slides"][0]["notes"], "[pause]")
        course.accept_lecture(self.chapter, self.path, self.out, 1,
                              {"slides": rows}, "repair")
        post.assert_called_once()
        self.assertTrue((self.out / "drafts/lecture-001.json").is_file())

    def test_colab_lecture_import_is_bound_to_course_and_validates_locally(self):
        from b2s_colab import lecture_notebook
        from b2s_ollama import brief_request
        self.cli("--fixture")
        dest = self.out / "drafts/lecture-002.json"
        dest.unlink()
        approved, board, data, identity = course.transfer_context(self.chapter, self.path, self.out, 2)
        selection = draft.selection(board, approved, *data)
        notebook = lecture_notebook(selection, identity, 2)
        for entry in notebook["cells"]:
            if entry["cell_type"] == "code":
                compile("".join(entry["source"]), "colab-cell", "exec")
        _, _, _, groups, _ = brief_request(selection)
        response = {key: dict(title=f"Example {chr(65+i)}", body="Explore the idea.",
                              notes=f"Let us examine example {chr(65+i)} together.")
                    for i, key in enumerate(groups)}
        result = dict(schema="book2slides-lecture-1", job="wrong", result=response)
        with self.assertRaisesRegex(ValueError, "another lecture"):
            course.accept_lecture(self.chapter, self.path, self.out, 2, result, "colab")
        result["job"] = identity
        first = self.out / "drafts/lecture-001.json"
        before = first.read_bytes()
        course.accept_lecture(self.chapter, self.path, self.out, 2, result, "colab")
        self.assertEqual(first.read_bytes(), before)
        self.assertTrue(draft.load(dest)["slides"][0]["model"].startswith("ollama/"))

    @patch("b2s_plan.post", side_effect=AssertionError)
    def test_order_isolation(self, post):
        token = self.cli("--fixture")
        self.assertFalse(list(self.out.rglob("*.pptx")))
        self.cli("--fixture", "--approve", token)
        manifest = self.manifest()
        self.assertEqual(manifest["status"], "Published")
        self.assertEqual([r["title"] for r in manifest["lectures"]],
                         [l["title"] for l in self.plan["lessons"]])
        for i, row in enumerate(manifest["lectures"], 1):
            deck = self.out/row["deck"]
            folder = self.out/row["folder"]
            self.assertEqual(deck.name, f"lecture-{i:03}.pptx")
            self.assertEqual(deck.read_bytes(), (folder/"lecture.pptx").read_bytes())
            self.assertEqual(bool(list(folder.glob("*.png"))), i == 1)
            self.assertEqual(set(draft.load(folder/"sources.json")),
                             set(self.plan["lessons"][i-1]["source_ids"]))
            scripts = [r["notes"] for r in draft.load(self.out/row["draft"])["slides"]]
            verify(deck, scripts)
        post.assert_not_called()

    @patch.dict("os.environ", OPENAI_API_KEY="test")
    @patch("b2s_plan.post")
    def test_resume_cloud(self, post):
        calls = []
        def respond(body, token):
            data = json.loads(json.loads(body)["messages"][1]["content"])
            calls.append(data["title"])
            if len(calls) == 2:
                raise KeyboardInterrupt
            ids = [b["id"] for b in data["passages"]]
            rows = draft.fixture(ids)
            return json.dumps({"choices": [{"message": {"content": json.dumps({"slides": rows})}}]})
        post.side_effect = respond
        args = ["--model", "gpt-4o-mini"]
        consent = self.cli(*args)
        with self.assertRaises(SystemExit):
            self.cli(*args, "--minutes", "8", "--consent", consent)
        post.assert_not_called()
        with self.assertRaises(SystemExit) as stopped:
            self.cli(*args, "--consent", consent)
        self.assertEqual(stopped.exception.code, 130)
        path = self.out/"drafts/lecture-001.json"
        before = path.read_bytes()
        with redirect_stdout(StringIO()) as preview:
            course.run([str(self.chapter), str(self.path), str(self.out), *args])
        self.assertIn("1 pending call", preview.getvalue())
        self.assertIn("(cached) · $0.00", preview.getvalue())
        self.assertIn("(pending) · $", preview.getvalue())
        token = self.cli(*args, "--consent", consent)
        self.cli(*args, "--approve", token)
        self.assertEqual(path.read_bytes(), before)
        a, b = [l["title"] for l in self.plan["lessons"]]
        self.assertEqual(calls, [a,b,b])

    @patch.dict("os.environ",{"ANTHROPIC_API_KEY":"test-only"})
    @patch("b2s_claude.post")
    def test_claude_course(self,post):
        from b2s_claude import DEFAULT
        def respond(body,token):
            request = json.loads(body)
            data = json.loads(request["messages"][0]["content"])
            self.assertIn(data["teaching"],request["system"])
            rows = draft.fixture([b["id"] for b in data["passages"]])
            return json.dumps(dict(stop_reason="end_turn",content=[
                dict(type="text",text=json.dumps({"slides":rows}))]))
        post.side_effect = respond
        args = ["--claude",DEFAULT,"--level","graduate","--style","professor"]
        consent = self.cli(*args)
        post.assert_not_called()
        with patch.dict("os.environ",{"ANTHROPIC_API_KEY":""}):
            with self.assertRaises(SystemExit):
                self.cli(*args,"--consent",consent)
        self.assertFalse((self.out/"settings.json").exists())
        post.assert_not_called()
        token = self.cli(*args,"--consent",consent)
        self.cli(*args,"--approve",token)
        self.assertEqual(post.call_count,2)
        self.assertEqual(self.manifest()["status"],"Published")
        self.assertEqual(draft.load(self.out/"settings.json")["model"],"anthropic/"+DEFAULT)
        self.assertNotIn("test-only",(self.out/"settings.json").read_text())

    def test_resume_export(self):
        token = self.cli("--fixture")
        real = course.render
        def interrupt(*args, **kwargs):
            if args[1]["lesson"] == 2:
                raise KeyboardInterrupt
            real(*args, **kwargs)
        with patch("b2s_course.render", side_effect=interrupt), self.assertRaises(SystemExit):
            self.cli("--fixture", "--approve", token)
        self.assertEqual(draft.load(self.out/"progress.json"),
                         {"completed": 1, "total": 2, "phase": "Exporting"})
        first, = self.out.glob("lecture-001/export-*/lecture.pptx")
        self.assertFalse(list(self.out.glob("slidestudio-*")))
        before = first.stat().st_mtime_ns
        with patch("b2s_course.render", wraps=real) as render:
            self.cli("--fixture", "--approve", token)
            self.assertEqual(render.call_count, 1)
        self.assertEqual(first.stat().st_mtime_ns, before)

    def test_edit_reapproval(self):
        token = self.cli("--fixture")
        self.cli("--fixture", "--approve", token)
        old = self.manifest()["lectures"]
        path = self.out/old[1]["draft"]
        obj = draft.load(path)
        obj["slides"][0]["notes"] = "Which value moves out of the window?"
        path.write_text(json.dumps(obj))
        with self.assertRaises(SystemExit):
            self.cli("--fixture", "--approve", token)
        new_token = self.cli("--fixture")
        self.assertNotEqual(token, new_token)
        self.cli("--fixture", "--approve", new_token)
        new = self.manifest()["lectures"]
        self.assertEqual(old[0]["folder"], new[0]["folder"])
        self.assertNotEqual(old[1]["folder"], new[1]["folder"])
        self.assertTrue((self.out/old[1]["deck"]).exists())
        self.assertEqual(draft.load(self.out/f"course-{token}.json")["lectures"], old)

    def test_manual_edits(self):
        token = self.cli("--fixture")
        self.cli("--fixture", "--approve", token)
        path = self.out/self.manifest()["lectures"][0]["folder"]/"lecture.pptx"
        path.write_bytes(b"manual edit")
        with self.assertRaises(SystemExit):
            self.cli("--fixture")
        self.assertEqual(path.read_bytes(), b"manual edit")

    def test_new_plan_or_unrelated_folder(self):
        self.out.mkdir()
        file = self.out/"personal.txt"
        file.write_text("original")
        with self.assertRaises(SystemExit):
            self.cli("--fixture")
        self.assertEqual(file.read_text(), "original")
        self.out = self.root/"new"
        self.cli("--fixture")
        self.chapter.write_text("Changed source")
        with self.assertRaises(SystemExit):
            self.cli("--fixture")

    def test_restyle_preserves_drafts(self):
        original = self.cli("--fixture")
        self.cli("--fixture", "--approve", original)
        prior = self.manifest()
        args = ["--fixture","--theme","signal","--mode","dark","--brand","Physics"]
        with patch("b2s_course.generate",side_effect=AssertionError):
            with self.assertRaises(SystemExit):
                self.cli(*args,"--approve",original)
            token = self.cli(*args)
            self.assertNotEqual(original,token)
            self.assertEqual(self.manifest()["status"],"Review")
            self.cli(*args,"--approve",token)
        current = self.manifest()
        self.assertEqual(current["design"]["theme"],"signal")
        self.assertNotEqual(current["lectures"][0]["deck"],prior["lectures"][0]["deck"])
        self.assertTrue((self.out/prior["lectures"][0]["deck"]).exists())

    @patch("b2s_plan.post",side_effect=AssertionError)
    def test_teaching_consent(self,post):
        args = ["--model","demo","--level","graduate","--style","professor"]
        code = self.cli(*args)
        self.assertNotEqual(code,self.cli(*args,"--questions"))
        with self.assertRaises(SystemExit):
            self.cli(*args,"--worked-example","--consent",code)
        with self.assertRaises(SystemExit):
            self.cli("--fixture","--style","professor")
        post.assert_not_called()
        self.assertFalse((self.out/"settings.json").exists())
