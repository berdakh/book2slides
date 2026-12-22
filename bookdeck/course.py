"""A semester course: one book, an ordered list of lectures, and backups. Everything is inside the course folder."""
from datetime import datetime
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import zipfile

from pydantic import BaseModel, ValidationError

from bookdeck import author, source
from bookdeck.deck import Strict
from bookdeck.job import digest, save
from bookdeck.slides import Revision, read

KEEP = 30
TEXTS = ("course.json", "revision.json", "job.json", "outline.md", "course.md", "deck.json")


# Lectures a week, minutes each, and whether they are taught in one sitting.
SCHEDULES = {"Twice a week, 70 minutes": (2, 70, False), "Three times a week, 50 minutes": (3, 50, False),
             "Once a week, 3 hours (three 50-minute parts with breaks)": (3, 50, True)}


class Lecture(BaseModel):
    week: int
    title: str
    pages: str      # empty for a lecture that comes from old slides
    minutes: int
    folder: str     # inside the course folder


class Course(BaseModel):
    title: str
    book: str = ""    # empty for a course made only from slides
    audience: str = ""
    weeks: int = 14
    per_week: int = 2
    minutes: int = 70
    one_sitting: bool = False
    density: str = ""
    style: str = ""
    lectures: list[Lecture] = []
    current: int = -1


class Slot(Strict):
    week: int
    title: str
    first: int
    last: int


class Plan(Strict):
    lectures: list[Slot]
    existing_weeks: list[int]


PLAN = """Plan a university course that teaches from one textbook: {book}. Course title: {title}.
There are {weeks} weeks with {each} lectures a week, so {count} lectures of {minutes} minutes. The audience: {audience}.
{sitting}{wishes}
These are the book's chapters and sections with their physical PDF pages:

{contents}

{made}Return {need} lectures in teaching order. Each has its week (1 to {weeks}), a short title, and the first and last PDF page to teach.
- A {minutes}-minute lecture covers roughly {low} to {high} pages in depth. Choose the most important material rather than rushing through the
  whole book, and leave out front matter, exercises and the index.
- Use the section boundaries above. A lecture may join neighbouring sections of a chapter, or take part of a long one.
- Teach what later lectures need first.
- existing_weeks: one week for each lecture listed as already existing, in the same order; empty if there are none. Keep its present week
  unless that would put it before something it needs. Existing lectures count towards the {each} a week."""


def started(folder):
    try:
        return json.loads((Path(folder)/"job.json").read_text(encoding="utf8"))
    except (OSError, ValueError):
        return {}


def titles(folder):
    """The slide titles of a finished lecture, written from the book or revised from old slides."""
    if (folder/"revision.json").exists():
        return Revision(folder).titles()
    deck = json.loads((folder/"deck.json").read_text(encoding="utf8"))
    return [slide["title"] for slide in deck["slides"] if slide["kind"] == "content"]


