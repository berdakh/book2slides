# Book2Slides

`bookdeck`: one command from a textbook chapter to a checked lecture.

```bash
bookdeck chapters book.pdf                 # list chapters and sections
bookdeck outline book.pdf 3.8 --minutes 40 # propose an outline and stop
bookdeck write lectures/book/3.8-orthogonal-projections    # approve it: write, render, check, fix, export
bookdeck revise lectures/book/3.8-orthogonal-projections "split slide 9 and add a numeric example"
```

`bookdeck-window` offers the same steps in a desktop window, with more controls:

- **Book pages:** the PDF beside your work, with zoom and search. It opens at the section you choose, and at the source page of the
  slide you click. "Start here" and "End here" pick any page range to teach.
- **Lecture settings:** length, audience, requests, slide density, model, care, review rounds and where to save.
- **Speaker notes:** click a slide to read or edit its notes, then "Update PowerPoint". This does not call the model.
- The chapter list shows which sections already have an outline or a lecture.

## The outline

`outline` writes `outline.md`: objectives, what students already know, slide density, and every slide with its point, book pages and
minutes. Nothing else is written until you approve it.

- Edit `outline.md` in any text editor, or in the window. It is plain text, so add, delete, reorder and reword as you like.
- Or ask for a change: `bookdeck revise FOLDER "add a second worked example"`. Your own edits are kept.
- `bookdeck write FOLDER` approves it. The deck follows its slides, order and density.

The total length is fixed when the outline is made; use `--redo` to start with a different one. To skip this step, use
`bookdeck make book.pdf 3.8 --minutes 40`, or untick "Let me approve the outline first" in the window.

## Setup

```bash
sudo apt install libreoffice-impress fonts-crosextra-carlito
pip install '.[desktop]'     # or '.' for the command line only
```

The model runs through the **Claude Code** login on your computer. Run `claude` once in a terminal to log in. To use an API key instead, install
`'.[api]'`, set `ANTHROPIC_API_KEY`, and add `--with api`. The chosen pages are sent to Anthropic either way.

## What happens

1. **Cut.** The chapter's pages are copied to `source.pdf` unchanged. Figures are found from the page's drawings and images
   and cropped with their labels.
2. **Outline.** Claude proposes the slides and you approve them (optional).
3. **Write.** Claude reads the actual pages, so equations and matrices are seen as printed, and returns the whole lecture as `deck.json`.
4. **Render.** The slides are laid out from measured text and written as native PowerPoint: editable text and tables, book
   figures, equations as sharp images with their LaTeX as alt text, and speaker notes.
5. **Look.** LibreOffice renders the slides. Claude compares those images with the book pages and corrects errors, crowding,
   bad crops, gaps in the explanation and speaking time.

## The lecture folder

| File | Purpose |
|---|---|
| `lecture.pptx` | The result. Open it in PowerPoint, LibreOffice or SlideStudio. |
| `outline.md` | The outline you approved. |
| `deck.json` | The source of the slides. Edit it, then run `bookdeck build FOLDER` (no model call). |
| `preview/` | One image per slide. |
| `history/` | Every earlier `deck.json` and `outline.md`. |
| `job.json` | Progress, cost and the review summary. |

Interrupted? Run the same command again; finished steps are not paid for twice. If you changed `lecture.pptx` by hand, the
next build keeps your version as `lecture-edited-N.pptx`. `make --redo` moves the old folder aside instead of deleting it.

Useful options for `outline` and `make`: `--pages 87-96` for a PDF without bookmarks, `--audience`, `--ask "…"`, `--rounds 2` (`write` and `make`) for a second
review, `--model claude-sonnet-5-6` for about half the price, `--effort high`.

## Limits

- Read the review summary and the slides before teaching. The check finds many mistakes, not all of them.
- Equations are images. To change one, edit its LaTeX in `deck.json` and rebuild.
- Scanned pages work for reading, but figures on them are not found automatically; Claude can request a crop.
- Tests: `QT_QPA_PLATFORM=offscreen python -m pytest bookdeck`

## The old app

Book2Slides 4.0 and earlier (the `book2slides-desktop` app) was removed in 5.0. The [audit](docs/audit.md) explains why. Its last version,
including Moodle export, flashcards, simulations, video and Ollama support, is commit `58df544`: `git checkout 58df544`.
