import importlib.util
import os
import unittest
from unittest.mock import patch,Mock
from b2s_plan import Cloud
import b2s_claude as claude
import b2s_price as pricing

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
qt = importlib.util.find_spec("PySide6")
if qt:
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QObject,Signal
    from PySide6.QtNetwork import QNetworkRequest
    from b2s_connection import ConnectionDialog,OPENAI,model_request,report

    class Reply(QObject):
        finished = Signal()
        def __init__(self):
            super().__init__()
            self.abort = Mock()
        def attribute(self,key):
            return 200
        def read(self,size):
            return b'{"data":[{"id":"example"}]}'


@unittest.skipUnless(qt,"Desktop dependencies required")
class KeyChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_provider_boundaries(self):
        for provider,host,header,other in [
                (OPENAI,"api.openai.com",b"Authorization",b"x-api-key"),
                (claude.KEY,"api.anthropic.com",b"x-api-key",b"Authorization")]:
            req = model_request(provider,"key")
            self.assertEqual(req.url().toString(),"https://"+host+"/v1/models")
            self.assertIn(b"key",bytes(req.rawHeader(header.decode())))
            self.assertFalse(req.hasRawHeader(other.decode()))
            self.assertEqual(req.attribute(QNetworkRequest.RedirectPolicyAttribute),QNetworkRequest.ManualRedirectPolicy)
        for provider,key in [(OPENAI,"sk-ant-example"),(claude.KEY,"sk-proj-other"),(OPENAI,"abc\nx")]:
            with self.assertRaises(ValueError):
                model_request(provider,key)

    def test_result(self):
        for code in (0,401,403,429,500,302,200):
            success,message = report(code,b"secret response")
            self.assertFalse(success)
            self.assertNotIn("secret",message)
        self.assertFalse(report(200,b'{"data":[]}')[0])

    def test_success_change_and_timeout(self):
        for provider in [OPENAI,claude.KEY]:
            dialog = ConnectionDialog(None,provider,"existing")
            self.assertTrue(dialog.test.isEnabled())
            first,second = Reply(),Reply()
            with patch.object(dialog.network,"get",side_effect=[first,second]) as get:
                dialog.test.click()
                self.assertFalse(dialog.test.isEnabled())
                first.finished.emit()
                self.assertIn("Connected",dialog.status.text())
                dialog.key.setText("replacement")
                self.assertFalse(dialog.status.text())
                dialog.test.click()
                dialog.timeout()
                second.abort.assert_called_once()
                self.assertIn("timed out",dialog.status.text())
                self.assertTrue(dialog.test.isEnabled())
                self.assertEqual(get.call_count,2)
            dialog.reject()

    def test_cancel(self):
        dialog = ConnectionDialog(None,OPENAI,"")
        self.assertFalse(dialog.test.isEnabled())
        dialog.key.setText("test")
        reply = Reply()
        with patch.object(dialog.network,"get",return_value=reply):
            dialog.start()
            dialog.reject()
            reply.abort.assert_called_once()
            self.assertIsNone(dialog.pending)


class Costs(unittest.TestCase):
    def test_rates(self):
        self.assertAlmostEqual(pricing.cost("anthropic/claude-sonnet-5-5",1000,500),.007)
        self.assertAlmostEqual(pricing.cost("gpt-4o-mini",1000,500),.00045)
        self.assertIsNone(pricing.cost("gpt-unknown",1000,500))
        self.assertEqual(pricing.cost("ollama/local",1000,500),0)
        self.assertIsNone(pricing.cost("gpt-4o",150000,500))

    def test_request_size_and_total(self):
        model = "gpt-4o-mini"
        payload = {"target_words":500,"passages":[{"text":"hello"}]}
        def estimate(prompt):
            return pricing.estimate(model,Cloud(model).request(prompt,payload)[0],payload)
        low,high = estimate("a"),estimate("a"*2500)
        self.assertLess(low.amount,high.amount)
        self.assertEqual(pricing.total([low,high]),pricing.dollars(low.amount+high.amount))
        self.assertIn("unavailable",pricing.total([pricing.Estimate("unknown",20,40)]))
