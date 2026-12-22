"""Offline tests. The model is replaced; PDF reading, layout, PowerPoint and LibreOffice are real."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import shutil
import threading

import pymupdf
import pytest
from pptx import Presentation

from bookdeck import author, cli, mathtext, render, source
from bookdeck.deck import Deck, Edit, Outline, Part, Review, Slide, apply
from bookdeck.job import Job

office = pytest.mark.skipif(not (shutil.which("soffice") or shutil.which("libreoffice")), reason="needs LibreOffice")


def slide(title="A point", kind="content", main=None, side=None, notes="Spoken words.", pages=(1,)):
    main = [dict(type="bullets", items=["One idea with $x_i$"])] if main is None else main
    return Slide.model_validate(dict(kind=kind, title=title, main=main, side=side or [], notes=notes, pages=list(pages)))


def deck(*slides):
    return Deck(title="T", subtitle="S", slides=list(slides) or [slide("Open", "title", [], pages=()), slide("B"), slide("C")])


@pytest.fixture
def book(tmp_path):
    doc = pymupdf.open()
    for n in range(1, 7):
        page = doc.new_page()
        page.insert_text((72, 60), f"Running head {n}")
        page.insert_textbox((72, 400, 520, 700), "Ordinary prose that fills several lines of the page. "*12)
        if n == 3:
            shape = page.new_shape()    # A drawing with axis labels and a caption.
            shape.draw_rect((150, 120, 350, 260))
            shape.draw_line((150, 260), (350, 120))
            shape.finish()
            shape.commit()
            page.insert_text((135, 190), "y")
            page.insert_text((150, 300), "Figure 1.1 A line")
        if n == 4:    # A framed example is text, not a figure.
            page.draw_rect((60, 390, 530, 710), color=(0, 0, 0), fill=(.95, .95, .95), overlay=False)
    doc.set_toc([[1, "1 First", 1], [2, "1.1 Alpha", 1], [2, "1.2 Beta", 3], [1, "2 Second", 5]])
    path = tmp_path/"book.pdf"
    doc.save(path)
    return path


class Model:
    name, model = "fake", "fake"

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def ask(self, folder, prompt, files, shape):
        assert all(Path(f).is_file() for f in files)
        self.calls.append((prompt, [f.name for f in files]))
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return (answer if isinstance(answer, dict) else answer.model_dump()), .5


def test_sections(book):
    with source.open_pdf(book) as doc:
        assert (source.select(doc, "1").first, source.select(doc, "1").last) == (1, 4)
        assert (source.select(doc, "1.1").first, source.select(doc, "1.1").last) == (1, 3)
        assert source.select(doc, "beta").number == "1.2"
        assert source.select(doc, "pages:2-3").last == 3
        for bad in ("9", "pages:0-2", "pages:5-9"):
            with pytest.raises(ValueError):
                source.select(doc, bad)


def test_figures_include_labels_but_not_framed_prose(book, tmp_path):
    found = source.figures(book, tmp_path/"figures")
    assert [(f.id, f.caption) for f in found] == [("p3f1", "Figure 1.1 A line")]
    with pymupdf.open(book) as doc:
        box = next(source.figure_boxes(doc[2]))
    assert box.x0 < 136 and box.y0 > 100    # The y label is inside, the running head is not.
    assert source.figure_file("crop:3:10,10,50,40", book, tmp_path/"figures").is_file()
    for bad in ("p9f9", "crop:99:1,1,5,5", "crop:1:50,1,5,5", "../x"):
        with pytest.raises(ValueError):
            source.figure_file(bad, book, tmp_path/"figures")


def shown(latex):
    return "".join({0: "", 1: "^", -1: "_"}[r.script]+r.text for r in mathtext.inline(latex))


@pytest.mark.parametrize("latex, text", [
    (r"\pi_U(\boldsymbol x)\in\mathbb{R}^n", "π_U(x) ∈ ℝ^n"), (r"\frac{1}{3}", "1/3"),
    (r"x-y=-1", "x − y = −1"), (r"\hat{\theta}", "θ̂"), (r"\lambda_1,\dots", "λ_1, …")])
def test_inline_math(latex, text):
    assert shown(latex) == text


@pytest.mark.parametrize("latex", [r"\begin{bmatrix}1\end{bmatrix}", r"x_{i_j}", r"\nosuchmacro"])
def test_inline_math_refuses_what_it_cannot_show(latex):
    with pytest.raises(mathtext.Unsupported):
        mathtext.inline(latex)


def test_display_math():
    data, w, h = mathtext.display(r"\begin{bmatrix}1&0\\1&2\end{bmatrix}")
    assert data[:4] == b"\x89PNG" and w > 20 and h > 40
    with pytest.raises(mathtext.Unsupported):
        mathtext.display(r"\begin{bmatrix}1")


@pytest.mark.parametrize("latex, tidied", [
    (r"\|x\|^2", r"\Vert x\Vert ^2"), (r"a \\| b", r"a \\| b"), (r"J := 1", r"J \coloneqq  1"), (r"x = -6", r"x ={-}6"), ("a-b", "a-b"),
    (r"\Bigl\|x\Bigr\|", r"\Vert x\Vert "), (r"\Bigl(x\Bigr)", r"\Bigl(x\Bigr)")])
def test_display_math_workarounds(latex, tidied):
    assert mathtext.tidy(latex) == tidied
    mathtext.display(latex.replace("|", "") if "\\\\" in latex else latex)


def test_apply_uses_original_numbers():
    before = deck(*(slide(str(i)) for i in range(1, 5)))
    review = Review(summary="", edits=[
        Edit(action="delete", slide=1, reason="", content=[]),
        Edit(action="insert_after", slide=2, reason="", content=[slide("2b")]),
        Edit(action="replace", slide=2, reason="", content=[slide("2x"), slide("2y")]),
        Edit(action="replace", slide=4, reason="", content=[slide("4x")])])
    assert [s.title for s in apply(before, review).slides] == ["2x", "2y", "2b", "3", "4x"]
    for bad in (Edit(action="replace", slide=9, reason="", content=[slide()]), Edit(action="delete", slide=1, reason="", content=[slide()])):
        with pytest.raises(ValueError):
            apply(before, Review(summary="", edits=[bad]))


def test_powerpoint_is_native_and_faults_are_reported(book, tmp_path):
    source.figures(book, tmp_path/"figures")
    good = slide("Good $x$", main=[dict(type="steps", items=[dict(text="Add", latex="1+1=2"), dict(text="Stop", latex="")]),
                                   dict(type="table", header=["a", "b"], rows=[["1", "2"]])],
                 side=[dict(type="figure", id="p3f1", caption="A line")], notes="Say this.")
    long = slide("Long", main=[dict(type="bullets", items=["many words in a bullet "*12]*6)])
    broken = slide("Broken", main=[dict(type="figure", id="p9f9", caption=""), dict(type="math", latex=r"\begin{bmatrix}", label="")], notes="", pages=(77,))
    faults = render.build(deck(good, long, broken), tmp_path/"d.pptx", ["i", "ii"], book, tmp_path/"figures")
    assert set(faults) == {2, 3} and "too tall" in faults[2][0] and len(faults[3]) == 4
    first = Presentation(tmp_path/"d.pptx").slides[0]
    assert first.shapes.title.text == "Good x" and first.notes_slide.notes_text_frame.text == "Say this."
    names = [s.name for s in first.shapes]
    assert "Table" in names and "Figure" in names and "Equation" in names
    for shape in first.shapes:
        assert shape.left >= 0 and shape.left+shape.width <= 960*12700 and shape.top+shape.height <= 540*12700


@office
def test_interrupted_run_resumes_and_hand_edits_survive(book, tmp_path):
    folder, said = tmp_path/"lecture", []
    review = Review(summary="Fixed one title.", edits=[Edit(action="replace", slide=2, reason="", content=[slide("Better")])])
    job = Job(folder, said.append)
    job.prepare(book, "1.2", minutes=20, audience="a", ask="")
    with pytest.raises(KeyboardInterrupt):
        job.make(Model(deck(), KeyboardInterrupt()), 1)

    again, model = Job(folder, said.append), Model(review)
    again.prepare(book, "1.2", minutes=20, audience="a", ask="")
    again.make(model, 1)
    assert len(model.calls) == 1 and "deck.json" in model.calls[0][1] and "slides-1.png" in model.calls[0][1]
    assert again.deck().slides[1].title == "Better" and again.info["stage"] == "done" and again.info["cost"] == 1.0
    assert len(list((folder/"preview").glob("*.png"))) == 3 and (folder/"history"/"deck-01.json").exists()
    with pytest.raises(ValueError, match="different minutes"):
        Job(folder).prepare(book, "1.2", minutes=30, audience="a", ask="")

    with (folder/"lecture.pptx").open("ab") as file:
        file.write(b" ")
    assert cli.main(["build", str(folder)]) == 0
    assert (folder/"lecture-edited-1.pptx").exists()


def plan(*titles, pages=(1,)):
    return Outline(title="Plan", objectives=["Do it"], prerequisites=["Sums"], density="concise",
                   slides=[Part(title=t, covers="Shows it", pages=list(pages), minutes=5) for t in titles or "ABC"])


@office
def test_outline_waits_for_approval(book, tmp_path, monkeypatch, capsys):
    folder = tmp_path/"lecture"
    model = Model(plan(pages=(9,)), plan(), plan("A", "B", "Changed"), deck(), Review(summary="Fine.", edits=[]))
    monkeypatch.setattr(author, "backend", lambda *_: model)
    outline = ["outline", str(book), "1.2", "--out", str(folder), "--minutes", "20"]
    assert cli.main(outline) == 0
    assert "outside 1 to 2" in model.calls[1][0]    # A page that does not exist was sent back.
    assert "bookdeck write" in capsys.readouterr().out and not (folder/"deck.json").exists()
    file = folder/"outline.md"
    assert "1. A  (book p. 3; 5 min)" in file.read_text() and "Slide density: concise" in file.read_text()
    assert cli.main(outline) == 0 and len(model.calls) == 2    # Asking again neither pays nor overwrites.

    file.write_text(file.read_text()+"4. My own slide\n")
    assert cli.main(["revise", str(folder), "rename C"]) == 0
    assert "outline.md" in model.calls[2][1] and "rename C" in model.calls[2][0]
    assert "My own slide" in (folder/"history"/"outline-01.md").read_text() and "Changed" in file.read_text()

    edited = file.read_text().replace("Changed", "Mine {x}")
    file.write_text("")
    assert cli.main(["write", str(folder)]) == 1 and len(model.calls) == 3
    file.write_text(edited)
    assert cli.main(["write", str(folder)]) == 0
    assert all("Mine {x}" in prompt for prompt, _ in model.calls[3:]) and len(model.calls) == 5
    assert Job(folder).info["stage"] == "done" and (folder/"lecture.pptx").exists()
    assert cli.main(["write", str(folder)]) == 1 and cli.main(outline) == 1 and len(model.calls) == 5


def test_unusable_answers_are_retried_once(tmp_path):
    model = Model({"title": "x"}, deck())
    result, cost = author.validated(model, tmp_path, "p", [], Deck)
    assert len(result.slides) == 3 and cost == 1 and "rejected" in model.calls[1][0]
    with pytest.raises(ValueError, match="not usable"):
        author.validated(Model({}, {}), tmp_path, "p", [], Deck)


def test_foreign_folder_is_refused(book, tmp_path, monkeypatch):
    monkeypatch.setattr(author, "backend", lambda *_: Model())
    (tmp_path/"mine").mkdir()
    (tmp_path/"mine"/"thesis.txt").write_text("keep")
    for extra in ([], ["--redo"]):
        assert cli.main(["make", str(book), "1", "--out", str(tmp_path/"mine"), *extra]) == 1
    assert (tmp_path/"mine"/"thesis.txt").read_text() == "keep"


def test_api_request(book, tmp_path, monkeypatch):
    """The real SDK against a local server: request shape, streaming and stop reasons."""
    pytest.importorskip("anthropic")
    seen, stop = [], ["end_turn"]

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
            text = deck().model_dump_json()
            message = dict(id="m", type="message", role="assistant", model="claude-opus-5-6", content=[], stop_reason=None,
                           stop_sequence=None, usage=dict(input_tokens=1000, output_tokens=0))
            events = [dict(type="message_start", message=message),
                      dict(type="content_block_start", index=0, content_block=dict(type="text", text="")),
                      dict(type="content_block_delta", index=0, delta=dict(type="text_delta", text=text)),
                      dict(type="content_block_stop", index=0),
                      dict(type="message_delta", delta=dict(stop_reason=stop[0], stop_sequence=None), usage=dict(output_tokens=100)),
                      dict(type="message_stop")]
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            for event in events:
                self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    try:
        model = author.backend("api", author.MODEL, "medium")
        result, cost = author.validated(model, tmp_path, "Write", [book], Deck)
        assert len(result.slides) == 3 and cost == pytest.approx(.006)
        content = seen[0]["messages"][0]["content"]
        assert content[1]["source"]["media_type"] == "application/pdf" and content[-1]["text"] == "Write"
        assert seen[0]["output_config"]["format"]["type"] == "json_schema" and "thinking" not in seen[0]
        stop[0] = "max_tokens"
        with pytest.raises(ValueError, match="max_tokens"):
            model.ask(tmp_path, "Write", [book], Deck)
    finally:
        server.shutdown()


@pytest.mark.skipif(os.name == "nt", reason="uses a shell script")
def test_claude_code_is_found_off_the_path_and_uses_the_login(tmp_path, monkeypatch):
    program = tmp_path/".local"/"bin"/"claude"
    program.parent.mkdir(parents=True)
    program.write_text("""#!/bin/sh