class Project:
    def __init__(self, folder, course=None):
        self.folder = Path(folder)
        self.file = self.folder/"course.json"
        if course:
            self.course = course
            self.save()
            return
        try:
            self.course = Course.model_validate_json(self.file.read_text(encoding="utf8"))
        except (OSError, ValidationError) as exc:
            raise ValueError(f"{self.folder} does not hold a readable course: {exc}") from exc

    @property
    def book(self):
        if not self.course.book:
            return None
        path = Path(self.course.book)
        return path if path.is_absolute() else (self.folder/path).resolve()

    def save(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        save(self.file, self.course.model_dump_json(indent=2))

    def path(self, lecture):
        return self.folder/lecture.folder

    def find(self, folder):
        """The lecture kept in this folder, or None."""
        wanted = Path(folder).resolve()
        return next((l for l in self.course.lectures if self.path(l).resolve() == wanted), None)

    def add(self, title, pages, minutes, week=None):
        from bookdeck.cli import slug
        used, name, number = {l.folder for l in self.course.lectures}, slug(title), 2
        folder = f"lectures/{name}"
        while folder in used or (self.folder/folder).exists():
            folder, number = f"lectures/{name}-{number}", number+1
        week = week or max((l.week for l in self.course.lectures), default=1)
        lecture = Lecture(week=week, title=title, pages=pages, minutes=minutes, folder=folder)
        self.course.lectures.append(lecture)
        self.order()
        return lecture

    def order(self):
        self.course.lectures.sort(key=lambda l: l.week)
        self.save()

    def bring(self, folder):
        """Copy a lecture made earlier into the course. The original stays where it is."""
        info, old = started(folder), read(folder)
        if old.get("slides"):
            lecture = self.add(old["name"], "", old.get("minutes") or self.course.minutes)
            shutil.copytree(folder, self.path(lecture))
            return lecture
        if not info.get("labels"):
            raise ValueError(f"{folder} is not a lecture folder.")
        lecture = self.add(info["name"], f"{info['first']}-{info['last']}", info["minutes"])
        shutil.copytree(folder, self.path(lecture))
        return lecture

    def move(self, lecture, step):
        """Swap with a neighbour. The weeks stay in order."""
        lectures = self.course.lectures
        here = lectures.index(lecture)
        there = here+step
        if 0 <= there < len(lectures):
            other = lectures[there]
            lecture.week, other.week = other.week, lecture.week
            lectures[here], lectures[there] = other, lecture
            self.save()

    def context(self, lecture):
        """What the model should know about the rest of the course while it prepares this lecture."""
        lectures = self.course.lectures
        here = lectures.index(lecture)
        lines = [f"# {self.course.title}", f"This is lecture {here+1} of {len(lectures)}, in week {lecture.week}: {lecture.title}", "", "## Already taught"]
        for number, other in enumerate(lectures[:here], 1):
            lines.append(f"### Lecture {number}: {other.title}"+(f" (PDF pages {other.pages})" if other.pages else ""))
            try:
                lines += [f"- {title}" for title in titles(self.path(other))]
            except (OSError, ValueError, KeyError):
                lines.append("(planned; its slides are not written yet)")
        lines += [] if here else ["Nothing. This is the first lecture."]
        lines += ["", "## Comes later", *(f"- {other.title}" for other in lectures[here+1:])]
        return "\n".join(lines)+"\n"

    def plan(self, model, wishes=""):
        """Ask for a semester plan. Lectures that already have work are kept."""
        if not self.book:
            raise ValueError("Add a textbook to this course first (File > Open textbook PDF).")
        with source.open_pdf(self.book) as doc:
            known, count = source.sections(doc), len(doc)
        if not known:
            raise ValueError("This PDF has no bookmarks, so a plan cannot be proposed. Add lectures by page range instead.")
        course = self.course
        weeks, each = course.weeks, course.per_week
        made = [l for l in course.lectures if started(self.path(l)) or read(self.path(l))]
        need = weeks*each-len(made)
        if need < 1:
            raise ValueError(f"The course already has {len(made)} lectures with work in them. Choose more weeks or lectures.")
        kept = "\n".join(f"- week {l.week}: {l.title}, "+(f"pages {l.pages}" if l.pages else
                         "from the lecturer's own slides: "+"; ".join(titles(self.path(l)))[:600]) for l in made)
        prompt = PLAN.format(
            book=self.book.name, title=course.title, weeks=weeks, each=each, count=weeks*each, minutes=course.minutes, audience=course.audience,
            sitting="The lectures of one week are parts of a single class with short breaks between them, so give each week one theme and let its "
                    "parts follow on from each other.\n" if course.one_sitting else "",
            wishes=f"The lecturer asks: {wishes}\n" if wishes else "", need=need, low=max(3, course.minutes//6), high=max(6, course.minutes//2),
            contents="\n".join(f"{'  '*(s.level-1)}{s.name}: {s.first}-{s.last}" for s in known if s.level <= 3),
            made=f"These lectures already exist. Do not plan their pages again; plan the others around them:\n{kept}\n\n" if made else "")

        def accept(plan):
            for slot in plan.lectures:
                if not 1 <= slot.week <= weeks or not 1 <= slot.first <= slot.last <= count:
                    raise ValueError(f"{slot.title}: use weeks 1 to {weeks} and pages 1 to {count}.")
            if len(plan.existing_weeks) != len(made) or not all(1 <= w <= weeks for w in plan.existing_weeks):
                raise ValueError(f"existing_weeks needs {len(made)} weeks between 1 and {weeks}.")
            if not plan.lectures:
                raise ValueError("The plan is empty.")
            return plan
        plan, cost = author.validated(model, self.folder, prompt, [], Plan, accept)
        course.lectures = made
        for lecture, week in zip(made, plan.existing_weeks):
            lecture.week = week
        for slot in plan.lectures:
            self.add(slot.title, f"{slot.first}-{slot.last}", course.minutes, slot.week)
        if made:    # Within a week, an existing lecture goes where its pages fall.
            course.lectures.sort(key=lambda l: (l.week, int(l.pages.split("-")[0] or 0)))
            self.save()
        return len(plan.lectures), cost


def backup(folder):
    """Zip the text of every lecture, and any PowerPoint edited by hand. Returns the file, or None when nothing changed."""
    folder = Path(folder)
    if not folder.is_dir():
        return None
    files = []
    for job in folder.rglob("job.json"):
        pptx = job.parent/"lecture.pptx"
        if "backups" not in job.parts and pptx.exists() and digest(pptx) != started(job.parent).get("built"):
            files.append(pptx)
    for job in folder.rglob("revision.json"):
        pptx = job.parent/"revised.pptx"
        if not {"backups", "history"} & set(job.parts) and pptx.exists() and digest(pptx) != read(job.parent).get("built"):
            files.append(pptx)
    files += [p for p in folder.rglob("*") if p.name in TEXTS and "backups" not in p.relative_to(folder).parts]
    if not files:
        return None
    place = folder/"backups"
    old = sorted(place.glob("backup-*.zip"))
    if old and max(p.stat().st_mtime for p in files) <= old[-1].stat().st_mtime:
        return None
    place.mkdir(exist_ok=True)
    target = place/f"backup-{datetime.now():%Y-%m-%d-%H%M%S}.zip"
    draft = target.with_suffix(".part")
    with zipfile.ZipFile(draft, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, path.relative_to(folder).as_posix())
    os.replace(draft, target)
    for extra in sorted(place.glob("backup-*.zip"))[:-KEEP]:
        extra.unlink()
    return target


def restore(folder, archive):
    """Put a backup's files back. The present state is backed up first; files made since then stay."""
    folder = Path(folder)
    try:
        with zipfile.ZipFile(archive) as file:
            names = [PurePosixPath(n) for n in file.namelist()]
            if any(n.is_absolute() or ".." in n.parts or n.name not in (*TEXTS, "lecture.pptx", "revised.pptx") for n in names) or file.testzip():
                raise ValueError(f"{archive} is not an undamaged Book2Slides backup.")
            contents = {n: file.read(str(n)) for n in names}
    except (OSError, zipfile.BadZipFile) as exc:
        raise ValueError(f"Cannot read {archive}: {exc}") from exc
    backup(folder)
    for name, data in contents.items():
        target = folder/name
        target.parent.mkdir(parents=True, exist_ok=True)
        draft = target.with_name(target.name+".part")
        draft.write_bytes(data)
        os.replace(draft, target)
    return len(contents)
