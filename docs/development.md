# Book2Slides | Development prompt for a coding agent

Build a standalone Python application that turns a technical textbook into a sequence of editable PowerPoint lectures. Every slide must carry its complete spoken script in its native PowerPoint speaker notes. The author should be able to open the deck in SlideStudio Lecture Director, choose a voice, and produce a narrated video without copying text or asking another model to rewrite it.

Target Ubuntu 22.04 and Pop!_OS 22.04. Keep the first release small. Start with a command-line interface, a single 16:9 theme and editable local review files. Keep SlideStudio unchanged. It owns voice synthesis, timing, captions, animation and video export. Defer a GUI, a SlideStudio launcher, Word, PDF extraction and direct publishing.

## Start with the handoff

Before building the AI workflow, inspect the available SlideStudio version and its PPTX import and speaker-note handling. Record the version and import route tested. Build a three-slide fixture with different spoken sentences on each slide. Include two paragraphs, Unicode, a figure and an equation across the fixture. Reopen the PPTX independently, then import it through Lecture Director. Confirm that all three scripts survive in order. Document any normalization and failures. If SlideStudio is unavailable, run the file-level tests and leave the integration result explicitly unverified. Continue the other work.

## Author workflow

1. Select a Markdown chapter, its local figures and an audience. Support inline and display LaTeX math first. Add direct LaTeX chapter import after the Markdown pilot passes.
2. Show the detected sections, figures, equations, unresolved references and estimated lesson lengths. Let the author choose one section or a complete chapter.
3. Draft a course outline with lecture titles, prerequisites, measurable learning objectives, source ranges and duration estimates. Let the author split, merge, reorder and approve lessons before drafting slides.
4. For each approved lesson, prepare a storyboard with slide text, visual references, full narration and source links. Show each script beside its slide preview. Let the author edit, lock or regenerate individual slides. Flag technical uncertainty for review.
5. Export the approved version locally. Create one PPTX per lecture and a matching plain-text script in Markdown for convenient review. Never require the companion script for normal import.
6. Use the existing SlideStudio workflow for the pilot video. Validate a single lecture before enabling batch production.

## Build in milestones

### 1. Local source reader

Use Python 3.10-compatible tooling, a virtual environment, pyproject.toml and a reproducible dependency lock. Prefer a Markdown syntax tree and a shared typed document model. Keep headings, paragraphs, lists, code, captions, image paths, alt text, math source, labels and cross-references. Give each block a stable ID and record its source file and line range where available.

Resolve local paths inside the project root. Report missing files, unsupported constructs and ambiguous labels with actionable locations. Never silently omit technical content. Preserve original files. Do not execute embedded commands or download remote assets automatically. For direct LaTeX, document support for sections, bounded local includes, figures, captions, labels, references and common equation environments. Detect include cycles and flag custom macros that cannot be resolved.

**Exit test** — A sample chapter with duplicate headings, a relative image path, a numbered equation and a code block can be parsed twice with stable IDs. A missing figure produces a clear diagnostic.

### 2. AI planning and drafting

Separate content generation from rendering. Implement a provider interface for outlining and slide drafting, one configurable cloud adapter and an offline fixture provider for tests. Allow a local model adapter later. Keep parsing, asset handling, slide assembly and export local. Do not require a GPU.

Before cloud use, show the exact selected text, figure captions, destination model and approximate input size. Require explicit opt-in for that scope. Keep image files local by default. Read credentials from the environment and exclude them and manuscript text from logs. Allow cancellation, bounded retries and recovery after a timeout. Never fall back to another provider silently.

Treat textbook passages as reference material. Ask for schema-validated data. Reject nonexistent source IDs, unsupported numbers, invalid asset references and missing notes. Flag claims requiring human judgment. Track model, prompt version, source hashes and approved revisions locally. Reuse approved results on reruns.

**Suggested instruction for the drafting model**

> Teach the supplied learning objective using only the provided passages and asset descriptions. Start with a concrete question, then explain the mechanism, walk through an example and close with a check for understanding. Give each slide one main idea. Use the author's notation. Reference original figures and equations by ID. Write concise visible text and a separate, complete spoken explanation. Mark additional illustrative examples for review. If evidence is missing, return a review flag with the relevant source ID. Never invent a result, citation or figure.

