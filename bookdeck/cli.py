"""bookdeck: one command from a textbook chapter to a checked lecture."""
import argparse
from pathlib import Path
import re
import shutil
import signal
import sys

from bookdeck import author, source
from bookdeck.job import Job


def parser():
    root = argparse.ArgumentParser(prog="bookdeck", description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("chapters", help="list the chapters and sections of a PDF")
    listing.add_argument("pdf", type=Path)
    make = commands.add_parser("make", help="write, check and export a lecture")
    make.add_argument("pdf", type=Path)
    make.add_argument("section", nargs="?", help="chapter or section: 3, 3.8, or part of its title")
    make.add_argument("--pages", help="physical PDF pages instead of a section, for example 87-96")
    make.add_argument("--name", help="lecture name to use with --pages")
    make.add_argument("--out", type=Path, help="lecture folder (default: lectures/<book>/<section>)")
    make.add_argument("--minutes", type=int, default=50, help="speaking time (default 50)")
    make.add_argument("--audience", default="university students meeting this topic for the first time")
    make.add_argument("--ask", default="", metavar="TEXT", help="anything else the lecture should do")
    make.add_argument("--rounds", type=int, default=1, help="review rounds after writing (default 1)")
    make.add_argument("--redo", action="store_true", help="set the existing lecture folder aside and start again")
    revise = commands.add_parser("revise", help="change an existing lecture in plain words")
    revise.add_argument("folder", type=Path)
    revise.add_argument("request", help='for example "split slide 9 and add a numeric example"')
    build = commands.add_parser("build", help="rebuild the PowerPoint after editing deck.json (no model call)")
    build.add_argument("folder", type=Path)
    for command in (make, revise):
        command.add_argument("--with", dest="backend", choices=("auto", "claude-code", "api"), default="auto",
                             help="Claude Code login or API key (default: Claude Code when installed)")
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
    if args.command == "revise":
        job = existing(args.folder)
        job.revise(author.backend(args.backend, args.model, args.effort), args.request)
        return
    if bool(args.section) == bool(args.pages):
        raise ValueError("Give either a section or --pages.")
    if not 5 <= args.minutes <= 180 or not 0 <= args.rounds <= 4:
        raise ValueError("Use 5 to 180 minutes and 0 to 4 review rounds.")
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
    job.make(model, args.audience, args.minutes, args.ask, args.rounds)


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
