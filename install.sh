#!/usr/bin/env bash
# Install from the checkout, keeping Python packages and any Pandoc fallback local.
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: ./install.sh [--no-launch] [--skip-apt] [--with-video] [--with-markdown] [--with-launcher]
  --no-launch  Install and check the app without opening a desktop window.
  --skip-apt   Use existing Linux dependencies without running sudo or apt.
  --with-video Install standalone Kokoro narration and FFmpeg support.
  --with-markdown  Install Pandoc and Beamer/TeX dependencies (Quarto installed separately).
  --with-launcher  Add Book2Slides to the Linux Applications menu.
  --help       Show this message.
Set BOOK2SLIDES_PYTHON to choose a Python 3.10+ executable for a new environment.
EOF
}
fail() { printf 'Book2Slides installation failed. %s\n' "$*" >&2; exit 1; }

launch=yes
apt=yes
video=no
markdown=no
launcher=no
for arg in "$@"; do
    case "$arg" in
        --no-launch) launch=no ;;
        --skip-apt) apt=no ;;
        --with-video) video=yes ;;
        --with-markdown) markdown=yes ;;
        --with-launcher) launcher=yes ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; fail "Unknown option $arg" ;;
    esac
done
(( EUID != 0 )) || fail "Run ./install.sh as your own user. Only apt needs sudo."
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
root="$PWD"
[[ -f pyproject.toml && -f b2s_gui.py ]] || fail "Run the script inside the Book2Slides repository."
unset PYTHONHOME PYTHONPATH QT_PLUGIN_PATH QT_QPA_PLATFORM_PLUGIN_PATH

