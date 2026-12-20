"""Portable regression tests; real locking uses the native OS in subprocesses."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from b2s_course import course_lock
from b2s_windows_credentials import dispatch, SERVICE
from b2s_layout import font, ImageFont


class Vault:
    def __init__(self):
        self.items = {}
    def get_password(self, service, user):
        return self.items.get((service, user))
    def set_password(self, service, user, value):
        self.items[service, user] = value
    def delete_password(self, service, user):
        del self.items[service, user]


class WindowsPortTests(unittest.TestCase):
    def test_lock_released_and_competing_process_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = """
import sys
from pathlib import Path
from b2s_course import course_lock
try:
    with course_lock(Path(sys.argv[1])):
        pass
except OSError:
    sys.exit(3)
"""
            def compete():
                return subprocess.run([sys.executable, "-c", script, str(root)],
                                      capture_output=True, timeout=30)
            with course_lock(root):
                blocked = compete()
                self.assertEqual(blocked.returncode, 3, blocked.stderr)
            released = compete()
            self.assertEqual(released.returncode, 0, released.stderr)
            with self.assertRaises(RuntimeError):
                with course_lock(root):
                    raise RuntimeError("forced failure")
            self.assertEqual(compete().returncode, 0)

    def test_credential_dispatch_no_output_on_store_or_clear(self):
        vault = Vault()
        claude = "ANTHROPIC_API_KEY"
        openai = "OPENAI_API_KEY"
        self.assertEqual(dispatch(vault, "lookup", claude), "")
        self.assertEqual(dispatch(vault, "store", claude, "unit-test-token"), "")
        self.assertEqual(vault.items[SERVICE, claude], "unit-test-token")
        self.assertEqual(dispatch(vault, "lookup", claude), "unit-test-token")
        self.assertEqual(dispatch(vault, "lookup", openai), "")
        self.assertEqual(dispatch(vault, "clear", claude), "")
        self.assertEqual(dispatch(vault, "clear", claude), "")
        self.assertEqual(dispatch(vault, "lookup", claude), "")
        for invalid in ("", "space here", "newline\n"):
            with self.assertRaises(ValueError):
                dispatch(vault, "store", claude, invalid)
        with self.assertRaises(ValueError):
            dispatch(vault, "store", "unknown", "unit-test-token")

    def test_fonts_from_matplotlib_data_if_os_fonts_missing(self):
        original = ImageFont.truetype
        def load(path, *args, **kwargs):
            if not Path(path).is_absolute():
                raise OSError("not installed")
            return original(path, *args, **kwargs)
        font.cache_clear()
        self.addCleanup(font.cache_clear)
        with patch.object(ImageFont, "truetype", side_effect=load):
            for bold in (False, True):
                for serif in (False, True):
                    self.assertTrue(font(bold, serif).getbbox("Attention"))


if __name__ == "__main__":
    unittest.main()
