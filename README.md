# Book2Slides

`bookdeck`: one command from a textbook chapter to a checked lecture.

```bash
bookdeck chapters book.pdf                 # list chapters and sections
bookdeck outline book.pdf 3.8 --minutes 40 # propose an outline and stop
bookdeck write lectures/book/3.8-orthogonal-projections    # approve it: write, render, check, fix, export
bookdeck revise lectures/book/3.8-orthogonal-projections "split slide 9 and add a numeric example"
```

## The workspace

`bookdeck-window` shows the book, the plan, the outline and the slides side by side. Every panel can be resized, moved, floated or
hidden (View menu), and the layout is remembered.

- **Steps 1 to 6** across the top (Import, Outline, Approve, Generate, Review, Export) show where a lecture is. **What's next?** (F2) opens
  a guide that takes you through each step. Untick "Open this guide automatically" once you know the way.
- **Book contents** and **Source PDF:** filter chapters, search the book, zoom, and mark any page range with "Start here" and "End here".
- **Lecture plan:** length, audience, requests, density, model, effort, review rounds and where to save.
- **Outline, Slides, Book figures:** click a slide or figure to see its book page. Double-click a figure to ask for it on a slide.
- **Slide inspector:** edit the speaker notes, or the slide's own source (text, LaTeX, tables, figures). F5 updates the PowerPoint
  without a model call.
- **Record:** the settings, every model call with its model, effort and cost, and every earlier version, which you can restore.

## Revising old slides

**File > Revise old slides** (or the tab) improves slides from past classes and writes speaker notes. It opens PowerPoint, LibreOffice and PDF
files. The original is copied and never changed.

1. **Open.** A PDF is converted to an editable PowerPoint on your computer, without a model call. Formulas and drawings stay pictures, exactly
   as drawn, and pages that only build up to the next one are left out.
2. **Suggest.** One model call returns text corrections with reasons, advice, and speaker notes for the length you set.
3. **Approve.** Compare old and new side by side. Untick or edit any suggestion, edit the notes, or ask for a change.
4. **Export.** **Save and close** saves it as PowerPoint, PDF or both and returns to the list. This costs nothing. A PDF has no speaker notes.

**Several decks:** choose them together under **Open old slides**. The list shows where each one stands. Tick the ones you want, then choose
**Suggest improvements** (one after the other, with the same settings) or **Save ticked**. A deck that fails is marked and the next one starts; after
two failures in a row the rest is not started. Saved files that you changed yourself are never replaced.

- **Keep the old design** is the cheapest: only changed text and notes are written, so layout, pictures and animations stay. **New design** writes
  every slide again in the clean lecture style. An 8-slide sample cost about $0.14 the first way and $0.39 the second, with Sonnet.
- Text inside pictures, charts and SmartArt is not changed; the advice points out errors there. A scanned PDF has no text to correct, but
  notes and a new design work.
- Results are kept in `revised-slides` beside your file. In a course, **Add old slides** copies each file in as its own lecture, and its notes can refer
  to earlier lectures. A course does not need a textbook.

```bash
bookdeck slides open "Old class.pptx"
bookdeck slides improve revised-slides/old-class.pptx --minutes 50      # --design new, --task notes
bookdeck slides change revised-slides/old-class.pptx "shorten the notes on slide 3"
bookdeck slides save revised-slides/* --to finished --format pptx pdf
```

## A semester course

**File > New course** keeps a whole semester together: one book, a schedule, a plan of lectures by week, and every lecture's files.

- Schedules: twice a week for 70 minutes, three times for 50, once for 3 hours, or your own. The usual length is 14 weeks. A 3-hour class is
  planned as three 50-minute parts with breaks, each with its own slides.
- **Propose plan** fills the semester from the book's table of contents. Lectures you have started are kept. Double-click a cell to edit it.
- Each new lecture is told what the lectures before it covered (slide titles) and what comes later, so it builds on them. The list it was given is
  `course.md` in its folder.
- **File > Open course** or **Recent courses** reopens it at the lecture you left. The app also reopens the last course by itself.

## Saving and backups

Everything is saved as you type. Closing the app always asks first. A backup is made every ten minutes, when you close the app, and with
Ctrl+S; the newest 30 are kept in the `backups` folder of the course (or of the book's lecture folder). **File > Restore from backup** backs up the present state,
then puts the old one back. Backups hold the course plan, outlines, slides, notes and any PowerPoint you edited by hand. They do not hold
the page copies, figures or slide previews, and they are on the same disk, so they do not replace a copy elsewhere.

## The outline

`outline` writes `outline.md`: objectives, what students already know, slide density, and every slide with its point, book pages and
minutes. Nothing else is written until you approve it.

- Edit `outline.md` in any text editor, or in the window. It is plain text, so add, delete, reorder and reword as you like.
- Or ask for a change: `bookdeck revise FOLDER "add a second worked example"`. Your own edits are kept.
- `bookdeck write FOLDER` approves it. The deck follows its slides, order and density.

The total length is fixed when the outline is made; use `--redo` to start with a different one. To skip this step, use
`bookdeck make book.pdf 3.8 --minutes 40`, or "Write without an outline" in the Lecture menu.

## Setup

```bash
sudo apt install libreoffice-impress fonts-crosextra-carlito
pip install '.[desktop]'     # or '.' for the command line only
```

On Linux, `bookdeck-window --install` (or **Help > Add to the applications menu**) adds Book2Slides and its icon to the menu. Run it again if you
move the folder.

Choose the model's connection under **Settings > AI connection**, or with `--with` on the command line:

| Connection | What it needs |
|---|---|
| Claude Code (`claude-code`, the default) | Run `claude` once in a terminal to log in. No key. |
| Claude API (`api`) | A key from the Claude Console |
| OpenAI API (`openai`) | A key from the OpenAI platform |

Keys are kept in the desktop keyring (on Linux: `sudo apt install libsecret-tools`), where Book2Slides 4 also kept them, so saved keys are
found again. `ANTHROPIC_API_KEY` and `OPENAI_API_KEY` also work. For the command line without the window, install `'.[api]'`.
`bookdeck models openai` tests a key and lists its models. The chosen pages are sent to the service you pick. OpenAI usage is shown
in tokens, not dollars.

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
- The OpenAI connection has been tested against a simulated server only. Compare its lectures with the book carefully.
- Tests: `QT_QPA_PLATFORM=offscreen python -m pytest bookdeck`

## The old app

Book2Slides 4.0 and earlier (the `book2slides-desktop` app) was removed in 5.0. The [audit](docs/audit.md) explains why. Its last version,
including Moodle export, flashcards, simulations, video and Ollama support, is commit `58df544`: `git checkout 58df544`.