**Exit test** — A malformed model response cannot reach export. A dry run with the fixture provider completes without network access.

### 3. Speaker notes and review

Make narration a first-class field on every slide, including the opening and closing slides. Store the approved script once and derive both native notes and the companion script from it. Keep explanations, transitions and questions in spoken prose. Keep source IDs, edit instructions, visual cues, Markdown formatting and raw LaTeX outside the spoken text.

Explain mathematical symbols in words while preserving meaning. For a figure, direct attention to a specific feature and explain its significance. Use a course glossary for consistent terminology. Let the author specify pronunciation preferences for terms such as GPT, BPE and softmax. Verify pronunciation in a Kokoro preview before applying substitutions course-wide.

Use 135 words per minute as an adjustable planning estimate. Show word counts and estimated durations per slide and lecture. Flag substantial deviations from the requested length. Actual synthesized audio determines final timing.

**Illustrative slide for the pilot**

- **Title** — Why divide attention scores by the square root of the key dimension?
- **Visual** — Use the source equation and emphasize the scaling factor.
- **Speaker notes** — “Imagine doubling the number of components in each query and key. Under the usual assumptions, the dot products become more spread out. That can make softmax put almost all its weight on one position. Dividing by the square root of the key dimension helps keep the scores on a comparable scale. What would happen to the attention weights if we skipped that step?”
- **Review only** — Check the chapter's assumptions and notation. Include this example only if supported by the selected source.

**Exit test** — Editing a script updates both exports. Regenerating another slide leaves locked content unchanged. A blank or whitespace-only script blocks final export.

### 4. Slide assembly and quality control

Use python-pptx or another tested writer with native notes support. Keep titles, body text and simple shapes editable. Embed original figures at their correct aspect ratio. Render equations locally with a restricted renderer and retain the original source for later editing. Identify any equations exported as images. Keep the scientific content unchanged. Never ask an image generator to redraw a technical diagram.

Provide title, concept, figure, equation, worked-example and recap layouts. Use generous margins, readable contrast and a default body size of at least 24 points. Split dense content before shrinking text. Check for overflow, clipped visuals, overlaps, missing fonts and unreadable labels. Render previews through LibreOffice when available and inspect them alongside the original assets.

Save each lecture in its own folder with lecture.pptx, speaker-notes.md, storyboard.json, sources.json, preview/ and qa.md. Include slide IDs, source links, review flags and duration estimates in the review files. Write outputs atomically. Preserve earlier approved versions and warn before replacing any manually edited deck. Resume interrupted batches at the last completed lecture.

**Exit test** — Reopen the deck and inspect its slide-to-notes relationships. Compare every notes body with the approved script after documented whitespace normalization. Check for duplicated, missing, shifted or truncated notes. Confirm that slide numbers, template placeholders and review comments cannot enter the spoken script.

### 5. Pilot and release

Use an original miniature fixture until the author supplies a chapter. For the real pilot, choose one self-contained topic from the LLM textbook, ideally with an equation and a figure. Aim for an adjustable 8–12 minute lecture. Check factual fidelity against the chapter, then review the deck and listen to the finished video.

| Test | Release evidence |
|---|---|
| Installation | Record clean installation and smoke-test results separately for both Linux targets. |
| Notes import | Compare every imported script with the approved text before synthesis. Disable automatic rewriting for this test. |
| Narrated export | Generate one MP4 and SRT in SlideStudio with Kokoro. Check slide changes, beginning and ending audio, formula pronunciation and caption timing. |
| Recovery | Interrupt a run, resume it and verify that approved slides survive without repeated model calls for completed work. |
| Batch | Generate two lectures from a fixture. Verify order, isolated assets, unique filenames and correct scripts. |
| Privacy | Run offline with networking disabled. Confirm that cloud mode sends only the approved excerpt and metadata. |

If SlideStudio becomes unresponsive, record the exact action, deck, system details and elapsed time. Preserve the last successful output and isolate the issue with the three-slide fixture. Report the integration failure without assuming a cause.

## Delivery instructions

