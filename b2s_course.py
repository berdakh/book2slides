"""Resumable, ordered course drafting and local publication."""
import argparse
import b2s_price
from b2s_progress import emit
import b2s_quality as quality
import b2s_ollama as ollama
import b2s_claude as claude
import fcntl
from hashlib import sha256
from html import escape
from math import ceil
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
from types import SimpleNamespace

from b2s_draft import (slide_prompt, VERSION, approved, check, generate, lesson_data,
                       load, render, selection)
from b2s_theme import Design, options
from b2s_plan import Cloud, digest, encode, save, strings
from book2slides import verify


def checksum(path):
    h = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic(path, text):
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / "new"
        staged.write_text(text, encoding="utf8")
        os.replace(staged, path)


def inventory(folder):
    return {str(p.relative_to(folder)): checksum(p) for p in sorted(folder.rglob("*"))
            if p.is_file() and p != folder / "receipt.json"}


def stage(chapter, plan, entry, root, publish):
    board = entry["board"]
    key = digest([board,entry["design"].metadata])
    number = board["lesson"]
    name = f"lecture-{number:03}"
    parent = root / name
    parent.mkdir(exist_ok=True)
    folder = parent / (("export-" if publish else "review-") + key)
    if folder.exists():
        if not (folder/"receipt.json").is_file() or load(folder/"receipt.json") != inventory(folder):
            raise ValueError(f"Changed or incomplete files in {folder}. Preserved. Use a new output directory.")
    else:
        with tempfile.TemporaryDirectory(dir=parent) as tmp:
            ready = Path(tmp) / "ready"
            render(chapter, board, plan, *entry["data"], ready, publish, quiet=True, design=entry["design"])
            if publish:
                verify(ready/"lecture.pptx", [r["notes"] for r in board["slides"]])
            (ready/"receipt.json").write_text(encode(inventory(ready)), encoding="utf8")
            ready.rename(folder)
    return folder


def queue(root, token, folders):
    target = root / ("slidestudio-" + token)
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            ready = Path(tmp) / "queue"
            ready.mkdir()
            for i, folder in enumerate(folders, 1):
                shutil.copyfile(folder/"lecture.pptx", ready/f"lecture-{i:03}.pptx")
            ready.rename(target)
    paths = []
    for i, folder in enumerate(folders, 1):
        path = target / f"lecture-{i:03}.pptx"
        if not path.is_file() or checksum(path) != checksum(folder/"lecture.pptx"):
            raise ValueError(f"Missing or edited queue file {path}. No files replaced.")
        paths.append(str(path.relative_to(root)))
    return paths


def export_chapters(chapter, plan, root, output, design):
    """Recompose the published slides in chapter order with native speaker notes."""
    from b2s_book import hierarchy
    manifest = load(root / "course.json")
    if manifest["status"] != "Published" or manifest["plan_revision"] != plan["revision"]:
        raise ValueError("Publish the course for this outline before exporting chapters.")
    if manifest["design"] != design.metadata:
        raise ValueError("Choose the published slide design before exporting chapters.")
    if output.exists():
        raise ValueError("Choose a new folder for the chapter decks.")
    entries = {entry["number"]: entry for entry in manifest["lectures"]}
    groups = hierarchy(plan)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        stage_root = Path(temporary)
        ready = stage_root / "chapters"
        ready.mkdir()
        result = []
        for index, group in enumerate(groups, 1):
            blocks, visuals, rows = {}, {}, []
            target_words = 0
            for number in group["lectures"]:
                _, passages, artwork = lesson_data(plan, number)
                folder = root / entries[number]["folder"]
                if not (folder/"receipt.json").is_file() or load(folder/"receipt.json") != inventory(folder):
                    raise ValueError(f"Published lecture {number} files changed. Republish that lecture first.")
                published = load(folder / "storyboard.json")
                verify(folder / "lecture.pptx", [row["notes"] for row in published["slides"]])
                blocks.update(passages)
                visuals.update(artwork)
                target_words += published["target_words"]
                for row in published["slides"]:
                    rows.append(dict(row, id=f"s{len(rows)+1}"))
            name = f"chapter-{index:03}"
            board = dict(status="draft", slides=rows, glossary={}, target_words=target_words)
            lesson = dict(title=group["title"], warnings=[], review=[], objectives=[])
            render(chapter, board, plan, lesson, blocks, visuals, stage_root/name,
                   True, quiet=True, design=design)
            deck = ready/(name+".pptx")
            shutil.move(stage_root/name/"lecture.pptx", deck)
            verify(deck, [row["notes"] for row in rows])
            result.append(dict(**group, deck=deck.name, slides=len(rows)))
            emit("Exporting", index, len(groups))
        atomic(ready/"chapters.json", encode(result))
        ready.rename(output)
    return result


