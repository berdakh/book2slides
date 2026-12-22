"""One lecture folder. Every finished step is on disk, so an interrupted run continues where it stopped."""
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil

from bookdeck import author, render, source
from bookdeck.deck import Deck, Outline, Review, apply, outline_text


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def save(path, text):
    draft = path.with_name(path.name+".part")
    draft.write_text(text, encoding="utf8")
    os.replace(draft, path)


class Job:
    def __init__(self, folder, say=print):
        self.folder, self.say = Path(folder), say
        self.file, self.deck_file = self.folder/"job.json", self.folder/"deck.json"
        self.outline_file = self.folder/"outline.md"
        self.course_file = self.folder/"course.md"
        self.pdf, self.figures = self.folder/"source.pdf", self.folder/"figures"
        self.pptx, self.preview = self.folder/"lecture.pptx", self.folder/"preview"
        self.info = json.loads(self.file.read_text(encoding="utf8")) if self.file.exists() else {}

    def record(self, **values):
        self.info.update(values)
        save(self.file, json.dumps(self.info, indent=2, ensure_ascii=False))

    def paid(self, step, model, cost, note="", **values):
        """Count a model call and keep a record of it, so a lecture can be explained and repeated later."""
        priced = getattr(model, "priced", True)
        call = dict(when=datetime.now().isoformat(" ", "seconds"), step=step, connection=model.name, model=model.model,
                    effort=getattr(model, "effort", ""), cost=round(cost, 4) if priced else None,
                    used=getattr(model, "used", ""), note=note)
        self.record(cost=self.info["cost"]+cost, calls=self.info.get("calls", [])+[call], **values)

    def spent(self):
        calls = self.info.get("calls", [])
        known = f"about ${self.info['cost']:.2f} at API list prices" if self.info.get("cost") else ""
        return " plus ".join(filter(None, (known, "OpenAI usage" if any(c["cost"] is None for c in calls) else "")))

    def prepare(self, pdf, wanted, name=None, **settings):
        """Cut out the pages and find the figures. Reopening the same lecture keeps its work."""
        with source.open_pdf(pdf) as doc:
            section = source.select(doc, wanted)
            identity = dict(book=Path(pdf).name, name=name or section.name, first=section.first, last=section.last)
            if self.info:
                changed = [k for k, v in {**identity, **settings}.items() if self.info.get(k) != v]
                if changed:
                    raise ValueError(f"{self.folder} already holds a lecture with a different {', '.join(changed)}. "
                                     "Choose another --out folder, or add --redo to start it again.")
                if self.info["stage"] != "preparing":
                    return
            self.folder.mkdir(parents=True, exist_ok=True)
            self.record(**identity, **settings, stage="preparing", cost=0)
            labels = source.excerpt(doc, section, self.pdf)
        found = source.figures(self.pdf, self.figures)
        render.contact_sheets([(f"{f.id}  {f.caption[:46]}", f.path) for f in found], self.folder, "figures", 3, 4, (500, 330))
        self.say(f"{identity['name']}: {len(labels)} pages, {len(found)} figures")
        self.record(labels=labels, captions={f.id: f.caption for f in found}, stage="prepared")

    def sheets(self):
        return sorted(self.folder.glob("figures-*.png"), key=lambda p: int(p.stem.split("-")[1]))

    def deck(self):
        try:
            return Deck.model_validate_json(self.deck_file.read_text(encoding="utf8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"{self.deck_file} is missing or invalid: {exc}") from exc

    def keep(self, path, text):
        """Every version stays in history/, including your own edits."""
        if path.exists():
            history = self.folder/"history"
            history.mkdir(exist_ok=True)
            number = len(list(history.glob(f"{path.stem}-*{path.suffix}")))+1
            shutil.copy2(path, history/f"{path.stem}-{number:02}{path.suffix}")
        save(path, text)

    def about(self):
        ask = "\n".join(filter(None, (self.info["ask"], author.COURSE if self.course_file.exists() else "")))
        return self.info["name"], self.info["book"], self.sheets(), self.info["audience"], self.info["minutes"], ask

    def reading(self):
        return [self.pdf, *self.sheets(), *([self.course_file] if self.course_file.exists() else [])]

    def outline(self, model, request=""):
        """Propose the outline, or change the one on disk, and stop there for the lecturer's approval."""
        if self.info["stage"] not in ("prepared", "outlined"):
            raise ValueError(f"{self.folder} already holds a written lecture. Add --redo to start again from a new outline.")
        if self.info["stage"] == "outlined" and not request:
            self.say(f"There is already an outline in {self.outline_file}.")
            return
        self.say(f"{'Changing' if request else 'Planning'} the outline with {model.name} ({model.model})...")
        labels, files = self.info["labels"], self.reading()
        if request:
            self.approved()    # Refuse to change an outline that is missing or empty.
            files.append(self.outline_file)

        def accept(outline):
            if len(outline.slides) < 3:
                raise ValueError("The outline has fewer than three slides.")
            if any(not 1 <= p <= len(labels) for part in outline.slides for p in part.pages):
                raise ValueError(f"The outline refers to pages outside 1 to {len(labels)}.")
            return outline
        plan, cost = author.validated(model, self.folder, author.outline_prompt(*self.about(), request=request), files, Outline, accept)
        self.keep(self.outline_file, outline_text(plan, labels))
        self.paid("outline change" if request else "outline", model, cost, request, stage="outlined")
        self.say(f"Outline: {len(plan.slides)} slides, about {sum(p.minutes for p in plan.slides):.0f} minutes. So far: {self.spent()}.")

    def approved(self):
        text = self.outline_file.read_text(encoding="utf8").strip() if self.outline_file.exists() else ""
        if not text:
            raise ValueError(f"{self.outline_file} is missing or empty. Earlier versions are in {self.folder/'history'}.")
        return text

    def build(self):
        """deck.json to PPTX and previews. A PPTX changed in PowerPoint is set aside, never lost."""
        if self.pptx.exists() and digest(self.pptx) != self.info.get("built"):
            number = len(list(self.folder.glob("lecture-edited-*.pptx")))+1
            kept = self.folder/f"lecture-edited-{number}.pptx"
            self.pptx.rename(kept)
            self.say(f"lecture.pptx was changed outside bookdeck. Kept as {kept.name}.")
        deck = self.deck()
        faults = render.build(deck, self.pptx, self.info["labels"], self.pdf, self.figures,
                              "" if self.info.get("slides") else "Book p. ")
        self.record(built=digest(self.pptx))
        images = render.previews(self.pptx, self.preview)
        if len(images) != len(deck.slides):
            raise ValueError(f"LibreOffice rendered {len(images)} pages for {len(deck.slides)} slides.")
        for old in self.folder.glob("slides-*.png"):
            old.unlink()
        slides = render.contact_sheets([(f"Slide {i}", p) for i, p in enumerate(images, 1)], self.folder, "slides")
        return faults, slides

    def write(self, model):
        outline = self.approved() if self.info["stage"] == "outlined" else ""
        self.say(f"Writing the lecture with {model.name} ({model.model})...")
        prompt = author.write_prompt(*self.about(), outline=outline)

        def accept(deck):
            if len(deck.slides) < 3:
                raise ValueError("The deck has fewer than three slides.")
            return deck
        deck, cost = author.validated(model, self.folder, prompt, self.reading(), Deck, accept)
        self.keep(self.deck_file, deck.model_dump_json(indent=2))
        self.paid("write", model, cost, stage="written", outline=outline)
        self.say(f"Wrote {len(deck.slides)} slides.")

    def edits(self, step, model, prompt, slides):
        deck = self.deck()
        files = [self.deck_file, self.pdf, *self.sheets(), *slides]
        (review, edited), cost = author.validated(model, self.folder, prompt, files, Review, lambda r: (r, apply(deck, r)))
        if review.edits:
            self.keep(self.deck_file, edited.model_dump_json(indent=2))
        self.paid(step, model, cost, review.summary, summary=review.summary)
        return review

    def review(self, model):
        faults, slides = self.build()
        self.say(f"Checking {len(self.deck().slides)} rendered slides against {'the old slides' if self.info.get('slides') else 'the book'} ({len(faults)} with layout faults)...")
        listed = "\n".join(f"- Slide {n}: {p}" for n, items in faults.items() for p in items) or "- none"
        words = sum(len(s.notes.split()) for s in self.deck().slides)
        wanted = self.info["minutes"]*author.PACE
        timing = f"The notes have {words} words and the lecture has time for about {wanted}."
        if abs(words-wanted) > .12*wanted:
            timing += f" Bring them within 10% by {'cutting or tightening the least useful slides' if words > wanted else 'explaining the hardest steps more fully'}."
        outline = self.info.get("outline", "")
        if outline:
            outline = ("The lecturer approved the outline below. Keep its topics, order and slide density; fix slides rather than "
                       f"dropping them, and report anything in it that disagrees with the book.\n\n<outline>\n{outline}\n</outline>\n\n")
        if self.info.get("slides"):
            outline = author.OLD
        review = self.edits("review", model, author.REVIEW.format(outline=outline, timing=timing, previews=", ".join(p.name for p in slides), faults=listed), slides)
        self.say(f"Review: {len(review.edits)} edits. {review.summary}")
        self.record(reviews=self.info.get("reviews", 0)+1)
        return bool(review.edits)

    def make(self, model, rounds):
        if self.info["stage"] in ("prepared", "outlined"):
            self.write(model)
        if self.info["stage"] == "written":
            while self.info.get("reviews", 0) < rounds and self.review(model):
                pass
            self.record(stage="done")
        return self.finish()

    def revise(self, model, request):
        _, slides = self.build()
        prompt = author.REVISE.format(sheets=author.sheet_text(self.sheets()), previews=", ".join(p.name for p in slides), request=request)
        review = self.edits(f"change: {request}", model, prompt, slides)
        self.say(review.summary)
        return self.finish()

    def check(self, model):
        """One more review of a finished lecture."""
        if self.info["stage"] != "done":
            raise ValueError(f"{self.folder} is not finished yet.")
        self.review(model)
        return self.finish()

    def restore(self, name):
        """Go back to an earlier deck from history/. The current one is kept there too."""
        path = self.folder/"history"/Path(name).name
        try:
            text = Deck.model_validate_json(path.read_text(encoding="utf8")).model_dump_json(indent=2)
        except (OSError, ValueError) as exc:
            raise ValueError(f"{path} is missing or invalid: {exc}") from exc
        self.keep(self.deck_file, text)
        return self.finish()

    def finish(self):
        faults, _ = self.build()
        for number, items in faults.items():
            for item in items:
                self.say(f"  Slide {number} still needs attention: {item}")
        cost = f", {self.spent()}" if self.spent() else ""
        deck = self.deck()
        spoken = round(sum(len(s.notes.split()) for s in deck.slides)/author.PACE)
        self.say(f"{self.pptx}  ({len(deck.slides)} slides, about {spoken} minutes{cost})")
        return faults
