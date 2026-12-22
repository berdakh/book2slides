"""Persistent, local textbook planning for the research studio.

Uses the same canonical source blocks and approved outline format as Book mode.
No model calls occur here. Course production uses the existing agent engine.
"""
from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
import json
import re
import shutil
import sys
import tempfile
import uuid

import b2s_book as book
from b2s_lesson import DENSITIES, DEFAULT_DENSITY, slide_range
import b2s_plan as plan
from b2s_pdf import document, fingerprint, page_numbers
from b2s_reader import Block, scoped
from b2s_research_pipeline import ResearchRun, read_json, write_json

FIELDS = ("title", "objectives", "prerequisites", "source_ids", "review")
TARGET = {"slides": 0, "minutes": 0}


def progress(message):
    print(json.dumps({"status": message}, ensure_ascii=False), flush=True)


def validate_target(target):
    if (not isinstance(target, dict) or not set(TARGET) <= set(target) <= set(TARGET) | {"density"}
            or not isinstance(target.get("density", DEFAULT_DENSITY), str)
            or target.get("density", DEFAULT_DENSITY) not in DENSITIES
            or type(target["slides"]) is not int or target["slides"] not in (0, *range(2, 11))
            or type(target["minutes"]) is not int or not 0 <= target["minutes"] <= 20):
        raise ValueError("Slide target: auto or 2–10; duration: auto or 1–20 minutes.")


def canonical_lessons(outline):
    return [{key: deepcopy(lesson[key]) for key in FIELDS} for lesson in outline["lessons"]]


def compress_pages(pages):
    pages = sorted(set(pages))
    if not pages:
        return ""
    ranges = []
    first = previous = pages[0]
    for page in pages[1:]:
        if page != previous + 1:
            ranges.append(str(first) if first == previous else f"{first}-{previous}")
            first = page
        previous = page
    ranges.append(str(first) if first == previous else f"{first}-{previous}")
    return ",".join(ranges)


