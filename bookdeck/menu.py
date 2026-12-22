"""The entry in the Linux applications menu. Its name matches the window's, so the dock shows the right icon."""
import os
from pathlib import Path
import shutil
import sys

NAME = "bookdeck"
ICON = Path(__file__).with_name("icon.svg")

ENTRY = """[Desktop Entry]
Type=Application
Name=Book2Slides
Comment=Turn a textbook chapter or old slides into a lecture
Exec=env {path} {python} -m bookdeck.window
Path={home}
Icon={icon}
StartupWMClass={name}
Terminal=false
Categories=Education;
"""


def quoted(text):
    """An argument of an Exec line."""
    for char in '\\"`$':
        text = text.replace(char, "\\"+char)
    return '"'+text.replace("\\", "\\\\").replace("%", "%%")+'"'


def install():
    """Add or refresh the menu entry. A desktop starts programs with a short PATH, so the present one is kept to find Claude Code."""
    if not sys.platform.startswith("linux"):
        raise ValueError("The applications menu entry is only for Linux.")
    share = Path(os.environ.get("XDG_DATA_HOME") or Path.home()/".local/share")
    icon, entry = share/"icons"/f"{NAME}.svg", share/"applications"/f"{NAME}.desktop"
    for path in (icon, entry):
        path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ICON, icon)
    entry.write_text(ENTRY.format(path=quoted("PATH="+os.environ.get("PATH", "")), python=quoted(sys.executable), home=Path.home(), icon=icon, name=NAME),
                     encoding="utf8")
    return entry
