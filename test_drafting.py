import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from shutil import copytree
from unittest.mock import patch

from pptx import Presentation

import b2s_draft as draft
import b2s_plan as plan


def write(path, obj):
    path.write_text(json.dumps(obj), encoding="utf8")


class Drafting(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        copytree(Path(__file__).parent / "examples", self.root / "examples")
        self.chapter = self.root / "examples/chapter.md"
        self.outline = self.root / "outline.json"
        self.approved = self.root / "approved.json"
        self.board = self.root / "draft.json"
        self.deck = self.root / "deck"
        self.log = io.StringIO()
        with redirect_stdout(self.log):
            plan.run(["plan", str(self.chapter), str(self.outline), "--audience", "Undergraduates"])
            plan.run(["approve", str(self.chapter), str(self.outline), str(self.approved)])
        self.call("draft", self.board, "--fixture", "--minutes", "0.75")
        self.data = draft.load(self.board)
        self.rows = self.data["slides"]

    def call(self, action, *args):
        with redirect_stdout(io.StringIO()) as output, redirect_stderr(self.log):
            draft.run([action, str(self.chapter), str(self.approved), *map(str, args)])
        return output.getvalue()

    def publish(self):
        review = self.root / "review"
        code = self.call("review", self.board, review).split()[-1]
        self.call("publish", self.board, self.deck, "--approve", code)
        return (review / "review.html").read_text()

    def test_generated_text_fit(self):
        for title,body in [("How\ndoes it work?", "A short\nphrase on\nthree lines."),
                           ("A"*39, "B"*105), ("A"*38, "B"*52+"\n"+"C"*52)]:
            row = dict(title=title,body=body,review=[],notes="Keep the script.")
            draft.fit_generated(row,1)
            self.assertTrue(draft.fits_slide(row["title"],row["body"]))
            self.assertEqual(row["notes"],"Keep the script.")
            if title=="A"*39:
                self.assertEqual(len(row["review"]),2)
            else:
                self.assertFalse(row["review"])
                self.assertEqual(row["body"].split(),body.split())
        self.rows[0]["title"] = "A"*39
        write(self.board,self.data)
        with self.assertRaises(SystemExit):
            self.call("review",self.board,self.root/"review")

    @patch("b2s_plan.post", side_effect=AssertionError)
    def test_edit_export(self, post):
        self.rows[0]["notes"] = "What changes as we move forward?\nLet’s try it."
        self.rows[0]["review"] = ["<script>review only</script>"]
        write(self.board, self.data)
        page = self.publish()
        self.assertIn("&lt;script&gt;", page)
        self.assertIn("data:image/png", page)
        self.assertIn("m = (2 + 8 + 5) / 3 = 5", page)
        scripts = [r["notes"] for r in self.rows]
        deck = Presentation(self.deck / "lecture.pptx")
        self.assertEqual([s.notes_slide.notes_text_frame.text for s in deck.slides], scripts)
        md = (self.deck / "speaker-notes.md").read_text()
        self.assertEqual(md, "".join(f"## Slide {i}\n\n{s}\n\n" for i, s in enumerate(scripts, 1)).rstrip()+"\n")
        self.assertEqual(draft.load(self.deck / "storyboard.json")["status"], "approved")
        post.assert_not_called()

    def test_lock_and_replace(self):
        self.rows[0]["locked"] = True
        self.rows[0]["notes"] = "Preserve my opening."
        self.rows[1]["notes"] = "Replace this line."
        write(self.board, self.data)
        dest = self.root / "new.json"
        with self.assertRaises(SystemExit):
            self.call("regenerate", self.board, dest, "--fixture", "--slide", "s1")
        self.call("regenerate", self.board, dest, "--fixture", "--slide", "s2")
        result = draft.load(dest)["slides"]
        self.assertEqual(result[::2], self.rows[::2])
        self.assertNotEqual(result[1], self.rows[1])
        self.assertEqual(draft.load(self.board), self.data)

    def test_stale(self):
        code = self.call("review", self.board, self.root / "review").split()[-1]
        self.rows[0]["notes"] = "An edit after review."
        write(self.board, self.data)
        with self.assertRaises(SystemExit):
            self.call("publish", self.board, self.deck, "--approve", code)
        self.assertFalse(self.deck.exists())
        self.chapter.write_text("Changed source")
        with self.assertRaises(SystemExit):
            self.call("draft", self.deck, "--fixture")

    def test_unapproved(self):
        self.approved = self.outline
        with self.assertRaises(SystemExit):
            self.call("draft", self.deck, "--fixture")
        obj = draft.load(self.approved)
        obj["status"] = "approved"
        write(self.approved, obj)
        with self.assertRaises(SystemExit):
            self.call("draft", self.deck, "--fixture")

    @patch("b2s_plan.post", side_effect=AssertionError)
    def test_selected_lesson_only(self, post):
        self.chapter = self.chapter.with_name("sections.md")
        self.approved = self.root / "two.json"
        outline = self.root / "two-draft.json"
        with redirect_stdout(self.log):
            plan.run(["plan", str(self.chapter), str(outline), "--audience", "Students"])
            plan.run(["approve", str(self.chapter), str(outline), str(self.approved)])
        preview = self.call("draft", self.deck, "--model", "test", "--lesson", "2")
        self.assertIn("print(sum", preview)
        self.assertNotIn("highlighted samples", preview)
        self.assertNotIn("window.png", preview)
        post.assert_not_called()

    @patch.dict(os.environ, OPENAI_API_KEY="dummy")
    @patch("b2s_plan.post")
    def test_cloud(self, post):
        dest = self.root / "cloud.json"
        args = ["draft", dest, "--model", "test"]
        preview = self.call(*args)
        code = preview.split()[-1]
        post.assert_not_called()
        with self.assertRaises(SystemExit):
            self.call(*args, "--minutes", "10", "--consent", code)
        post.assert_not_called()
        rows = [{k: r[k] for k in draft.FIELDS} for r in self.rows]

        def respond(value):
            post.return_value = json.dumps({"choices": [{"message": {"content": json.dumps(value)}}]})

        for bad in (None, {}, {"slides": []}, {"slides": self.rows}):
            respond(bad)
            with self.assertRaises(SystemExit):
                self.call(*args, "--consent", code)
            self.assertFalse(dest.exists())
        for key, value in [("notes", " "), ("notes", "$x$"), ("notes", rows[1]["notes"]),
                           ("source_ids", ["unknown"]), ("visual", "../other.png"),
                           ("body", "A longer sentence about the average. "*5+"999."),
                           ("body", "The average is 999."), ("notes", "[pause]")]:
            respond({"slides": [dict(rows[0], **{key: value}), *rows[1:]]})
            with self.assertRaises(SystemExit):
                self.call(*args, "--consent", code)
            self.assertFalse(dest.exists())
        spoken = rows[0]["notes"]
        respond({"slides": [dict(rows[0], notes="  **" + spoken + "**  "), *rows[1:]]})
        self.call(*args, "--consent", code)
        body = post.call_args.args[0]
        self.assertNotIn(b"dummy", body)
        self.assertNotIn(b"PNG", body)
        self.assertIn(b"Undergraduates", body)
        self.assertEqual(draft.load(dest)["slides"][0]["model"], "test")
        self.assertEqual(draft.load(dest)["slides"][0]["notes"], spoken)
        new = self.root / "revised.json"
        args = ["regenerate", dest, new, "--model", "test", "--slide", "s2"]
        code = self.call(*args).split()[-1]
        respond({"slides": [dict(rows[1], notes="Which samples do you see?")]})
        self.call(*args, "--consent", code)
        self.assertEqual(draft.load(new)["slides"][1]["notes"], "Which samples do you see?")
        self.assertNotIn(rows[0]["notes"].encode(), post.call_args.args[0])

    @unittest.skipUnless(os.getenv("TEST_SLIDESTUDIO"), "Optional SlideStudio checkout")
    def test_worker(self):
        from slidestudio.tools import deck
        self.publish()
        work = self.root / "import"
        work.mkdir()
        deck(work, self.deck / "lecture.pptx", editable=True)
        imported = draft.load(work / "manifest.json")["slides"]
        self.assertEqual([s["notes"] for s in imported], [r["notes"] for r in self.rows])

    @patch("b2s_plan.post",side_effect=AssertionError)
    def test_guided_revision_consent(self,post):
        self.rows[0]["model"]="demo"
        self.rows[0]["notes"]="Short explanation."
        write(self.board,self.data)
        args=["regenerate",self.board,self.deck,"--slide","s1","--model","demo"]
        plain = self.call(*args).split()[-1]
        guided = self.call(*args,"--improve")
        self.assertIn("revision_goals",guided)
        self.assertNotEqual(plain,guided.split()[-1])
        with self.assertRaises(SystemExit):
            self.call(*args,"--improve","--consent",plain)
        self.rows[0]["locked"]=True
        write(self.board,self.data)
        with self.assertRaises(SystemExit):
            self.call(*args,"--improve")
        post.assert_not_called()
        self.assertFalse(self.deck.exists())