def run_chapters(args):
    p = argparse.ArgumentParser(prog="book2slides chapters")
    p.add_argument("chapter", type=Path)
    p.add_argument("plan", type=Path)
    p.add_argument("course", type=Path)
    p.add_argument("output", type=Path)
    options(p)
    a = p.parse_args(args)
    try:
        export_chapters(a.chapter, approved(a.chapter, a.plan), a.course, a.output, Design.from_args(a))
    except (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.TimeoutExpired) as exc:
        p.error(str(exc))


def progress(root, phase, finished, total):
    emit(phase,finished,total)
    atomic(root/"progress.json", encode(dict(phase=phase, completed=finished, total=total)))


def index(root, plan, jobs, token, paths=None):
    items = []
    for i, job in enumerate(jobs, 1):
        lesson = job["data"][0]
        rows = job["board"]["slides"]
        words = sum(len(s["notes"].split()) for s in rows)
        folder = job["export"] if paths else job["review"]
        findings = load(folder/"quality.json")["findings"]
        items.append(dict(findings=findings,number=i, title=lesson["title"], slides=len(rows),
                          objectives=lesson["objectives"], prerequisites=lesson["prerequisites"],
                          words=words, seconds=ceil(words*60/plan["wpm"]),
                          folder=str(folder.relative_to(root)),
                          draft=str(job["file"].relative_to(root)),
                          deck=paths[i-1] if paths else None))
    status = "Published" if paths else "Review"
    seconds = sum(r["seconds"] for r in items)
    manifest = dict(design=jobs[0]["design"].metadata, status=status, revision=token, plan_revision=plan["revision"],
                    estimated_seconds=seconds, wpm=plan["wpm"], lectures=items)
    page = ['''<!doctype html><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Course overview</title><style>
body{margin:6% auto;padding:0 5%;max-width:900px;background:#f3f7f7;color:#102d42;font:17px/1.5 system-ui}
article{border-left:5px solid #006d69;background:white;padding:1rem 2rem;margin:1em 0}
h2{margin:0}a{color:#00645f;font-weight:600;margin-right:1em}small{color:#356173}</style>''',
            f"<h1>Course overview</h1><p>{status} · {len(items)} lectures · "
            f"{seconds//60} min {seconds%60} sec estimated at {plan['wpm']} wpm</p>"]
    for item in items:
        folder = item["folder"]
        page.append(f"""<article><small>LECTURE {item['number']:03} · {item['slides']} slides ·
{item['words']} words · {item['seconds']} sec</small><h2>{escape(item['title'])}</h2>
<p>{escape(' '.join(item['objectives']))}</p>
<a href="{folder}/review.html">Review slides and scripts</a>
<a href="{folder}/qa.md">Quality checks ({item["findings"]})</a>""")
        if paths:
            page.append(f"""<a href="{item['deck']}">PowerPoint</a>
<a href="{folder}/speaker-notes.md">Script</a>""")
        page.append("</article>")
    if paths:
        # Retain each published order even after a different revision is active.
        atomic(root/f"course-{token}.json", encode(manifest))
    atomic(root/"course.json", encode(manifest))
    atomic(root/"index.html", "\n".join(page))
    progress(root, status, len(jobs), len(jobs))
    print(root/"index.html")
    if paths:
        print("SlideStudio import folder", (root/paths[0]).parent)
    else:
        print("After reviewing all lectures, repeat with --approve", token)


def lecture_board(plan, number, minutes, glossary, preferences):
    lesson = plan["lessons"][number - 1]
    duration = minutes or lesson["estimated_seconds"] / 60
    return dict(**preferences, status="draft", lesson=number, plan_revision=plan["revision"],
                glossary=glossary, target_words=ceil(duration * plan["wpm"]))


