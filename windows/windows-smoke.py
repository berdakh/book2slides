"""Actual offline desktop + renderer verification. No textbook or provider access."""
from pathlib import Path
import json
import os
import sys
import subprocess
from importlib.metadata import version

from PIL import Image, ImageDraw
from pptx import Presentation
import pymupdf
import b2s_markdown as md


def main(root):
    root.mkdir(parents=True, exist_ok=False)
    print("Book2Slides", version("book2slides"))
    from b2s_gui import sample
    from b2s_reader import read
    from b2s_draft import fixture
    blocks = read(sample())
    assert len(blocks) == 8
    for group in (blocks[:5], blocks[5:]):
        fixture({b.id: b for b in group})

    # Test the native vault with a unique dummy credential, never a real API key.
    if sys.platform == "win32":
        from keyring.backends.Windows import WinVaultKeyring
        from uuid import uuid4
        backend = WinVaultKeyring()
        account = "temporary-" + uuid4().hex
        service = "Book2Slides installation test"
        backend.set_password(service, account, "test-only")
        try:
            assert backend.get_password(service, account) == "test-only"
        finally:
            backend.delete_password(service, account)
        assert backend.get_password(service, account) is None

    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from b2s_gui import create_desktop_window
    QSettings.setDefaultFormat(QSettings.IniFormat)
    for scope in (QSettings.UserScope, QSettings.SystemScope):
        QSettings.setPath(QSettings.IniFormat, scope, str(root / "isolated-settings"))
    app = QApplication([])
    window = create_desktop_window()
    window.confirm_on_close = False
    window.show()
    app.processEvents()
    assert window.grab().save(str(root / "desktop-smoke.png"))
    window.close()
    app.processEvents()
    print("Desktop startup passed.")

    render_checks(root)


def render_checks(root, *, require_pptx_preview=True):
    figure = Image.new("RGB", (400, 180), "white")
    draw = ImageDraw.Draw(figure)
    draw.rectangle((35, 50, 140, 140), fill="#258e99")
    draw.rectangle((225, 15, 330, 140), fill="#315b9c")
    draw.text((35, 145), "Token A", fill="black")
    draw.text((225, 145), "Token B", fill="black")
    figure.save(root / "figure.png")
    lecture = root / "lecture.md"
    lecture.write_text(r"""---
title: Installation check
---

## Scientific equation

$$
A=\operatorname{softmax}\left(\frac{QK^T}{\sqrt{d_k}}\right)
$$

::: notes
Explain the scaling factor.
:::

## Scientific figure

![Synthetic attention chart](figure.png){width=60%}
""", encoding="utf-8")
    results = []
    for engine in ("pandoc", "quarto"):
        for fmt in ("pptx", "beamer", "revealjs"):
            manifest = md.build(lecture, root / "exports", engine=engine, format=fmt)
            info = json.loads(manifest.read_text(encoding="utf-8"))
            artifact = manifest.parent / info["artifact"]
            assert artifact.is_file() and artifact.stat().st_size
            if fmt == "pptx":
                deck = Presentation(artifact)
                assert len(deck.slides) == 3
                assert "Explain the scaling factor." in deck.slides[1].notes_slide.notes_text_frame.text
                assert info["statistics"]["linear_math_fallbacks"] >= 1
                if require_pptx_preview:
                    assert len(info["previews"]) == 3, "LibreOffice preview failed"
                    # Independently verify Poppler availability on the preview PDF.
                    preview_pdf = manifest.parent / info["preview_pdf"]
                    subprocess.run(["pdftoppm", "-f", "1", "-l", "1", "-png",
                                    str(preview_pdf), str(manifest.parent / "poppler-check")], check=True, timeout=60)
                    assert list(manifest.parent.glob("poppler-check-*.png"))
            elif fmt == "beamer":
                with pymupdf.open(artifact) as doc:
                    assert len(doc) == 3
                assert len(info["previews"]) == 3
            else:
                assert "<section" in artifact.read_text(encoding="utf-8")
            results.append({"engine": engine, "format": fmt, "artifact": str(artifact), "status": "passed"})
            print("PASS", engine, fmt, str(artifact))
    (root / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print("All six renderer builds completed. HTML playback must be checked manually.")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
