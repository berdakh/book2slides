"""Revising old slides: the engine, the PDF conversion, the tab and courses made from slides."""
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path

import pymupdf
import pytest
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches

from bookdeck import cli, course, slides, unpdf
from bookdeck.course import Course, Project
from bookdeck.slides import Fix, Improved, Revision, Suggestions, paragraphs, rewrite, text_of
from bookdeck.tests import test_bookdeck
from bookdeck.tests.test_bookdeck import Model, deck, slide

book, window = test_bookdeck.book, test_bookdeck.window    # The shared fixtures.


@pytest.fixture
def old(tmp_path):
    """Three slides: mixed formatting and existing notes, a table and a group, and a hidden slide."""
    made = Presentation()
    first = made.slides.add_slide(made.slide_layouts[1])
    first.shapes.title.text = "Sigmoid"
    frame = first.placeholders[1].text_frame
    run = frame.paragraphs[0].add_run()
    run.text, run.font.bold, run.font.color.rgb = "Sigmoid", True, RGBColor(200, 0, 0)
    frame.paragraphs[0].add_run().text = ": between -1 and 1"
    frame.add_paragraph().text = "Drop me"
    first.notes_slide.notes_text_frame.text = "Old notes"
    second = made.slides.add_slide(made.slide_layouts[5])
    second.shapes.title.text = "Results"
    table = second.shapes.add_table(1, 2, Inches(1), Inches(2), Inches(4), Inches(1)).table
    table.cell(0, 0).text, table.cell(0, 1).text = "LeNet", "0.8 %"
    group = second.shapes.add_group_shape()
    group.shapes.add_textbox(Inches(1), Inches(4), Inches(3), Inches(1)).text_frame.text = "In a group"
    made.slides.add_slide(made.slide_layouts[5]).shapes.title.text = "Hidden"
    made.slides[2]._element.set("show", "0")
    path = tmp_path/"Old class.pptx"
    made.save(path)
    return path


def answer(*entries, summary="Fixed the range."):
    return Suggestions(summary=summary, slides=[Improved(slide=n, fixes=[Fix(id=i, text=t, why="because") for i, t in fixes], advice=advice, notes=notes)
                                               for n, fixes, advice, notes in entries])


GOOD = ((1, [("2", "Sigmoid: between 0 and 1"), ("3", "")], "", "First."), (2, [("4", "Now\nTwo")], "Split it.", "Second."), (3, [], "", "Third."))


@pytest.mark.parametrize("new, runs", [
    ("Bold plain", ["Bold", " plain"]), ("Bold text here", ["Bold", " text here"]), ("Bolder plain text", ["Bolder", " plain text"]),
    ("New plain text", ["New", " plain text"]), ("Bold plain text!", ["Bold", " plain text!"]), ("Other", ["Other", ""])])
def test_rewriting_keeps_formatting(new, runs):
    frame = Presentation().slides.add_slide(Presentation().slide_layouts[6]).shapes.add_textbox(0, 0, 99, 99).text_frame
    bold, plain = frame.paragraphs[0].add_run(), frame.paragraphs[0].add_run()
    bold.text, bold.font.bold, plain.text = "Bold", True, " plain text"
    rewrite(frame.paragraphs[0], new)
    assert text_of(frame.paragraphs[0]) == new
    if new != "Other":
        assert [r.text for r in frame.paragraphs[0].runs] == runs and frame.paragraphs[0].runs[0].font.bold


