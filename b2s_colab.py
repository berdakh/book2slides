"""Portable, resumable Colab jobs for math-aware PDF preparation."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import json
import re
import uuid

SCHEMA = "book2slides-prep-1"
COLAB_URL = "https://colab.research.google.com/"
BACKENDS = ("pymupdf", "marker")
LECTURE_MODEL = "qwen2.5:3b-instruct-q4_K_M"
DISPLAY_MATH = re.compile(r"\$\$(.+?)\$\$|\\\[(.+?)\\\]", re.S)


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
    runtime_setup = "from google.colab import files\nprint('Ready to use temporary Colab storage.')"
    setup = "%pip -q install 'pymupdf>=1.26.6,<2' pillow"
    if config["backend"] == "marker":
        setup += "\n%pip -q install marker-pdf"
    runner = r'''import hashlib, json, os, re, subprocess, tempfile, zipfile
from pathlib import Path

CONFIG = json.loads(__CONFIG__)
manifest = None
ROOT = Path('/content/Book2Slides')
ROOT.mkdir(parents=True, exist_ok=True)
SOURCE = ROOT / CONFIG['source_sha256'] / CONFIG['source_name']
SOURCE.parent.mkdir(exist_ok=True)
identity = hashlib.sha256(json.dumps(CONFIG, sort_keys=True).encode()).hexdigest()
WORK = ROOT / ('prep-v2-' + identity)
WORK.mkdir(exist_ok=True)

print(f"Expected PDF: {CONFIG['source_name']} | Pages {CONFIG['first_page']}–{CONFIG['last_page']}")
if not SOURCE.is_file() or hashlib.sha256(SOURCE.read_bytes()).hexdigest() != CONFIG['source_sha256']:
    uploaded = files.upload()
    matching = next((data for data in uploaded.values()
                     if hashlib.sha256(data).hexdigest() == CONFIG['source_sha256']), None)
    if matching is None:
        raise RuntimeError(f"No upload matches the PDF used to export this notebook: {CONFIG['source_name']}. "
                           "Upload that exact copy, or export a fresh notebook from your current PDF.")
    with tempfile.NamedTemporaryFile(dir=SOURCE.parent, delete=False) as staged:
        staged.write(matching)
    os.replace(staged.name, SOURCE)
print('PDF verified. Continue to step 4.')

import fitz
manifest = None
def simple_batch(a, b, folder):
    doc = fitz.open(SOURCE)
    pages = []
    for number in range(a, b + 1):
        page = doc[number - 1]
        text = page.get_text('text', sort=True).strip()
        equations, figures, tables = [], [], []
        drawings = page.get_drawings()
        info = page.get_text('dict', sort=True)
        candidate = 0
        for block in info.get('blocks', []):
            for line in block.get('lines', []):
                value = ''.join(span.get('text', '') for span in line.get('spans', [])).strip()
                if len(value) <= 180 and re.search(r'[=≈∑∫≤≥√]|\\frac|\\sum', value):
                    candidate += 1
                    bbox = list(line.get('bbox', []))
                    crop_name = f'page-{number:04}-equation-{candidate:02}.png'
                    if len(bbox) == 4:
                        clip = fitz.Rect(bbox) + (-8, -6, 8, 6)
                        page.get_pixmap(matrix=fitz.Matrix(2.5, 2.5), clip=clip, annots=False).save(folder / crop_name)
                    equations.append({'id': f'p{number}-eq{candidate}', 'latex': value,
                                      'confidence': 0.35, 'review': True, 'bbox': bbox,
                                      'crop': f'{folder.name}/{crop_name}' if len(bbox) == 4 else ''})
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

def marker_pages(text, count):
    matches = list(re.finditer(r'(?:^|\n\n)(\d+)\n-{20,}\n\n', text))
    labels = [int(match.group(1)) for match in matches]
    if not labels or labels not in (list(range(count)), list(range(1, count + 1))):
        return []
    pages = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        pages.append(text[match.end():end].strip())
    return pages if all(pages) else []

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
                    prefix = md.parent.relative_to(WORK).as_posix()
                    text = re.sub(r'\]\((?!https?://|data:|/)([^)]+)\)',
                                  lambda match: '](prepared-assets/' + prefix + '/' + match.group(1) + ')', text)
                    pages = simple_batch(a, b, folder)
                    sections = marker_pages(text, b - a + 1)
                    if not sections:
                        error = 'Marker did not return verified page boundaries.'
                        continue
                    for page, section in zip(pages, sections):
                        page['markdown'] = section
                        page['equations'] = [
                            {'id': f"p{page['page']}-marker-eq{i}",
                             'latex': next(v for v in pair if v).strip(),
                             'confidence': 0.75, 'review': True, 'math_index': i-1}
                            for i, pair in enumerate(DISPLAY_MATH.findall(section), 1)
                        ]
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
        fallback = any(warning.startswith('Marker unavailable;') for page in batch for warning in page['warnings'])
        if not fallback:
            with tempfile.NamedTemporaryFile(mode='w', dir=WORK, delete=False, encoding='utf8') as staged:
                json.dump(batch, staged, ensure_ascii=False)
            os.replace(staged.name, checkpoint)
        print(f'Completed pages {first}–{last}')
    all_pages.extend(batch)

manifest = dict(CONFIG, pages=all_pages, generated_by='Book2Slides Colab preparation')
print(f"Prepared {len(all_pages)} pages. Continue to step 5.")

if globals().get('manifest') is None:
    raise RuntimeError('Complete step 4 before downloading results.')
(WORK / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
archive = WORK.with_suffix('.zip')
with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as z:
    z.write(WORK / 'manifest.json', 'manifest.json')
    for first in range(CONFIG['first_page'], CONFIG['last_page'] + 1, CONFIG['batch_pages']):
        last = min(CONFIG['last_page'], first + CONFIG['batch_pages'] - 1)
        for file in sorted((WORK / f'batch-{first:04}-{last:04}').rglob('*')):
            if file.is_file() and file.suffix.lower() in {'.png', '.jpg', '.jpeg', '.webp'}:
                z.write(file, file.relative_to(WORK))
print('Ready:', archive)
files.download(str(archive))
'''.replace("__CONFIG__", repr(json.dumps(config))).replace(
        "all_pages = []", f"DISPLAY_MATH = re.compile({DISPLAY_MATH.pattern!r}, re.S)\nall_pages = []")
    upload, processing = runner.split("\nimport fitz\n", 1)
    processing, download = processing.split("\nif globals().get('manifest') is None:", 1)
    steps = [
        ("## 1. Set up the Colab runtime\nFor Marker, select a GPU under **Runtime → Change runtime type**. Run this cell to enable upload and download. Files and checkpoints are stored in this runtime's temporary storage.", runtime_setup),
        ("## 2. Install the PDF tools\nRun the cell below and wait for it to finish.", setup),
        ("## 3. Upload and verify your PDF\nRun this cell and choose the original PDF from your laptop when prompted. Wait for **PDF verified**. If verification fails, retry this cell with the exact PDF selected in Book2Slides.", upload),
        ("## 4. Convert the selected pages\nRun this cell and watch the batch progress. Rerun it to reuse completed batches in the same runtime. If Colab replaces or resets the runtime, start again at step 1 and upload the PDF again.", "import fitz\n" + processing),
        ("## 5. Download the results ZIP\nRun this cell and save the ZIP to your laptop before closing or resetting the runtime. In Book2Slides, choose **Import Colab results** and select that ZIP.", "if globals().get('manifest') is None:" + download),
    ]
    return {"nbformat": 4, "nbformat_minor": 5,
            "metadata": {"colab": {"name": "Book2Slides-PDF-Preparation.ipynb",
                                    "provenance": []},
                         "kernelspec": {"name": "python3", "display_name": "Python 3"},
                         "accelerator": "GPU"},
            "cells": [cell("markdown", "# Book2Slides PDF Preparation\n\n"
                            "Run the numbered cells one at a time, from top to bottom.")]+[
                item for instructions, code in steps
                for item in (cell("markdown", instructions), cell("code", code))]}


def lecture_notebook(selection, identity, number):
    """Build a single-lecture notebook using the same structured Qwen request as local Ollama."""
    from b2s_ollama import brief_request
    if len(json.dumps(selection, ensure_ascii=False, separators=(",", ":")).encode()) > 18000:
        raise ValueError("This lecture exceeds the local Qwen request limit. Split the source into smaller lessons.")
    prompt, content, schema, _, _ = brief_request(selection)
    request = dict(model=LECTURE_MODEL, stream=False, format=schema,
                   messages=[dict(role="system", content=prompt), dict(role="user", content=content)],
                   options=dict(temperature=0, num_ctx=8192, num_predict=3200))
    setup = """import os, shutil, subprocess, time, urllib.request