class TextbookProject:
    """One writer/project at a time; immutable historical approval and agent revisions."""

    def __init__(self, root):
        self.root = Path(root).resolve()
        self.manifest = read_json(self.root / "textbook.json")
        if self.manifest.get("schema") != 1:
            raise ValueError("Unsupported textbook studio project.")
        self.source = Path(self.manifest["source"])
        self.outline = read_json(self.root / "outline.json")
        if (self.outline["model"] != "offline-book" and not self.manifest.get("legacy_origin")) or self.outline["status"] != "draft":
            raise ValueError("Expected a Book mode draft.")
        self.blocks = [Block(**item) for item in self.outline["sources"]]
        self.index = {b.id: b for b in self.blocks}
        self.chapter_by_id = dict(zip([b.id for b in self.blocks], book.chapter_keys(self.blocks)))
        self._validate_coverage(canonical_lessons(self.outline))
        self.targets = self.outline["studio_targets"]
        if len(self.targets) != len(self.outline["lessons"]):
            raise ValueError("Teaching targets do not match lecture count.")
        for target in self.targets:
            validate_target(target)

    @classmethod
    def create(cls, source, workspace, pages="all", audience="University students", research=None,
               notify=lambda _: None):
        source = Path(source).expanduser().resolve(strict=True)
        if not audience.strip():
            raise ValueError("Enter an intended audience.")
        is_pdf = source.suffix.lower() == ".pdf"
        if not source.is_file() or source.suffix.lower() not in (".pdf", ".tex", ".md", ".markdown", ".txt"):
            raise ValueError("Choose a PDF, Markdown, LaTeX or text textbook.")
        section = None
        pdf_hash = None
        selected = []
        if is_pdf:
            notify("Reading PDF page count and verifying the source…")
            with document(source) as doc:
                selected = list(range(1, len(doc)+1)) if pages.strip().lower() == "all" else page_numbers(pages, len(doc))
            section = "pages:" + compress_pages(selected)
            pdf_hash = fingerprint(source)
        blocks = None
        if is_pdf and research:
            try:
                run = ResearchRun(research)
                if run.source_path.resolve() == source and run.manifest["pages"] == selected:
                    extracted = read_json(run.artifact("extract"))
                    if extracted["sha256"] == pdf_hash and extracted["pages"] == selected:
                        blocks = [Block(**item) for item in extracted["blocks"]]
                        notify("Reusing committed research extraction…")
            except (ValueError, OSError, KeyError, TypeError):
                pass
        if blocks is None:
            notify("Extracting text, headings and visual references locally…")
            blocks = scoped(source, section)
        recovery = None
        if is_pdf:
            from b2s_pdf import recover_pdf_prose
            blocks,recovery = recover_pdf_prose(source,blocks,notify)
        pdf_blocks = [b for b in blocks if b.kind == "PDFPage"]
        if not blocks or (pdf_blocks and all(b.warnings and b.warnings[0].startswith("No text") for b in pdf_blocks)):
            raise ValueError("No selectable textbook text. Run OCR or use prepared source first.")
        if is_pdf and fingerprint(source) != pdf_hash:
            raise ValueError("Source changed during extraction; start a new project.")
        notify("Segmenting the textbook into bounded lecture units…")
        serial = [asdict(b) for b in blocks]
        result = book.Book().outline(blocks, audience.strip(), None)
        # Book mode's "Selected reading" units may have no heading of their own.
        # Carry the preceding heading forward, while omitting numbers that are not
        # present in this unit's cited text (the normal approval validator applies).
        index = {b.id: b for b in blocks}
        preceding = ""
        chapter = None
        keys = dict(zip(index, book.chapter_keys(blocks)))
        for lesson in result["lessons"]:
            group = [index[k] for k in lesson["source_ids"]]
            current = keys[group[0].id][0]
            if current != chapter:
                preceding = ""
                chapter = current
            headings = [b.title for b in group if b.level and not re.fullmatch(r"Page \d+", b.title)]
            if headings:
                preceding = headings[-1]
            elif preceding and lesson["title"] == "Selected reading":
                supported = plan.numbers(" ".join(b.text for b in group))
                title = re.sub(r"(?<![\w.])[-+]?\d+(?:\.\d+)?%?",
                               lambda m: m.group() if m.group() in supported else "", preceding)
                title = re.sub(r"^chapter\s*[:–—.\-]\s*", "", title, flags=re.I)
                title = " ".join(title.split()).strip(" :–—.-")
                if title:
                    lesson["title"] = title + " — continued"
        draft = dict(status="draft", model="offline-book", prompt_version=plan.VERSION,
                     audience=audience.strip(), section=section, wpm=135, sources=serial,
                     source_hash=plan.digest(serial), lessons=plan.validate(result, blocks, 135, draft=True),
                     studio_targets=[dict(TARGET) for _ in result["lessons"]])
        if recovery:
            draft["pdf_text_recovery"] = recovery
        workspace = Path(workspace).expanduser().resolve()
        workspace.mkdir(parents=True, exist_ok=True)
        root = Path(tempfile.mkdtemp(prefix="textbook-", dir=workspace))
        write_json(root / "outline.json", draft)
        write_json(root / "textbook.json", dict(schema=1, source=str(source), pdf_sha256=pdf_hash,
                                                 pages=selected, research=str(research or "")))
        return cls(root)

    def outline_review(self):
        """Suggest changes conservatively and leave inclusion decisions to the reviewer."""
        lessons = self.outline["lessons"]
        titles = [" ".join(re.findall(r"\w+", lesson["title"].casefold())) for lesson in lessons]
        counts = Counter(titles)
        front_matter = {
            "brief contents", "contents", "table of contents", "preface",
            "copyright", "dedication", "acknowledgments", "acknowledgements",
            "title page", "about this book", "how to use this book",
            "how this book is organized", "livebook discussion forum",
        }
        for number, (lesson, title) in enumerate(zip(lessons, titles), 1):
            reasons = []
            skip = title in front_matter
            if skip:
                reasons.append("Possible front matter")
            if title and counts[title] > 1:
                reasons.append("Repeated title")
            if lesson["title"].rstrip().endswith(("…", "...")) or title.split()[-1:] in (
                    ["with"], ["of"], ["the"], ["and"], ["for"], ["to"]):
                reasons.append("Possibly incomplete title")
            blocks = self.range_info(number)
            if self.can_join(number) and sum(len(b.text.split()) for b in blocks) < 200:
                reasons.append("Short section — consider merging with the next lecture")
            if reasons:
                yield number, skip, reasons

    def exclude_lectures(self, numbers):
        numbers = set(numbers)
        lessons = canonical_lessons(self.outline)
        if not numbers:
            return False
        if not numbers < set(range(1, len(lessons) + 1)):
            raise ValueError("Keep at least one lecture in the course.")
        ids = [key for n in numbers for key in lessons[n - 1]["source_ids"]]
        excluded = set(self.outline.get("excluded_source_ids", ())).union(ids)
        keep = [i for i in range(len(lessons)) if i + 1 not in numbers]
        return self._commit([lessons[i] for i in keep], [self.targets[i] for i in keep], excluded)

    def _validate_coverage(self, lessons, excluded=None):
        ids = [key for lesson in lessons for key in lesson["source_ids"]]
        if excluded is None:
            excluded = set(self.outline.get("excluded_source_ids", ()))
        if excluded - self.index.keys() or ids != [b.id for b in self.blocks if b.id not in excluded]:
            raise ValueError("Lecture boundaries must cover each source block once, in source order.")
        for lesson in lessons:
            if not lesson["source_ids"] or len({self.chapter_by_id[key][0] for key in lesson["source_ids"]}) != 1:
                raise ValueError("A lecture must stay inside a single chapter.")

    def _commit(self, lessons, targets, excluded=None):
        if len(lessons) != len(targets):
            raise ValueError("Lecture targets must match the outline.")
        self._validate_coverage(lessons, excluded)
        for target in targets:
            validate_target(target)
        updated = {**self.outline, "studio_targets": deepcopy(targets)}
        if excluded is not None:
            updated["excluded_source_ids"] = [b.id for b in self.blocks if b.id in excluded]
        excluded_ids = set(updated.get("excluded_source_ids", ()))
        eligible = [b for b in self.blocks if b.id not in excluded_ids]
        updated["lessons"] = plan.validate({"lessons": deepcopy(lessons)}, eligible, self.outline["wpm"], draft=True)
        if updated == self.outline:
            return False
        history = self.root / "revisions"
        history.mkdir(exist_ok=True)
        old = history / ("draft-" + plan.digest(self.outline) + ".json")
        if not old.exists():
            write_json(old, self.outline)
        write_json(self.root / "outline.json", updated)
        self.outline, self.targets = updated, updated["studio_targets"]
        return True

    def edit(self, number, title, objectives, prerequisites, slides, minutes, density=None):
        lessons = canonical_lessons(self.outline)
        targets = deepcopy(self.targets)
        if not 1 <= number <= len(lessons):
            raise ValueError("Select a lecture.")
        lessons[number-1].update(title=title.strip(), objectives=objectives, prerequisites=prerequisites)
        targets[number-1] = dict(slides=slides, minutes=minutes,
                                 **({"density":density} if density is not None else {}))
        return self._commit(lessons, targets)

    def set_density(self, density):
        if density not in DENSITIES:
            raise ValueError("Choose a slide density.")
        return self._commit(canonical_lessons(self.outline),
                            [dict(t, density=density) for t in self.targets])

    def range_info(self, number):
        return [self.index[key] for key in self.outline["lessons"][number-1]["source_ids"]]

    def chapter_info(self):
        return book.hierarchy(self.outline)

    def can_join(self, number):
        lessons = self.outline["lessons"]
        return (1 <= number < len(lessons) and
                self.chapter_by_id[lessons[number-1]["source_ids"][0]][0] ==
                self.chapter_by_id[lessons[number]["source_ids"][0]][0])

    def boundary_choices(self, number, with_next=False):
        """Return valid split indices; do not split a PDF page's source blocks."""
        selected = self.range_info(number)
        if with_next:
            if not self.can_join(number):
                raise ValueError("Select adjacent lectures within one chapter.")
            selected += self.range_info(number+1)
        return [(i, block) for i, block in enumerate(selected) if i and
                not (block.file.lower().endswith(".pdf") and
                     (block.file, block.start) == (selected[i-1].file, selected[i-1].start))]

    def repartition(self, number, split, with_next=False):
        if split not in {i for i, _ in self.boundary_choices(number, with_next)}:
            raise ValueError("Choose a valid source boundary; both lectures must contain content.")
        lessons = canonical_lessons(self.outline)
        targets = deepcopy(self.targets)
        idx = number-1
        original = lessons[idx]
        keys = original["source_ids"] + (lessons[idx+1]["source_ids"] if with_next else [])
        if with_next:
            second = lessons[idx+1]
        else:
            heading = self.index[keys[split]].title
            second = dict(title=heading or original["title"]+" continued",
                          objectives=["Explain the central concepts in the selected passages."],
                          prerequisites=[], review=["Review the revised lecture scope."], source_ids=[])
        original["source_ids"], second["source_ids"] = keys[:split], keys[split:]
        original["review"] = list(dict.fromkeys(original["review"]+["Review the revised lecture scope."]))
        second["review"] = list(dict.fromkeys(second["review"]+["Review the revised lecture scope."]))
        lessons[idx:idx+(2 if with_next else 1)] = [original, second]
        if not with_next:
            targets.insert(idx+1, deepcopy(targets[idx]))
        return self._commit(lessons, targets)

    def merge_next(self, number):
        if not self.can_join(number):
            raise ValueError("Merge only adjacent lectures within one chapter.")
        lessons = canonical_lessons(self.outline)
        targets = deepcopy(self.targets)
        left, right = lessons[number-1:number+1]
        left["source_ids"].extend(right["source_ids"])
        for key in ("objectives", "review"):
            left[key] = list(dict.fromkeys(left[key]+right[key]))
        left["review"].append("Review the merged scope and slide target.")
        del lessons[number]
        del targets[number]
        return self._commit(lessons, targets)

    def is_approved(self):
        try:
            approval = read_json(self.root / "approval.json")
            approved = read_json(self.root / "approved.json")
            return (approval["draft"] == plan.digest(self.outline) and
                    approval["revision"] == approved["revision"] and
                    approved["status"] == "approved" and
                    plan.digest({k:v for k,v in approved.items() if k!="revision"}) == approved["revision"])
        except (OSError, ValueError, KeyError, TypeError):
            return False

    def approve(self, notify=lambda _: None):
        """Reparse the exact original source and run the standard approval validation."""
        notify("Checking the textbook against the saved source blocks…")
        expected = self.manifest["pdf_sha256"]
        if expected and fingerprint(self.source) != expected:
            raise ValueError("The original PDF changed. Create a new textbook project.")
        native = scoped(self.source,self.outline["section"])
        recovery = self.outline.get("pdf_text_recovery")
        if recovery is not None:
            from b2s_pdf import verified_pdf_recovery
            native = verified_pdf_recovery(self.source,self.outline["section"],recovery,native)
            included = {k for lesson in self.outline["lessons"] for k in lesson["source_ids"]}
            damaged = [str(r["page"]) for r in recovery["pages"]
                       if r["status"]=="unresolved" and r["source_id"] in included]
            if damaged:
                raise ValueError("Unresolved PDF text on pages "+", ".join(damaged)+
                                 ". Install local OCR and rebuild, or create a new project excluding those pages.")
        parsed = [asdict(b) for b in native]
        if parsed != self.outline["sources"] or plan.digest(parsed) != self.outline["source_hash"]:
            raise ValueError("Source or assets changed. Reimport the textbook.")
        notify("Validating lecture boundaries, sources and objectives…")
        lessons = canonical_lessons(self.outline)
        self._validate_coverage(lessons)
        excluded = set(self.outline.get("excluded_source_ids", ()))
        eligible = [b for b in self.blocks if b.id not in excluded]
        approved = {**deepcopy(self.outline), "status": "approved",
                    "lessons": plan.validate({"lessons": lessons}, eligible, self.outline["wpm"])}
        approved["revision"] = plan.digest(approved)
        if plan.digest(read_json(self.root/"outline.json")) != plan.digest(self.outline):
            raise ValueError("The draft changed while approval was running. Reopen it.")
        history = self.root / "revisions"
        history.mkdir(exist_ok=True)
        artifact = history / ("approved-"+approved["revision"]+".json")
        if not artifact.exists():
            write_json(artifact, approved)
        write_json(self.root/"approved.json", approved)
        write_json(self.root/"approval.json", {"draft": plan.digest(self.outline), "revision": approved["revision"]})
        return approved

    def approved(self, verify_source=False):
        if not self.is_approved():
            raise ValueError("Approve the current outline before production.")
        if verify_source:
            from b2s_draft import approved
            return approved(self.source, self.root/"approved.json")
        return read_json(self.root/"approved.json")

    def stats(self):
        words = sum(len(b.text.split()) for b in self.blocks)
        return dict(chapters=len(self.chapter_info()), lectures=len(self.targets), words=words,
                    blocks=len(self.blocks), pages=len(self.manifest["pages"]),
                    slides=sum(slide_range(t)[2] for t in self.targets),
                    warnings=sum(bool(l["warnings"]) for l in self.outline["lessons"]))

    def lecture_pages(self, number):
        blocks = self.range_info(number)
        if not all(b.file.lower().endswith(".pdf") for b in blocks):
            raise ValueError("The research crop workflow requires a PDF source.")
        return compress_pages(b.start for b in blocks)