def test_revising_a_powerpoint(old, tmp_path, monkeypatch, capsys):
    before = sha256(old.read_bytes()).hexdigest()
    folder = slides.place(old)
    assert cli.main(["slides", "open", str(old)]) == 0
    revision = Revision(folder)
    assert folder == tmp_path/"revised-slides/old-class.pptx" and slides.place(old) == folder
    assert [s["title"] for s in revision.info["slides"]] == ["Sigmoid", "Results", "Hidden"] and revision.info["slides"][2]["hidden"]
    assert len(list(revision.before.glob("*.png"))) == 3    # The hidden slide is shown too.

    model = Model(answer((1, [("9", "x")], "", "a"), *GOOD[1:]), answer(*GOOD))
    monkeypatch.setattr(cli.author, "backend", lambda *_: model)
    assert cli.main(["slides", "improve", str(folder), "--minutes", "10", "--ask", "Add humour"]) == 0
    prompt, files = model.calls[0]
    assert files == ["slides.json", "old-1.png"] and "1300 words" in prompt and "Add humour" in prompt
    assert "no paragraph with id 9" in model.calls[1][0]
    assert sha256(old.read_bytes()).hexdigest() == before == sha256((folder/"original.pptx").read_bytes()).hexdigest()

    made = Presentation(folder/"revised.pptx")
    body = made.slides[0].placeholders[1].text_frame
    assert [p.text for p in body.paragraphs] == ["Sigmoid: between 0 and 1"]
    assert body.paragraphs[0].runs[0].font.bold and str(body.paragraphs[0].runs[0].font.color.rgb) == "C80000"
    assert [text_of(p) for p, _ in paragraphs(made.slides[1]).values()] == ["Results", "LeNet", "0.8 %", "Now", "Two"]
    assert [s.notes_slide.notes_text_frame.text for s in made.slides] == ["First.", "Second.", "Third."]
    assert made.slides[2]._element.get("show") == "0" and "Hidden" == made.slides[2].shapes.title.text

    # Refuse one suggestion, and change the PowerPoint by hand: neither is lost.
    revision = Revision(folder)
    revision.info["slides"][0]["fixes"][0]["on"] = False
    revision.edited()
    revision.write_notes(1, "My own words.")
    assert revision.stale()
    made.slides[0].shapes.title.text = "By hand"
    made.save(folder/"revised.pptx")
    assert cli.main(["slides", "build", str(folder)]) == 0 and "Kept as revised-edited-1.pptx" in capsys.readouterr().out
    made = Presentation(folder/"revised.pptx")
    assert made.slides[0].placeholders[1].text_frame.text == "Sigmoid: between -1 and 1" and not Revision(folder).stale()
    assert made.slides[1].notes_slide.notes_text_frame.text == "My own words."

    # A change in plain words sees the present state and touches only what it names.
    model = Model(answer((2, [("1", "Error rates")], "", "")))
    assert cli.main(["slides", "change", str(folder), "Better title on slide 2"]) == 0
    now = json.loads((folder/"slides.json").read_text())
    assert now[0]["paragraphs"][1]["text"] == "Sigmoid: between -1 and 1" and now[1]["notes"] == "My own words."
    info = Revision(folder).info
    assert [f["text"] for f in info["slides"][1]["fixes"]] == ["Error rates", "Now\nTwo"] and info["slides"][1]["notes"] == "My own words."
    assert Revision(folder).titles() == ["Sigmoid", "Error rates", "Hidden"] and len(list((folder/"history").glob("*.json"))) == 2


def test_only_notes_or_only_text(old, monkeypatch):
    folder = slides.place(old)
    revision = Revision(folder)
    revision.open(old)
    model = Model(answer(*GOOD), answer(*((n, f, a, "") for n, f, a, _ in GOOD)))
    revision.improve(model, task="notes")
    assert not any(s["fixes"] for s in revision.info["slides"]) and revision.notes(0) == "First." and "Do not change the slides" in model.calls[0][0]
    revision.info["slides"][0]["notes"] = "Old notes"
    revision.improve(model, task="text")
    assert revision.info["slides"][0]["fixes"] and revision.notes(0) == "Old notes"


def test_unreadable_files(tmp_path, capsys):
    for name, words in (("a.docx", "Choose a PowerPoint"), ("a.pptx", "not a readable PowerPoint"), ("a.pdf", "Cannot open")):
        (tmp_path/name).write_bytes(b"nonsense")
        assert cli.main(["slides", "open", str(tmp_path/name)]) == 1 and words in capsys.readouterr().err
    assert cli.main(["slides", "improve", str(tmp_path)]) == 1