from pathlib import Path
from google.colab import files
subprocess.run(['nvidia-smi', '-L'], check=True)
if not shutil.which('ollama'):
    installer = Path('/tmp/book2slides-install-ollama.sh')
    urllib.request.urlretrieve('https://ollama.com/install.sh', installer)
    subprocess.run(['sh', str(installer)], check=True)
env = dict(os.environ, OLLAMA_NO_CLOUD='1', OLLAMA_HOST='127.0.0.1:11434')
base = 'http://127.0.0.1:11434'
try:
    urllib.request.urlopen(base + '/api/version', timeout=2).close()
except OSError:
    with open('/tmp/book2slides-ollama.log', 'w') as log:
        service = subprocess.Popen(['ollama', 'serve'], env=env, stdout=log, stderr=log)
    for attempt in range(30):
        try:
            urllib.request.urlopen(base + '/api/version', timeout=2).close()
            break
        except OSError:
            if service.poll() is not None or attempt == 29:
                raise RuntimeError('Ollama did not start. See /tmp/book2slides-ollama.log.')
            time.sleep(1)
subprocess.run(['ollama', 'pull', MODEL], env=env, check=True)
print('Model ready. Run step 2.')
"""
    run = """import json
draft_result = None
request = urllib.request.Request(base + '/api/chat', data=json.dumps(PAYLOAD).encode(),
                                 headers={'Content-Type': 'application/json'})
