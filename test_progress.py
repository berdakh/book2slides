import io
import os
from pathlib import Path
import tempfile
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch

import b2s_ollama as ollama
import b2s_progress as progress


class Diagnostics(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ,XDG_STATE_HOME=folder.name,B2S_PROGRESS="1")
        env.start()
        self.addCleanup(env.stop)

    def test_stream(self):
        def send(route,payload,timeout,progress):
            self.assertTrue(payload["stream"])
            progress(dict(message=dict(content='{"answer":')))
            last = dict(message=dict(content="42}"),done=True)
            progress(last)
            return last
        log = io.StringIO()
        with patch.object(ollama,"verify"),patch.object(ollama,"request",side_effect=send),redirect_stderr(log):
            self.assertEqual(ollama.chat("demo:3b","private prompt","private book",{}),{"answer":42})
        self.assertIn('"write"',log.getvalue())
        self.assertNotIn("private",log.getvalue())
        self.assertNotIn("answer",log.getvalue())

    def test_interrupted(self):
        with patch("http.client.HTTPConnection") as http:
            response = http.return_value.getresponse.return_value
            response.status = 200
            response.readline.side_effect = [b'{"done":false}\n',b""]
            with self.assertRaisesRegex(ValueError,"Incomplete Ollama"):
                ollama.request("chat",{"stream":True},progress=lambda event:None)

    def test_diagnostics(self):
        run = progress.Run(["plan",Path("/private/book.pdf"),"--audience","private students",
                            "--ollama","qwen2.5:3b","--section","pages:1-4"])
        run.advance("wait")
        run.finish("Failed · "+progress.safe_error("Ollama HTTP 500 private chapter text /home/user sk-secret"))
        report = run.path.read_text()
        self.assertIn("HTTP 500",report)
        self.assertIn("pages:1-4",report)
        self.assertIn("qwen2.5:3b",report)
        self.assertNotIn("private",report)
        self.assertNotIn("sk-secret",report)
        self.assertNotIn("/home",report)
        self.assertEqual(run.path.stat().st_mode & 0o777,0o600)
        self.assertLess(run.percent,100)

    @patch("b2s_progress.time.monotonic")
    def test_eta(self,clock):
        clock.return_value = 0
        run = progress.Run(["plan"])
        run.advance("wait")
        self.assertIsNone(run.eta)
        run.advance("write",1,400)
        clock.return_value = 5
        run.advance("write",200,400)
        self.assertIn("~00:05",run.display())
        clock.return_value = 30
        self.assertIn("No update",run.display())
        run.advance("write",800,400)
        self.assertLess(run.percent,100)
        run.finish("Completed")
        self.assertEqual(run.percent,100)

    def test_course(self):
        run = progress.Run(["course","--approve","digest"])
        values = []
        for phase in ("Drafting","Rendering reviews","Exporting"):
            for i in range(3):
                run.advance(phase,i,2)
                values.append(run.percent)
        self.assertEqual(values,sorted(values))
        self.assertLess(values[-1],100)
        run.finish("Stopped by user")
        self.assertNotEqual(run.percent,100)
