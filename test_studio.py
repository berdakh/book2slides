"""Lecture editing, undo history and provider boundaries."""
import unittest
from unittest.mock import patch
from b2s_edit import Session, rewrite
from b2s_figures import settings


class EditTests(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(id=f"s{i}",model="offline-fixture",prompt_version="v",locked=False,
                          source_ids=[str(i)],title=str(i)) for i in range(1,4)]
        self.s = Session(self.rows)
        self.job = dict(model="ollama/local",field="notes",selected="The average.",action="Clarify",
                        sources=["A moving average."],other="unrelated notes")

    def test_move_copy_history(self):
        s = self.s
        s.move(0,2)
        self.assertEqual([r["id"] for r in s.rows],["s1","s2","s3"])
        self.assertEqual(s.current["title"],"1")
        s.insert(True)
        s.current["source_ids"].append("2")
        self.assertEqual(s.rows[2]["source_ids"],["1"])
        s.undo()
        s.undo()
        self.assertEqual(self.rows,s.rows)
        s.undo(True)
        s.insert()
        self.assertFalse(s.future)
        self.assertFalse(s.current["title"])
        self.assertEqual(len(self.rows),3)

    def test_delete_limits(self):
        self.s.current["locked"] = True
        with self.assertRaises(ValueError):
            self.s.delete()
        self.s.index = 1
        self.s.delete()
        with self.assertRaises(ValueError):
            self.s.delete()

    def test_manual_equation_review(self):
        from b2s_quality import audit
        row = dict(id="s1",title="Sum",body="Add the samples.",notes="Add the samples.",
                   source_ids=["a"],visual=None,locked=False,equation_edit="2+3=5")
        report = audit(dict(slides=[row],target_words=20),{"a":{"text":"Add the samples."}},140)
        self.assertIn("Equation",[f["kind"] for f in report["slides"][0]["flags"]])

    def test_position(self):
        self.assertEqual(settings({})["x"],50)
        for value in (101,-1,True,"1"):
            with self.assertRaises(ValueError):
                settings({"y":value})

    def test_rewrite(self):
        with patch("b2s_ollama.chat",return_value={"replacement":"A moving average."}) as chat:
            self.assertEqual(rewrite(self.job)["replacement"],"A moving average.")
            self.assertNotIn("unrelated",str(chat.call_args))
            with self.assertRaises(ValueError):
                rewrite(dict(self.job,action="Shorten"))
            chat.return_value = {"replacement":""}
            with self.assertRaises(ValueError):
                rewrite(self.job)

    def test_cloud_preview(self):
        self.job["model"] = "test-cloud"
        with patch("b2s_plan.post") as post:
            preview = rewrite(self.job)
            self.assertEqual(set(preview["preview"]),{"field","selected","sources"})
            self.job["selected"] = "Changed"
            with self.assertRaisesRegex(ValueError,"Request changed"):
                rewrite(self.job,preview["code"])
            post.assert_not_called()