print('Generating slides and speaker notes…')
with urllib.request.urlopen(request, timeout=600) as response:
    reply = json.load(response)
if reply.get('done') is not True or reply.get('done_reason') == 'length':
    raise RuntimeError('The model did not complete the lecture.')
draft_result = json.loads(reply['message']['content'])
if not isinstance(draft_result, dict) or set(draft_result) != set(PAYLOAD['format']['properties']):
    draft_result = None
    raise RuntimeError('The model did not return every requested slide.')
print(f'Generated {len(draft_result)} slides. Run step 3.')
"""
    download = """if globals().get('draft_result') is None:
    raise RuntimeError('Finish step 2 first.')
output = Path(FILENAME)
output.write_text(json.dumps({'schema': 'book2slides-lecture-1', 'job': JOB,
                              'result': draft_result}, ensure_ascii=False), encoding='utf8')
files.download(str(output))
"""
    steps = [
        ("## 1. Start the GPU and install Qwen\nSelect a GPU in **Runtime → Change runtime type**, then run this cell.",
         f"MODEL = {LECTURE_MODEL!r}\n" + setup),
        ("## 2. Generate one lecture\nRun this cell. The approved passages for this lecture are embedded in this notebook.",
         f"PAYLOAD = {request!r}\n" + run),
        ("## 3. Download the draft\nSave the JSON file and import it into the same lecture in Book2Slides.",
         f"JOB = {identity!r}\nFILENAME = {'lecture-%03d-colab.json' % number!r}\n" + download),
    ]
    return dict(nbformat=4, nbformat_minor=5, metadata={"accelerator": "GPU"},
                cells=[item for title, code in steps
                       for item in (cell("markdown", title), cell("code", code))])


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
    if (not isinstance(value["source_sha256"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", value["source_sha256"])
            or not isinstance(value["source_name"], str)
            or not value["source_name"].lower().endswith(".pdf")
            or Path(value["source_name"]).name != value["source_name"]
            or value["backend"] not in BACKENDS
            or any(type(value[key]) is not int for key in ("first_page", "last_page", "batch_pages"))
            or not 1 <= value["first_page"] <= value["last_page"]
            or not 5 <= value["batch_pages"] <= 100):
        raise ValueError("Unsafe or unsupported preparation configuration.")


def marker_pages(text: str, count: int) -> list[str]:
    """Parse Marker's paginated Markdown without guessing absent boundaries."""
    if not isinstance(text, str) or count < 1:
        return []
    matches = list(re.finditer(r"(?:^|\n\n)(\d+)\n-{20,}\n\n", text))
    labels = [int(match.group(1)) for match in matches]
    if labels not in (list(range(count)), list(range(1, count + 1))):
        return []
    pages = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        pages.append(text[match.end():end].strip())
    return pages if all(pages) else []