class LegacyProject:
    """Read-only access to retired wizard projects; never open the old GUI."""

    def __init__(self, path):
        self.path = Path(path).expanduser().resolve(strict=True)
        if self.path.name != "project.b2s" or not self.path.is_file():
            raise ValueError("Choose a saved project.b2s file.")
        self.root = self.path.parent
        self.data = read_json(self.path)
        if (not isinstance(self.data, dict) or type(self.data.get("stage")) is not int
                or not 1 <= self.data["stage"] <= 4 or not isinstance(self.data.get("source"), str)):
            raise ValueError("Unsupported legacy project manifest. Existing files are unchanged.")
        source = Path(self.data["source"]).expanduser()
        self.source = (self.root / source).resolve() if not source.is_absolute() else source.resolve()

    def artifacts(self):
        """Only list ordinary saved data; do not traverse symlinks or run anything."""
        accepted = {".json", ".b2s", ".pptx", ".pdf", ".md", ".markdown", ".txt", ".tex",
                    ".html", ".png", ".jpg", ".svg", ".mp4", ".srt", ".vtt", ".wav", ".csv"}
        for entry in sorted(self.root.iterdir()):
            if entry.is_symlink():
                continue
            if entry.is_file() and entry.suffix.lower() in accepted:
                yield entry
            elif entry.is_dir() and entry.name in ("course", "agents", "production", "videos", "revisions"):
                import os
                for folder, dirs, files in os.walk(entry, followlinks=False):
                    dirs[:] = sorted(d for d in dirs if not (Path(folder)/d).is_symlink())
                    for name in sorted(files):
                        path = Path(folder)/name
                        if not path.is_symlink() and path.is_file() and path.suffix.lower() in accepted:
                            yield path

    def can_copy(self):
        return (self.source.exists() and (self.root/"outline.json").is_file()
                and not (self.root/"outline.json").is_symlink())

    def editable_copy(self, workspace, notify=lambda _: None):
        """Create a new compatible textbook project; the original is read only.

        Retain the exact approved revision and agent team data if possible.
        Direct-draft exports remain in the original project; they are NOT agents.
        Import refuses incompatible scopes and interrupted production receipts.
        """
        if not self.can_copy():
            raise ValueError("The original source and saved outline are required for an editable copy.")
        workspace = Path(workspace).expanduser().resolve()
        if workspace.is_relative_to(self.root):
            raise ValueError("Choose an output folder outside the original project.")
        notify("Verifying the saved outline and original source locally…")
        old = read_json(self.root/"outline.json")
        if old.get("status") != "draft":
            raise ValueError("Expected the original draft outline.")
        blocks = scoped(self.source, old["section"])
        if old.get("pdf_text_recovery") is not None:
            from b2s_pdf import verified_pdf_recovery
            blocks = verified_pdf_recovery(self.source,old["section"],old["pdf_text_recovery"],blocks)
        serial = [asdict(b) for b in blocks]
        if serial != old["sources"] or plan.digest(serial) != old["source_hash"]:
            raise ValueError("The original source or its assets changed. Saved files remain available.")
        draft = deepcopy(old)
        draft.setdefault("studio_targets", [dict(TARGET) for _ in draft["lessons"]])
        lessons = canonical_lessons(draft)
        # Validate exact order and chapter membership BEFORE the validation helper
        # can restore missing source IDs or make other changes to a draft.
        keys = dict(zip([b.id for b in blocks], book.chapter_keys(blocks)))
        if [k for lesson in lessons for k in lesson["source_ids"]] != list(keys):
            raise ValueError("This older outline has different passage ordering. View the archived results instead.")
        if any(len({keys[k][0] for k in l["source_ids"]}) != 1 for l in lessons):
            raise ValueError("This older outline crosses chapter boundaries. View the archived results instead.")
        draft["lessons"] = plan.validate({"lessons":lessons}, blocks, old["wpm"], draft=True)
        approved = None
        approved_path = self.root/"approved.json"
        if self.data["stage"] >= 2:
            from b2s_draft import approved as verify
            if approved_path.is_symlink():
                raise ValueError("Resolve the approved outline before copying.")
            approved = verify(self.source, approved_path)
            if (canonical_lessons(approved) != canonical_lessons(draft)
                    or approved["audience"] != draft["audience"]
                    or approved["section"] != draft["section"]
                    or approved["wpm"] != draft["wpm"]):
                raise ValueError("The saved approval does not match the older outline. Original project preserved.")
        is_pdf = self.source.suffix.lower() == ".pdf"
        pages = sorted({b.start for b in blocks if b.kind=="PDFPage"}) if is_pdf else []
        pdf_hash = fingerprint(self.source) if is_pdf else None
        manifest = dict(schema=1,source=str(self.source),pdf_sha256=pdf_hash,pages=pages,
                        research="",legacy_origin=str(self.path))
        workspace.mkdir(parents=True, exist_ok=True)
        root = Path(tempfile.mkdtemp(prefix=".textbook-import-working-", dir=workspace))
        final = workspace/("textbook-import-"+uuid.uuid4().hex)
        try:
            notify("Creating a separate editable course; original files will not change…")
            write_json(root/"textbook.json",manifest)
            write_json(root/"outline.json",draft)
            if approved:
                # Keep approval bytes/revision exactly, so completed six-agent work
                # can be reused without inventing completion or requesting again.
                shutil.copyfile(approved_path,root/"approved.json")
                (root/"revisions").mkdir()
                shutil.copyfile(root/"approved.json",root/"revisions"/("approved-"+approved["revision"]+".json"))
                write_json(root/"approval.json",dict(draft=plan.digest(draft),revision=approved["revision"]))
                self.copy_agent_state(root, approved["revision"])
            project = TextbookProject(root)
            if approved and project.approved(True) != approved:
                raise ValueError("Imported approval did not match the original.")
            root.rename(final)
            return TextbookProject(final)
        except BaseException:
            if root.is_dir():shutil.rmtree(root)
            raise

    def copy_agent_state(self, root, revision):
        from b2s_course import checksum
        original = self.root/"agents"/revision
        production = self.root/"production"/revision
        receipts = production/"responses"
        if any(p.is_symlink() for p in (original.parent,original,production.parent,production,receipts)):
            raise ValueError("Symlinked checkpoints cannot be copied safely.")
        if receipts.is_dir() and any(receipts.iterdir()):
            raise ValueError("Unprocessed production receipts exist. Keep this original project for recovery.")
        if original.exists():
            # Check stable bytes and exclude symlinks before copying. The old
            # Book2Slides instance must be closed before choosing editable copy.
            records = list(original.rglob("*"))
            if not original.is_dir() or any(p.is_symlink() or not (p.is_file() or p.is_dir()) for p in records):
                raise ValueError("Unsupported checkpoint files; the original remains intact.")
            before = {p.relative_to(original): checksum(p) for p in records if p.is_file()}
            target = root/"agents"/revision
            shutil.copytree(original,target)
            if (before != {p.relative_to(original): checksum(p) for p in original.rglob("*") if p.is_file()}
                    or before != {p.relative_to(target): checksum(p) for p in target.rglob("*") if p.is_file()}):
                raise ValueError("The original checkpoints changed during copying. Close other Book2Slides windows and try again.")
        # Preserve the budget and current model preference, not stale workers,
        # receipts (which may contain absolute paths), or publication manifests.
        for name in ("production-budget.sqlite3","production-provider.json","slide-design.json"):
            source=self.root/name
            if source.is_symlink():
                raise ValueError("Symlinked project settings cannot be copied safely.")
            if source.is_file():
                if name.endswith(".sqlite3") and any(source.with_name(name+s).exists() for s in ("-wal","-shm","-journal")):
                    raise ValueError("Close other Book2Slides windows before copying the budget.")
                before=checksum(source)
                shutil.copyfile(source,root/name)
                if checksum(source)!=before or checksum(root/name)!=before:
                    raise ValueError("Saved settings changed during copying. Original preserved.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="task", required=True)
    create = sub.add_parser("create")
    for field in ("source", "workspace"):
        create.add_argument(field)
    create.add_argument("--pages", default="all")
    create.add_argument("--audience", default="University students")
    create.add_argument("--research")
    legacy = sub.add_parser("import-legacy")
    legacy.add_argument("manifest")
    legacy.add_argument("workspace")
    for command in ("approve", "verify"):
        sub.add_parser(command).add_argument("root")
    args = parser.parse_args(argv)
    try:
        if args.task == "create":
            project = TextbookProject.create(args.source, args.workspace, args.pages,
                                             args.audience, args.research, progress)
        elif args.task == "import-legacy":
            project = LegacyProject(args.manifest).editable_copy(args.workspace, progress)
        else:
            project = TextbookProject(args.root)
            if args.task == "approve":
                project.approve(progress)
            else:
                progress("Verifying approved outline and source…")
                project.approved(True)
        print(json.dumps({"ok": True, "root": str(project.root)}), flush=True)
        return 0
    except (ValueError, OSError, KeyError, TypeError, RuntimeError, AttributeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}), flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
