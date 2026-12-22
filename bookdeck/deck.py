"""The deck format. deck.json is the source of truth and is meant to be edited by hand."""
from typing import Literal, Union

from pydantic import BaseModel, ConfigDict


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Bullets(Strict):
    type: Literal["bullets"]
    items: list[str]


class Text(Strict):
    type: Literal["text"]
    text: str


class Callout(Strict):
    type: Literal["callout"]
    label: str
    text: str


class Math(Strict):
    type: Literal["math"]
    latex: str
    label: str


class Step(Strict):
    text: str
    latex: str


class Steps(Strict):
    type: Literal["steps"]
    items: list[Step]


class Figure(Strict):
    type: Literal["figure"]
    id: str
    caption: str


class Table(Strict):
    type: Literal["table"]
    header: list[str]
    rows: list[list[str]]


Block = Union[Bullets, Text, Callout, Math, Steps, Figure, Table]


class Slide(Strict):
    kind: Literal["title", "section", "content"]
    title: str
    main: list[Block]
    side: list[Block]
    notes: str
    pages: list[int]


class Deck(Strict):
    title: str
    subtitle: str
    slides: list[Slide]


class Part(Strict):
    title: str
    covers: str
    pages: list[int]
    minutes: float


class Outline(Strict):
    title: str
    objectives: list[str]
    prerequisites: list[str]
    density: Literal["concise", "standard", "detailed"]
    slides: list[Part]


def outline_text(outline, labels):
    """The outline as plain text. It is only ever read by people and the model, so it can be edited freely."""
    lines = [f"# {outline.title}", "", "Objectives", *(f"- {x}" for x in outline.objectives),
             "", "Students already know", *(f"- {x}" for x in outline.prerequisites),
             "", f"Slide density: {outline.density}   (concise, standard or detailed)", "", "Slides"]
    for number, part in enumerate(outline.slides, 1):
        where = "book p. "+", ".join(labels[p-1] for p in part.pages)+"; " if part.pages else ""
        lines += [f"{number}. {part.title}  ({where}{part.minutes:g} min)", f"   {part.covers}"]
    return "\n".join(lines)+"\n"


class Edit(Strict):
    action: Literal["replace", "insert_after", "delete"]
    slide: int
    reason: str
    content: list[Slide]


class Review(Strict):
    summary: str
    edits: list[Edit]


def apply(deck, review):
    """All slide numbers refer to the deck that was reviewed, so apply from the back."""
    slides = list(deck.slides)
    order = {"insert_after": 0, "replace": 1, "delete": 1}
    changed = set()
    for edit in sorted(review.edits, key=lambda e: (-e.slide, order[e.action])):
        low = 0 if edit.action == "insert_after" else 1
        if not low <= edit.slide <= len(deck.slides):
            raise ValueError(f"The review refers to slide {edit.slide}, which does not exist.")
        if (edit.action == "delete") == bool(edit.content):
            raise ValueError(f"The {edit.action} edit for slide {edit.slide} has the wrong content.")
        if edit.action != "insert_after":
            if edit.slide in changed:
                raise ValueError(f"Slide {edit.slide} is edited twice.")
            changed.add(edit.slide)
        start = edit.slide if edit.action == "insert_after" else edit.slide-1
        slides[start:edit.slide] = edit.content
    if not slides:
        raise ValueError("The review removed every slide.")
    return deck.model_copy(update={"slides": slides})
