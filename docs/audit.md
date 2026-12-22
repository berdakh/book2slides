# Audit of the Book2Slides 4.0 workflow

Method: read the generation path, ran the test suite, and ran `plan --book` on a real 417-page textbook
(*Mathematics for Machine Learning*). No paid model calls were made with the old pipeline, so findings about its
generated slides come from its code and its measured inputs.

## What goes wrong, in order of damage

1. **The model never sees the book.** `b2s_pdf.read_pdf` sends extracted text. For Example 3.11 the matrices arrive as
   `6 0 0 0 1 2 1 1 1`, detached from their equations. The Math OCR, Colab, Marker and equation-review features
   all exist to repair this one decision.
2. **Lectures are word-count slices.** `b2s_book.segments` cuts at 1,050 words or 20 blocks. The test book became 234
   "lectures": 99 were titled "Selected reading" and 23 took a sentence fragment as title, such as `Section 4.1).`
   The objective is always "Explain *title* in your own words." At six calls each, that is 1,404 paid calls.
3. **Slides are too small to teach with.** Titles are limited to 38 characters and bodies to three lines of 52
   (`b2s_draft.fits_slide`). Longer text is cut with "…" by `fit_generated`. Each slice gets 2 to 4 slides by default.
4. **Most figures are missed.** The reader found 29 figures and 36 tables in the whole book. The visual agent is told that it
   cannot see images, so it chooses by caption or draws generic flow boxes.
5. **Checks measure form, not quality.** Every passage must be cited, and every number must literally occur in the cited
   text, so a deck fails for computing a correct intermediate result. Nothing looks at a rendered slide.
6. **Six agents pass summaries along.** Narration is written before visuals exist and is told not to mention them.
7. **Claude requests can run out of room.** `b2s_claude.request` allows 8,192 output tokens, which on current models
   includes thinking. The cost estimate does not count thinking.
8. **The program outgrew the task.** 21,600 lines in 66 flat modules (tests not included), with circular imports between the GUI files, and
   more code for simulations, a Python console, video and Colab than for writing a lecture.

The test suite had 294 passes and 1 failure (`test_ollama.py::test_resume_after_long_slide`; it fails with Python 3.13, other
versions were not tried). None of the problems above can make a test fail.

## What replaces it

| | 4.0 | bookdeck |
|---|---|---|
| Input to the model | Extracted text | The PDF pages and cropped figures |
| Unit | About 1,050 words | A chapter or section, for a given number of minutes |
| Calls per lecture | 6 agents | 1 to write, 1 to review what was rendered |
| Slide capacity | 3 lines | Whatever fits at 17 to 24 pt, measured |
| Quality check | Citations and number matching | Rendered slides compared with the book |
| Steps for the user | Import, outline, approve, generate, review, export | `make`, then `revise` if needed |

Video stays with SlideStudio, which reads the speaker notes.

## Not carried over

Moodle packages, flashcards, simulations, local Ollama models, Markdown/Beamer export and OpenAI models existed only in the old
workflow. It was removed in 5.0; its last version is commit `58df544`.
