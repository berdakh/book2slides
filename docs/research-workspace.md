# Book2Slides Developer Workspace

The installed desktop launcher opens only the Developer Workspace. Step 1 begins
with the course navigator; the previous five-step wizard is no longer installed.
Open existing `textbook.json` courses with **File → Open project…** or
**File → Recent projects**. Set saved Claude/OpenAI credentials in Settings.
Older `project.b2s` manifests open in the same workspace as read-only saved
projects. Inspect their saved artifacts or create a separate editable copy when
their source and lecture scope still validate. A matching approved revision and
six-agent checkpoints are preserved in the copy; prior direct-course drafts and
exports remain in the original project and are not claimed as agent completion.
The original is never converted, deleted or overwritten. If a copy cannot be
validated, the original remains accessible. Close other instances before copying.
Old shortcut flags are accepted silently but cannot launch the former wizard.
The original ZIP diagnostic dialog is retained as a dock (View → Colab ZIP diagnostics)
and its command-line interface is unchanged:

```bash
python -m b2s_developer results.zip original.pdf
```

## Offline first run

Install Book2Slides with its normal desktop extra (or use the existing approved
installation). There are no new Python requirements, model downloads, paid API calls
or project migration. The optional slide-rendering stage uses LibreOffice Impress.

```bash
# With the normal Book2Slides Python environment activated:
python -m b2s_research_pipeline sample ./research-demo
python -m b2s_research_gui --pdf ./research-demo/signal-analysis.pdf --workspace ./research-demo
```

Select pages 1–2, click **Create research run**, then run a stage independently or
click **Run conversion**. Click **Render slide preview** to see the real exported deck.
The first time a run is created, a separate randomly named folder is created;
the original PDF and existing project folders are not modified.

- **Editor:** open/create/save Python scripts; F5 runs the active file;
  Ctrl+Enter runs the selection (or the current `# %%` cell).
- **Console:** persistent Python subprocess, expressions/statements, output, errors,
  and command history. The console and editor share the same namespace.
- **Variable inspector:** type, size/shape, bounded representation; double-click for
  a console inspection. Modify values using Python, not grid editing.
- **Intermediate results:** raw extracted text and geometry, source-page images,
  figure/table/equation crops, slide plan JSON, export report, and PPTX previews.
  The source PDF page number and crop bounding box are retained.
- **Docking:** drag the title bars to move, float, tab or redock panels; drag separators
  to resize; use View to reopen closed panels or reset the layout.
- **Kernel:** Stop terminates the worker and clears in-memory variables. Restart
  restores the active run binding; completed on-disk results remain available.

Stage buttons run the built-in implementation. Editing a script and pressing F5 /
Ctrl+Enter runs that edited code, not the built-in stage button. A fresh process can
reopen each committed stage:

```bash
RUN=$(python -m b2s_research_pipeline create ./research-demo/signal-analysis.pdf ./research-demo --pages 1-2)
python -m b2s_research_pipeline extract "$RUN"
python -m b2s_research_pipeline visuals "$RUN"
python -m b2s_research_pipeline plan "$RUN"
python -m b2s_research_pipeline export "$RUN"
python -m b2s_research_pipeline preview "$RUN"
```

A plan can be edited and committed as a new revision:

```python
slides = read_json(run.artifact("plan"))["slides"]
slides[0]["title"] = "Reviewed discrete-time signal"
run.revise_plan(slides)
run.export()
```

Every successful stage writes a new revision and atomically updates `run.json`.
Reruns invalidate later **active** stages, leaving historic files intact. Python
variables can still contain earlier values until reassigned; the results panel reads
the active manifest. Stop during a stage may leave an uncommitted revision folder,
but it never becomes the active output. Use one writer per run.

The source path is recorded with its SHA-256; a modified PDF cannot be used in the
same run. Runs created with a PDF inside their workspace also record a relative
source location, so a self-contained sample folder can move with the PDF.

## Boundaries

This is an extensible research prototype, not a Spyder clone or a general code
debugger. Execution is ordinary local Python with your user permissions; only run
trusted scripts, and don't treat the process as a security sandbox.
It does not support debugger breakpoints, terminal stdin, interactive plotting
windows, LSP completion or full Jupyter/IPython magic. Matplotlib uses Agg;
save a PNG and use View → Preview local file.

