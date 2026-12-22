# Book2Slides

`bookdeck`: one command from a textbook chapter to a checked lecture.

```bash
bookdeck chapters book.pdf                 # list chapters and sections
bookdeck make book.pdf 3.8 --minutes 40    # write, render, check, fix, export
bookdeck revise lectures/book/3.8-orthogonal-projections "split slide 9 and add a numeric example"
```

`bookdeck-window` offers the same steps in a small desktop window.

## Setup

```bash
sudo apt install libreoffice-impress fonts-crosextra-carlito
pip install '.[desktop]'     # or '.' for the command line only
```

The model runs through your **Claude Code** login when `claude` is installed. To use an API key instead, install
`'.[api]'`, set `ANTHROPIC_API_KEY`, and add `--with api`. The chosen pages are sent to Anthropic either way.

## What happens

1. **Cut.** The chapter's pages are copied to `source.pdf` unchanged. Figures are found from the page's drawings and images
   and cropped with their labels.
2. **Write.** Claude reads the actual pages, so equations and matrices are seen as printed, and returns the whole lecture as `deck.json`.
3. **Render.** The slides are laid out from measured text and written as native PowerPoint: editable text and tables, book
   figures, equations as sharp images with their LaTeX as alt text, and speaker notes.
4. **Look.** LibreOffice renders the slides. Claude compares those images with the book pages and corrects errors, crowding,
   bad crops, gaps in the explanation and speaking time.

## The lecture folder

| File | Purpose |
|---|---|
| `lecture.pptx` | The result. Open it in PowerPoint, LibreOffice or SlideStudio. |
| `deck.json` | The source of the slides. Edit it, then run `bookdeck build FOLDER` (no model call). |
| `preview/` | One image per slide. |
| `history/` | Every earlier `deck.json`. |
| `job.json` | Progress, cost and the review summary. |

Interrupted? Run the same `make` command again; finished steps are not paid for twice. If you changed `lecture.pptx` by hand, the
next build keeps your version as `lecture-edited-N.pptx`. `make --redo` moves the old folder aside instead of deleting it.

Useful options for `make`: `--pages 87-96` for a PDF without bookmarks, `--audience`, `--ask "…"`, `--rounds 2` for a second
review, `--model claude-sonnet-5-6` for about half the price, `--effort high`.

## Limits

- Read the review summary and the slides before teaching. The check finds many mistakes, not all of them.
- Equations are images. To change one, edit its LaTeX in `deck.json` and rebuild.
- Scanned pages work for reading, but figures on them are not found automatically; Claude can request a crop.
- Tests: `QT_QPA_PLATFORM=offscreen python -m pytest bookdeck`

## The old app

Book2Slides 4.0 and earlier (the `book2slides-desktop` app) was removed in 5.0. The [audit](docs/audit.md) explains why. Its last version,
including Moodle export, flashcards, simulations, video and Ollama support, is commit `58df544`: `git checkout 58df544`.
