"""Invisible Windows launcher; launch actual Qt runtime with valid stdio."""
from pathlib import Path
import subprocess
import sys


def main():
    if sys.platform != "win32":
        return
    root = Path(__file__).resolve().parent
    python = Path(sys.executable).with_name("python.exe")
    (root / "logs").mkdir(exist_ok=True)
    with (root / "logs" / "desktop.log").open("ab") as log:
        try:
            subprocess.Popen([str(python), "-I", "-m", "b2s_gui"],
                             cwd=root, stdin=subprocess.DEVNULL, stdout=log,
                             stderr=subprocess.STDOUT,
                             creationflags=subprocess.CREATE_NO_WINDOW)
        except OSError as exc:
            log.write(("Book2Slides launch failed: " + str(exc) + "\n").encode("utf-8"))
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, "Could not start Book2Slides. See logs/desktop.log.", "Book2Slides", 0x10)


if __name__ == "__main__":
    main()