The built-in offline research path reuses Book2Slides' PDF region detection and
does not invoke paid agents. Equation candidates retain their original crop.
Optional CPU math recovery and explicit LaTeX review are available after rendering
source visuals; see [CPU math OCR](math-ocr.md). Complex structures may need image
recognition or manual editing, and scans require manually selected equation regions.
Complex layouts and long books require spot checking and page-range batches. Draft slides are a deterministic source-excerpt
baseline, not the main AI lecture-generation pipeline; their editable PowerPoint
text and notes are separate from the PDF-derived picture objects. Text is shortened
on slides to fit the template; full source lines and the draft wording are retained
in notes. The legacy Import / Plan / Generate / Review / Export and Colab preparation flows
remain available through the explicit compatibility launch. LibreOffice preview errors do not invalidate an exported deck.

## Tests

```bash
QT_QPA_PLATFORM=offscreen MPLBACKEND=Agg \
  python -m unittest -v test_research test_colab test_pdf
QT_QPA_PLATFORM=offscreen python -m unittest \
  test_gui.DesktopTests.test_developer_workspace_streams_saved_zip_check
```

Test native X11 docking and large textbook workflows on the target Pop!_OS
installation before production release.

## Unified textbook-to-course studio

The Developer Workspace now opens on **Textbook course** in the same dockable
window. The Python editor, console, variable inspector, source research stages and
Colab diagnostics still work. Choose **View → Reset panel layout** to restore docks.

1. Choose a PDF, LaTeX, Markdown or text textbook and an output folder. Select
   `all` or a PDF page range. Build course outline (local, no API). The existing
   Book planner detects headings, or uses page bands for unstructured PDFs;
   it targets 1,050 words / 20 blocks / 18 KB per lecture. Large indivisible
   passages and OCR needs are flagged rather than silently dropped.
2. Expand chapters, choose a lecture, edit its title, objectives, prerequisites and
   slide/minute targets, then **Save lecture**. Split, merge or move an adjacent
   lecture boundary inside its chapter; the source order and coverage are checked.
   Review draft warnings and verify/approve the outline.
3. **Inspect selected PDF pages** to create a scoped research run and extract the
   original figures/equations. It does not render all 500 pages. Use the Python
   editor or independent stage buttons to draft, export and render offline.
4. **Open production** and choose the selected lecture, chapter or whole course.
   The existing six-agent pipeline estimates remaining requests, previews cited
   cloud data, checks the persistent production budget and asks for consent before
   calls. Provider keys are acquired through existing connection controls; no keys
   are written to textbook projects. Prior course knowledge is bounded and reused
   in sequential generation. Malformed prose whitespace and missing/blank curriculum
   objective lists (restored from the approved outline) are repaired locally and
   validated again; the original response is archived. Reopening production
   attempts the same repair for saved incomplete stages without overwriting completed
   agents. Irrecoverable responses display the failing field, where known, and keep
   their checkpoint. With a positive production budget you may explicitly enable
   one extra corrective request per failed stage in the run approval dialog.
   This uses the same provider and cited context, reserves its own estimate, and
   stops after a second failure; network errors, refusals and token-limit failures
   do not trigger corrective calls. Actual charges may differ from estimates.
   The optional lower-cost routing uses the existing
   model price table; estimates are not guaranteed bills.
5. Pause after a request; stop interrupts a worker (its estimate may remain
   reserved), and resume from checkpoints. Reset selected lecture archives the
   old outputs without resetting spending or unrelated lectures. Inspect in Agent
   Studio for manual review/editing; paid generation is routed through course
   production to honor the same budget. Individual completed lectures can export
   there. **Export available slides…** exports every lecture with a saved slide
   draft in the selected export scope (all available, selected chapter or selected
   lecture). It preserves any actual speaker notes, explicitly marks missing stages
   and includes a manifest/README and separate lecture/chapter decks. It never
   marks a draft published or enables final video. Export while idle or after
   pausing generation; the separate snapshot is local and cannot overwrite older
   snapshots or a final course. Full course export still requires all six agents for
   all lectures, then emits lecture and chapter decks, notes, knowledge index,
   QC and assessment packages.
6. Reopen via **Open project** and select `textbook.json`. Approved revisions and
   historical agent outputs remain separate; generation scope and last lecture
   selection persist per approved revision. Reopen Step 4 and review/approve
   only the remaining requests. Closing prompts for confirmation; if a request
   is active, confirm to finish that request, save and pause before closing.
   Changes to an approved outline create a new revision on approval. The current PDF must be unchanged. Existing research
   runs and legacy projects are not migrated or overwritten.

Direct launch (with the installed environment):

```bash
python -m b2s_research_gui --pdf /path/to/textbook.pdf --workspace ~/Book2SlidesCourses
python -m b2s_research_gui --course ~/Book2SlidesCourses/textbook-EXAMPLE
```

