"""API keys live in the desktop keyring, never in project files, command arguments or logs."""
import os
import shutil
import subprocess
import sys

CLAUDE, OPENAI = "ANTHROPIC_API_KEY", "OPENAI_API_KEY"
LABELS = {CLAUDE: "Claude", OPENAI: "OpenAI"}


def problem(name, key):
    if not key or not key.isascii() or not key.isprintable() or any(c.isspace() for c in key):
        return "Enter a single API key without spaces."
    if (name == OPENAI and key.startswith("sk-ant-")) or (name == CLAUDE and key.startswith("sk-") and not key.startswith("sk-ant-")):
        return f"This looks like a key for another company, not {LABELS[name]}."
    return ""


def tool(action, name, value=None):
    """Linux: the same keyring entries that Book2Slides 4 used, so its saved keys keep working."""
    program = shutil.which("secret-tool")
    if not program:
        raise ValueError("Saving keys needs the desktop keyring tool: sudo apt install libsecret-tools")
    label = [f"--label=Book2Slides {LABELS[name]}"] if action == "store" else []
    try:
        done = subprocess.run([program, action, *label, "application", "book2slides", "provider", name],
                              input=value or "", capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        raise ValueError("The desktop keyring did not answer. Unlock it and try again.") from None
    if done.returncode and (action == "store" or done.stderr.strip()):
        raise ValueError("The desktop keyring refused. Unlock it and try again.")
    return done.stdout.strip()


def vault():
    try:
        import keyring
    except ImportError:
        raise ValueError("Saving keys needs the keyring package: pip install 'book2slides[desktop]'") from None
    return keyring


def saved(name):
    if sys.platform == "linux":
        return tool("lookup", name)
    return vault().get_password("Book2Slides", name) or ""


def store(name, value):
    if problem(name, value):
        raise ValueError(problem(name, value))
    if sys.platform == "linux":
        tool("store", name, value)
    else:
        vault().set_password("Book2Slides", name, value)


def forget(name):
    if sys.platform == "linux":
        tool("clear", name)
    elif saved(name):
        vault().delete_password("Book2Slides", name)


def find(name):
    """The key from the environment, else the saved one, else ''."""
    if os.environ.get(name):
        return os.environ[name]
    try:
        return saved(name)
    except ValueError:
        return ""
