#!/usr/bin/env bash
# Install the PDF-to-video workflow using each application's existing installer.
set -euo pipefail

launch=yes
pointer=no
studio_dir="$HOME/slidestudio"
fail() { printf 'PDF-to-video setup: %s\n' "$*" >&2; exit 1; }

while (( $# )); do
    case "$1" in
        --no-launch) launch=no; shift ;;
        --with-pointer) pointer=yes; shift ;;
        --slidestudio-dir)
            (( $# >= 2 )) || fail "--slidestudio-dir requires a checkout path."
            studio_dir=$2
            shift 2 ;;
        -h|--help)
            printf '%s\n' 'Usage: bash install-video-workflow.sh [--no-launch] [--with-pointer] [--slidestudio-dir PATH]' \
                'Installs Book2Slides and sets up a compatible SlideStudio 2.2.0 runtime on Ubuntu or Pop!_OS amd64.'
            exit 0 ;;
        *) fail "Unknown option: $1" ;;
    esac
done

(( EUID != 0 )) || fail "Run as your desktop user. The app installers request sudo for system packages."
command -v git >/dev/null && command -v dpkg >/dev/null || fail "Install Git on Ubuntu or Pop!_OS first."
[[ $(dpkg --print-architecture) == amd64 ]] || fail "This installer requires amd64 Linux."
root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
data="${XDG_DATA_HOME:-$HOME/.local/share}/slidestudio"
studio_python="$data/app-2.2.0/bin/python"
studio_repo="https://github.com/berdakh/slidestudio.git"
unset PYTHONHOME PYTHONPATH VIRTUAL_ENV QT_PLUGIN_PATH QT_QPA_PLATFORM_PLUGIN_PATH

if [[ ! -x $studio_python ]] && ! command -v slidestudio-professional >/dev/null; then
    printf '%s\n' 'Preparing the SlideStudio checkout.'
    if [[ ! -e $studio_dir ]]; then
        git clone --branch feature/v2-professional --single-branch "$studio_repo" "$studio_dir"
    fi
    [[ -f $studio_dir/install.sh && -f $studio_dir/pyproject.toml ]] ||
        fail "Choose a SlideStudio 2.2 checkout with --slidestudio-dir."
    [[ $(git -C "$studio_dir" remote get-url origin) == "$studio_repo" ||
       $(git -C "$studio_dir" remote get-url origin) == git@github.com:berdakh/slidestudio.git ]] ||
        fail "The SlideStudio checkout has an unexpected origin."
    grep -Eq '^version[[:space:]]*=[[:space:]]*"2\.2\.0"[[:space:]]*$' "$studio_dir/pyproject.toml" ||
        fail "The SlideStudio checkout must be version 2.2.0."
    ( cd -- "$studio_dir" && bash ./install.sh )
fi

if [[ ! -x $studio_python ]]; then
    package_version=$(dpkg-query -W -f='${Version}' slidestudio-professional 2>/dev/null || true)
    case "$package_version" in
        2.2.0|2.2.0-*) ;;
        *) fail "The installed SlideStudio launcher has no compatible 2.2.0 runtime. Keep it intact and choose a compatible machine or installation." ;;
    esac
    QT_QPA_PLATFORM=offscreen slidestudio-professional --smoke-test
fi
[[ -x $studio_python ]] || fail "SlideStudio did not create its 2.2.0 runtime."
"$studio_python" -I -c 'from importlib.metadata import version; assert version("slidestudio") == "2.2.0"'

printf '%s\n' 'Installing Book2Slides.'
bash "$root/install.sh" --no-launch
book_python="$root/.venv/bin/python"

setup_model() {
    local name=$1
    if ! "$studio_python" -I -c 'import sys; from slidestudio.models import available; sys.exit(not available(sys.argv[1]))' "$name"; then
        printf 'Setting up %s with the SlideStudio model installer.\n' "$name"
        "$studio_python" -I -m slidestudio.models "$name"
    fi
}
setup_model Kokoro
if [[ $pointer == yes ]]; then
    setup_model MiniLM
fi

printf '%s\n' 'Checking the Book2Slides video connection.'
QT_QPA_PLATFORM=offscreen "$book_python" -I - "$studio_python" <<'PY'
import json
import subprocess
import sys
from b2s_video import WORKER, runtime

python = runtime()
if not python or python != sys.argv[1]:
    raise SystemExit("Book2Slides found a different SlideStudio runtime. Check BOOK2SLIDES_SLIDESTUDIO_PYTHON or use Locate Python.")
probe = subprocess.run([python, "-I", str(WORKER)], input='{"action":"check"}',
                       text=True, capture_output=True, check=True, timeout=60)
for line in probe.stdout.splitlines():
    if line.startswith("B2S_VIDEO "):
        event = json.loads(line.removeprefix("B2S_VIDEO "))
        if event["event"] == "ready":
            if event["missing"]:
                raise SystemExit("Missing video components: " + ", ".join(event["missing"]))
            print("SlideStudio connected. Kokoro narration is ready.")
            break
else:
    raise SystemExit("SlideStudio did not return a video readiness check.")
PY

printf 'Launch Book2Slides with %q\n' "$root/.venv/bin/book2slides-desktop"
if [[ $launch == yes && -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then
    exec "$root/.venv/bin/book2slides-desktop"
fi