The navigator reports approximate slide totals (six per automatic lecture) and
Linux RSS for the GUI and direct workers, not total computer memory or GPU use.
Chapter discovery and local objectives are heuristic; inspect before approving.
Scanned pages need OCR. The planner does not generate model-quality teaching
material without the existing AI generation workflow. The original PDF is
never modified. Review source citations and scientific content before teaching.

## Professional GUI

The workspace toolbar switches the same course between four specialized views:
**Course planning** (outline plus source PDF), **Slide authoring** (visual editor,
thumbnails, properties and notes), **Research IDE** (Python, console, variables
and stages) and **AI production** (agent checkpoints, approval and course overview).
The View menu reopens and floats the main docks; the embedded slide editor has
horizontal and vertical splitters, and **Focus canvas** hides the surrounding docks.
Settings offers a persistent light/dark theme, font size and per-project slide design.

- Search the navigator by chapter, lecture or slide title. Completed and partial
  lectures show ✓ and ◐ respectively; an empty circle indicates no saved agent results.
- The source PDF viewer renders a single page on demand, with page number, zoom
  and detected scientific regions. Click **Open PDF window…** in the dock or
  **View source PDF** in the outline review to open a larger, independent,
  normal top-level window on the selected original page. Double-click its native
  title bar or use **Maximize / restore** or F11 (the button also has a screen-fit
  fallback if a window manager ignores maximize).
- In course planning, **Select PDF pages…** opens that same viewer with a page
  checklist. Click a page number to preview it; check pages individually or use
  **Include current page**. For a continuous range, navigate to the first page,
  click **Start range**, navigate to the last page and click **End range**. Or type ranges such as `6-12, 20, 35-40` and click **Add range**.
  Ranges are inclusive and can be disjoint. The count and scope update immediately.
  **Use selected pages** applies them to the PDF pages field; **Cancel** leaves
  the previous input unchanged. Use **Build course outline** to create slides'
  source outline locally. Existing saved courses and their generation checkpoints
  are not edited: building a different scope creates a separate project.
  These are physical PDF page numbers, not printed textbook page labels.
- Click the PDF canvas to navigate with **Left/Right** (previous/next page),
  **Up/Down** (scroll at higher zoom; turn pages at the edges), **Page Up/Down**
  (turn pages), and **Home/End** (first/last page). The search and page-number
  fields keep their normal text-editing behavior.
- **Ctrl+F** focuses the PDF search field. Enter a phrase and click **Search**
  or press Enter to scan the entire PDF locally, not just the selected chapter.
  **Prev hit / Next hit**, Shift+F3 / F3 step through results and wrap at the
  ends; the active result is highlighted and brought into view. Search yields
  between small batches and can be stopped; refine terms if the 20,000-region
  limit is reached. Search finds selectable text, not text in image-only pages.
  Export a selected scientific region into a **new** PNG file; extraction
  verifies the original file hash. The source PDF is never edited. Non-PDF projects
  use their text passages.
- Generate the slides, notes and visuals stages before opening authoring. Drag to
  reorder slide thumbnails or use Add, Copy, Delete; edit title/body and source
  assignments in the inspector, and write unique notes under the canvas. Save
  writes the same lecture checkpoint and invalidates the stale AI review.
- Select **Arrange elements** to move title, body or the scientific visual frame;
  drag the bottom-right handle to resize. Double-click a frame to edit its content.
  Uncheck to restore automatic layout. Overlapping/out-of-bounds frames or unreadable
  text fail validation. Animated scientific sequences retain automatic geometry.
  The Style tab changes layout, font family, maximum text sizes and colors.
  Ordinary scientific diagrams export as editable grouped shapes; PDF crops and
  complex MathText remain images. This is frame-based authoring, not an unrestricted
  drawing editor. Layout and text appearance are shared by preview and PPTX export.
- In AI production, click any agent to inspect saved results, last errors, prerequisites
  and the next estimate. **Run / retry selected agent** previews and asks for approval
  for exactly one request. It applies the same ledger and budget as course generation,
  archives the prior state and pauses after the request. An upstream result change
  can invalidate dependent agents and a saved canvas. Only the approved lecture's
  scoped text and context are sent; the PDF images stay local.
- The overview counts saved agent results and slides, tracks remaining scope cost
  estimates and reported/estimated spend, and lists outline and quality flags.
  These flags are not a guarantee of correctness.

Keyboard: Ctrl+S saves the current script/outline/lecture, F5 runs Python or opens
presenter mode, Ctrl+Enter runs a Python cell in the Research IDE; Ctrl+Z and
Ctrl+Shift+Z undo/redo canvas edits. Unsaved lecture edits prompt before switching.
The installed CLI and previous standalone studios remain available.

Run the new offline integration tests with:

```bash
QT_QPA_PLATFORM=offscreen python -m unittest -v test_professional
```