@pytest.fixture
def old_pdf(tmp_path):
    """A build-up page, its full page, and a page with a symbol font, a picture and turned text."""
    doc = pymupdf.open()
    for lines in (2, 3):
        page = doc.new_page(width=362, height=272)
        page.draw_rect((0, 0, 362, 30), fill=(.1, .2, .5), color=None)
        page.insert_text((20, 20), "Gradient descent", fontsize=14, color=(1, 1, 1))
        for i, text in enumerate(("Follow the slope down, one step at a time, until", "the loss stops falling", "Choose the step size with care")[:lines]):
            if i != 1:
                page.insert_text((20, 70+16*i), "•", fontsize=11)
            page.insert_text((32, 70+16*i), text, fontsize=11)
    page = doc.new_page(width=362, height=272)
    page.insert_text((20, 20), "Notation", fontsize=14)
    page.insert_text((20, 80), "abc", fontname="symb", fontsize=11)
    page.insert_text((340, 200), "turned", fontsize=9, rotate=90)
    path = tmp_path/"Old.pdf"
    doc.save(path)
    return path


def test_pdf_becomes_an_editable_powerpoint(old_pdf, tmp_path):
    count, skipped = unpdf.convert(old_pdf, tmp_path/"out.pptx", tmp_path/"kept.pdf")
    assert (count, skipped) == (2, 1)
    made = Presentation(tmp_path/"out.pptx")
    boxes = [s for s in made.slides[0].shapes if s.has_text_frame]
    title, body = boxes
    assert title.text_frame.text == "Gradient descent" and str(title.text_frame.paragraphs[0].runs[0].font.color.rgb) == "FFFFFF"
    assert [p.text for p in body.text_frame.paragraphs] == ["Follow the slope down, one step at a time, until the loss stops falling", "Choose the step size with care"]
    assert 'buChar char="•"' in body.text_frame.paragraphs[1]._p.xml
    assert abs(title.left.pt-20*960/362) < 2 and 28 <= title.text_frame.paragraphs[0].runs[0].font.size.pt <= 38
    assert [s.text_frame.text for s in made.slides[1].shapes if s.has_text_frame] == ["Notation"]    # Symbols and turned text stay in the picture.
    picture = pymupdf.Pixmap(made.slides[0].shapes[0].image.blob)
    dark = lambda x, y, w, h: sum(sum(picture.pixel(i, j)) < 200 for i in range(x, x+w, 3) for j in range(y, y+h, 3))
    assert not dark(80, 300, 1500, 200)    # The words are not also in the picture behind them.


def test_new_design_from_pdf(old_pdf, tmp_path):
    revision = Revision(tmp_path/"r")
    revision.open(old_pdf)
    model = Model(deck(slide("Old class", "title", main=[], pages=(1,)), slide("Bad", pages=(7,))),
                  deck(slide("Old class", "title", main=[], pages=(1,)), slide("Steps follow the slope", main=[dict(type="bullets", items=["One"])], pages=(1,)),
                       slide("Notation", main=[dict(type="bullets", items=["Two"])], pages=(2,))))
    revision.improve(model, "new", minutes=10)
    assert "old slides 1 to 2" in model.calls[1][0] and len(model.calls) == 2    # No review is paid for when the layout is clean.
    assert revision.fresh and revision.pptx == revision.job.pptx and revision.titles() == ["Steps follow the slope", "Notation"]
    assert [bool(o) and o.name for _, o, _ in revision.pairs()] == ["001.png", "001.png", "002.png"]
    assert "Book p." not in " ".join(s.text_frame.text for x in Presentation(revision.pptx).slides for s in x.shapes if s.has_text_frame)
    revision.write_notes(1, "Mine.")
    assert Revision(tmp_path/"r").notes(1) == "Mine."


