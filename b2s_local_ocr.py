"""Experimental CPU-only math extraction into the existing PDF review ZIP.

PyMuPDF locates candidates; an optional neural recognizer proposes LaTeX.
No source text is replaced here. The existing reviewed-source export applies
the user's edits to the original text, not to the OCR prediction.
"""
from argparse import ArgumentParser
from collections import Counter
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED
import os

from b2s_colab import configuration, digest, inspect_archive, latex_check
from b2s_pdf import document, lines_on, regions


def cpu_recognizer():
    """Initialize once, only when explicitly requested. May fetch model weights."""
    try:
        from pix2tex.cli import LatexOCR
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError("Install pix2tex and its CPU PyTorch dependencies first.") from exc
    # Upstream LatexOCR() defaults to its CPU configuration.
    model = LatexOCR()

    def recognize(png):
        with Image.open(BytesIO(png)) as image:
            return model(image.convert("RGB"))
    return recognize


def _crop(page, box, scale):
    import pymupdf
    clip = pymupdf.Rect(box) * page.rotation_matrix & page.rect
    if clip.is_empty or clip.is_infinite:
        raise ValueError("Invalid PDF crop.")
    # Bound individual render sizes even for unusually large PDF pages.
    scale = min(scale, 2100 / max(clip.width, clip.height))
    return page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip,
                           annots=False).tobytes("png")


def prepare(pdf, output, first, last, *, recognize=None, progress=None):
    """Create a fresh, source-bound review ZIP; pilot limit is 20 pages."""
    pdf, output = Path(pdf), Path(output)
    if output.suffix.lower() != ".zip" or output.exists():
        raise ValueError("Choose a new ZIP output path; existing files are preserved.")
    if last - first + 1 > 20:
        raise ValueError("Local OCR pilot is limited to 20 pages. Choose a smaller range.")
    config = configuration(pdf, first, last, 20, "pymupdf")
    import pymupdf
    pages = []
    with TemporaryDirectory(dir=output.parent) as temp:
        staged = Path(temp) / "results.zip"
        with document(pdf) as source, ZipFile(staged, "w", ZIP_DEFLATED) as archive:
            if last > len(source):
                raise ValueError("Selected pages exceed the PDF length.")
            for number in range(first, last + 1):
                page = source[number - 1]
                lines = lines_on(page)
                text = "\n".join(t for t, _, _ in lines)
                counts = Counter(t for t, _, _ in lines)
                prefix = f"local/page-{number:04}"
                warnings = []
                equations, figures = [], []
                preview = prefix + ".png"
                archive.writestr(preview, _crop(page, page.rect * page.derotation_matrix, 1.4))
                if not text:
                    warnings.append("No text extracted; full-page OCR or manual review required.")
                if "\ufffd" in text:
                    warnings.append("Some extracted characters may be unreadable.")
                for index, (kind, bounds, caption) in enumerate(regions(page, lines, warnings), 1):
                    name = f"{prefix}-{kind.lower()}-{index:03}.png"
                    png = _crop(page, bounds, 2.5)
                    archive.writestr(name, png)
                    if kind != "Equation":
                        figures.append({"path": name, "caption": caption or f"{kind} from page {number}"})
                        continue
                    box = pymupdf.Rect(bounds)
                    matches = [t for t, _, rect in lines
                               if rect.get_area() and (box & rect).get_area() >= .9 * rect.get_area()]
                    # Only propose replacement of an isolated uniquely mapped line.
                    if len(matches) != 1 or counts[matches[0]] != 1:
                        warnings.append(f"Equation region {index} cannot be mapped to one unique text line; retained as image.")
                        figures.append({"path": name, "caption": f"Unmapped equation candidate from page {number}"})
                        continue
                    original = matches[0]
                    record = {"id": f"p{number}-local-eq{index}", "latex": original,
                              "confidence": 0.0, "review": True, "bbox": bounds, "crop": name}
                    if recognize is not None:
                        try:
                            proposed = recognize(png)
                            if not isinstance(proposed, str) or not latex_check(proposed)["valid"]:
                                raise ValueError("Invalid or unsupported LaTeX prediction.")
                            record["suggested_latex"] = proposed.strip()
                        except Exception:
                            # No guessed replacement and no silent success on recognizer failure.
                            warnings.append(f"Equation {index}: OCR failed or produced invalid LaTeX; original retained.")
                    equations.append(record)
                warnings.append("Equation detection is heuristic: image-only or inline math may be missed.")
                pages.append({"page": number, "markdown": text, "equations": equations,
                              "preview": preview, "figures": figures, "tables": [], "warnings": warnings})
                if progress:
                    progress(number, last, len(equations))
            if digest(pdf) != config["source_sha256"]:
                raise ValueError("The PDF changed during preparation.")
            manifest = dict(config, pages=pages, generated_by="Book2Slides local equation OCR pilot",
                            equation_ocr="pix2tex-cpu" if recognize is not None else "extract-only")
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        inspect_archive(staged, pdf, (first, last))
        # Atomic publication without ever overwriting an existing output.
        os.link(staged, output)
    return manifest


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--first", type=int, default=1)
    parser.add_argument("--last", type=int, required=True)
    parser.add_argument("--engine", choices=("extract-only", "pix2tex"), default="extract-only")
    args = parser.parse_args()
    try:
        # Validate the scope before potentially loading/downloading model weights.
        if args.last < args.first or args.last - args.first + 1 > 20:
            raise ValueError("Choose an ascending range of at most 20 pages.")
        if args.output.exists() or args.output.suffix.lower() != ".zip":
            raise ValueError("Choose a new ZIP output path.")
        configuration(args.pdf, args.first, args.last, 20, "pymupdf")
        with document(args.pdf) as source:
            if args.last > len(source):
                raise ValueError("Selected pages exceed the PDF length.")
        recognizer = cpu_recognizer() if args.engine == "pix2tex" else None
        manifest = prepare(args.pdf, args.output, args.first, args.last, recognize=recognizer,
                           progress=lambda n, last, k: print(f"Page {n}/{last}: {k} equation candidates", flush=True))
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(2, f"Book2Slides: {exc}\n")
    print(f"Prepared {len(manifest['pages'])} pages. Import the ZIP via Import Colab results; review every candidate.")


if __name__ == "__main__":
    main()