def transfer_context(chapter, outline, root, number):
    plan = approved(chapter, outline)
    settings = load(root / "settings.json")
    if settings["plan"] != plan["revision"] or not 1 <= number <= len(plan["lessons"]):
        raise ValueError("The selected lecture does not match the saved course.")
    if settings["glossary"] != digest({}):
        raise ValueError("Lecture transfer currently requires a course without a custom glossary.")
    preferences = {"teaching": settings["teaching"]} if "teaching" in settings else {}
    board = lecture_board(plan, number, settings["minutes"], {}, preferences)
    data = lesson_data(plan, number)
    identity = digest([settings, number])
    return plan, board, data, identity


def accept_lecture(chapter, outline, root, number, result, kind):
    """Validate and save a missing course draft without contacting a provider."""
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        plan, board, data, identity = transfer_context(chapter, outline, root, number)
        if not isinstance(result, dict):
            raise ValueError("Expected a JSON object for this lecture.")
        if kind == "colab":
            if result.get("job") != identity or result.get("schema") != "book2slides-lecture-1":
                raise ValueError("This Colab result belongs to another lecture or course.")
            from b2s_colab import LECTURE_MODEL
            _, _, _, groups, _ = ollama.brief_request(selection(board, plan, *data))
            response = ollama.brief_response(result.get("result"), groups)
            model = ollama.PREFIX + LECTURE_MODEL
        elif kind == "pilot":
            from b2s_draft import FIELDS
            if (result.get("lesson") != number or result.get("plan_revision") != plan["revision"]
                    or not isinstance(result.get("slides"), list)):
                raise ValueError("This draft belongs to another lecture or outline.")
            response = {"slides": [{key: row[key] for key in FIELDS} for row in result["slides"]]}
            model = result["slides"][0]["model"] if result["slides"] else ""
            if not ollama.local(model):
                raise ValueError("Choose an Ollama draft for this lecture.")
        else:
            response = result
            model = load(root / "settings.json")["model"]
        if not model:
            raise ValueError("This workflow requires a model-generated draft.")
        path = root / "drafts" / f"lecture-{number:03}.json"
        if path.exists():
            raise ValueError("This lecture already has a completed draft.")
        generate(SimpleNamespace(model=model, consent=None), board, plan, *data, imported=response)
        save(path, board)
        return path
    finally:
        os.close(fd)