@pytest.fixture
def tab(window, monkeypatch):
    """The tab, with its worker run in this process."""
    reviser = window.reviser
    reviser.commands = []

    def command(task, *arguments):
        reviser.task = task
        reviser.commands.append(list(map(str, arguments)))
        said = StringIO()
        with redirect_stdout(said), redirect_stderr(said):
            code = cli.main(["slides", *map(str, arguments)])
        reviser.log.setPlainText(said.getvalue())
        reviser.finished(code)
    monkeypatch.setattr(reviser, "command", command)
    window.tabs.setCurrentWidget(reviser)
    return reviser


def test_tab(tab, window, old, monkeypatch, tmp_path):
    assert all(d.isHidden() for d in window.docks) and window.request.isHidden() and not tab.improve.isEnabled() and "Step 1" in tab.steps.text()
    tab.add([old])
    assert tab.list.count() == 3 and "hidden" in tab.list.item(2).text() and tab.improve.isEnabled() and not tab.old.image.isNull()
    monkeypatch.setattr(cli.author, "backend", lambda *_: Model(answer(*GOOD)))
    tab.audience.setText("seniors")
    tab.start()
    args = cli.parser().parse_args(["slides", *tab.commands[-1]])
    assert (args.design, args.task, args.audience, args.model) == ("old", "both", "seniors", "claude-sonnet-5-6")
    assert tab.fixes.rowCount() == 2 and tab.fixes.item(1, 2).text() == "(remove this text)" and "2 changes" in tab.list.item(0).text()
    assert tab.notes.toPlainText() == "First." and not tab.update.isEnabled() and "Fixed the range" in tab.summary.toPlainText()

    from PySide6.QtCore import Qt
    tab.fixes.item(1, 0).setCheckState(Qt.CheckState.Unchecked)
    tab.fixes.item(0, 2).setText("Sigmoid: from 0 to 1")
    tab.notes.setPlainText("My words.")
    assert tab.update.isEnabled() and "1 change\n" in tab.list.item(0).text()+"\n" and "Step 3" in tab.steps.text().split("<b")[1]
    tab.list.setCurrentRow(1)
    assert "Split it." in tab.advice.text()
    opened = []
    monkeypatch.setattr(window, "show_file", opened.append)
    tab.show_button.click()    # Updates first, so that what opens is what was shown.
    assert tab.commands[-1][0] == "build" and opened == [tab.revision.revised] and tab.list.currentRow() == 1
    body = Presentation(opened[0]).slides[0]
    assert [p.text for p in body.placeholders[1].text_frame.paragraphs] == ["Sigmoid: from 0 to 1", "Drop me"]
    assert body.notes_slide.notes_text_frame.text == "My words."

    window.tabs.setCurrentWidget(window.outline)
    assert not any(d.isHidden() for d in window.docks) and not window.request.isHidden()
    window.backup()
    assert list((tab.revision.folder/"backups").glob("*.zip"))
    from bookdeck.window import Window
    again = Window(window.settings)    # Opening the tab later returns to the same slides.
    again.tabs.setCurrentWidget(again.reviser)
    assert again.reviser.revision.folder == tab.revision.folder and again.reviser.list.count() == 3
    again.close()