def latex_check(expression: str) -> dict:
    """Syntax/render check only; mathematical correctness remains instructor work."""
    value = expression.strip() if isinstance(expression, str) else ""
    if not value:
        return dict(valid=False, error="Empty equation")
    if len(value) > 1200 or re.search(r"\\(?:input|include|write|openout|read|usepackage)\b", value):
        return dict(valid=False, error="Unsupported or unsafe LaTeX command")
    try:
        from matplotlib.mathtext import MathTextParser
        MathTextParser("agg").parse("$" + value + "$", dpi=144)
        return dict(valid=True, error="")
    except Exception as exc:
        return dict(valid=False, error=str(exc).splitlines()[-1][:180])


def initial_equation_value(equation: dict) -> str:
    """Prefill a valid optional local OCR suggestion, preserving original text."""
    proposed = equation.get("suggested_latex")
    if isinstance(proposed, str) and latex_check(proposed)["valid"]:
        return proposed
    return equation.get("latex", "")


def render_latex(expression: str) -> bytes:
    """Render the same MathText expression that passed the local syntax gate."""
    result = latex_check(expression)
    if not result["valid"]:
        raise ValueError(result["error"])
    from io import BytesIO
    from matplotlib.mathtext import math_to_image
    stream = BytesIO()
    math_to_image("$" + expression.strip() + "$", stream, format="png", dpi=180,
                  color="#182e43")
    return stream.getvalue()


def quality(manifest: dict, equation_values: dict[str, str | None] | None = None,
            *, accepted_blank=(), approved_equations=()) -> dict:
    """Conservative preparation gate. A high score never proves correctness."""
    validate_config(manifest)
    pages = manifest.get("pages", [])
    expected = set(range(manifest["first_page"], manifest["last_page"] + 1))
    actual = {p.get("page") for p in pages if isinstance(p, dict)}
    missing = sorted(expected - actual)
    blank = sorted(p.get("page") for p in pages if not p["markdown"].strip() and p["page"] not in accepted_blank)
    equations = [e for p in pages for e in p.get("equations", [])]
    values = equation_values or {}
    invalid = []
    low = []
    for equation in equations:
        key = equation.get("id", "")
        value = values.get(key, equation.get("latex", ""))
        if value is None:
            continue
        result = latex_check(value)
        if not result["valid"]:
            invalid.append(dict(id=key, page=next((p["page"] for p in pages if equation in p.get("equations", [])), None), error=result["error"]))
        if equation.get("review") or equation.get("confidence", 1) < .8:
            low.append(key)
    boundary = [p.get("page") for p in pages for warning in p.get("warnings", [])
                if "page boundaries" in warning]
    pending = set(low) - set(approved_equations)
    blockers = len(missing) + len(blank) + len(invalid)
    penalty = blockers * 20 + len(set(boundary)) * 5 + len(pending) * 2
    return dict(score=max(0, 100 - min(100, penalty)), ready=blockers == 0,
                pages=len(actual), expected=len(expected), missing=missing, blank=blank,
                equations=len(equations), invalid=invalid, review=len(pending),
                review_ids=sorted(pending),
                boundary_warnings=sorted(set(boundary)), blockers=blockers)


