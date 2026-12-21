"""Exercise long outlines, text-only lessons and desktop key storage without real secrets."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import json
import os
import tempfile
import unittest
from unittest.mock import patch

import b2s_claude as claude
import b2s_plan as plan
from b2s_reader import read,Block
from test_claude import reply,MODEL


class LongPlans(unittest.TestCase):
    def setUp(self):
        self.blocks=[Block(f"block{i}","book.pdf",i,i,"Plain","A passage.") for i in range(110)]
        self.cloud=plan.Cloud(MODEL)
        with redirect_stdout(StringIO()) as out:
            self.cloud.outline(self.blocks,"Students",None)
        self.preview=out.getvalue()
        self.code=self.preview.split()[-1]

    @patch.dict(os.environ,{claude.KEY:"dummy"})
    @patch("b2s_claude.post")
    def test_long_plan(self,send):
        self.assertIn("5 outline requests",self.preview)
        with self.assertRaisesRegex(ValueError,"changed"):
            self.cloud.outline(self.blocks,"Teachers",self.code)
        send.assert_not_called()
        def answer(body,token):
            passages=json.loads(json.loads(body)["messages"][0]["content"])["passages"]
            self.assertLessEqual(len(passages),24)
            return reply(dict(lessons=[dict(title="Topic",prerequisites=[],review=[],
                objectives=["Explain"],source_ids=[p["id"] for p in passages])]))
        send.side_effect=answer
        lessons=plan.validate(self.cloud.outline(self.blocks,"Students",self.code),self.blocks,135)
        self.assertEqual(send.call_count,5)
        self.assertEqual([i for row in lessons for i in row["source_ids"]],[b.id for b in self.blocks])

    @patch.dict(os.environ,{claude.KEY:"dummy"})
    @patch("b2s_claude.post")
    def test_no_retry_on_truncation(self,send):
        send.return_value=json.dumps(dict(stop_reason="max_tokens",content=[]))
        with self.assertRaisesRegex(ValueError,"batch 1/5.*output token limit"):
            self.cloud.outline(self.blocks,"Students",self.code)
        self.assertEqual(send.call_count,1)

    def test_plain_text(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"notes.txt"
            path.write_text("A paragraph.\nSecond line.\n\n![Do not load](absent.png)")
            a,b=read(path)
            self.assertEqual((a.start,a.end,b.start),(1,2,4))
            self.assertFalse(b.figures)


os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
try:
    import b2s_connection as conn
    import b2s_gui as gui
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QTimer
    from PySide6.QtTest import QTest
    from shiboken6 import isValid
except ImportError:
    gui=None


@unittest.skipUnless(gui and os.name=="posix","Linux desktop")
class Keys(unittest.TestCase):
    def wait(self,condition):
        for _ in range(300):
            if condition():
                return
            QTest.qWait(10)
        self.fail("Keyring operation did not complete")

    def test_restart_update_clear(self):
        app=QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ,{k:"" for k in conn.PROVIDERS}):
            tool=Path(folder)/"secret-tool"
            # Simulated keyring for dummy values only. No access to the real login keyring.
            tool.write_text("""#!/usr/bin/env python3
import sys, pathlib
assert 'dummy-' not in ' '.join(sys.argv)
f=pathlib.Path(__file__).parent/sys.argv[-1]
if sys.argv[1]=='lookup':
    if not f.exists(): sys.exit(1)
    print(f.read_text())
elif sys.argv[1]=='store':
    f.write_text(sys.stdin.read())
elif sys.argv[1]=='clear':
    f.unlink()
""")
            tool.chmod(0o700)
            def launch():
                w=gui.create_desktop_window()
                w.confirm_on_close=False
                self.addCleanup(lambda: w.close() if isValid(w) else None)
                w.restore_keys()
                self.wait(lambda:not w.loading_keys)
                return w
            def click(value):
                d=app.activeModalWidget()
                if value:
                    d.key.setText(value)
                    d.save.click()
                else:
                    d.clear.click()
                QTimer.singleShot(3000,d.reject)
            with patch.object(conn,"SECRET_TOOL",str(tool)):
                w=launch()
                for k in conn.PROVIDERS:
                    QTimer.singleShot(10,lambda k=k:click("dummy-"+k))
                    w.configure_api(k)
                    self.assertIn(k,w.saved_keys)
                w.close()
                w=launch()
                self.assertEqual(w.keys,{k:"dummy-"+k for k in conn.PROVIDERS})
                QTimer.singleShot(10,lambda:click("dummy-replaced"))
                w.configure_api(conn.OPENAI)
                QTimer.singleShot(10,lambda:click(None))
                w.configure_api(claude.KEY)
                w.close()
                w=launch()
                self.assertEqual(w.keys,{conn.OPENAI:"dummy-replaced",claude.KEY:""})

    def test_unavailable(self):
        app=QApplication.instance() or QApplication([])
        with patch.object(conn,"SECRET_TOOL","/nonexistent/book2slides"):
            d=conn.ConnectionDialog(None,conn.OPENAI,"")
            d.key.setText("dummy-key")
            d.save.click()
            self.wait(lambda:not d.saving)
            self.assertEqual(d.result(),0)
            self.assertTrue(d.use.isEnabled())
            self.assertNotIn("dummy-key",d.status.text())
            d.reject()
