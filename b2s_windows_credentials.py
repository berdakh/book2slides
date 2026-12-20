"""Windows Credential Manager worker; secret input over stdin, never CLI args."""
import sys

PROVIDERS = {"ANTHROPIC_API_KEY", "OPENAI_API_KEY"}
SERVICE = "Book2Slides"


def dispatch(backend, action, provider, value=""):
    if provider not in PROVIDERS:
        raise ValueError("Unknown provider")
    if action == "lookup":
        return backend.get_password(SERVICE, provider) or ""
    if action == "store":
        if not value or not value.isascii() or not value.isprintable() or any(c.isspace() for c in value):
            raise ValueError("Invalid key")
        backend.set_password(SERVICE, provider, value)
    elif action == "clear":
        if backend.get_password(SERVICE, provider) is not None:
            backend.delete_password(SERVICE, provider)
    else:
        raise ValueError("Unknown operation")
    return ""


def main():
    try:
        if sys.platform != "win32" or len(sys.argv) != 3:
            return 2
        # Force the native OS vault; do not allow plaintext third-party backends.
        from keyring.backends.Windows import WinVaultKeyring
        action, provider = sys.argv[1:]
        value = sys.stdin.read(4097) if action == "store" else ""
        if len(value) > 4096:
            return 2
        result = dispatch(WinVaultKeyring(), action, provider, value)
        if action == "lookup":
            sys.stdout.write(result)
        return 0
    except Exception:
        # No exception text can leak credentials to logs.
        return 1


if __name__ == "__main__":
    sys.exit(main())