def pilot_range(first: int, last: int, headings: list[int] | None = None,
                maximum: int = 20) -> tuple[int, int]:
    """Choose one bounded chapter-like range without triggering generation."""
    if not 1 <= first <= last or maximum < 5:
        raise ValueError("Invalid pilot range.")
    anchors = sorted(n for n in (headings or []) if first <= n <= last)
    start = anchors[0] if anchors else first
    following = next((n for n in anchors[1:] if n > start), last + 1)
    return start, min(last, following - 1, start + maximum - 1)


def export_job(pdf: Path, notebook_path: Path, first: int, last: int,
               batch: int = 20, backend: str = "marker") -> tuple[Path, Path]:
    config = configuration(pdf, first, last, batch, backend)
    notebook_path.parent.mkdir(parents=True, exist_ok=True)
    notebook_path.write_text(json.dumps(notebook(config), ensure_ascii=False, indent=2) + "\n")
    job = notebook_path.with_suffix(".book2slides.json")
    state = dict(config, job_id=uuid.uuid4().hex,
                 stages=dict(notebook_generated=True, colab_opened=False,
                             results_imported=False, equations_approved=False),
                 notebook=str(notebook_path), results="", reviewed_source="")
    job.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n")
    return notebook_path, job


def update_job(path: Path, stage: str, value=True, **fields) -> dict:
    allowed = {"notebook_generated", "colab_opened", "results_imported", "equations_approved"}
    if stage not in allowed or not path.is_file():
        raise ValueError("Invalid or missing preparation job.")
    state = json.loads(path.read_text(encoding="utf8"))
    validate_config(state)
    if not isinstance(state.get("stages"), dict) or not allowed <= state["stages"].keys():
        raise ValueError("Invalid preparation stage record.")
    state["stages"][stage] = bool(value)
    for key, item in fields.items():
        if key in {"results", "reviewed_source"}:
            state[key] = str(item)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    temporary.replace(path)
    return state


def inspect_archive(path: Path, pdf: Path, expected_range=None, job=None, *, allow_missing=False) -> dict:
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
    if expected_range is not None and (manifest["first_page"], manifest["last_page"]) != expected_range:
        raise ValueError("Colab results do not match the selected page range.")
    if job is not None and any(manifest[key] != job[key] for key in ("backend", "batch_pages")):
        raise ValueError("Colab results do not match the saved converter and batch settings.")
    pages = manifest.get("pages")
    expected = list(range(manifest["first_page"], manifest["last_page"] + 1))
    if not isinstance(pages, list) or any(
            not isinstance(p, dict) or type(p.get("page")) is not int
            or not isinstance(p.get("markdown"), str) for p in pages):
        raise ValueError("Preparation ZIP has invalid page records.")
    numbers = [p["page"] for p in pages]
    present = set(numbers)
    required = [number for number in expected if not allow_missing or number in present]
    if numbers != required:
        raise ValueError("Preparation ZIP has missing or reordered pages.")
    return manifest


def import_archive(path: Path, pdf: Path, destination: Path, *, allow_missing=False, members=None) -> dict:
    manifest = inspect_archive(path, pdf, allow_missing=allow_missing)
    destination.mkdir(parents=True, exist_ok=True)
    with ZipFile(path) as archive:
        archive.extractall(destination, members=members)
    return manifest


def suggest_page_repairs(pdf, pages, progress=None):
    """Recover the text layer or identify a PDF page with no visible objects."""
    from b2s_pdf import document

    reviews = {}
    if not pages:
        return reviews
    with document(pdf) as source:
        for index, number in enumerate(pages):
            if progress and not progress(index):
                return None
            page = source[number - 1]
            text = page.get_text(sort=True).strip()
            if text and any(character.isalnum() for character in text) and not re.search(
                    r"\ufffd|\(cid:\d+\)", text):
                reviews[number] = text
            elif (not text and not page.first_annot and not page.first_widget
                  and not page.get_bboxlog()):
                reviews[number] = None
    return reviews


