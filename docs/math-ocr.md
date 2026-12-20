# CPU math OCR pilot (Linux first)

No model or API is required for the default path. Existing research stages, saved
course projects, Colab and SlideStudio remain unchanged. Equation detection groups
PDF glyph fragments into source crops, including stacked math and formulas without
an equals sign. It is heuristic and display-oriented, not a general layout model.

## In the Research Workspace

1. Choose a PDF, create a run, **Extract PDF blocks**, **Render source visuals**.
2. In Results select an Equation and open **Math OCR / equation review**. Choose
   **Recognize selected · PDF text** (or recognize all pending PDF-text candidates).
   Simple linear equations and clear indices can be recovered without neural
   inference. For recognized Computer Modern / AMS font encodings, a bounded
   geometric parser also handles bold Latin letters/digits, blackboard-bold
   Latin capitals, nested scripts, one fraction and one radical (including a
   matched large-parenthesis pair around a fraction). Unsupported layouts,
   fonts, multiple rules, accents and large operators abstain. Every result
   remains a candidate requiring explicit comparison to the source crop.
3. On image-only pages select the original Page, choose **Add equation crop from
   selected page**, and drag around the full expression. A new visuals revision
   preserves previous files; current downstream stages are invalidated as usual.
4. Optionally use **Recognize selected · pix2tex CPU** on a crop. See setup below.
5. **Review / approve LaTeX** opens the source crop and editable math. Compare every
   token and correct it, then approve explicitly. Reject retains the crop. No
   recognition output is automatically approved, and rerunning recognition does
   not overwrite approved/rejected records.
6. **Export reviewed equations to Markdown** saves a standalone companion
   `equations.md` next to visuals.json; every equation retains a relative crop link.
   Keep the research directory intact. Rerun **Draft slide plan** to incorporate
   approvals; the standard research PPTX still shows the original crop, with
   approved LaTeX in notes. Existing plans remain snapshots until deliberately
   regenerated or revised.
7. In Markdown Studio, **From research** copies the new plan to an editable
   lecture. Approved, still-current formulas become display math; other formulas
   are crops. The original equation images and equation-provenance.json are kept.
   Pandoc can export native Office Math with the existing linear fallback, or
   Beamer; not every expression is supported by every renderer.

Review states are checkpointed atomically in `math.json` with page, crop
coordinates, SHA-256, backend, runtime, status, error and reviewed LaTeX. A new
automatic visuals run starts new crop reviews; adding a manual crop carries forward
valid earlier reviews. Do not delete old revision folders; they may hold crops
referenced by newer revisions. Source and crop fingerprints prevent accidental
reuse of stale approvals. This is not a cryptographic signature of authorship.
PDF candidates now carry a recognizer version: recognize all pending refreshes
unreviewed older-version candidates, without modifying approvals or rejections.
Legacy PDF math-extension control glyph codes are marked unreadable in plain
text/notes before XML export; native math recognition still reads raw glyphs.

## Optional image reader: pix2tex

The pilot deliberately does not add PyTorch/pix2tex to Book2Slides' mandatory
requirements. Install in a **separate** Python environment from the upstream
pix2tex project, selecting CPU PyTorch. The adapter was exercised with
pix2tex 0.1.4, torch 2.5.1+cpu, torchvision 0.20.1+cpu, transformers 5.27.1
and tokenizers 0.23.3 on a Linux Python 3.12 host, not Pop!_OS 22.04. This is
an experimental backend, not a validated dependency lock or an accuracy claim.
Prefer a tested environment; do not upgrade existing Book2Slides/SlideStudio
dependencies for this pilot. Independently verify provenance/license and integrity
of official weights before using them; do not load random checkpoints.
Set these variables before launching Book2Slides or running the CLI:

```bash
export B2S_MATH_PYTHON="$HOME/.venvs/b2s-math/bin/python"
export B2S_MATH_WEIGHTS="$HOME/models/pix2tex/weights.pth"
```

An optional trusted image_resizer.pth can be placed next to weights.pth.
The worker uses restricted tensor-only checkpoint loading, CPU thread caps,
120-second per-crop timeout (CLI configurable), disables the clipboard and
Python-level outgoing connections, and removes common API tokens. The Python
network guard is not an OS sandbox; use only trusted code and model files.
No setup or weight downloads are triggered by Book2Slides. An error, timeout,
invalid or blank prediction remains needs_review. Do not use full-book pix2tex
batching until a real acceptance test demonstrates adequate accuracy and speed.

## Reproducible CPU checks

From the Book2Slides checkout, after the normal install. The original synthetic
scientific fixture needs a working TeX Live pdflatex with amsmath/amssymb and
font maps (on Ubuntu/Pop!_OS, texlive-latex-base and texlive-latex-recommended).
The tests require the normal PDF, GUI and test dependencies, plus Pandoc for
the conditional native Office Math check.

```bash
python math_ocr_fixture.py /tmp/b2s-math-fixture
python benchmark_math_ocr.py /tmp/b2s-math-fixture --output /tmp/b2s-math-results.json
python benchmark_math_ocr_v2.py generate /tmp/b2s-advanced-math-fixture
python benchmark_math_ocr_v2.py measure /tmp/b2s-advanced-math-fixture --output /tmp/b2s-advanced-math-results.json
QT_QPA_PLATFORM=offscreen python -m unittest -v test_math_ocr test_pdf test_research test_markdown
```