def execute(a, plan):
    design = Design.from_args(a)
    root = a.output
    glossary = load(a.glossary) if a.glossary else {}
    if not isinstance(glossary, dict) or not strings(list(glossary)+list(glossary.values())):
        raise ValueError("Expected a glossary mapping terms to text")
    if a.minutes is not None and not 0 < a.minutes <= 180:
        raise ValueError("Choose a duration between zero and 180 minutes")
    if a.model is not None and not a.model.strip():
        raise ValueError("Provide a model name")
    if not a.model and a.consent:
        raise ValueError("Offline mode does not accept cloud consent")
    cloud = a.model and not ollama.local(a.model)
    preferences = quality.preferences(a)
    jobs = []
    for i in range(1, len(plan["lessons"])+1):
        data = lesson_data(plan, i)
        board = lecture_board(plan, i, a.minutes, glossary, preferences)
        payload = selection(board, plan, *data)
        body, code = Cloud(a.model).request(slide_prompt(payload), payload) if cloud else (b"", None)
        jobs.append(dict(design=design,data=data, board=board, payload=payload, size=len(body), code=code,
                         estimate=b2s_price.estimate(a.model,body,payload) if cloud else None,
                         file=root/"drafts"/f"lecture-{i:03}.json"))
    config = dict(**preferences,version=VERSION, plan=plan["revision"], model=a.model, minutes=a.minutes,
                  glossary=digest(glossary), requests=[j["code"] for j in jobs])
    scope = digest(config)
    marker = root/"settings.json"
    if marker.exists():
        if load(marker) != config:
            raise ValueError("Course settings changed. Use a fresh folder to preserve this course.")
    elif any(root.iterdir()):
        raise ValueError("Choose an empty folder or a previous course directory")
    missing = [j for j in jobs if not j["file"].exists()]
    if a.approve and missing:
        raise ValueError("Prepare and review all drafts before approving")
    if cloud and missing and a.consent != scope:
        if a.consent is not None:
            raise ValueError("Consent does not match the approved course requests")
        print(f"{Cloud(a.model).url} · {a.model} · one request per missing lesson")
        print(f"Estimated cost    {b2s_price.total(j['estimate'] for j in missing)} USD   ·   {len(missing)} pending call" + ("" if len(missing)==1 else "s"))
        for j in jobs:
            print("Lesson", j["board"]["lesson"], j["size"], "bytes",
                  "(cached) · $0.00" if j not in missing else "(pending) · "+j["estimate"].describe())
        for j in missing:
            print("Lesson",j["board"]["lesson"],"request")
            print(encode(j["payload"]))
        print("To authorize this course request set, repeat with --consent", scope)
        return
    if missing and claude.active(a.model) and not os.environ.get(claude.KEY,"").strip():
        raise ValueError("Set ANTHROPIC_API_KEY before sending")
    if missing and ollama.local(a.model):
        ollama.verify(a.model[len(ollama.PREFIX):])
    if not marker.exists():
        save(marker, config)
    progress(root, "Drafting", 0, len(jobs))
    for i, job in enumerate(jobs, 1):
        path = job["file"]
        if path.exists():
            board = load(path)
            if any(board[k] != v for k,v in job["board"].items()):
                raise ValueError(f"Draft {i} does not match this course")
            check(board["slides"], *job["data"][1:])
            job["board"] = board
        else:
            print(f"Drafting lecture {i}/{len(jobs)}", flush=True)
            args = SimpleNamespace(model=a.model, consent=job["code"])
            replies = []
            try:
                generate(args, job["board"], plan, *job["data"], capture=replies.append)
            except ValueError as exc:
                if replies:
                    rejected = root / "rejected" / path.name
                    rejected.parent.mkdir(exist_ok=True)
                    atomic(rejected, encode(dict(lecture=i, revision=plan["revision"],
                                                  model=a.model, response=replies[-1])))
                raise ValueError(f"Lecture {i}: {exc}") from exc
            save(path, job["board"])
        progress(root, "Drafting", i, len(jobs))
    token = digest([scope, design.metadata, [digest(j["board"]) for j in jobs]])
    if a.approve and a.approve != token:
        raise ValueError("Drafts changed. Run without --approve and review the new course.")
    published = root/f"course-{token}.json"
    publishing = bool(a.approve) or (published.is_file() and load(published)["revision"] == token)
    progress(root, "Rendering reviews", 0, len(jobs))
    for job in jobs:
        if a.approve and not (root / f"lecture-{job['board']['lesson']:03}" /
                               ("review-" + digest([job["board"],design.metadata]))).exists():
            raise ValueError("Missing review. Run without --approve first.")
        job["review"] = stage(a.chapter, plan, job, root, False)
        progress(root, "Rendering reviews", job["board"]["lesson"], len(jobs))
    if not publishing:
        index(root, plan, jobs, token)
        return
    progress(root, "Exporting", 0, len(jobs))
    folders = []
    for i, job in enumerate(jobs, 1):
        print(f"Verifying lecture {i}/{len(jobs)}", flush=True)
        folder = stage(a.chapter, plan, job, root, True)
        job["export"] = folder
        folders.append(folder)
        progress(root, "Exporting", i, len(jobs))
    paths = queue(root, token, folders)
    index(root, plan, jobs, token, paths)


def run(args):
    p = argparse.ArgumentParser(prog="book2slides course",
        description="Prepare or resume an ordered course. Review before local publication.")
    p.add_argument("chapter", type=Path)
    p.add_argument("plan", type=Path)
    p.add_argument("output", type=Path)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--fixture", action="store_true")
    group.add_argument("--model")
    group.add_argument("--claude",metavar="MODEL",help="Use the Anthropic Claude API")
    group.add_argument("--ollama",metavar="TAG")
    quality.options(p)
    p.add_argument("--glossary", type=Path)
    p.add_argument("--minutes", type=float, help="Target minutes per lecture")
    p.add_argument("--consent")
    p.add_argument("--approve")
    options(p)
    a = p.parse_args(args)
    try:
        ollama.normalize(a)
        claude.normalize(a)
        plan = approved(a.chapter, a.plan)
        a.output.mkdir(parents=True, exist_ok=True)
        fd = os.open(a.output, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            execute(a, plan)
        finally:
            os.close(fd)
    except KeyboardInterrupt:
        p.exit(130, "Stopped. Repeat the command to reuse completed lectures.\n")
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, subprocess.TimeoutExpired) as exc:
        p.error(str(exc))