if [[ $apt == yes ]]; then
    command -v apt-get >/dev/null && command -v dpkg-query >/dev/null ||
        fail "This installer targets Ubuntu and Pop!_OS. For a prepared system use --skip-apt."
    packages=(git libsecret-tools ca-certificates python3 python3-venv python3-pip python3-dev build-essential
        libreoffice-impress poppler-utils fonts-dejavu-core libgl1 libegl1 libxkbcommon-x11-0
        libxcb-cursor0 libxcb-xinerama0 libxcb-icccm4 libxcb-keysyms1 libxcb-image0
        libxcb-render-util0 libxcb-shape0 libxcb-xkb1 libxcb-randr0 libxcb-xfixes0)
    if [[ $video == yes ]]; then packages+=(ffmpeg); fi
    if [[ $markdown == yes ]]; then
        packages+=(pandoc texlive-latex-recommended texlive-latex-extra texlive-fonts-recommended lmodern)
    fi
    missing=()
    for package in "${packages[@]}"; do
        if [[ $(dpkg-query -W -f='${db:Status-Status}' "$package" 2>/dev/null || true) != installed ]]; then
            missing+=("$package")
        fi
    done
    if (( ${#missing[@]} )); then
        command -v sudo >/dev/null || fail "Install Linux dependencies with an administrator, then rerun with --skip-apt."
        printf 'Installing missing Linux packages %s\n' "${missing[*]}"
        sudo apt-get update
        sudo apt-get install -y "${missing[@]}"
    fi
fi
command -v soffice >/dev/null || command -v libreoffice >/dev/null || fail "Install libreoffice-impress."
command -v pdftoppm >/dev/null || fail "Install poppler-utils."

envdir="$root/.venv"
py="$envdir/bin/python"
if [[ ! -e "$envdir" ]]; then
    base="${BOOK2SLIDES_PYTHON:-/usr/bin/python3}"
    "$base" -c 'import sys; sys.exit(sys.version_info < (3,10))' ||
        fail "Python 3.10 or newer is required. Check BOOK2SLIDES_PYTHON."
    "$base" -m venv "$envdir"
fi
[[ -f "$envdir/pyvenv.cfg" && -x "$py" ]] ||
    fail "Existing .venv is incomplete. Move it aside and rerun the installer."
"$py" -c 'import sys; sys.exit(sys.prefix == sys.base_prefix or sys.version_info < (3,10))' ||
    fail "Existing .venv needs Python 3.10 or newer. Move it aside and rerun."
export PATH="$envdir/bin:$PATH"
export PIP_DISABLE_PIP_VERSION_CHECK=1
"$py" -m pip install --upgrade pip setuptools wheel
if [[ $video == yes ]]; then
    command -v ffmpeg >/dev/null || fail "Install FFmpeg for standalone video."
    "$py" -m pip install '.[desktop,video]'
    "$py" -I -m book2slides video --install-models
else
    "$py" -m pip install '.[desktop]'
fi

# Check the actual reader and the sample's source IDs, not just the version string.
check_reader() {
    "$py" -I - <<'PY'
from b2s_gui import sample
from b2s_reader import read
from b2s_draft import fixture
blocks = read(sample())
if len(blocks) != 8:
    raise SystemExit("Unexpected sample passage count")
for group in (blocks[:5], blocks[5:]):
    fixture({b.id: b for b in group})
PY
}
if ! check_reader >/dev/null 2>&1; then
    echo "Installing a private copy of Pandoc for Markdown support."
    "$py" -m pip install --only-binary=:all: 'pypandoc_binary==1.17'
    "$py" -I - <<'PY'
from importlib.metadata import distribution
from pathlib import Path
import os, sys
binary = Path(distribution("pypandoc_binary").locate_file("pypandoc/files/pandoc"))
if not os.access(binary,os.X_OK):
    raise SystemExit("Bundled Pandoc executable unavailable")
link = Path(sys.prefix)/"bin/pandoc"
if not link.exists() and not link.is_symlink():
    link.symlink_to(binary)
PY
    check_reader || fail "Could not read the bundled Markdown sample."
fi
if [[ $markdown == yes ]]; then
    "$py" -m b2s_markdown doctor
    command -v quarto >/dev/null || echo "Optional Quarto: install from https://quarto.org/docs/get-started/ and restart the desktop."
fi
"$py" -m pip check
QT_QPA_PLATFORM=offscreen "$py" -I - <<'PY'
from importlib.metadata import version
from PySide6.QtWidgets import QApplication
import pymupdf, reportlab, pptx
from b2s_gui import Studio
app = QApplication([])
window = Studio()
window.close()
print("Book2Slides",version("book2slides"),"passed the desktop startup check.")
PY
if [[ $launcher == yes ]]; then
    QT_QPA_PLATFORM=offscreen "$py" -I - "$envdir/bin/book2slides-desktop" <<'PY'
import os
from pathlib import Path
import sys

from PySide6.QtWidgets import QApplication
from b2s_gui import logo

def desktop_string(value):
    return value.replace(chr(92), chr(92) * 2).replace(chr(10), r"\n").replace(chr(13), r"\r")

def exec_argument(value):
    value = "".join(chr(92) + c if c in '\"$' + chr(96) + chr(92) else c for c in value)
    return desktop_string('"' + value.replace("%", "%%") + '"')

data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
if not data.is_absolute():
    data = Path.home() / ".local/share"
entry = data / "applications" / "book2slides.desktop"
icon = data / "book2slides" / "book2slides.png"
for path in (entry, icon):
    path.parent.mkdir(parents=True, exist_ok=True)
app = QApplication([])
if not logo().save(str(icon)):
    raise SystemExit("Could not save the Book2Slides icon.")
entry.write_text(
    "[Desktop Entry]\nType=Application\nName=Book2Slides\n"
    f"Exec={exec_argument(sys.argv[1])}\nIcon={desktop_string(str(icon))}\n"
    "Terminal=false\nCategories=Education;\n",
    encoding="utf-8",
)
print(f"Applications menu launcher installed: {entry}")
PY
fi
printf 'Launch again with %q\n' "$envdir/bin/book2slides-desktop"
if [[ "$launch" == yes && -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then
    exec "$envdir/bin/book2slides-desktop"
fi