def test_course_from_slides_only(tab, window, old, old_pdf, tmp_path, monkeypatch, book):
    window.create_course(tmp_path, Course(title="My class", audience="seniors", per_week=1))
    assert window.project.book is None and window.pdf is None and not window.course_buttons[-1].isEnabled()
    broken = tmp_path/"broken.pptx"
    broken.write_bytes(b"x")
    monkeypatch.setattr("bookdeck.reviser.QMessageBox.warning", lambda *_: None)
    tab.add([old, broken, old_pdf])
    lectures = window.project.course.lectures
    assert [(l.title, l.pages) for l in lectures] == [("Old class", ""), ("Old", "")]    # The unreadable file is not in the plan.
    folder = window.project.path(lectures[0])
    assert folder == tmp_path/"my-class/lectures/old-class" and (folder/"original.pptx").read_bytes() == old.read_bytes()
    assert window.plan_table.topLevelItem(0).text(2) == "slides" and window.plan_table.topLevelItem(0).text(4) == "opened" and not window.docks[0].isHidden() and window.docks[2].isHidden()

    model = Model(answer(*GOOD), answer((1, [], "", "a"), (2, [], "", "b")))
    monkeypatch.setattr(cli.author, "backend", lambda *_: model)
    window.entry_chosen(window.plan_table.topLevelItem(0))
    assert tab.revision.folder == folder and tab.audience.text() == "seniors" and tab.minutes.value() == 70
    window.project.course.style = "Always greet."
    window.project.save()
    tab.start()
    assert "1 of 2 lectures ready" in window.course_title.text()
    window.entry_chosen(window.plan_table.topLevelItem(1))
    tab.start()
    told = (window.project.path(lectures[1])/"course.md").read_text()
    assert "### Lecture 1: Old class" in told and "- Results" in told and "Always greet." in told and "course.md" in model.calls[1][1]

    # The course survives closing, a backup holds the revisions, and a textbook can join later.
    window.open_course(window.project.folder)
    assert tab.revision.folder == window.project.path(window.entry) and window.entry.title == "Old"
    window.backup()
    archive = next((tmp_path/"my-class/backups").glob("*.zip"))
    revision = Revision(folder)
    revision.write_notes(0, "Spoiled")
    course.restore(window.project.folder, archive)
    assert Revision(folder).notes(0) == "First."
    with pytest.raises(ValueError, match="Add a textbook"):
        window.project.plan(Model())
    monkeypatch.setattr("bookdeck.window.QFileDialog.getOpenFileName", lambda *_: (str(book), ""))
    window.choose()
    assert window.project.book == Path(book) and len(window.project.course.lectures) == 2 and window.course_buttons[-1].isEnabled()
    from bookdeck.course import Plan, Slot
    model = Model(Plan(lectures=[Slot(week=1, title="New", first=1, last=2)], existing_weeks=[2, 3]))
    window.project.plan(model)
    assert "from the lecturer's own slides: Sigmoid" in model.calls[0][0]
    assert [l.title for l in Project(window.project.folder).course.lectures] == ["New", "Old class", "Old"]


def test_running_header_is_not_the_title(tmp_path):
    doc = pymupdf.open()
    for number, title in enumerate(("Why a dual?", "Lagrange function", "Strong duality", "Solving with QP", "Support vectors"), 1):
        page = doc.new_page(width=362, height=272)
        page.insert_text((20, 12), "Dual Support Vector Machine", fontsize=7)
        page.insert_text((20, 40), title, fontsize=15)
        page.insert_text((20, 90), f"Some text on slide {number}", fontsize=10)
        page.insert_text((330, 265), f"{number}/5", fontsize=6)
    doc.save(tmp_path/"svm.pdf")
    revision = Revision(tmp_path/"r")
    revision.open(tmp_path/"svm.pdf")
    assert [s["title"] for s in revision.info["slides"]] == ["Why a dual?", "Lagrange function", "Strong duality", "Solving with QP", "Support vectors"]
    path, texts = revision.texts()
    assert set(texts.values()) == {s["title"] for s in revision.info["slides"]} | {f"Some text on slide {n}" for n in range(1, 6)}


def test_course_panel_stays_with_old_slides(tab, window, old, tmp_path):
    """Also after closing and starting the app again."""
    window.create_course(tmp_path, Course(title="Mine"))
    tab.add([old])
    assert window.tabs.currentWidget() is tab and not window.docks[0].isHidden()
    assert window.close()
    from bookdeck.window import Window
    again = Window(window.settings)
    again.show()
    assert again.tabs.currentWidget() is again.reviser and not again.docks[0].isHidden() and again.docks[2].isHidden()
    again.tabs.setCurrentWidget(again.outline)
    assert not any(d.isHidden() for d in again.docks)
    again.close()


