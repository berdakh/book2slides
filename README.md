# Book2Slides

First milestone • offline PowerPoint handoff. Start with the [sample deck](examples/lecture.pptx) or edit the [storyboard](examples/storyboard.json) and rebuild. The [chapter](examples/chapter.md) is a reference for human review. Markdown parsing, AI drafting and LaTeX rendering remain on the [roadmap](docs/development.md).

## Run locally

Use Python 3.12 with venv and DejaVu Sans. The lock covers the tested Python 3.12 runtime. For Python 3.10 use pip install -e . without the lock until a compatible lock is tested.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.lock -e .
book2slides examples/storyboard.json out/v1
python -m unittest -v
```

Edit one notes field in examples/storyboard.json, leaving the other entries intact. Keep the figure next to the input. Run the same command with out/v2 and compare speaker-notes.md against v1. Existing folders are protected. This rebuilds the whole deck from JSON. Manual PowerPoint edits do not round-trip. Individual AI regeneration and slide locks are pending.

Each slide needs a title, body and spoken notes. Optionally supply a local figure or a short plain-text equation. The sample equation is editable text. Keep copy short and inspect the layout manually. Automatic overflow checks are pending.

## SlideStudio handoff

1. Open Home → Lecture Director. Add examples/lecture.pptx as the only deck and select a fresh output folder.
2. Choose editable import. Preserve existing notes and disable rewriting. Compare all three scripts in order with examples/speaker-notes.md before synthesis. The companion file is only for review.
3. Check the first slide's paragraph break, the shaded region on slide two and the arithmetic on slide three. Preview Kokoro, then review the exported MP4 and SRT for pronunciation, timing and complete opening and closing audio.

## Verification

Passed five tests with Python 3.12.16 and SlideStudio 1.7.0 at 8723b4f. Ran the installed CLI in a virtual environment using preinstalled packages. The original three scripts matched the editable importer manifest exactly. The writer normalizes line endings to LF and strips outer whitespace. The independent XML check follows presentation order, forward and reverse notes relationships and only the body placeholder. SlideStudio tools.deck also strips outer whitespace.

To include the optional fifth test, make SlideStudio's dependencies available and run from this checkout with the appropriate source path.

```bash
TEST_SLIDESTUDIO=1 PYTHONPATH=../slidestudio/src python -m unittest -v
```

Blocked here by missing PySide6 and LibreOffice • full Lecture Director UI and rendered import. Only the editable tools.deck worker ran, using pypdfium2 5.13.0. No automated test failed.

Untested • clean Ubuntu and Pop!_OS 22.04 installation, real textbook pilot, Kokoro, video and caption export, visual review, network isolation and batch recovery.