A direct CLI exercise on the fixture:

```bash
RUN=$(python -m b2s_research_pipeline create /tmp/b2s-math-fixture/digital.pdf /tmp/b2s-runs --pages 1-4)
python -m b2s_research_pipeline extract "$RUN"
python -m b2s_research_pipeline visuals "$RUN"
python -m b2s_research_pipeline math-recognize "$RUN"
# Inspect the active visuals.json in the run's run.json manifest.
# Use the relative path of a particular Equation asset.
python -m b2s_research_pipeline math-review "$RUN" "$ASSET" --latex 'y=mx+b'
python -m b2s_research_pipeline math-markdown "$RUN"
python -m b2s_research_pipeline plan "$RUN"
```

For a scan, use math-crop RUN PAGE X0 Y0 X1 Y1 (unrotated PDF points, top-left).
For image inference: math-recognize RUN --asset ASSET --backend pix2tex
--threads 4 --timeout 120. No external services are used.

The benchmark counts a crop as usable when it covers at least 90% of its
ground-truth box and is at most twice its area. LaTeX exact match ignores spaces
and braces around one-character indices only; this is not symbolic equivalence.
The synthetic fixture is a small regression sample, not independent textbook
validation. Multi-column displays, unusual fonts, broken text maps, noisy scans,
and equation numbering require further tests. Automatic scan localization and
general complex-math OCR are not claimed.

## Advanced digital fixture

The new fixture uses 25 independently specified LaTeX formulas on 25 digital
single-equation pages (15 development, 10 post-development challenge examples).
It tests style and nested script hierarchy, including multi-head attention,
scaled dot-product attention, simple radicals, accents and unsupported matrices.
The exact-match metric normalizes whitespace, single-character script braces
and the upright softmax operator spelling only. No algebraic or generalized
textbook accuracy claim follows from this benchmark.

On the CPU-only test container, PR #20 commit b374473 emitted 3 wrong
candidates (0 exact / 25), abstaining 22 times. The updated recognizer emits
17 exact / 25, no wrong candidates and 8 abstentions. All 25 crops pass the
geometric criterion in both versions. The development set has 10 exact / 15;
the challenge set has 7 exact / 10. This is a targeted single-font family
synthetic benchmark, not a blind external evaluation. No image OCR model
accuracy or actual Pop!_OS laptop performance is inferred.

To compare an earlier trusted checkout, supply its local source module:
`python benchmark_math_ocr_v2.py measure /tmp/b2s-advanced-math-fixture --baseline-module /path/to/trusted/old/b2s_math_ocr.py`.
Only use code you trust; this option imports it as Python.

## V3 — matrices, sums, integrals and LibreOffice

The local PDF recognizer now handles selected Computer Modern two/three-row
rectangular grids, bracket vectors, limits on common summation and integral
glyphs, and summation inside a simple fraction. All results are candidates.
A two-row, single-column parenthesized grid may be a binomial; it deliberately
abstains. Multiple integrals, larger/misaligned grids, cases, determinants and
unknown font encodings may still require the crop or manual LaTeX review.
Previously approved equations are not overwritten when upgrading.

The additional original synthetic benchmark (14 development and 10 challenge
formulas) compares against a trusted V2 checkout:

```bash
python benchmark_math_ocr_v3.py generate /tmp/b2s-math-v3-fixture
python benchmark_math_ocr_v3.py measure /tmp/b2s-math-v3-fixture --output /tmp/b2s-math-v3-results.json
python benchmark_math_ocr_v3.py measure /tmp/b2s-math-v3-fixture --baseline-module /path/to/trusted/v2/b2s_math_ocr.py
```

The V3 metric also removes explicit thin-space commands (`\\,`), which
cannot reliably be recovered from glyph positions. On the 24-page digital
fixture the V2 baseline abstained on all 24; V3 reconstructed 18 exactly,
abstained on 6 (two without usable crops), and emitted no incorrect candidates.
The original 25-equation V2 metric yields 19 exact, 6 abstentions and no wrong
candidates with V3. These are small Computer Modern regression fixtures,
not scan or real textbook acceptance results.

In Markdown Studio, select **LibreOffice typeset (.pptx)** and **Pandoc**.
The ordinary PowerPoint export is unchanged and continues to retain editable
Office Math with its compatibility fallback. The typeset path compiles
standalone display equations using local TeX Live (no network, no shell escape)
and embeds high-resolution equation PNGs on white backgrounds into the PPTX.
The source Markdown remains editable, and speaker notes remain present.
Equation images themselves are not editable Math objects in Impress.
Inline math, notes, and display math not isolated in its own paragraph stay
on the existing compatibility path; inspect the manifest's remaining count.
The build stops with a diagnostic on unsupported or oversized TeX rather than
silently emitting broken math. On Pop!_OS use the existing TeX/Pandoc install
option and LibreOffice for previews.

```bash
python -m b2s_markdown build lecture.md exports --format pptx-libreoffice
python -m b2s_markdown build lecture.md exports --format pptx
```