@pytest.fixture
def maths(tmp_path):
    """Formulas as LaTeX draws them: every raised or lowered part is a separate piece."""
    doc = pymupdf.open()
    page = doc.new_page(width=362, height=272)
    page.insert_text((100, 24), "Dual SVM", fontsize=14)
    for x, y, text, size in ((46, 90, "min", 10), (80, 90, "q", 10), (86, 92, "nm", 7), (98, 90, "= z", 10), (112, 86, "T", 7), (112, 93, "n", 7), (117, 90, "z", 10),
                             (28, 130, "a", 10), (34, 126, "T", 7), (34, 133, "m", 7), (41, 130, "= the unit direction", 10),
                             (28, 150, "Large problems need a specal solver", 10)):
        page.insert_text((x, y), text, fontsize=size)
    for y in (130, 150):
        page.insert_text((16, y), "•", fontsize=10)
    path = tmp_path/"Maths.pdf"
    doc.save(path)
    return path


def test_formulas_stay_as_drawn(maths, tmp_path):
    shown = lambda name: [s.text_frame.text for s in Presentation(tmp_path/name).slides[0].shapes if s.has_text_frame]
    unpdf.convert(maths, tmp_path/"a.pptx", tmp_path/"kept.pdf")
    assert shown("a.pptx") == ["Dual SVM", "min", "Large problems need a specal solver"]
    slides.office(tmp_path/"a.pptx", tmp_path/"a.pdf")
    with pymupdf.open(tmp_path/"a.pdf") as doc:    # The words are level with the formulas beside them.
        spans = [s for b in doc[0].get_text("dict")["blocks"] for l in b.get("lines", ()) for s in l["spans"]]
        assert abs(next(s for s in spans if s["text"].strip() == "min")["origin"][1]*362/960-90) < .4


def test_pdf_opened_by_an_older_version(maths, tmp_path, monkeypatch, capsys):
    """Its formulas are repaired without paying again, and the suggestions stay on their texts."""
    with monkeypatch.context() as before:
        before.setattr(unpdf, "formulas", lambda lines: None)
        before.setattr(unpdf, "VERSION", 1)
        revision = Revision(tmp_path/"r")
        revision.open(maths)
        _, texts = revision.texts()
        key = {text: i for (_, i), text in texts.items()}
        stacked = next(t for t in key if "unit direction" in t)
        revision.improve(Model(answer((1, [(key["Large problems need a specal solver"], "Large problems need a special solver"), (key[stacked], "a is a unit direction")],
                                       "", "Words."))), minutes=5)
    revision = Revision(tmp_path/"r")
    assert revision.stale() and revision.status() == "edited"
    assert cli.main(["slides", "build", str(revision.folder)]) == 0
    revision = Revision(tmp_path/"r")
    now = [text_of(p) for p, _ in paragraphs(Presentation(revision.revised).slides[0]).values()]
    assert "Large problems need a special solver" in now and "a is a unit direction" in now and not any("nm" in t or "= z" in t for t in now)
    assert not revision.stale() and revision.notes(0) == "Words." and len(revision.info["calls"]) == 1


