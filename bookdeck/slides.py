"""Improve slides from past classes. The original is copied, never changed, and every suggestion can be refused."""
from collections import Counter
from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import pymupdf
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE, PP_PLACEHOLDER
from pptx.oxml.ns import qn

from bookdeck import author, render, source, unpdf
from bookdeck.deck import Deck, Strict
from bookdeck.job import Job, digest, save

KINDS = (".pptx", ".ppt", ".odp", ".pdf")
TASKS = {"both": "Improve the text and write speaker notes", "notes": "Only write speaker notes", "text": "Only improve the text"}
SMALL = {PP_PLACEHOLDER.DATE, PP_PLACEHOLDER.FOOTER, PP_PLACEHOLDER.SLIDE_NUMBER}
PLAIN = {qn(f"a:{name}") for name in ("pPr", "r", "br", "endParaRPr")}


class Fix(Strict):
    id: str
    text: str
    why: str


class Improved(Strict):
    slide: int
    fixes: list[Fix]
    advice: str
    notes: str


class Suggestions(Strict):
    summary: str
    slides: list[Improved]


IMPROVE = """A lecturer taught with these slides before and wants to teach with them again. {sheets} show them as projected. slides.json holds
their text; each paragraph has an id. Look at every slide.
{about}
{task}
{course}
Return summary and slides. summary: tell the lecturer in a few plain sentences what is good, what was wrong, and what to double-check.
slides has one entry for every slide, in order: slide (its number), fixes (a list of id, text and why; [] when there are none), advice and notes.
Every field is always present. Where these instructions say empty, use an empty string "", never null."""

TEXT = """Improve the wording and content while keeping the design. A fix replaces one whole paragraph; text you do not list stays as it is.
- Fix what matters: factual, mathematical and language errors, unclear or vague titles, crowded or wordy text, missing definitions of terms,
  outdated statements. Leave good text alone; no fixes is the right answer for a good slide.
- A title should state the point of its slide where that is natural. Keep the lecturer's voice, language, terms and notation.
- The new text must fit where the old text was, so make it no longer than the old. An empty text removes the paragraph. A line break in the
  text makes a new paragraph with the same formatting; use one only if you also shorten or remove others on that slide.
- Plain text only, no Markdown or LaTeX. Do not invent facts, results, citations or dates about the course.
- why: the reason in a few words. For a factual correction, say what was wrong.
- advice: only what text cannot fix (a slide to split, an unreadable or outdated picture, a missing example, an error inside a picture), in one or
  two sentences; otherwise empty."""

NOTES = """notes: the words the lecturer says aloud on that slide, in natural spoken prose and in the language of the slides. {length}
Explain the reasoning, the pictures and the transitions rather than reading the slide out. Match the slide as it will be after your fixes. Keep
what is useful in the lecturer's existing notes. Write mathematics in words, with no symbols, markup or stage directions."""

CHANGE = """slides.json holds the text and speaker notes of a lecture; each paragraph has an id. {sheets} show how the slides look now.
The lecturer asks for this change:

{request}

Return only the slides that need to change. A fix replaces one whole paragraph and must fit where it was; an empty text removes it. Plain text only.
notes: the complete new notes of the slide if they need to change, in natural spoken prose without symbols; otherwise empty. advice: empty unless the
request cannot be met by changing text, then say why. summary: what you changed, in a sentence or two.
Each entry of slides has slide (its number), fixes (a list of id, text and why; [] when there are none), advice and notes. Every field is always present;
where nothing is needed use an empty string "", never null."""

REBUILD = """A lecturer taught with the slides in source.pdf before and wants an improved lecture with a new, clean design. Look at every page.
{sheets}
{about}
Make the new slides from the old ones:
- Keep the topics, their order, the examples, the notation and the language. Correct errors, state the point of a slide in its title, shorten
  crowded text, split a slide that holds two ideas, and drop pages that only repeat another. Add a short example or question where students would
  otherwise get lost. Do not invent results, citations or dates.
- Rewrite equations and simple tables as math and table blocks. Reuse the old pictures and diagrams as figures; captions need no figure number.
- pages: the old slides (pages of source.pdf, counted from 1) each new slide is made from. Give them for every slide, title and section slides too.
- notes: the words the lecturer says aloud, in natural spoken prose. {length} They add reasoning, intuition and transitions rather than
  reading the slide out, with mathematics in words and no symbols, markup or stage directions.
"""


