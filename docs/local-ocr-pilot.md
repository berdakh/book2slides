# Experimental local math OCR pilot

Status: candidate source update for review. It is not a proven Mathpix replacement.
No neural weights or manuscript are included. The existing PDF/Colab routes are
unchanged, except that the existing equation reviewer can prefill an optional
valid OCR suggestion while retaining the extracted source text.

## Design

For born-digital PDF pages, use the existing PyMuPDF text layer, region detection,
and bounding boxes. Crop only isolated equation candidates and retain original
page previews and figure/table crops. Optionally ask pix2tex to propose LaTeX from
the candidate crop, and accept a suggestion into the review field only when the
existing restricted MathText parser can render it. Always review the crop against
the proposed expression before choosing Use reviewed source. This syntax gate
does not verify mathematical equivalence. Repeated or otherwise ambiguous
source lines are retained as image candidates rather than replaced.

Scope intentionally limited to 1–20 pages per pilot. There is no full-page OCR,
image-equation detector, structured table recovery, checkpoint/resume, or
production-wide automation in this patch. Image-only and inline equations may be
missed, and a complex valid expression may exceed MathText's supported syntax.
The initial recognition pass never rewrites the source PDF. The review manifest
preserves the extracted line and the separate suggestion. Keep outputs and the
source private.

## Run (Linux pilot)

From the Book2Slides environment, install the existing PDF dependencies.
Use a separate test environment for pix2tex and CPU PyTorch to avoid disrupting
a working installation. Verify current upstream package and weight licensing,
versions and compatibility with the actual Python environment first.

```bash
python -m pip install -e '.[pdf]'
python -m unittest -v test_local_ocr test_colab
python benchmark_local_ocr.py --pages 20
python -m b2s_local_ocr textbook.pdf local-prep.zip --first 1 --last 10
```

Once pix2tex and compatible CPU dependencies are installed, a real model run
can be tried on a disposable small page range (the first initialization can
download model checkpoints; no manuscript is sent to an external API by this
adapter):

```bash
python -m b2s_local_ocr textbook.pdf neural-prep.zip --first 1 --last 10 --engine pix2tex
```

Open the original PDF in Book2Slides and select Import Colab results with the
new ZIP, not an unrelated saved Colab job. Use a fresh review session; compare
every suggested equation against its crop, manually correct or dismiss false
detections, and save reviewed Markdown. Do not overwrite your original
manuscript. Test on Linux and Windows separately before distribution.

## Research and evidence

- Pix2TeX: https://github.com/lukas-blecher/LaTeX-OCR — image-to-LaTeX inference;
  narrow crop adapter and upstream Python API with CPU configuration.
- Pix2Text: https://github.com/breezedeus/Pix2Text — candidates for full-page
  math/layout detection with newer models; benchmark detection recall, speed
  and the applicable weights license separately before integrating.
- Marker: https://github.com/datalab-to/marker — existing optional whole-page
  Colab path; keep it for difficult/scanned pages until alternatives are verified.
- Mathpix Snip: https://mathpix.com/pricing/snip — optional paid-service
  benchmark only with explicit user approval and permission to upload source.

### Measured this session (synthetic, not accuracy)

Python 3.12.16, PyMuPDF 1.26.6. 20 synthetic pages each included one simple
text-layer equation and one equation raster. Extraction found 20 text
candidates and retained the 20 raster equations as figure crops. It did not
recognize the raster equations. A stub produced 20 renderable suggestions,
which validates the plumbing only, not actual OCR accuracy.

| Workload | Wall time (seconds) |
|---|---:|
| Existing PyMuPDF text and region metadata | 0.030 |
| New extraction, crops and ZIP | 0.655 |
| Same pipeline with mocked recognizer and syntax checks | 1.368 |

The 20-page archive was 302106 bytes. One timing run, on the execution
environment, with a repeated simple fixture; not a throughput estimate for
the author's laptop or 500-page book. 19 tests passed (7 new local tests,
12 existing Colab preparation tests). PySide6 was unavailable, so the GUI
change was syntax-checked, not launched. Pix2TeX and Torch were absent and
package lookup did not provide a distribution in this environment; no real OCR
weights were loaded or recognition quality measured.

### Next validation

Create a 10–20 page ground-truth sample from the author's original TeX and PDF
with fractions, matrices, aligned equations, subscripts, inline math and
image-only/scanned equations. Compare detection precision/recall and normalized
expression fidelity by human review; compare wall time, peak RAM, rejected
formulas and author correction time for Pix2TeX, Pix2Text and Marker. Use actual
model results to decide whether to expand detection and enable a default
local route. Do not extrapolate the synthetic results to a full textbook.
