"""Portable, resumable Colab jobs for math-aware PDF preparation."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import json
import re

SCHEMA = "book2slides-prep-1"
COLAB_URL = "https://colab.research.google.com/"
BACKENDS = ("pymupdf", "marker")


def digest(path: Path) -> str:
    value = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def configuration(pdf: Path, first: int, last: int, batch: int = 20,
                  backend: str = "marker") -> dict:
    if not pdf.is_file() or pdf.suffix.lower() != ".pdf":
        raise ValueError("Choose a PDF textbook.")
    if backend not in BACKENDS:
        raise ValueError("Choose a supported PDF preparation backend.")
    if not (1 <= first <= last and 5 <= batch <= 100):
        raise ValueError("Choose an ascending page range and a 5–100 page batch size.")
    return dict(schema=SCHEMA, source_name=pdf.name, source_sha256=digest(pdf),
                first_page=first, last_page=last, batch_pages=batch, backend=backend)


def notebook(config: dict) -> dict:
    validate_config(config)
    setup = """# Book2Slides math-aware PDF preparation
# Run this cell, authorize Google Drive, then run all remaining cells.
from google.colab import drive, files
drive.mount('/content/drive')
!pip -q install pymupdf pillow
"""
    if config["backend"] == "marker":
        setup += "# Marker is optional and may take several minutes to install.\n!pip -q install marker-pdf\n"
    runner = r'''import hashlib, json, os, re, shutil, subprocess, zipfile
from pathlib import Path
import fitz

CONFIG = json.loads(__CONFIG__)
ROOT = Path('/content/drive/MyDrive/Book2Slides')
ROOT.mkdir(parents=True, exist_ok=True)
SOURCE = ROOT / CONFIG['source_name']
WORK = ROOT / ('prep-' + CONFIG['source_sha256'][:12])
WORK.mkdir(exist_ok=True)

if not SOURCE.exists():
    uploaded = files.upload()
    if CONFIG['source_name'] not in uploaded:
        raise RuntimeError('Upload the PDF selected in Book2Slides.')
    SOURCE.write_bytes(uploaded[CONFIG['source_name']])
actual = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
if actual != CONFIG['source_sha256']:
    raise RuntimeError('The uploaded PDF is not the file selected in Book2Slides.')

def simple_batch(a, b, folder):
    doc = fitz.open(SOURCE)
    pages = []
    for number in range(a, b + 1):
        page = doc[number - 1]
        text = page.get_text('text', sort=True).strip()
        equations, figures, tables = [], [], []
        drawings = page.get_drawings()
        for i, line in enumerate(text.splitlines(), 1):
            if len(line) <= 180 and re.search(r'[=≈∑∫≤≥√]|\\frac|\\sum', line):
                equations.append({'id': f'p{number}-eq{i}', 'latex': line,
                                  'confidence': 0.35, 'review': True})
        image = folder / f'page-{number:04}.png'
        page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5), annots=False).save(image)
        for index, info in enumerate(page.get_images(full=True), 1):
            try:
                pix = fitz.Pixmap(doc, info[0])
                name = f'page-{number:04}-figure-{index:02}.png'
                if pix.alpha or pix.n < 5:
                    pix.save(folder / name)
                else:
                    fitz.Pixmap(fitz.csRGB, pix).save(folder / name)
                figures.append({'path': f'{folder.name}/{name}', 'caption': f'Figure from PDF page {number}'})
            except Exception as exc:
                figures.append({'path': '', 'caption': f'Figure extraction failed: {exc}'})
        try:
            for index, table in enumerate(page.find_tables().tables, 1):
                rows = table.extract()
                if rows:
                    tables.append({'id': f'p{number}-table{index}', 'rows': rows, 'review': True})
        except Exception:
            pass
        pages.append({'page': number, 'markdown': text, 'equations': equations,
                      'preview': f'{folder.name}/{image.name}', 'figures': figures, 'tables': tables,
                      'warnings': ([] if text else ['No text extracted; OCR or Marker review required.'])})
    doc.close()
    return pages

def marker_batch(a, b, folder):
    # Marker CLI names have changed across releases. Export the batch PDF and
    # try the supported command; fall back to PyMuPDF while retaining warnings.
    source = fitz.open(SOURCE)
    part = fitz.open()
    part.insert_pdf(source, from_page=a-1, to_page=b-1)
    batch_pdf = folder / f'batch-{a:04}-{b:04}.pdf'
    part.save(batch_pdf)
    part.close(); source.close()
    target = folder / 'marker'
    target.mkdir(exist_ok=True)
    commands = [['marker_single', str(batch_pdf), '--output_dir', str(target),
                 '--output_format', 'markdown', '--mode', 'balanced', '--paginate_output'],
                ['marker', str(batch_pdf), '--output_dir', str(target),
                 '--output_format', 'markdown']]
    error = ''
    for command in commands:
        try:
            run = subprocess.run(command, capture_output=True, text=True, timeout=3600)
            if run.returncode == 0:
                md = next(target.rglob('*.md'), None)
                if md:
                    text = md.read_text(errors='replace')
                    pages = simple_batch(a, b, folder)
                    # Marker provides batch Markdown. Keep page previews and a
                    # reviewable source instead of guessing page boundaries.
                    pages[0]['markdown'] = text
                    found = re.findall(r'\$\$(.+?)\$\$|\\\[(.+?)\\\]', text, re.S)
                    pages[0]['equations'] = [
                        {'id': f'p{a}-marker-eq{i}', 'latex': next(v for v in pair if v).strip(),
                         'confidence': 0.75, 'review': True}
                        for i, pair in enumerate(found, 1)
                    ] or pages[0]['equations']
                    pages[0]['warnings'].append('Marker batch Markdown begins here; verify page boundaries.')
                    return pages
            error = (run.stderr or run.stdout)[-500:]
        except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
            error = str(exc)
    pages = simple_batch(a, b, folder)
    pages[0]['warnings'].append('Marker unavailable; used PyMuPDF fallback. ' + error)
    return pages

all_pages = []
for first in range(CONFIG['first_page'], CONFIG['last_page'] + 1, CONFIG['batch_pages']):
    last = min(CONFIG['last_page'], first + CONFIG['batch_pages'] - 1)
    checkpoint = WORK / f'batch-{first:04}-{last:04}.json'
    folder = WORK / f'batch-{first:04}-{last:04}'
    folder.mkdir(exist_ok=True)
    if checkpoint.exists():
        batch = json.loads(checkpoint.read_text())
        print(f'Reused pages {first}–{last}')
    else:
        batch = (marker_batch if CONFIG['backend'] == 'marker' else simple_batch)(first, last, folder)
        checkpoint.write_text(json.dumps(batch, ensure_ascii=False, indent=2))
        print(f'Completed pages {first}–{last}')
    all_pages.extend(batch)

manifest = dict(CONFIG, pages=all_pages, generated_by='Book2Slides Colab preparation')
(WORK / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
archive = WORK.with_suffix('.zip')
with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as z:
    z.write(WORK / 'manifest.json', 'manifest.json')
    for file in sorted(WORK.rglob('*')):
        if file.is_file() and file.name != 'manifest.json':
            z.write(file, file.relative_to(WORK))
print('Ready:', archive)
files.download(str(archive))
'''.replace("__CONFIG__", repr(json.dumps(config)))
    return {"nbformat": 4, "nbformat_minor": 5,
            "metadata": {"colab": {"name": "Book2Slides-PDF-Preparation.ipynb",
                                    "provenance": []},
                         "kernelspec": {"name": "python3", "display_name": "Python 3"},
                         "accelerator": "GPU"},
            "cells": [cell("markdown", "# Book2Slides PDF Preparation\n\n"
                            "This notebook processes the selected textbook in resumable Drive checkpoints. "
                            "The final ZIP returns to the Book2Slides equation-review window."),
                      cell("code", setup), cell("code", runner)]}


def cell(kind: str, source: str) -> dict:
    value = dict(cell_type=kind, metadata={}, source=[line + "\n" for line in source.splitlines()])
    if kind == "code":
        value.update(execution_count=None, outputs=[])
    return value


def validate_config(value: dict) -> None:
    required = {"schema", "source_name", "source_sha256", "first_page", "last_page",
                "batch_pages", "backend"}
    if not isinstance(value, dict) or not required <= value.keys() or value["schema"] != SCHEMA:
        raise ValueError("Invalid Book2Slides preparation configuration.")
    if (not re.fullmatch(r"[0-9a-f]{64}", value["source_sha256"])
            or Path(value["source_name"]).name != value["source_name"]
            or value["backend"] not in BACKENDS):
        raise ValueError("Unsafe or unsupported preparation configuration.")


def export_job(pdf: Path, notebook_path: Path, first: int, last: int,
               batch: int = 20, backend: str = "marker") -> tuple[Path, Path]:
    config = configuration(pdf, first, last, batch, backend)
    notebook_path.parent.mkdir(parents=True, exist_ok=True)
    notebook_path.write_text(json.dumps(notebook(config), ensure_ascii=False, indent=2) + "\n")
    job = notebook_path.with_suffix(".book2slides.json")
    job.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n")
    return notebook_path, job


def inspect_archive(path: Path, pdf: Path) -> dict:
    if not path.is_file() or path.suffix.lower() != ".zip":
        raise ValueError("Choose the ZIP downloaded from the Book2Slides notebook.")
    with ZipFile(path) as archive:
        names = archive.namelist()
        if ("manifest.json" not in names or len(names) > 5000 or
                any(Path(n).is_absolute() or ".." in Path(n).parts for n in names)):
            raise ValueError("Unsafe or incomplete preparation ZIP.")
        if sum(i.file_size for i in archive.infolist()) > 4 * 1024**3:
            raise ValueError("Preparation ZIP is too large.")
        manifest = json.loads(archive.read("manifest.json"))
    validate_config(manifest)
    if manifest["source_sha256"] != digest(pdf):
        raise ValueError("Colab results belong to another PDF.")
    pages = manifest.get("pages")
    expected = list(range(manifest["first_page"], manifest["last_page"] + 1))
    if (not isinstance(pages, list) or [p.get("page") for p in pages] != expected or
            any(not isinstance(p.get("markdown"), str) for p in pages)):
        raise ValueError("Preparation ZIP has missing or reordered pages.")
    return manifest


def import_archive(path: Path, pdf: Path, destination: Path) -> dict:
    manifest = inspect_archive(path, pdf)
    destination.mkdir(parents=True, exist_ok=True)
    with ZipFile(path) as archive:
        archive.extractall(destination)
    return manifest


def prepared_markdown(manifest: dict, equations: dict[str, str] | None = None) -> str:
    """Create the reviewed, page-addressable source used by course planning."""
    validate_config(manifest)
    equations = equations or {}
    parts = [f"# Prepared source · {manifest['source_name']}"]
    for page in manifest.get("pages", []):
        number = page["page"]
        text = page["markdown"].strip()
        for equation in page.get("equations", []):
            key = equation.get("id", "")
            original = equation.get("latex", "")
            replacement = equations.get(key, original).strip()
            if original and replacement and f"$${original}$$" in text:
                text = text.replace(f"$${original}$$", f"$${replacement}$$", 1)
            elif original and replacement and f"\\[{original}\\]" in text:
                text = text.replace(f"\\[{original}\\]", f"$${replacement}$$", 1)
            elif original and replacement and original in text:
                text = text.replace(original, f"$${replacement}$$", 1)
            elif replacement:
                text += f"\n\n$${replacement}$$"
        figures = [f"![{item.get('caption', 'Extracted figure')}](prepared-assets/{item['path']})"
                   for item in page.get("figures", []) if item.get("path")]
        tables = []
        for table in page.get("tables", []):
            rows = table.get("rows", [])
            if rows:
                width = max(len(r) for r in rows)
                clean = [[str(v or "").replace("|", "\\|") for v in r] + [""] * (width-len(r)) for r in rows]
                tables.extend(["| " + " | ".join(clean[0]) + " |",
                               "| " + " | ".join(["---"] * width) + " |"] +
                              ["| " + " | ".join(r) + " |" for r in clean[1:]])
        parts.extend([f"\n## PDF page {number}\n", text or "*No reviewed text extracted.*",
                      *figures, *tables])
    return "\n".join(parts).strip() + "\n"