def office(path, target):
    """Convert with LibreOffice into the folder of target."""
    program = shutil.which("soffice") or shutil.which("libreoffice")
    if not program:
        raise ValueError("LibreOffice is needed to read the slides (sudo apt install libreoffice-impress).")
    with tempfile.TemporaryDirectory() as tmp:
        try:
            subprocess.run([program, f"-env:UserInstallation={(Path(tmp)/'profile').as_uri()}", "--headless", "--convert-to", target.suffix[1:],
                            "--outdir", tmp, str(path)], check=True, capture_output=True, timeout=240)
            shutil.move(Path(tmp)/(Path(path).stem+target.suffix), target)
        except (subprocess.SubprocessError, OSError) as exc:
            raise ValueError(f"LibreOffice could not read {Path(path).name}: {exc}") from exc


def pictures(pptx, folder):
    """An image of every slide. LibreOffice leaves hidden slides out, so they are shown in a copy first."""
    deck = Presentation(pptx)
    hidden = [s for s in deck.slides if s._element.get("show") in ("0", "false")]
    with tempfile.TemporaryDirectory() as tmp:
        shown = Path(pptx)
        if hidden:
            for slide in hidden:
                del slide._element.attrib["show"]
            shown = Path(tmp)/"shown.pptx"
            deck.save(shown)
        images = render.previews(shown, folder)
    if len(images) != len(deck.slides):
        raise ValueError(f"LibreOffice rendered {len(images)} pages for {len(deck.slides)} slides.")
    return images


def paragraphs(slide):
    """Every paragraph whose text can be replaced, in a fixed order: {id: (paragraph, name of its shape)}."""
    found = []

    def walk(shapes):
        for shape in shapes:
            if shape.is_placeholder and shape.placeholder_format.type in SMALL:
                continue
            if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
                walk(shape.shapes)
            elif shape.has_text_frame:
                kind = "title" if shape == slide.shapes.title else "text"
                found.extend((p, kind) for p in shape.text_frame.paragraphs)
            elif getattr(shape, "has_table", False) and shape.has_table:
                found.extend((p, "table") for row in shape.table.rows for cell in row.cells if not cell.is_spanned for p in cell.text_frame.paragraphs)
    walk(slide.shapes)
    usable = [(p, kind) for p, kind in found if text_of(p) and all(child.tag in PLAIN for child in p._p)]
    return {str(i): item for i, item in enumerate(usable, 1)}


def headings(deck):
    """The title of every slide. Without a title placeholder it is the largest text that is not a running header."""
    pages = [list(paragraphs(slide).values()) for slide in deck.slides]
    common = running(pages)
    found = []
    for page in pages:
        named = next((text_of(p) for p, kind in page if kind == "title"), "")
        own = [p for p, _ in page if text_of(p) not in common and re.search(r"[^\W\d]", text_of(p))]
        size = lambda p: max((r.font.size or 0 for r in p.runs), default=0)
        found.append((named or (text_of(max(own, key=size)) if own else next((text_of(p) for p, _ in page), "")))[:90])
    return found


def running(pages):
    """Texts printed on most slides, such as the lecture's name in a header."""
    counts = Counter(text for page in pages for text in {text_of(p) for p, kind in page if kind != "title"})
    return {text for text, count in counts.items() if count > max(3, len(pages)/2)}


def text_of(paragraph):
    return re.sub(r"\s+", " ", paragraph.text).strip()


def rewrite(paragraph, text):
    """Change a paragraph's text. Words that stay keep their own formatting; an empty text removes the paragraph."""
    element = paragraph._p
    for br in element.findall(qn("a:br")):    # A manual line break would be in the wrong place in new text.
        run = element.makeelement(qn("a:r"), {})
        look = br.find(qn("a:rPr"))
        if look is not None:
            run.append(deepcopy(look))
        run.append(run.makeelement(qn("a:t"), {}))
        run[-1].text = " "
        element.replace(br, run)
    if not text.strip():
        if len(element.getparent().findall(qn("a:p"))) > 1:
            element.getparent().remove(element)
        else:
            for run in element.findall(qn("a:r")):
                element.remove(run)
        return
    first, *more = [line.strip() for line in text.splitlines() if line.strip()]
    place = element
    for line in more:
        extra = deepcopy(element)
        place.addnext(extra)
        place = extra
        change(extra, line)
    change(element, first)


