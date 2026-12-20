# Book2Slides 4.0: Markdown Studio

Markdown Studio is an additional authoring workspace in the existing textbook-to-course desktop. It does not migrate, overwrite or delete existing JSON plans, agent checkpoints, projects, PowerPoint decks or Python research runs.

## Install

On Ubuntu / Pop!_OS 22.04:

```sh
./install.sh --with-markdown --no-launch
```

The optional flag installs Pandoc and the TeX Live packages for Beamer. Install Quarto separately using the official Linux installer at https://quarto.org/docs/get-started/; make sure `quarto` is on PATH. The installer checks the existing Markdown reader and installs a private Pandoc if the system binary is too old. Markdown Studio uses this private binary even when the desktop launcher has not activated the virtual environment. Run `book2slides markdown doctor` (or `.venv/bin/python -m b2s_markdown doctor`) to see binary availability; this is not a complete TeX compile or compatibility check.

Open the Textbook-to-Course Studio, choose **Markdown studio**, and use:
- **New / Open** to create or edit an independent `.md`, `.markdown`, or `.qmd` lecture.
- **From lecture** to create a separate Markdown draft for the selected course lecture. A completed agent draft imports its text, speaker notes and referenced PDF/raster figures or LaTeX math. If no completed agent draft exists it creates an outline and separate source passages for instructor editing. Complex drawing/arrangement and animations remain in the original slide board.
- **From research** to copy a completed Research IDE slide plan and its candidate figure/equation crops into a new draft. Verify the candidates against the source before teaching.
- **Insert figure** copies a local image into the lecture's figures directory.
- **Build / preview** (F5): select Pandoc or Quarto, then PowerPoint, Beamer PDF or Reveal.js HTML. Native exports are opened with **Open export**. PPTX previews use LibreOffice Impress when present; Beamer uses its actual PDF pages. Reveal.js opens in an external browser.
- **Save** (Ctrl+S) writes atomically with an external modification check. Use a separate lecture directory for relative image paths. Rendering runs in a subprocess with timeout, and each completed build receives its own immutable revision folder with build manifest, log and source snapshot.

## Portable Markdown convention

```markdown
---
title: A scientific lecture
author: Instructor
---

## One slide per heading

$$
y = \sum_i w_i x_i
$$

![Example](figures/example.png){width=60%}

::: notes
Spoken instructor explanation and source citation.
:::
```

Use level-two headings and ordinary Pandoc Markdown, local PNG/JPEG, standard LaTeX math, code fences, tables and column divs. Save instructor notes in `::: notes` blocks. The optional title metadata produces a title slide. This first release is intentionally a portable subset: unsupported YAML metadata is ignored, raw HTML/TeX is disabled, remote image fetches and path traversal are rejected, and Quarto code-cell execution is disabled on export. Run trusted Python intentionally in the existing Research IDE, save the generated figure locally, then insert it. Render trusted content only; this is not a hardened hostile-document sandbox.

```sh
book2slides markdown build lecture.md exports --engine pandoc --format pptx
book2slides markdown build lecture.md exports --engine quarto --format beamer
book2slides markdown build lecture.md exports --engine quarto --format revealjs
```

Beamer can also choose `--theme Madrid` (default), `default`, `Boadilla`, or `metropolis` if installed, and `--pdf-engine pdflatex|xelatex|tectonic`. Beamer builds include companion Pandoc-generated `lecture.tex` and its referenced assets. A local PowerPoint reference template is optional. HTML embedding may depend on third-party math resources; use the Beamer PDF for fully reliable offline viewing.

## Compatibility and review

PPTX exports retain native Office Math (OMML) plus linear notation fallbacks for viewers that do not support it; the underlying Markdown preserves the exact LaTeX. Impress may display linear notation rather than typeset fractions, while PowerPoint can use the native math choice. Complex unsupported fallback formulas show an explicit review marker, never a misleading approximation. Beamer PDF and Reveal.js provide typeset math; notes in Beamer source are hidden in normal PDF output, and PPTX notes are stored separately from the slide body.

Markdown, source figures, and speaker notes can be carried into future revision builds without calling a provider again. The existing Claude/OpenAI multi-agent workflow is still used for paid drafts, with explicit approval and budget controls. No AI API call is performed by the Markdown renderer. The original course parser and crop detector limitations remain; review their chapter boundaries and scientific regions, or author from the original LaTeX/Markdown source.