def test_saving_copies(old, tmp_path):
    folder, out = slides.place(old), tmp_path/"out"
    out.mkdir()
    revision = Revision(folder)
    revision.open(old)
    revision.improve(Model(answer(*GOOD)))
    assert revision.status() == "ready"
    save = lambda *kinds: cli.main(["slides", "save", "--to", str(out), "--format", *kinds, "--", str(folder)])
    assert save("pptx", "pdf") == 0 and Revision(folder).status() == "saved"
    with pymupdf.open(out/"Old class-revised.pdf") as doc:
        assert len(doc) == 2 and "between 0 and 1" in doc[0].get_text()    # A hidden slide is not in a PDF.
    revision = Revision(folder)
    revision.write_notes(0, "Newer.")
    assert Revision(folder).status() == "edited" and save("pptx") == 0 and len(list(out.iterdir())) == 2    # Our own copy is replaced.
    assert Presentation(out/"Old class-revised.pptx").slides[0].notes_slide.notes_text_frame.text == "Newer."
    (out/"Old class-revised.pptx").write_bytes(b"changed by hand")
    assert save("pptx") == 0 and (out/"Old class-revised.pptx").read_bytes() == b"changed by hand" and (out/"Old class-revised-2.pptx").exists()
    assert cli.main(["slides", "save", str(folder), "--to", str(tmp_path/"nowhere")]) == 1


def test_several_decks(tab, window, old, old_pdf, maths, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    broken, told, asked = tmp_path/"broken.pptx", [], []
    broken.write_bytes(b"x")
    monkeypatch.setattr("bookdeck.reviser.QMessageBox.warning", lambda *a: told.append(a[-1]))
    monkeypatch.setattr("bookdeck.reviser.QMessageBox.question", lambda *a, **_: asked.append(a[2]) or QMessageBox.StandardButton.Yes)
    column = lambda n: sorted(tab.decks.item(row, n).text() for row in range(tab.decks.rowCount()))
    tab.add([old, broken, old_pdf, maths])
    assert tab.stack.currentIndex() == 0 and column(0) == ["Maths", "Old", "Old class"] and column(2) == ["To do"]*3 and "not a readable" in told[0]
    assert tab.many_button.text() == "Suggest improvements for 3 ticked" and not tab.save_button.isEnabled()

    # Each is done in turn; one that fails is marked and does not hold up the others.
    replies = {3: answer(*GOOD), 2: None, 1: answer((1, [], "", "a"))}

    class Any(Model):
        def ask(self, folder, prompt, files, shape):
            reply = replies[len(Revision(folder).info["slides"])]
            if not reply:
                raise ValueError("Out of credit.")
            return reply.model_dump(), .1
    monkeypatch.setattr(cli.author, "backend", lambda *_: Any())
    tab.start_many()
    assert "3 decks with 6 slides" in asked[0]
    assert column(2) == ["Ready to check", "Ready to check", "Stopped. Out of credit."] and not tab.queue
    replies[2] = answer((1, [], "", "a"), (2, [], "", "b"))
    failed = next(p for p in tab.shown if "Stopped" in tab.decks.item(tab.shown.index(p), 2).text())
    tab.ticked = {str(failed)}
    tab.refresh()
    tab.start_many()
    assert column(2) == ["Ready to check"]*3

    # Check one, save and close it, then save them all together.
    out = tmp_path/"finished"
    out.mkdir()
    monkeypatch.setattr("bookdeck.reviser.QFileDialog.getExistingDirectory", lambda *_: str(out))
    tab.decks.selectRow(tab.shown.index(slides.place(old)))
    tab.open_deck()
    assert tab.stack.currentIndex() == 1 and tab.list.count() == 3 and not tab.all_button.isHidden()
    tab.close_button.click()
    assert tab.stack.currentIndex() == 0 and tab.revision is None and column(2) == ["Ready to check"]*2+["Saved"] and [p.name for p in out.iterdir()] == ["Old class-revised.pptx"]
    tab.format.setCurrentText("PowerPoint and PDF")
    tab.tick_all()
    tab.save_many()
    assert column(2) == ["Saved"]*3 and len(list(out.iterdir())) == 6

    # Two failures in a row stop the rest, so that nothing more is paid for.
    replies = dict.fromkeys(replies)
    tab.start_many()
    assert "Two decks failed" in told[-1] and sum("Stopped" in t for t in column(2)) == 2
    tab.decks.selectRow(0)
    tab.drop_deck()
    assert tab.decks.rowCount() == 2