def change(element, new):
    parts = [r.find(qn("a:t")) for r in element.findall(qn("a:r"))]
    texts = [p.text or "" for p in parts]
    old = "".join(texts)
    start = 0
    while start < min(len(old), len(new)) and old[start] == new[start]:
        start += 1
    same = 0
    while same < min(len(old), len(new))-start and old[-1-same] == new[-1-same]:
        same += 1
    end, middle, position, placed = len(old)-same, new[start:len(new)-same], 0, False
    for number, (part, text) in enumerate(zip(parts, texts)):
        stop = position+len(text)
        here = not placed and (start < stop or start == end <= stop or number == len(parts)-1)
        placed |= here
        head, tail = text[:max(0, start-position)], text[max(0, end-position):] if stop > end else ""
        part.text = head+(middle if here else "")+tail
        position = stop


def place(file, base=None):
    """The folder for a file: a new one, or the one that already holds this very file."""
    from bookdeck.cli import slug
    base, number, mark = base or Path(file).resolve().parent/"revised-slides", 1, digest(file)
    while True:
        folder = base/(slug(Path(file).name)+(f"-{number}" if number > 1 else ""))
        if not folder.exists() or not any(folder.iterdir()) or read(folder).get("digest") == mark:
            return folder
        number += 1


def read(folder):
    try:
        return json.loads((Path(folder)/"revision.json").read_text(encoding="utf8"))
    except (OSError, ValueError):
        return {}