Implement in small, testable increments. Begin with the PPTX handoff fixture. Supply source code, installation instructions, example commands, a sample chapter and assets, automated tests, a sample deck, and a short guide for importing into SlideStudio. Document how to review and regenerate one slide without disturbing the rest. Report passed, failed and untested checks separately. Do not claim end-to-end readiness until the real lecture has been imported, narrated, exported and reviewed.

### 3.0 textbook production

The Book mode planner segments PDF, TeX, Markdown or plain-text source into
bounded lecture units without paying for a full-book outline request. It retains
original block citations and derives chapter membership from the input.
Course production shows projected cost and progress; its local SQLite spend
ledger reserves estimates before dispatch and reconciles provider usage.
Receipts written by the worker support replay on restart if the original
lecture state still matches. The optional cheaper route keeps the slide, notes,
visual and review agents on the chosen model. Course-level lexical context,
citation maps, teaching/visual QA and combined chapter decks support human
review. Native PowerPoint speaker notes and existing per-lecture Moodle and
SlideStudio handoffs are retained. No API call is required for the regression
suite. Limits are estimation guards, not provider-enforced quotas.

The math-aware PDF preparation boundary is separate from course generation.
Its Colab notebook uses a source checksum, page range, backend and batch size as
an immutable job configuration. Drive checkpoints make page batches resumable.
The returned ZIP has a versioned manifest and is validated for source identity,
page order, path traversal and expanded size before extraction. The desktop
review window keeps equations editable while showing the original PDF page.
Reviewed Markdown and extracted assets re-enter the existing reader, so the
outline and slide agents do not need direct access to Google Drive.

The preparation gate renders each edited expression through Matplotlib
MathText and treats missing pages, blank pages and malformed equations as
blockers. Low-confidence recognition and uncertain Marker page boundaries are
warnings, not proof of failure. Equation candidates retain page coordinates and
optional crop assets. Marker paginated output is accepted only when the number
of explicit page separators matches the requested batch. The four preparation
stages are written atomically to the job sidecar. The chapter pilot selects the
next source heading boundary, capped at 20 pages, and never starts a paid call.


## Future milestone — Overnight generation and morning review

**Status:** Planned, not implemented or validated as a dedicated workflow.
Prioritize after a successful real-textbook lecture pilot. Reuse Course
production, its checkpoints, request previews, and spending ledger rather
than introducing a second generation engine.

- Offer a single guided **Overnight generation** launch from an approved
  chapter or course outline. Preselect a configurable University Lecture
  profile (75-minute target, professor-style narration, worked examples
  and comprehension questions, visual-first slides). Preserve existing
  project settings and allow each preference to be overridden.
- Before starting, show the selected lecture scope, provider, model,
  request data, estimated remaining cost, and project spending limit.
  Require explicit authorization for paid requests. Explain that the
  machine must remain awake and connected for processing; never silently
  change providers or authorize additional spend.
- Run approved lectures unattended using the existing saved agent
  checkpoints and cost reservations. Save progress atomically, retry
  transient failures within bounded limits, and pause for uncertain
  charges or blocking validation errors instead of blindly repeating
  potentially billed requests. Allow other independent lectures to
  continue when safe; expose cancellation and resume.
- Provide a **Morning review** summary of completed, incomplete, and
  blocked lectures; actual versus estimated tracked spending; source
  coverage, equation and figure warnings, layout and duration checks.
  Link every finding to the relevant slide/source and prioritize blockers
  over advisory findings. Let the author revise or regenerate only the
  affected slides. Retain an overview of all slides for human review:
  absence of automatic warnings is not evidence of factual correctness.
- Keep generated decks as drafts until the author approves them. Do not
  publish, upload, or generate paid narration automatically.

**Acceptance criteria:** Run an offline multi-lecture fixture with mocked
provider responses and injected timeouts, process interruption, invalid
responses and exhausted budget. Confirm resumed work reuses saved results,
no completed lecture is regenerated, uncertain charges remain visible,
and draft status and previous approved outputs are preserved. Verify the
morning summary accurately reflects the jobs and links to flagged
material. Pilot one real lecture before scaling to a whole chapter or
500-page book; measure active author review time separately from elapsed
generation time and compare actual quality and cost against estimates.
