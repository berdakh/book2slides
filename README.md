# Book2Slides

Version 0.2 adds Markdown inspection and lecture planning. You can review a chapter, select a section and approve an editable outline. The [sample deck](examples/lecture.pptx) uses the separate [storyboard exporter](examples/storyboard.json). Generating narrated storyboards from approved outlines is the next step on the [roadmap](docs/development.md).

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

Passed eleven tests (six planning tests and five handoff tests) with Python 3.12.16 and SlideStudio 1.7.0 at 8723b4f. Ran the installed CLI in a virtual environment using preinstalled packages. The original three scripts matched the editable importer manifest exactly. The writer normalizes line endings to LF and strips outer whitespace. The independent XML check follows presentation order, forward and reverse notes relationships and only the body placeholder. SlideStudio tools.deck also strips outer whitespace.

To include the optional SlideStudio test, make SlideStudio's dependencies available and run from this checkout with the appropriate source path.

```bash
TEST_SLIDESTUDIO=1 PYTHONPATH=../slidestudio/src python -m unittest -v
```

Blocked here by missing PySide6 and LibreOffice • full Lecture Director UI and rendered import. Only the editable tools.deck worker ran, using pypdfium2 5.13.0. No automated test failed.

Untested • clean Ubuntu and Pop!_OS 22.04 installation, real textbook pilot, Kokoro, video and caption export, visual review, network isolation and batch recovery.

The 0.2 CLI smoke test used Python 3.12.16 with preinstalled dependencies on Debian 13 and Pandoc 3.1.11.1. Verified chapter and section planning, approval and legacy PPTX export. Cloud tests used a mock transport for consent scope, failure handling and retries. Live model output and billing were not tested.
