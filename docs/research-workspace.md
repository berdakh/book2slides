# Book2Slides Research Workspace (prototype)

The original Studio **Developer Workspace** button opens a Python research environment.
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
does not invoke paid agents. Equation candidates use the original image crop with
a plain-text extraction for review; they are not reliably reconstructed editable
LaTeX/OMML. Scans need OCR first; complex layouts and long books require spot
checking and page-range batches. Draft slides are a deterministic source-excerpt
baseline, not the main AI lecture-generation pipeline; their editable PowerPoint
text and notes are separate from the PDF-derived picture objects. Text is shortened
on slides to fit the template; full source lines and the draft wording are retained
in notes. The existing Import / Plan / Generate / Review / Export and Colab flows
are unchanged. LibreOffice preview errors do not invalidate an exported deck.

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
   in sequential generation. The optional lower-cost routing uses the existing
   model price table; estimates are not guaranteed bills.
5. Pause after a request; stop interrupts a worker (its estimate may remain
   reserved), and resume from checkpoints. Reset selected lecture archives the
   old outputs without resetting spending or unrelated lectures. Inspect in Agent
   Studio for manual review/editing; paid generation is routed through course
   production to honor the same budget. Individual completed lectures can export
   there. Full course export requires all six agents for all lectures, then emits
   lecture and chapter decks, notes, knowledge index, QC and assessment packages.
6. Reopen via **Open project** and select `textbook.json`. Approved revisions and
   historical agent outputs remain separate; changes to an approved outline create
   a new revision on approval. The current PDF must be unchanged. Existing research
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
