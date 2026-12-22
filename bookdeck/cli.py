"""bookdeck: one command from a textbook chapter to a checked lecture."""
import argparse
from pathlib import Path
import re
import shlex
import shutil
import signal
import sys

from bookdeck import author, source
from bookdeck.job import Job, save


def lecture_options(command):
    command.add_argument("pdf", type=Path)
    command.add_argument("section", nargs="?", help="chapter or section: 3, 3.8, or part of its title")
    command.add_argument("--pages", help="physical PDF pages instead of a section, for example 87-96")
    command.add_argument("--name", help="lecture name to use with --pages")
    command.add_argument("--out", type=Path, help="lecture folder (default: lectures/<book>/<section>)")
    command.add_argument("--minutes", type=int, default=50, help="speaking time (default 50)")
    command.add_argument("--audience", default="university students meeting this topic for the first time")
    command.add_argument("--ask", default="", metavar="TEXT", help="anything else the lecture should do")
    command.add_argument("--course", type=Path, help="course folder: tells the model what earlier lectures covered")
    command.add_argument("--redo", action="store_true", help="set the existing lecture folder aside and start again")


def parser():
    root = argparse.ArgumentParser(prog="bookdeck", description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("chapters", help="list the chapters and sections of a PDF")
    listing.add_argument("pdf", type=Path)
    make = commands.add_parser("make", help="write, check and export a lecture in one go")
    outline = commands.add_parser("outline", help="propose an outline and stop, so you can edit and approve it")
    write = commands.add_parser("write", help="approve the outline: write, check and export the lecture")
    write.add_argument("folder", type=Path)
    for command in (make, outline):
        lecture_options(command)
    for command in (make, write):
        command.add_argument("--rounds", type=int, default=1, help="review rounds after writing (default 1)")
    revise = commands.add_parser("revise", help="change an outline or a finished lecture in plain words")
    revise.add_argument("folder", type=Path)
    revise.add_argument("request", help='for example "split slide 9 and add a numeric example"')
    build = commands.add_parser("build", help="rebuild the PowerPoint after editing deck.json (no model call)")
    build.add_argument("folder", type=Path)
    review = commands.add_parser("review", help="check a finished lecture against the book once more")
    review.add_argument("folder", type=Path)
    restore = commands.add_parser("restore", help="go back to an earlier version of the slides (no model call)")
    restore.add_argument("folder", type=Path)
    restore.add_argument("version", help="a file in the lecture's history folder, for example deck-02.json")
    plan = commands.add_parser("plan", help="propose the lectures of a course made in the window")
    plan.add_argument("folder", type=Path)
    plan.add_argument("--ask", default="", metavar="TEXT", help="anything else the plan should do")
    old = commands.add_parser("slides", help="improve slides from past classes (PowerPoint or PDF) and add speaker notes")
    steps = old.add_subparsers(dest="step", required=True)
    opened = steps.add_parser("open", help="copy the slides into a new folder (no model call)")
    opened.add_argument("file", type=Path)
    opened.add_argument("--out", type=Path, help="folder (default: revised-slides/<file> beside the file)")
    improve = steps.add_parser("improve", help="suggest better text and write speaker notes")
    improve.add_argument("folder", type=Path)
    improve.add_argument("--design", choices=("old", "new"), default="old", help="keep the old design (cheaper, default) or make a new one")
    improve.add_argument("--task", choices=("both", "notes", "text"), default="both")
    improve.add_argument("--minutes", type=int, default=50, help="speaking time (default 50)")
    improve.add_argument("--audience", default="")
    improve.add_argument("--ask", default="", metavar="TEXT", help="anything else the revision should do")
    improve.add_argument("--course", type=Path, help="course folder this lecture belongs to")
    alter = steps.add_parser("change", help="ask for a change in plain words")
    alter.add_argument("folder", type=Path)
    alter.add_argument("request")
    again = steps.add_parser("build", help="update the PowerPoint after editing revision.json (no model call)")
    again.add_argument("folder", type=Path)
    keep = steps.add_parser("save", help="save copies of finished slides in a folder (no model call)")
    keep.add_argument("folders", type=Path, nargs="+")
    keep.add_argument("--to", type=Path, required=True, metavar="FOLDER")
    keep.add_argument("--format", nargs="+", choices=("pptx", "pdf"), default=["pptx"])
    models = commands.add_parser("models", help="test a connection and list its models")
    models.add_argument("backend", choices=("claude-code", "api", "openai"))
    for command in (make, outline, write, revise, review, plan, improve, alter):
        command.add_argument("--with", dest="backend", choices=("auto", "claude-code", "api", "openai"), default="auto",
                             help="Claude Code login, Claude API key or OpenAI API key (default: Claude Code when installed)")
        command.add_argument("--model", default=author.MODEL)
        command.add_argument("--effort", default="medium", choices=("low", "medium", "high", "xhigh", "max"))
    return root


def slug(text):
    return re.sub(r"[^\w.]+", "-", text.casefold()).strip("-.")[:60] or "lecture"


def run(args):
    if args.command == "chapters":
        with source.open_pdf(args.pdf) as doc:
            known = source.sections(doc)
            if not known:
                print(f"No bookmarks in this PDF ({len(doc)} pages). Use: bookdeck make {args.pdf} --pages 1-20")
            for s in known:
                if s.level <= 3:
                    print(f"{'  '*(s.level-1)}{s.name}  (PDF pages {s.first}-{s.last})")
        return
    if args.command == "build":
        existing(args.folder).finish()
        return
    if args.command == "models":
        print("\n".join(author.models(args.backend)))
        return
    if args.command == "plan":
        from bookdeck.course import Project
        project = Project(args.folder)
        model = author.backend(args.backend, args.model, args.effort)
        print(f"Planning {project.course.title} with {model.name} ({model.model})...")
        count, cost = project.plan(model, args.ask)
        print(f"Planned {count} lectures{f', about ${cost:.2f} at API list prices' if cost else ''}.")
        for lecture in project.course.lectures:
            print(f"  Week {lecture.week}: {lecture.title} (PDF pages {lecture.pages})")
        return
    if args.command == "slides":
        from bookdeck.slides import Revision, place
        if args.step == "open":
            if not args.file.is_file():
                raise ValueError(f"{args.file} was not found.")
            revision = Revision(args.out or place(args.file))
            revision.open(args.file)
            print(f"\nNext:\n  bookdeck slides improve {shlex.quote(str(revision.folder))}")
            return
        if args.step == "save":
            failed = []
            for folder in args.folders:
                try:
                    Revision(folder).export(args.to, args.format)
                except (ValueError, OSError) as exc:
                    failed.append(f"{folder.name}: {exc}")
            if failed:
                raise ValueError("Not saved: "+"; ".join(failed))
            return
        revision = Revision(args.folder)
        revision.ready()
        if args.step == "build":
            revision.build()
            return
        if args.step == "improve" and not 5 <= args.minutes <= 180:
            raise ValueError("Use 5 to 180 minutes.")
        model = author.backend(args.backend, args.model, args.effort)
        if args.step == "change":
            revision.change(model, args.request)
            return
        known = ""
        if args.course:
            from bookdeck.course import Project
            project = Project(args.course)
            lecture = project.find(args.folder)
            known = project.context(lecture)+(f"\nThe lecturer's style for every lecture: {project.course.style}\n" if project.course.style else "") if lecture else ""
        revision.improve(model, args.design, args.task, args.minutes, args.audience, args.ask, known)
        return
    if args.command == "restore":
        existing(args.folder).restore(args.version)
        return
    if args.command == "review":
        existing(args.folder).check(author.backend(args.backend, args.model, args.effort))
        return
    if args.command == "revise":
        job = existing(args.folder)
        model = author.backend(args.backend, args.model, args.effort)
        if job.info["stage"] == "outlined":
            job.outline(model, args.request)
            show(job)
        else:
            job.revise(model, args.request)
        return
    if args.command == "write":
        job = existing(args.folder)
        if job.info["stage"] not in ("outlined", "written"):
            raise ValueError(f"{args.folder} has no outline waiting for approval.")
        rounds(args)
        job.make(author.backend(args.backend, args.model, args.effort), args.rounds)
        return
    if bool(args.section) == bool(args.pages):
        raise ValueError("Give either a section or --pages.")
    if not 5 <= args.minutes <= 180:
        raise ValueError("Use 5 to 180 minutes.")
    if args.command == "make":
        rounds(args)
    model = author.backend(args.backend, args.model, args.effort)
    wanted = f"pages:{args.pages}" if args.pages else args.section
    with source.open_pdf(args.pdf) as doc:
        section = source.select(doc, wanted)
    folder = args.out or Path("lectures")/slug(args.pdf.stem)/slug(args.name or section.name)
    if args.redo and folder.exists():
        existing(folder)    # Only ever move a folder that is one of ours.
        number = 1
        while (aside := folder.with_name(f"{folder.name}-old-{number}")).exists():
            number += 1
        shutil.move(folder, aside)
        print(f"Previous lecture kept in {aside}")
    if folder.exists() and any(folder.iterdir()) and not (folder/"job.json").exists():
        raise ValueError(f"{folder} is not empty. Choose another --out folder.")
    job = Job(folder)
    job.prepare(args.pdf, wanted, args.name, minutes=args.minutes, audience=args.audience, ask=args.ask)
    if args.course and job.info["stage"] == "prepared":
        from bookdeck.course import Project
        project = Project(args.course)
        lecture = project.find(folder)
        if lecture:
            save(job.course_file, project.context(lecture))
    if args.command == "make":
        job.make(model, args.rounds)
    else:
        job.outline(model)
        show(job)


def rounds(args):
    if not 0 <= args.rounds <= 4:
        raise ValueError("Use 0 to 4 review rounds.")


def show(job):
    print(f"\n{job.approved()}\n\nEdit {job.outline_file} if you like, then approve it with:\n  bookdeck write {shlex.quote(str(job.folder))}")


def existing(folder):
    job = Job(folder)
    if not job.info:
        raise ValueError(f"{folder} is not a lecture folder.")
    return job


def main(argv=None):
    args = parser().parse_args(argv)

    def stop(*_):
        raise KeyboardInterrupt    # Unwinds through subprocess.run, which stops the model call too.
    signal.signal(signal.SIGTERM, stop)
    try:
        run(args)
    except (ValueError, OSError) as exc:
        print(f"bookdeck: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped. Run the same command again to continue.", file=sys.stderr)
        return 130
    return 0