def obvious_code(expression):
    """Identify strong syntax markers without treating naked assignments as code."""
    value = expression.strip()
    return bool(
        re.fullmatch(r"<(?:button|input|script|div|span|a|img|form|select|option)\s+[\w:-]+=[^<>]+>(?:[^<>]*</[a-z]+>)?", value, re.I)
        or re.match(r"^>>>\s+\S", value)
        or re.match(r"^(?:async\s+)?def\s+[A-Za-z_]\w*\s*\(.*", value)
    )


def apply_page_reviews(manifest, reviews):
    """Apply recovered text or an explicit blank decision to unresolved pages."""
    pages = {page["page"]: page for page in manifest["pages"]}
    accepted = set()
    for number, value in reviews.items():
        page = pages.get(number, {"page": number, "markdown": ""})
        if not manifest["first_page"] <= number <= manifest["last_page"] or page["markdown"].strip():
            raise ValueError(f"PDF page {number} does not need text recovery.")
        if value is None:
            accepted.add(number)
        elif not value.strip():
            raise ValueError(f"Enter recovered text or explicitly accept PDF page {number} as blank.")
        pages[number] = dict(page, markdown=value or "")
    return dict(manifest, pages=[pages[n] for n in sorted(pages)]), accepted


def chapter_ranges(bookmarks, first, last, page_count):
    """Return complete top-level bookmark ranges covered by this result."""
    usable = [(level, title.strip(), number) for level, title, number in bookmarks
              if title.strip() and 1 <= number <= page_count]
    if not usable:
        return []
    top = min(level for level, _, _ in usable)
    chapters = {}
    for level, title, number in usable:
        if level == top:
            chapters.setdefault(number, title)
    starts = sorted(chapters)
    return [(chapters[start], start, after - 1)
            for start, after in zip(starts, starts[1:] + [page_count + 1])
            if first <= start and after - 1 <= last]


def restrict_pages(manifest, page_range):
    if page_range is None:
        return manifest
    first, last = page_range
    if not manifest["first_page"] <= first <= last <= manifest["last_page"]:
        raise ValueError("Choose a page range covered by the Colab results.")
    return dict(manifest, first_page=first, last_page=last,
                pages=[page for page in manifest["pages"] if first <= page["page"] <= last])


def source_sidecar(markdown):
    return markdown.with_suffix(markdown.suffix + ".book2slides-source.json")


def read_source_link(markdown):
    sidecar = source_sidecar(markdown)
    if not sidecar.is_file():
        return None
    value = json.loads(sidecar.read_text(encoding="utf8"))
    if (not isinstance(value, dict) or value.get("schema") != 1
            or not isinstance(value.get("pdf"), str)
            or not isinstance(value.get("pdf_sha256"), str)
            or value.get("markdown_sha256") != digest(markdown)
            or not isinstance(value.get("pages"), list)
            or any(not isinstance(entry, list) or len(entry) != 3
                   or any(type(number) is not int or number <= 0 for number in entry)
                   or entry[1] > entry[2] for entry in value["pages"])):
        return None
    return value


def cited_pdf_pages(blocks, source_link=None):
    """Resolve cited source blocks to physical, one-based PDF pages."""
    if source_link is None:
        return sorted({block["start"] for block in blocks})
    return sorted({page for page, first, last in source_link["pages"]
                   if any(block["start"] <= last and block["end"] >= first for block in blocks)})