/bin/cat > prompt.txt
echo "{\\"structured_output\\": {\\"key\\": \\"$ANTHROPIC_API_KEY\\"}, \\"total_cost_usd\\": 1}"
""")
    program.chmod(0o755)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    model = author.backend("auto", author.MODEL, "medium")
    assert model.ask(tmp_path, "Write", [], Deck) == ({"key": ""}, 1)
    assert (tmp_path/"prompt.txt").read_text().endswith("Write")
    program.unlink()
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    with pytest.raises(ValueError, match="run 'claude' once"):
        author.backend("auto", author.MODEL, "medium")


def test_missing_api_key_is_explained(book, tmp_path, monkeypatch, capsys):
    pytest.importorskip("anthropic")
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert cli.main(["make", str(book), "1", "--with", "api", "--out", str(tmp_path/"out")]) == 1
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err


def test_window_outline(book, tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from bookdeck.window import Window
    app = QApplication.instance() or QApplication([])
    window = Window(QSettings(str(tmp_path/"s.ini"), QSettings.Format.IniFormat))
    window.load(book)
    alpha, beta = (window.tree.topLevelItem(0).child(i) for i in (0, 1))
    window.tree.setCurrentItem(beta)
    assert window.make.text() == "Make outline"
    file = window.folder/"outline.md"
    file.parent.mkdir(parents=True)
    file.write_text("1. Théorème\n", encoding="utf8")
    (window.folder/"job.json").write_text(json.dumps(dict(stage="outlined", minutes=25, audience="a", ask="")))
    window.selected()
    assert window.outline.toPlainText() == "1. Théorème\n" and window.views.currentWidget() is window.outline
    assert window.make.text() == "Approve and write lecture" and not window.minutes.isEnabled() and "25-minute" in window.status.text()
    window.outline.setPlainText("1. Mine\n")
    window.tree.setCurrentItem(alpha)    # Leaving the section neither loses the edit nor clears the file.
    assert window.outline.toPlainText() == "" and file.read_text() == "1. Mine\n"
    window.tree.setCurrentItem(beta)
    assert window.outline.toPlainText() == "1. Mine\n"
    started = []
    monkeypatch.setattr(window.process, "start", lambda program, arguments: started.append(arguments[2:]))
    window.start()
    assert started[0][:2] == ["write", str(window.folder)] and cli.parser().parse_args(started[0]).effort == "medium"
    window.close()
    app.processEvents()


def test_window_reads_the_book_and_edits_notes(book, tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from bookdeck.window import Window
    app = QApplication.instance() or QApplication([])
    window = Window(QSettings(str(tmp_path/"s.ini"), QSettings.Format.IniFormat))
    window.settings.setValue("place", str(tmp_path/"elsewhere"))
    window.load(book)
    window.show()
    app.processEvents()
    viewer, beta = window.viewer, window.tree.topLevelItem(0).child(1)
    window.tree.setCurrentItem(beta)
    assert viewer.page.value() == 3 and window.folder.is_relative_to(tmp_path/"elsewhere")
    viewer.search.setText("running head")
    for step, page in ((1, 3), (1, 4), (-1, 3), (-1, 2), (-1, 1), (-1, 6), (1, 1)):    # Wraps at both ends.
        viewer.find(step)
        assert viewer.page.value() == page
    viewer.search.setText("nowhere")
    viewer.find(1)
    assert "not found" in viewer.found.text() and viewer.page.value() == 1
    for zoom in range(viewer.zoom.count()):
        viewer.zoom.setCurrentIndex(zoom)
        assert not viewer.image.pixmap().isNull()

    viewer.show_page(2)
    window.mark(first=2)
    assert window.choice()[0] == "2-4"
    window.mark(last=1)
    assert window.choice()[0] == "1-1" and viewer.page.value() == 2
    window.tree.setCurrentItem(window.tree.topLevelItem(0).child(0))
    assert window.choice()[1] == "1.1 Alpha"    # Choosing a section replaces the typed pages.

    window.tree.setCurrentItem(beta)
    folder = window.folder
    (folder/"preview").mkdir(parents=True)
    (folder/"job.json").write_text(json.dumps(dict(stage="done", book="book.pdf", first=3, minutes=25, audience="a", ask="")))
    (folder/"deck.json").write_text(deck(slide("A"), slide("B", notes="Old words", pages=(2,))).model_dump_json())
    for n in (1, 2):
        mathtext_png = mathtext.display("x")[0]
        (folder/"preview"/f"{n:03}.png").write_bytes(mathtext_png)
    (folder/"lecture.pptx").write_bytes(b"x")
    os.utime(folder/"deck.json", (1, 1))
    window.refresh()
    assert beta.text(2) == "ready" and window.slides.count() == 2 and not window.update_button.isEnabled()
    window.slides.setCurrentRow(1)
    assert window.notes.toPlainText() == "Old words" and viewer.page.value() == 4
    window.notes.setPlainText("New words")
    saved = [s.notes for s in Job(folder).deck().slides]
    assert saved == ["Spoken words.", "New words"] and window.update_button.isEnabled()
    window.refresh()    # Clearing the list must not write empty notes.
    assert [s.notes for s in Job(folder).deck().slides] == saved and window.notes.isReadOnly()
    started = []
    monkeypatch.setattr(window.process, "start", lambda program, arguments: started.append(arguments[2:]))
    window.density.setCurrentText("Concise")
    window.model.setCurrentText("Cheaper (Sonnet)")
    window.start()
    args = cli.parser().parse_args(started[0])
    assert args.redo and "concise" in args.ask and "sonnet" in args.model
    window.close()
    app.processEvents()


def test_window(book, tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from bookdeck.window import Window
    app = QApplication.instance() or QApplication([])
    window = Window(QSettings(str(tmp_path/"s.ini"), QSettings.Format.IniFormat))
    assert not window.make.isEnabled()
    window.load(book)
    window.tree.setCurrentItem(window.tree.topLevelItem(0).child(1))
    assert window.choice() == ("3-4", "1.2 Beta") and window.make.isEnabled()
    started = []
    monkeypatch.setattr(window.process, "start", lambda program, arguments: started.append(arguments))
    window.start()
    args = cli.parser().parse_args(started[0][2:])
    assert args.command == "outline" and args.pages == "3-4" and args.name == "1.2 Beta" and args.minutes == 50
    window.folder.mkdir(parents=True)
    (window.folder/"job.json").write_text(json.dumps(dict(stage="written", minutes=25, audience="a", ask="")))
    window.refresh()
    assert window.make.text() == "Continue lecture"
    window.start()
    assert started[1][2:4] == ["write", str(window.folder)]
    (window.folder/"job.json").write_text(json.dumps(dict(stage="prepared", minutes=25, audience="a", ask="")))
    window.approve.setChecked(False)
    window.start()
    args = cli.parser().parse_args(started[2][2:])
    assert args.command == "make" and args.minutes == 25
    window.close()
    app.processEvents()
