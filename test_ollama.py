"""Offline regression tests for the loopback transport and course flow."""
from contextlib import redirect_stdout,redirect_stderr
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import b2s_course as course
import b2s_draft as draft
import b2s_ollama as local
import b2s_plan as plan


class LocalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = Path(__file__).parent/"examples/chapter.md"
        self.calls = []
        self.remote = False
        self.result = None
        owner = self
        class Server(BaseHTTPRequestHandler):
            def log_message(self,*args):
                pass
            def handle_request(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length",0))) or "{}")
                owner.calls.append((self.command,self.path,body,self.headers.get("Authorization")))
                if self.path=="/api/tags":
                    response = dict(models=[{"name":"demo:3b"},{"name":"skip:cloud"}])
                elif self.path=="/api/show":
                    response = {"remote_host":"https://example.invalid"} if owner.remote else {"capabilities":["completion"]}
                elif self.path=="/api/chat":
                    response = dict(done=True,message=dict(content=json.dumps(owner.result)))
                elif self.path=="/api/pull":
                    response = dict(status="success")
                else:
                    response = {}
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(response).encode()+b"\n")
            do_GET = do_POST = do_DELETE = handle_request
        server = ThreadingHTTPServer(("127.0.0.1",0),Server)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        for mock in (patch.object(local,"PORT",server.server_port),
                     patch("b2s_plan.post",side_effect=AssertionError("cloud fallback")),
                     patch("b2s_layout.shutil.which",return_value=None)):
            mock.start()
            self.addCleanup(mock.stop)

    def cli(self,func,*args):
        with redirect_stdout(io.StringIO()) as out,redirect_stderr(io.StringIO()):
            func(list(map(str,args)))
        return out.getvalue().strip()

    def test_management(self):
        self.assertEqual([x["name"] for x in local.installed()],["demo:3b"])
        self.result = dict(answer=5)
        self.assertIn("passed",self.cli(local.run,"test","demo:3b"))
        self.assertNotIn("moving average",str(self.calls))
        self.cli(local.run,"pull","demo:3b")
        with self.assertRaises(SystemExit):
            self.cli(local.run,"remove","demo:3b")
        self.assertEqual(self.calls[-1][1],"/api/pull")
        self.cli(local.run,"remove","demo:3b","--yes")
        self.assertEqual(self.calls[-1][:2],("DELETE","/api/delete"))

    def test_remote_and_missing(self):
        for tag in ["unknown","http://server/model","demo:cloud","abc-cloud","../m",""]:
            with self.assertRaises(ValueError):
                local.verify(tag)
        self.remote = True
        with self.assertRaisesRegex(ValueError,"Remote"):
            local.chat("demo:3b","system","private textbook",{})
        self.assertNotIn("private textbook",str(self.calls))

    def test_invalid(self):
        for args in [("--model","other","--ollama","demo:3b"),("--ollama","demo:3b","--consent","x")]:
            with self.assertRaises(SystemExit):
                self.cli(plan.run,"plan",self.source,self.root/"plan","--audience","Students",*args)
        with self.assertRaisesRegex(ValueError,"fewer pages"):
            local.generate("ollama/demo:3b","prompt",{"passages":["x"*18001]})
        self.assertFalse(self.calls)
        with self.assertRaisesRegex(ValueError,"JSON"):
            local.chat("demo:3b","system","test",{})

    def test_omitted_pdf_passages(self):
        from b2s_reader import Block
        from dataclasses import asdict
        blocks = [Block(f"block-{i}", "test.pdf", i//2+1, i//2+1,
                        "PDFPage" if i%2 else "Header", "Memory", level=1-i%2)
                  for i in range(28)]
        def lesson(ids):
            return dict(title="Memory",objectives=["Explain memory"],review=[],
                        prerequisites=[],source_ids=ids)
        self.result = dict(lessons=[lesson(["p2","p2","p13"]),lesson(["p16","p27"])])
        outline,approved = self.root/"plan",self.root/"approved"
        with patch.object(plan,"scoped",return_value=blocks):
            log = self.cli(plan.run,"plan",self.source,outline,"--audience","Students",
                           "--ollama","demo:3b","--pages","1-14")
            self.assertIn("automatically assigned",log)
            data = draft.load(outline)
            self.assertEqual(data["sources"],[asdict(b) for b in blocks])
            a,b = data["lessons"]
            self.assertEqual(a["source_ids"],[x.id for x in blocks[:14]])
            self.assertEqual(b["source_ids"],[x.id for x in blocks[14:]])
            self.assertEqual(len(a["restored_ids"])+len(b["restored_ids"]),24)
            original = outline.read_text()
            b["source_ids"].pop()
            outline.write_text(json.dumps(data))
            with self.assertRaises(SystemExit):
                self.cli(plan.run,"approve",self.source,outline,approved)
            outline.write_text(original)
            self.cli(plan.run,"approve",self.source,outline,approved)
        self.assertNotIn("restored_ids",draft.load(approved)["lessons"][0])
        calls = [body for _,path,body,_ in self.calls if path=="/api/chat"]
        self.assertEqual(len(calls),1)
        request = json.loads(calls[0]["messages"][1]["content"])
        self.assertEqual(request["passages"][-1]["id"],"p28")

    def test_resume_after_long_slide(self):
        chapter = self.source.parent/"course.md"
        outline,approved = self.root/"plan",self.root/"approved"
        self.cli(plan.run,"plan",chapter,outline,"--audience","Students")
        self.cli(plan.run,"approve",chapter,outline,approved)
        args = [chapter,approved,self.root/"course","--ollama","demo:3b","--minutes","0.5"]
        normal = dict(title="Moving average",body="A window moves.",notes="Which samples are in the window?")
        closing = dict(title="Check",body="Compare values.",notes="How do the values change?")
        first = dict(slide_1=normal,slide_2=closing)
        with patch.object(local,"chat",side_effect=[first,KeyboardInterrupt]):
            with self.assertRaises(SystemExit):
                self.cli(course.run,*args)
        drafts = self.root/"course"/"drafts"
        saved = (drafts/"lecture-001.json").read_bytes()
        self.assertFalse((drafts/"lecture-002.json").exists())
        title = "What changes when the moving average window shifts forward?"
        body = "An expanding moving average window includes additional measurements from the input signal over time."
        self.assertLessEqual(len(body),104)
        self.result = dict(slide_1=dict(normal,title=title,body=body),slide_2=closing)
        token = self.cli(course.run,*args).split()[-1]
        self.assertEqual(saved,(drafts/"lecture-001.json").read_bytes())
        slide = draft.load(drafts/"lecture-002.json")["slides"][0]
        self.assertTrue(draft.fits_slide(slide["title"],slide["body"]))
        self.assertIn(title," ".join(slide["review"]))
        self.assertIn(body," ".join(slide["review"]))
        self.assertEqual(normal["notes"],slide["notes"])
        self.cli(course.run,*args,"--approve",token)
        self.assertEqual(sum(route=="/api/chat" for _,route,_,_ in self.calls),1)
        self.assertEqual(draft.load(self.root/"course/course.json")["status"],"Published")

    def test_pipeline(self):
        from b2s_reader import read
        blocks = read(self.source)
        self.result = plan.Offline().outline(blocks,"Students",None)
        outline = self.root/"plan"
        approved = self.root/"approved"
        opts = ["--ollama","demo:3b"]
        self.cli(plan.run,"plan",self.source,outline,"--audience","Students",*opts)
        self.cli(plan.run,"approve",self.source,outline,approved)
        self.assertEqual(draft.load(approved)["model"],"ollama/demo:3b")
        rows = {"slide_1":dict(title="Moving averages",body="A window moves forward.",notes="What does the window contain?"),
                "slide_2":dict(title="Calculate the mean",body="Compare successive windows.",notes="Does the mean change?")}
        self.result = rows
        self.cli(draft.run,"draft",self.source,approved,self.root/"deck",*opts)
        self.result = {"slide_1":rows["slide_2"]}
        self.cli(draft.run,"regenerate",self.source,approved,self.root/"deck",self.root/"next","--slide","s2",*opts)
        self.assertEqual(draft.load(self.root/"next")["slides"][1]["model"],"ollama/demo:3b")
        self.result = rows
        args = [self.source,approved,self.root/"course",*opts]
        token = self.cli(course.run,*args).split()[-1]
        before = len(self.calls)
        self.cli(course.run,*args,"--approve",token)
        self.assertEqual(len(self.calls),before)
        self.assertEqual(draft.load(self.root/"course/course.json")["status"],"Published")
        self.assertTrue(all(auth is None for _,_,_,auth in self.calls))
        self.assertEqual(sum(route=="/api/chat" for _,route,_,_ in self.calls),4)

    def test_scoped_narration(self):
        passages = [dict(id="p",text="A short passage.")]
        selection = dict(passages=passages,visuals={"p-fig0":dict(source="p")},target_words=60)
        row = dict(title="Question",body="A short summary",notes="How does this work?")
        self.result = {"slide_1":row,"slide_2":dict(row,title="Answer",notes="Let's look closer.")}
        rows = local.generate("ollama/demo:3b","",selection)["slides"]
        self.assertIsNone(rows[0]["visual"])
        self.assertEqual(rows[1]["visual"],"p-fig0")
        self.assertEqual(rows[1]["source_ids"],["p"])
        self.result = {"slide_1":row}
        with self.assertRaisesRegex(ValueError,"Incomplete"):
            local.generate("ollama/demo:3b","",selection)

    def test_no_service(self):
        with patch("b2s_ollama.http.client.HTTPConnection",return_value=Mock()) as conn:
            conn.return_value.request.side_effect = ConnectionRefusedError()
            with self.assertRaisesRegex(ValueError,"ollama serve"):
                local.installed()
            conn.return_value.close.assert_called_once()

    def test_caption_context(self):
        passages = [dict(id=str(n),text=t) for n,t in enumerate(
            ["Introduction","Explanation","![Three values](window.png)","The mean is 5.","Summary"])]
        selection = dict(passages=passages,visuals={"2-fig0":dict(source="2")},target_words=102)
        self.result = {f"slide_{n}":dict(title="A title",body="A short point",notes="Read this.")
                       for n in range(1,4)}
        rows = local.generate("ollama/demo:3b","",selection)["slides"]
        self.assertEqual(rows[1]["source_ids"],["2","3"])
        payload = json.loads(self.calls[-1][2]["messages"][-1]["content"])
        self.assertEqual(payload["slide_2"],["Three values","The mean is 5."])
