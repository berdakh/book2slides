# Book2Slides

Version 0.4 turns one approved lesson into an editable PowerPoint with full speaker notes. Start with [installation](#run-locally), then try the [offline walkthrough](#offline-walkthrough) or [draft with a model](#draft-one-approved-lesson). The [development brief](docs/development.md) tracks broader goals.

## Slide design and equations

[Download the six-slide PowerPoint](examples/showcase/lecture.pptx) · [Inspect the source](examples/design.json) · [Read the speaker notes](examples/showcase/speaker-notes.md)

![Six slides about moving averages rendered by LibreOffice](examples/showcase/overview.jpg)

After installing the project, run this offline example.

```bash
book2slides examples/design.json out/showcase
```

The 16:9 theme uses editable headings, body text, geometric shapes and progress bars. The exporter chooses title, concept and recap by position. An original figure or equation takes precedence. Set the optional `layout` in a draft slide or legacy row to select a compatible layout. Use `worked-example` for a calculation or walkthrough. Set it before review and keep slide IDs and citations intact.

| Layout | Intended use |
|---|---|
| title | Opening question and brief context |
| concept | A principle and its explanation |
| figure | Local image at its original aspect ratio |
| equation | Centered expression with a short explanation |
| worked-example | Calculation, diagram or text walkthrough |
| recap | Closing question or takeaway |

For a legacy JSON row, put the math expression in `equation` without dollar delimiters. Escape each backslash for JSON. For example, `"equation": "\\frac{1}{N} \\sum_{k=0}^{N-1} x_{t-k}"`. In the approved workflow, visuals reference original source blocks. The reader retains the math source in sources.json. To change a source equation, edit the chapter and reapprove the changed plan.

Short basic arithmetic remains editable text. Other single expressions use Matplotlib MathText and are embedded as transparent PNGs. No external TeX shell is invoked. Supported examples include fractions, sums, Greek symbols, roots, superscripts and subscripts. Custom macros, full LaTeX documents, multiline environments and oversized expressions require revision. Check notation against the original after rendering.

Install LibreOffice Impress and Poppler utilities for slide images. On Ubuntu the packages are `libreoffice-impress`, `poppler-utils` and `fonts-dejavu-core`. The exporter uses a temporary LibreOffice profile, writes preview/001.png and subsequent pages, and records preview status in qa.md. The review page includes rendered images when available and falls back to HTML if conversion is unavailable. Review keeps the temporary PowerPoint private to the staging directory. Publish writes the final deck.

The fitter measures DejaVu Sans, wraps text and checks content boxes for overlap and off-slide placement. Body text stays at 24 points or larger. If a slide cannot fit, split the content and narration manually to preserve their alignment. Inspect diagram labels and mathematical details visually. Text inside supplied images is not measured.

## Plan a chapter

Install the Python project below and put Pandoc on PATH. The Markdown reader uses the Pandoc 3.1.11.1 CommonMark syntax tree with source positions and dollar math. Older system packages may lack these extensions. Check with `pandoc --version`. The original PowerPoint command works without Pandoc.

```bash
book2slides inspect examples/sections.md
book2slides plan examples/sections.md out/plan.json --audience "Engineering students"
# Review the lessons in out/plan.json before approval.
book2slides approve examples/sections.md out/plan.json out/approved.json
```

Use `--section b-434c2ed872e8-1` on inspect or plan for just the first Window section of the example. IDs distinguish repeated headings. Selecting a parent includes child sections. The summary shows direct content per heading. Use `inspect examples/sections.md --json` for exact blocks, line ranges and diagnostics. Estimates use source word counts at 135 words per minute. Adjust with `--wpm`. Recalculate from narration once scripts exist.

The offline template groups blocks under headings. It provides placeholder objectives and leaves prerequisite lists empty for the author. Review every title, objective, prerequisite and warning. Edit the lessons array to reorder entries, split one by distributing source_ids, or merge entries by combining their IDs. Retain every selected block and leave sources intact. Approval rechecks the chapter and local asset hashes, validates lesson fields and coverage, recomputes estimates and ranges, and writes a separate revision. Existing files are protected. Store plans privately because they contain the selected manuscript.

### Optional AI outline

Use a model supporting JSON object responses through OpenAI Chat Completions. Replace MODEL_NAME with the model available to you.

```bash
book2slides plan examples/sections.md out/ai.json --audience "Engineering students" --model MODEL_NAME
```

This previews the selected Markdown, captions, audience, model, request size and consent digest locally. Review the terminal output privately. Raw Markdown includes embedded paths and any inline data. No image files are attached. To send, set OPENAI_API_KEY in the environment and repeat the command with `--consent DIGEST` using the displayed digest. Any change to the request requires a fresh preview. Cancel with Ctrl+C. Transient errors retry twice. A retry can incur another charge. There is no fallback. Use approve locally without another model request.

Validation checks structure, references to selected blocks, coverage and unsupported numeric literals. It cannot prove scientific accuracy. Review claims and mathematical meaning against the cited lines.

### Markdown boundaries

Keep local figures under the chapter directory. Remote images and paths escaping that directory are flagged. Use inline image syntax with optional quoted caption, dollar-delimited math, labels such as `{#fig:window}` or `\label{eq:mean}`, and references such as `@fig:window` or `\eqref{eq:mean}`. The reader preserves code and lists. Tables and raw markup require review. Inputs with unmapped lines, including some metadata and reference definitions, stop with a location. Direct LaTeX chapter import is pending.

## Draft one approved lesson

After installation and outline approval, run the following with your chapter and approved plan. Replace MODEL_NAME with a model supporting JSON object responses on OpenAI Chat Completions.

```bash
book2slides draft examples/sections.md out/approved.json out/slides.json --lesson 1 --minutes 1 --model MODEL_NAME
```

The first run only previews the request. Check the selected lesson, audience, objectives, glossary and passages. Set OPENAI_API_KEY in your environment and repeat the command with the printed `--consent DIGEST` to send it. Only the selected lesson's passages and relevant metadata are sent. Raw Markdown can contain paths, embedded data and references. Figure files stay local. Model calls may incur charges. A failed or malformed response does not automatically trigger another provider. Review factual accuracy, including spoken numbers, yourself.

Lesson numbers start at one. The default target uses the estimated source duration. Choose a realistic target for the available material. Pass `--glossary terms.json` for a JSON map such as `{"BPE":"byte pair encoding"}`. Glossary entries guide terminology. Preview pronunciation in Kokoro before applying substitutions. Book2Slides does not synthesize speech.

### Review and publish

```bash
book2slides review examples/sections.md out/approved.json out/slides.json out/review
# Open out/review/review.html locally and inspect all scripts and citations.
book2slides publish examples/sections.md out/approved.json out/slides.json out/lecture --approve DIGEST
```

Replace DIGEST with the exact value printed by review after checking that version. Publication here writes local files only. The output folder contains lecture.pptx, speaker-notes.md, storyboard.json, sources.json, review.html, qa.md and referenced images. Each script is written into the slide's native notes and checked independently against the original text. Reuse the approved deck without another model request.

Review flags, source links, duration estimates and glossary text stay outside the spoken script. A deviation above 20 percent triggers a length warning. Simple short equations remain editable text. MathText equations are rasterized with source retained. Figures must be local PNG or JPEG files. Inspect long lines and formulas in your presentation application.

### Edit, lock or regenerate

Edit title, body or notes in the draft JSON. Preserve IDs and source links. Set a slide's locked field to true to protect it from regeneration. To replace only the second slide, use the same model and a fresh destination.

```bash
book2slides regenerate examples/sections.md out/approved.json out/slides.json out/revised.json --slide s2 --model MODEL_NAME
```

Preview and consent again. The replacement request includes the target slide, its position and the selected lesson's source context. Other scripts are excluded. Review out/revised.json in a new folder before publishing. Changes invalidate the old approval digest. Keep the original draft and approved outline for revisions.

### Offline walkthrough

The hand-authored fixture is specific to examples/chapter.md. It exercises the complete local workflow without calling a model. It does not adapt to custom objectives or generate new content. See the [exported example](examples/pilot/lecture.pptx) and [script](examples/pilot/speaker-notes.md).

```bash
book2slides plan examples/chapter.md out/demo/plan.json --audience "Engineering students"
book2slides approve examples/chapter.md out/demo/plan.json out/demo/approved.json
book2slides draft examples/chapter.md out/demo/approved.json out/demo/slides.json --fixture --minutes 0.75
book2slides review examples/chapter.md out/demo/approved.json out/demo/slides.json out/demo/review
# After reviewing the HTML, substitute the printed digest below.
book2slides publish examples/chapter.md out/demo/approved.json out/demo/slides.json out/demo/deck --approve DIGEST
```

## Run locally

Use Python 3.12 with venv and DejaVu Sans. The lock covers the tested Python 3.12 runtime. For Python 3.10 use pip install -e . without the lock until a compatible lock is tested.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.lock -e .
book2slides examples/storyboard.json out/v1
python -m unittest -v
```

### Legacy storyboard exporter

Edit one notes field in examples/storyboard.json, leaving the other entries intact. Keep the figure next to the input. Run the same command with out/v2 and compare speaker-notes.md against v1. Existing folders are protected. This rebuilds the whole deck from JSON. Manual PowerPoint edits do not round-trip. For AI regeneration and slide locks use the approved lesson workflow above.

Each slide needs a title, body and spoken notes. Optionally supply a local figure or a short plain-text equation. The sample equation is editable text. Keep copy short and inspect the layout manually. Read qa.md for layout details.

## SlideStudio handoff

1. Open Home → Lecture Director. Add examples/lecture.pptx as the only deck and select a fresh output folder.
2. Choose editable import. Preserve existing notes and disable rewriting. Compare all three scripts in order with examples/speaker-notes.md before synthesis. The companion file is only for review.
3. Check the first slide's paragraph break, the shaded region on slide two and the arithmetic on slide three. Preview Kokoro, then review the exported MP4 and SRT for pronunciation, timing and complete opening and closing audio.

## Verification

Passed 23 tests (five layout, seven drafting, six planning and five handoff tests) with Python 3.12.16 and SlideStudio 1.7.0 at 8723b4f. Ran the installed CLI in a virtual environment using preinstalled packages. The original three scripts matched the editable importer manifest exactly. The writer normalizes line endings to LF and strips outer whitespace. The independent XML check follows presentation order, forward and reverse notes relationships and only the body placeholder. SlideStudio tools.deck also strips outer whitespace.

To include the optional SlideStudio tests, make SlideStudio's dependencies available and run from this checkout with the appropriate source path.

```bash
TEST_SLIDESTUDIO=1 PYTHONPATH=../slidestudio/src python -m unittest -v
```

The six-slide showcase passed both editable and rendered imports using the SlideStudio tools.deck worker with pypdfium2 5.13.0. Every script matched in order. All six rendered pages retained their heading and body text. Reviewed all six LibreOfficeDev 26.8 preview images. Full Lecture Director GUI testing requires PySide6 and remains pending.

Untested • clean Ubuntu and Pop!_OS 22.04 installation, real textbook pilot, Kokoro, video and caption export, Microsoft PowerPoint rendering, network isolation and batch recovery.

The 0.4 CLI smoke test used Python 3.12.16 with preinstalled dependencies on Debian 13 and Pandoc 3.1.11.1. Verified chapter and section planning, approval, offline drafting, review, publication and legacy PPTX export. SlideStudio imported all three new scripts in order. The selected-lesson test verified that lesson two excluded lesson one from the request preview. Cloud tests used a mock transport for consent scope, failure handling and retries. Live model output and billing were not tested.