def export_reviewed(path: Path, pdf: Path, target: Path, equations: dict, expected_range, job=None, *, page_reviews=None, page_range=None, title=None):
    """Write a new asset directory for each export, including exports to the same target."""
    from tempfile import TemporaryDirectory
    manifest = inspect_archive(path, pdf, expected_range, job, allow_missing=True)
    manifest, accepted = apply_page_reviews(manifest, page_reviews or {})
    subset = page_range is not None and page_range != (manifest["first_page"], manifest["last_page"])
    manifest = restrict_pages(manifest, page_range)
    if not quality(manifest, equations, accepted_blank=accepted)["ready"]:
        raise ValueError("Resolve missing pages, blank pages and invalid LaTeX before exporting.")
    assets = target.parent / ("prepared-assets-" + uuid.uuid4().hex)
    pages = []
    markdown = prepared_markdown(manifest, equations, asset_dir=assets.name,
                                 accepted_blank=accepted, title=title, page_lines=pages)
    members = None
    if subset:
        referenced = set(re.findall(r"\]\(" + re.escape(assets.name) + r"/([^)]*)\)", markdown))
        with ZipFile(path) as archive:
            members = sorted(referenced.intersection(archive.namelist()))
    with TemporaryDirectory(dir=target.parent) as temporary:
        stage = Path(temporary)
        import_archive(path, pdf, stage / "assets", allow_missing=True, members=members)
        reviewed = stage / "reviewed.md"
        reviewed.write_text(markdown, encoding="utf8")
        link = stage / "source.json"
        link.write_text(json.dumps(dict(schema=1, pdf=str(pdf.resolve()),
                                        pdf_sha256=manifest["source_sha256"],
                                        markdown_sha256=digest(reviewed), pages=pages)), encoding="utf8")
        (stage / "assets").rename(assets)
        reviewed.replace(target)
        link.replace(source_sidecar(target))


def prepared_markdown(manifest: dict, equations: dict[str, str] | None = None,
                      asset_dir: str = "prepared-assets", *, accepted_blank=(), title=None, page_lines=None) -> str:
    """Create the reviewed, page-addressable source used by course planning."""
    validate_config(manifest)
    equations = equations or {}
    parts = ["# " + (" ".join(title.split()) if title else f"Prepared source · {manifest['source_name']}")]
    line = 1
    for page in manifest.get("pages", []):
        number = page["page"]
        text = page["markdown"].strip()
        blocks = list(DISPLAY_MATH.finditer(text))
        replacements = {}
        plain_edits = []
        for equation in page.get("equations", []):
            key = equation.get("id", "")
            original = equation.get("latex", "")
            replacement = equations.get(key, original)
            if replacement is not None:
                replacement = replacement.strip()
            math_index = equation.get("math_index")
            for index, block in enumerate(blocks):
                if (index not in replacements and (math_index is None or math_index == index)
                        and next(value for value in block.groups() if value is not None).strip() == original.strip()):
                    replacements[index] = original if replacement is None else f"$${replacement}$$"
                    break
            else:
                if replacement is None:
                    continue
                if "-marker-eq" in key or math_index is not None:
                    raise ValueError(f"Equation {key} cannot be matched on page {number}. Regenerate the notebook results.")
                if original and replacement:
                    plain_edits.append((original, replacement))
        for index, block in reversed(list(enumerate(blocks))):
            if index in replacements:
                text = text[:block.start()] + replacements[index] + text[block.end():]
        for original, replacement in plain_edits:
            pattern = re.compile(r"^[ \t]*" + re.escape(original) + r"[ \t]*$", re.M)
            text, count = pattern.subn(lambda _: f"$${replacement}$$", text, count=1)
            if not count:
                text += f"\n\n$${replacement}$$"
        text = text.replace("](prepared-assets/", f"]({asset_dir}/")
        figures = [f"![{item.get('caption', 'Extracted figure')}]({asset_dir}/{item['path']})"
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
        empty_label = "*Accepted as blank.*" if number in accepted_blank else "*No reviewed text extracted.*"
        section = "\n".join([f"\n## PDF page {number}\n", text or empty_label, *figures, *tables])
        end = line + section.count("\n") + 1
        if page_lines is not None:
            page_lines.append([number, line + 2, end])
        line = end
        parts.append(section)
    return "\n".join(parts).strip() + "\n"
