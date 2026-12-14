import json
import os
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

import b2s_claude as claude
import b2s_edit
import b2s_science
from b2s_plan import Cloud

MODEL = claude.PREFIX+claude.DEFAULT


def reply(data):
    return json.dumps(dict(stop_reason="end_turn",content=[dict(type="text",text=json.dumps(data))]))


class ClaudeTests(unittest.TestCase):
    def test_http(self):
        with patch("b2s_claude.http.client.HTTPSConnection") as transport:
            conn = transport.return_value
            conn.getresponse.return_value.status = 200
            conn.getresponse.return_value.read.return_value = b"response"
            self.assertEqual(claude.post(b"request","example-key"),b"response")
            self.assertEqual(transport.call_args.args[0],"api.anthropic.com")
            method,path,body,headers = conn.request.call_args.args
            self.assertEqual((method,path,body),("POST","/v1/messages",b"request"))
            self.assertEqual(headers["x-api-key"],"example-key")
            self.assertEqual(headers["anthropic-version"],claude.VERSION)
            conn.getresponse.return_value.status = 401
            with self.assertRaisesRegex(ValueError,"401"):
                claude.post(b"x","example-key")
            self.assertEqual(conn.close.call_count,2)

    @patch("b2s_plan.post",side_effect=AssertionError)
    @patch("b2s_claude.post")
    def test_confirmation(self,send,openai):
        cloud = Cloud(MODEL)
        data = {"title":"Signal"}
        body,code = cloud.request("Teach",data)
        payload = json.loads(body)
        self.assertEqual(payload["model"],claude.DEFAULT)
        self.assertIn("Teach",payload["system"])
        self.assertEqual(json.loads(payload["messages"][0]["content"]),data)
        self.assertNotIn("response_format",payload)
        with patch.dict(os.environ,{"OPENAI_API_KEY":"not-for-claude"},clear=True):
            with redirect_stdout(StringIO()) as preview:
                self.assertIsNone(cloud.generate("Teach",data,None))
            self.assertIn("https://api.anthropic.com/v1/messages",preview.getvalue())
            self.assertNotIn("not-for-claude",preview.getvalue())
            with self.assertRaisesRegex(ValueError,"ANTHROPIC_API_KEY"):
                cloud.generate("Teach",data,code)
            os.environ[claude.KEY]="secret-value"
            for other,prompt,selection in [(cloud,"Teach",{}),(cloud,"Change",data),
                                           (Cloud("anthropic/claude-other"),"Teach",data)]:
                with self.assertRaisesRegex(ValueError,"Request changed"):
                    other.generate(prompt,selection,code)
            send.assert_not_called()
            send.return_value = reply({"lessons":[]})
            self.assertEqual(cloud.generate("Teach",data,code),{"lessons":[]})
            send.assert_called_once_with(body,"secret-value")
            openai.assert_not_called()

    def test_invalid(self):
        for v in ["", "gpt-example","sk-ant-test","claude-abc\nxyz"]:
            with self.assertRaises(ValueError):
                claude.model_id(v)
        for raw in [b"bad",reply([]),reply({}).replace("end_turn","max_tokens"),
                    reply({}).replace("end_turn","refusal")]:
            with self.assertRaises(ValueError):
                claude.parse(raw)

    @patch.dict(os.environ,{claude.KEY:"test-only"})
    @patch("b2s_claude.post")
    def test_rewrite_and_diagram(self,send):
        job = dict(field="notes",model=MODEL,action="Clarify",selected="input",sources=["Input signal."])
        code = b2s_edit.rewrite(job)["code"]
        send.assert_not_called()
        send.return_value = reply({"replacement":"The input signal."})
        self.assertEqual(b2s_edit.rewrite(job,code)["replacement"],"The input signal.")
        job = dict(kind="flow",model=MODEL,title="Pipeline",sources=["Input → Filter → Output"])
        code = b2s_science.suggest(job)["code"]
        self.assertEqual(send.call_count,1)
        send.return_value = reply(dict(labels=["Input","Filter","Output"],note="Filter the input."))
        self.assertEqual(b2s_science.suggest(job,code)["science"]["values"][1],"Filter")