class Revision:
    """A folder with the original, the suggestions (revision.json) and the revised PowerPoint."""

    def __init__(self, folder, say=print):
        self.folder, self.say = Path(folder), say
        self.file = self.folder/"revision.json"
        self.base, self.revised = self.folder/"base.pptx", self.folder/"revised.pptx"
        self.before, self.after = self.folder/"before", self.folder/"after"
        self.info = read(folder)
        self.job = Job(self.folder/"new-design", say)

    @property
    def fresh(self):
        """True when the new design is the one in use."""
        return self.info.get("design") == "new" and self.job.deck_file.exists()

    @property
    def pptx(self):
        return self.job.pptx if self.fresh else self.revised

    @property
    def original(self):
        return self.folder/self.info["original"]

    def record(self, **values):
        self.info.update(values)
        save(self.file, json.dumps(self.info, indent=2, ensure_ascii=False))

    def keep(self):
        """Set the present suggestions aside before they are replaced."""
        history = self.folder/"history"
        history.mkdir(exist_ok=True)
        shutil.copy2(self.file, history/f"revision-{len(list(history.glob('revision-*.json')))+1:02}.json")

    def paid(self, step, model, cost, note):
        call = dict(when=datetime.now().isoformat(" ", "seconds"), step=step, connection=model.name, model=model.model, effort=getattr(model, "effort", ""),
                    cost=round(cost, 4) if getattr(model, "priced", True) else None, used=getattr(model, "used", ""), note=note)
        self.record(calls=self.info.get("calls", [])+[call], summary=note)

    def spent(self):
        calls = self.info.get("calls", [])+self.job.info.get("calls", [])
        known = sum(c["cost"] or 0 for c in calls)
        return " plus ".join(filter(None, (f"about ${known:.2f} at API list prices" if known else "",
                                           "OpenAI usage" if any(c["cost"] is None for c in calls) else "")))

    # Import

    def open(self, file):
        """Copy the slides in and make them readable. No model call."""
        file = Path(file)
        kind = file.suffix.lower()
        if kind not in KINDS:
            raise ValueError("Choose a PowerPoint (.pptx, .ppt), LibreOffice (.odp) or PDF file.")
        if not file.is_file():
            raise ValueError(f"{file} was not found.")
        if self.info.get("slides"):
            self.say(f"{file.name} is already open in {self.folder}.")
            return
        self.folder.mkdir(parents=True, exist_ok=True)
        original = self.folder/f"original{kind}"
        shutil.copy2(file, original)
        skipped, pdf = 0, self.folder/"slides.pdf"
        if kind == ".pdf":
            with source.open_pdf(original) as doc:
                printed = [w for p in doc for w in p.get_text("words")]
            _, skipped = unpdf.convert(original, self.base, pdf)
        elif kind == ".pptx":
            shutil.copy2(original, self.base)
        else:
            office(original, self.base)
        try:
            deck = Presentation(self.base)
        except Exception as exc:
            raise ValueError(f"{file.name} is not a readable PowerPoint file, or it is locked with a password: {exc}") from exc
        if not len(deck.slides):
            raise ValueError(f"{file.name} has no slides.")
        if kind == ".pdf":    # The PDF itself is the best picture of the old slides.
            self.photograph(pdf, self.before)
        else:
            pictures(self.base, self.before)
        slides = []
        for number, (slide, title) in enumerate(zip(deck.slides, headings(deck)), 1):
            old = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
            notes = old.text.strip() if old is not None else ""
            slides.append(dict(slide=number, title=title, fixes=[], advice="", notes=notes, before=notes,
                               hidden=slide._element.get("show") in ("0", "false")))
        self.record(converter=unpdf.VERSION, name=file.stem, original=original.name, digest=digest(file), kind=kind[1:], skipped=skipped, design="old", slides=slides, calls=[],
                    summary="", stage="opened")
        self.say(f"{file.name}: {len(slides)} slides.")
        if skipped:
            self.say(f"{skipped} pages that only led up to the next one (animation steps) were left out.")
        if kind == ".pdf" and not printed:
            self.say("This PDF holds only pictures (a scan), so its text cannot be edited. Speaker notes and a new design still work.")

    def outdated(self):
        """True for a PDF that was converted by an older version."""
        return self.info.get("kind") == "pdf" and self.info.get("converter", 1) < unpdf.VERSION

    def upgrade(self):
        """Convert the PDF again. The suggestions and the notes stay."""
        if not self.outdated():
            return
        fixes = {e["slide"]: {f["old"] for f in e["fixes"]} for e in self.info["slides"]}
        base, kept = self.folder/"base-new.pptx", self.folder/"slides-new.pdf"
        unpdf.convert(self.original, base, kept, fixes)
        lost = 0
        for slide, entry in zip(Presentation(base).slides, self.info["slides"]):
            ids = {}
            for key, (p, _) in paragraphs(slide).items():
                ids.setdefault(text_of(p), []).append(key)
            found = [(f, ids[f["old"]].pop(0)) for f in entry["fixes"] if ids.get(f["old"])]
            lost += len(entry["fixes"])-len(found)
            entry["fixes"] = [dict(f, id=key) for f, key in found]
        if lost:
            self.keep()
            self.say(f"{lost} suggestions no longer match a text and were left out. The history folder still has them.")
        base.replace(self.base)
        kept.replace(self.folder/"slides.pdf")
        self.record(converter=unpdf.VERSION)

    @staticmethod
    def photograph(pdf, folder):
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        with pymupdf.open(pdf) as doc:
            for number, page in enumerate(doc, 1):
                scale = 1280/page.rect.width
                page.get_pixmap(matrix=pymupdf.Matrix(scale, scale)).save(folder/f"{number:03}.png")

    # Old design

    def sheets(self, folder, stem):
        for old in self.folder.glob(f"{stem}-*.png"):
            old.unlink()
        images = sorted(folder.glob("*.png"))
        return render.contact_sheets([(f"Slide {i}", p) for i, p in enumerate(images, 1)], self.folder, stem)

    def texts(self, now=False):
        """slides.json: what the model reads. With now, the text as it stands after the accepted suggestions."""
        content, deck = [], Presentation(self.base)
        # A PDF repeats its header, footer and page number as ordinary text on every slide. They are not for the model.
        common = running([list(paragraphs(slide).values()) for slide in deck.slides]) if self.info["kind"] == "pdf" else set()
        for slide, entry in zip(deck.slides, self.info["slides"]):
            new = {f["id"]: f["text"] for f in entry["fixes"] if f["on"]} if now else {}
            content.append(dict(slide=entry["slide"], notes=entry["notes"],
                                paragraphs=[dict(id=k, kind=kind, text=new.get(k, text_of(p))) for k, (p, kind) in paragraphs(slide).items()
                                            if text_of(p) not in common and not (common and re.fullmatch(r"\d+\s*/\s*\d+", text_of(p)))]))
        path = self.folder/"slides.json"
        save(path, json.dumps(content, indent=1, ensure_ascii=False))
        return path, {(c["slide"], p["id"]): p["text"] for c in content for p in c["paragraphs"]}

    def about(self, minutes, audience, ask):
        return "\n".join(filter(None, (f"The audience: {audience}." if audience else "", f"Speaking time: {minutes} minutes.",
                                       f"The lecturer also asks: {ask}" if ask else "")))

    def length(self, minutes):
        return f"All notes together come to about {minutes*author.PACE} words, which is {minutes} minutes of speech; share them out by how much each slide needs."

    def improve(self, model, design="old", task="both", minutes=50, audience="", ask="", course=""):
        """One model call. The suggestions are all switched on and shown in revised.pptx for approval."""
        self.ready()
        self.upgrade()
        for entry, title in zip(self.info["slides"], headings(Presentation(self.base))):    # Slides opened by an older version.
            entry["title"] = title
        self.record(minutes=minutes, audience=audience, ask=ask, task=task)
        if course:
            save(self.folder/"course.md", course)
        if design == "new":
            return self.rebuild(model, minutes, audience, ask)
        self.say(f"Studying {len(self.info['slides'])} slides with {model.name} ({model.model})...")
        path, old = self.texts()
        files = [path, *self.sheets(self.before, "old")]
        if course:
            files.append(self.folder/"course.md")
        wanted = [TEXT if task != "notes" else "Do not change the slides: return no fixes. advice: only errors the lecturer must know about, otherwise empty.",
                  NOTES.format(length=self.length(minutes)) if task != "text" else "notes: always empty. The lecturer's own notes stay."]
        prompt = IMPROVE.format(sheets=", ".join(p.name for p in files if p.suffix == ".png"), about=self.about(minutes, audience, ask),
                                task="\n\n".join(wanted), course="\n"+COURSE if course else "")
        count = len(self.info["slides"])

        def accept(answer):
            seen = [s.slide for s in answer.slides]
            if sorted(seen) != list(range(1, count+1)):
                raise ValueError(f"Return exactly one entry for each of the slides 1 to {count}.")
            self.known(answer, old)
            silent = [s.slide for s in answer.slides if not s.notes.strip()]
            if task != "text" and silent:
                raise ValueError(f"Speaker notes are missing on slides {silent}.")
            return answer
        answer, cost = author.validated(model, self.folder, prompt, files, Suggestions, accept)
        self.keep()
        entries = {s.slide: s for s in answer.slides}
        for entry in self.info["slides"]:
            new = entries[entry["slide"]]
            entry["fixes"] = [] if task == "notes" else [dict(id=f.id, old=old[entry["slide"], f.id], text=f.text, why=f.why, on=True)
                                                         for f in new.fixes if f.text.strip() != old[entry["slide"], f.id]]
            entry["advice"] = new.advice.strip()
            if task != "text":
                entry["notes"] = new.notes.strip()
        self.info.update(design="old", stage="suggested")
        self.paid(TASKS[task], model, cost, answer.summary)
        self.say(f"{sum(len(e['fixes']) for e in self.info['slides'])} text changes suggested. {answer.summary}")
        self.build()

    def ready(self):
        if not self.info.get("slides"):
            raise ValueError(f"{self.folder} holds no slides yet.")

    @staticmethod
    def known(answer, texts):
        seen = set()
        for slide in answer.slides:
            for fix in slide.fixes:
                if (slide.slide, fix.id) not in texts:
                    raise ValueError(f"Slide {slide.slide} has no paragraph with id {fix.id}.")
                if (slide.slide, fix.id) in seen:
                    raise ValueError(f"Slide {slide.slide}, paragraph {fix.id} is changed twice.")
                seen.add((slide.slide, fix.id))

    def change(self, model, request):
        """Make a change asked for in plain words."""
        self.ready()
        if self.fresh:
            self.job.revise(model, request)
            return
        self.upgrade()
        self.say(f"Making the change with {model.name} ({model.model})...")
        path, now = self.texts(now=True)
        _, first = self.original_texts()
        sheets = self.sheets(self.after if self.after.exists() else self.before, "now")
        prompt = CHANGE.format(sheets=", ".join(p.name for p in sheets), request=request)
        count = len(self.info["slides"])

        def accept(answer):
            if any(not 1 <= s.slide <= count for s in answer.slides) or len({s.slide for s in answer.slides}) != len(answer.slides):
                raise ValueError(f"Return each changed slide once, with a number from 1 to {count}.")
            self.known(answer, now)
            return answer
        answer, cost = author.validated(model, self.folder, prompt, [path, *sheets], Suggestions, accept)
        self.keep()
        for new in answer.slides:
            entry = self.info["slides"][new.slide-1]
            for fix in new.fixes:
                entry["fixes"] = [f for f in entry["fixes"] if f["id"] != fix.id]
                if fix.text.strip() != first[new.slide, fix.id]:
                    entry["fixes"].append(dict(id=fix.id, old=first[new.slide, fix.id], text=fix.text, why=fix.why, on=True))
            entry["fixes"].sort(key=lambda f: int(f["id"]))
            entry["advice"], entry["notes"] = new.advice.strip() or entry["advice"], new.notes.strip() or entry["notes"]
        self.info["stage"] = "suggested"
        self.paid(f"change: {request}", model, cost, answer.summary)
        self.say(answer.summary)
        self.build()

    def original_texts(self):
        deck = Presentation(self.base)
        return deck, {(n, k): text_of(p) for n, slide in enumerate(deck.slides, 1) for k, (p, _) in paragraphs(slide).items()}

    def build(self):
        """Original plus accepted suggestions. No model call. A revised.pptx changed in PowerPoint is set aside, never lost."""
        self.ready()
        if self.fresh:
            self.job.finish()
            return
        self.upgrade()
        if self.revised.exists() and digest(self.revised) != self.info.get("built"):
            number = len(list(self.folder.glob("revised-edited-*.pptx")))+1
            self.revised.rename(self.folder/f"revised-edited-{number}.pptx")
            self.say(f"revised.pptx was changed outside Book2Slides. Kept as revised-edited-{number}.pptx.")
        deck = Presentation(self.base)
        for slide, entry in zip(deck.slides, self.info["slides"]):
            targets = paragraphs(slide)
            for fix in entry["fixes"]:
                if fix["on"]:
                    rewrite(targets[fix["id"]][0], fix["text"])
                    if len(fix["text"]) > 1.25*len(fix["old"])+25:
                        self.say(f"  Slide {entry['slide']}: a text is much longer than before. Check that it fits.")
            if entry["notes"] != entry["before"]:
                frame = slide.notes_slide.notes_text_frame
                if frame is None:
                    self.say(f"  Slide {entry['slide']}: this file has no place for speaker notes, so they were not added.")
                else:
                    frame.text = entry["notes"]
        draft = self.folder/"draft.pptx"
        deck.save(draft)
        draft.replace(self.revised)
        self.record(built=digest(self.revised), edited=False)
        pictures(self.revised, self.after)
        self.say(f"{self.revised}  ({len(self.info['slides'])} slides{', '+self.spent() if self.spent() else ''})")

    # New design

    def rebuild(self, model, minutes, audience, ask):
        """Write the slides again in the clean lecture design. Costs more, because every slide is written out."""
        job, pdf = self.job, self.folder/"slides.pdf"
        if not pdf.exists():
            self.base_pdf(pdf)
        if job.info:
            number = len(list(self.folder.glob("new-design-old-*")))+1
            job.folder.rename(self.folder/f"new-design-old-{number}")
            job = self.job = Job(job.folder, self.say)
        with pymupdf.open(pdf) as doc:
            count = len(doc)
        job.prepare(pdf, f"pages:1-{count}", self.info["name"], minutes=minutes, audience=audience or "university students", ask=ask)
        job.record(slides=True)
        self.say(f"Rebuilding {count} slides with {model.name} ({model.model})...")
        prompt = REBUILD.format(sheets=author.sheet_text(job.sheets()), about=self.about(minutes, audience, ask), length=self.length(minutes))
        files, course = job.reading(), self.folder/"course.md"
        if course.exists():
            shutil.copy2(course, job.course_file)
            files, prompt = job.reading(), prompt+COURSE

        def accept(deck):
            if any(not 1 <= p <= count for s in deck.slides for p in s.pages) or not deck.slides:
                raise ValueError(f"Use old slides 1 to {count} in pages.")
            return deck
        deck, cost = author.validated(model, job.folder, prompt+author.FORMAT+"\nReturn the whole deck.", files, Deck, accept)
        job.keep(job.deck_file, deck.model_dump_json(indent=2))
        job.paid("new design", model, cost, f"{len(deck.slides)} slides", stage="written")
        self.record(design="new", stage="suggested")
        if job.finish():    # Only pay for a second look when the layout check found something.
            job.review(model)
            job.finish()
        job.record(stage="done")

    def base_pdf(self, pdf):
        deck = Presentation(self.base)
        for slide in deck.slides:
            slide._element.attrib.pop("show", None)
        with tempfile.TemporaryDirectory() as tmp:
            shown = Path(tmp)/"shown.pptx"
            deck.save(shown)
            office(shown, pdf)

    # For the window

    def pairs(self):
        """[(title, old image, new image, index of the new slide)] in the order of the slides in use."""
        old, new = sorted(self.before.glob("*.png")), sorted((self.job.preview if self.fresh else self.after).glob("*.png"))
        at = lambda images, i: images[i] if images and 0 <= i < len(images) else None
        if self.fresh:
            return [(s.title, at(old, s.pages[0]-1) if s.pages else None, at(new, i)) for i, s in enumerate(self.job.deck().slides)]
        return [(e["title"], at(old, i), at(new, i)) for i, e in enumerate(self.info["slides"])]

    def titles(self):
        """What a course should remember of this lecture."""
        if self.fresh:
            return [s.title for s in self.job.deck().slides if s.kind == "content"]
        now = [{f["old"]: f["text"] for f in e["fixes"] if f["on"]} for e in self.info["slides"]]
        return [fixed.get(e["title"], e["title"]) for e, fixed in zip(self.info["slides"], now) if e["title"]]

    def notes(self, row):
        return self.job.deck().slides[row].notes if self.fresh else self.info["slides"][row]["notes"]

    def write_notes(self, row, text):
        if self.fresh:
            deck = self.job.deck()
            deck.slides[row] = deck.slides[row].model_copy(update={"notes": text})
            save(self.job.deck_file, deck.model_dump_json(indent=2))
        else:
            self.info["slides"][row]["notes"] = text
            self.edited()

    def edited(self):
        self.record(edited=True)

    def stale(self):
        """True when something was edited after the PowerPoint was made."""
        if self.fresh:
            return self.pptx.exists() and self.job.deck_file.stat().st_mtime > self.pptx.stat().st_mtime
        return bool(self.info.get("edited")) or self.info.get("stage") == "suggested" and self.outdated()

    # Saving

    def status(self):
        """Where this deck stands: opened, edited, ready or saved."""
        if self.info.get("stage") != "suggested" or not self.pptx.exists():
            return "edited" if self.info.get("edited") else "opened"
        if self.stale():
            return "edited"
        return "saved" if self.info.get("saved", {}).get("version") == self.pptx.stat().st_mtime_ns else "ready"

    def export(self, folder, formats=("pptx",)):
        """Save copies as <name>-revised. A file there that was changed since, or that is not ours, is never replaced."""
        self.ready()
        folder = Path(folder).resolve()
        if not folder.is_dir():
            raise ValueError(f"{folder} is not a folder.")
        if self.stale() or not self.pptx.exists():
            self.build()
        mine, files = self.info.get("saved", {}).get("files", {}), {}
        for kind in formats:
            number = 1
            while True:
                target = folder/f"{self.info['name']}-revised{f'-{number}' if number > 1 else ''}.{kind}"
                if not target.exists() or mine.get(str(target)) == digest(target):
                    break
                number += 1
            if kind == "pdf":
                office(self.pptx, target)
            else:
                shutil.copy2(self.pptx, target)
            files[str(target)] = digest(target)
            self.say(f"Saved {target}")
        self.record(saved=dict(files={**mine, **files}, folder=str(folder), version=self.pptx.stat().st_mtime_ns))


COURSE = """course.md describes the course this lecture belongs to. Refer back to what it lists as already taught where that helps, keep its notation, and do
not explain what it lists as coming later.
"""
