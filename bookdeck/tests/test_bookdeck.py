"""Offline tests. The model is replaced; PDF reading, layout, PowerPoint and LibreOffice are real."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import shutil
import sys
import threading

import pymupdf
import pytest
from pptx import Presentation

from bookdeck import author, cli, keys, mathtext, render, source
from bookdeck.course import Course, Plan, Project, Slot, backup, restore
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
    assert [c["step"] for c in again.info["calls"]] == ["write", "review"] and again.info["calls"][1]["note"] == "Fixed one title."
    assert len(list((folder/"preview").glob("*.png"))) == 3 and (folder/"history"/"deck-01.json").exists()
    with pytest.raises(ValueError, match="different minutes"):
        Job(folder).prepare(book, "1.2", minutes=30, audience="a", ask="")

    with (folder/"lecture.pptx").open("ab") as file:
        file.write(b" ")
    assert cli.main(["build", str(folder)]) == 0
    assert (folder/"lecture-edited-1.pptx").exists()
    assert cli.main(["restore", str(folder), "deck-01.json"]) == 0
    assert Job(folder).deck().slides[1].title == "B" and (folder/"history"/"deck-02.json").exists()
    assert cli.main(["restore", str(folder), "../job.json"]) == 1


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
                      dict(type="message_delta", delta=dict(stop_reason=stop.pop(0) if len(stop) > 1 else stop[0], stop_sequence=None), usage=dict(output_tokens=100)),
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
        # An answer that never fits the schema is asked for again, at last without enforcement, and every try is counted.
        failed = "schema_enforcement_failed"
        del seen[:]
        stop[:] = [failed, "end_turn"]
        assert model.ask(tmp_path, "Write", [book], Deck)[1] == pytest.approx(.012) and len(seen) == 2
        del seen[:]
        stop[:] = [failed, failed, "end_turn"]
        assert len(model.ask(tmp_path, "Write", [book], Deck)[0]["slides"]) == 3 and "format" not in seen[2]["output_config"]
        assert seen[2]["output_config"]["effort"] == "medium" and '"slides"' in seen[2]["messages"][0]["content"][-1]["text"]
        stop[:] = ["max_tokens"]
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


def test_openai_request(book, tmp_path, monkeypatch):
    pytest.importorskip("openai")
    seen, end = [], ["completed"]

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            data = json.dumps(dict(object="list", data=[dict(id=i, object="model", created=1, owned_by="x") for i in
                                                        ("gpt-5.1", "gpt-6.2-sol", "gpt-realtime-2", "tts-9")])).encode()
            self.send_response(200 if self.headers["authorization"] == "Bearer sk-test" else 401)
            self.send_header("content-type", "application/json")
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            seen.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
            part = dict(type="refusal", refusal="No.") if end[0] == "refused" else dict(type="output_text", text=deck().model_dump_json(), annotations=[])
            status = "completed" if end[0] == "refused" else end[0]
            reply = dict(id="r", object="response", created_at=1, model="m", status=status, error=None, parallel_tool_calls=False, tools=[],
                         tool_choice="auto", incomplete_details=dict(reason="max_output_tokens") if status == "incomplete" else None,
                         output=[dict(type="message", id="i", role="assistant", status="completed", content=[part])],
                         usage=dict(input_tokens=1000, output_tokens=100, total_tokens=1100, input_tokens_details=dict(cached_tokens=0),
                                    output_tokens_details=dict(reasoning_tokens=0)))
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            if end[0] != "cut":
                event = dict(type=f"response.{status}", sequence_number=1, response=reply)
                self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("OPENAI_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    image = tmp_path/"figures-1.png"
    image.write_bytes(mathtext.display("x")[0])
    try:
        assert author.models("openai") == ["gpt-6.2-sol", "gpt-5.1"]
        model = author.backend("openai", author.MODEL, "high")
        assert model.model == "gpt-6.2-sol"
        result, _ = author.validated(model, tmp_path, "Write", [book, image], Deck)
        assert len(result.slides) == 3 and model.used == "1,000 tokens in, 100 out"
        sent, content = seen[0], seen[0]["input"][0]["content"]
        assert [c["type"] for c in content] == ["input_file", "input_text", "input_image", "input_text"]
        assert content[0]["file_data"].startswith("data:application/pdf;base64,") and content[-1]["text"] == "Write"
        assert sent["store"] is False and sent["reasoning"] == {"effort": "high"} and sent["text"]["format"]["strict"] is True

        def strict(node):    # The rules OpenAI sets for strict schemas.
            if isinstance(node, dict):
                if node.get("type") == "object":
                    assert node["additionalProperties"] is False and set(node["required"]) == set(node["properties"])
                assert "default" not in node or "properties" in node
                for value in node.values():
                    strict(value)
            elif isinstance(node, list):
                for value in node:
                    strict(value)
        for shape in (Deck, Outline, Review):
            strict(shape.model_json_schema())
        for how, message in (("incomplete", "max_output_tokens"), ("refused", "declined: No"), ("cut", "before the answer was complete")):
            end[0] = how
            with pytest.raises(ValueError, match=message):
                model.ask(tmp_path, "Write", [book], Deck)
        monkeypatch.setenv("OPENAI_API_KEY", "sk-wrong")
        with pytest.raises(ValueError, match="rejected"):
            author.models("openai")
    finally:
        server.shutdown()


@pytest.fixture
def ring(tmp_path, monkeypatch):
    """A stand-in for the Linux keyring tool that records its arguments."""
    if sys.platform != "linux":
        pytest.skip("uses the Linux keyring tool")
    folder = tmp_path/"ring"
    folder.mkdir()
    program = folder/"secret-tool"
    program.write_text(f"""#!/bin/sh
echo "$@" >> {folder}/calls
for last; do :; done
case $1 in
store) cat > {folder}/$last ;;
lookup) [ -f {folder}/$last ] && cat {folder}/$last ;;
clear) rm -f {folder}/$last ;;
esac
""")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    for name in keys.LABELS:
        monkeypatch.delenv(name, raising=False)
    return folder


def test_keys_stay_in_the_keyring(ring, monkeypatch):
    assert keys.find(keys.OPENAI) == ""
    keys.store(keys.OPENAI, "sk-secret")
    assert keys.find(keys.OPENAI) == "sk-secret" and "sk-secret" not in (ring/"calls").read_text()
    assert "application book2slides provider OPENAI_API_KEY" in (ring/"calls").read_text()    # As version 4 stored it.
    monkeypatch.setenv("OPENAI_API_KEY", "sk-env")
    assert keys.find(keys.OPENAI) == "sk-env"
    keys.forget(keys.OPENAI)
    assert keys.saved(keys.OPENAI) == ""
    for name, value in ((keys.OPENAI, "sk-ant-x"), (keys.CLAUDE, "sk-x"), (keys.OPENAI, "two words"), (keys.CLAUDE, "")):
        with pytest.raises(ValueError):
            keys.store(name, value)


def test_missing_api_key_is_explained(book, tmp_path, monkeypatch, capsys):
    pytest.importorskip("anthropic")
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert cli.main(["make", str(book), "1", "--with", "api", "--out", str(tmp_path/"out")]) == 1
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err


@pytest.fixture
def window(book, tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from bookdeck.window import Window
    app = QApplication.instance() or QApplication([])
    made = Window(QSettings(str(tmp_path/"s.ini"), QSettings.Format.IniFormat))
    made.load(book)
    made.show()
    app.processEvents()
    from PySide6.QtWidgets import QMessageBox
    made.answers = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a: made.answers.append(a[1:3]) or QMessageBox.StandardButton.Yes)
    made.started = []
    monkeypatch.setattr(made.process, "start", lambda program, arguments: made.started.append(arguments[2:]))
    yield made
    made.close()
    app.processEvents()


def beta(window):
    item = window.tree.topLevelItem(0).child(1)
    window.tree.setCurrentItem(item)
    return item


def job_file(folder, stage, **values):
    folder.mkdir(parents=True, exist_ok=True)
    info = dict(book="book.pdf", name="1.2 Beta", first=3, last=4, stage=stage, minutes=25, audience="a", ask="", cost=0) | values
    (folder/"job.json").write_text(json.dumps(info))


def test_window_starts_and_continues(window):
    window.tree.setCurrentItem(None)
    assert not window.propose.isEnabled() and not window.write.isEnabled()
    beta(window)
    assert window.choice() == ("3-4", "1.2 Beta") and window.propose.isEnabled() and not window.write.isEnabled()
    window.ask.setPlainText("- short\n- clear")    # A leading dash must not look like an option.
    window.density.setCurrentText("Concise")
    window.effort.setCurrentText("high")
    window.start("outline")
    args = cli.parser().parse_args(window.started[-1])
    assert (args.command, args.pages, args.name, args.minutes, args.effort) == ("outline", "3-4", "1.2 Beta", 50, "high")
    assert args.ask.startswith("- short") and "concise" in args.ask and args.backend == "claude-code"
    window.start("make")
    assert cli.parser().parse_args(window.started[-1]).rounds == 1

    job_file(window.folder, "written")
    window.refresh()
    assert window.write.text() == "Continue writing" and not window.propose.isEnabled()
    window.approve()
    assert cli.parser().parse_args(window.started[-1]).folder == window.folder
    job_file(window.folder, "prepared")
    window.start("make")
    args = cli.parser().parse_args(window.started[-1])
    assert args.minutes == 25 and args.ask == ""


def test_window_outline(window):
    item = beta(window)
    file = window.folder/"outline.md"
    job_file(window.folder, "outlined")
    file.write_text("1. Théorème\n", encoding="utf8")
    window.selected()
    assert window.outline.toPlainText() == "1. Théorème\n" and window.tabs.currentWidget() is window.outline
    assert window.write.isEnabled() and not window.minutes.isEnabled() and "25 minutes" in window.next.text()
    window.outline.setPlainText("1. Mine\n")
    window.tree.setCurrentItem(window.tree.topLevelItem(0).child(0))    # Leaving neither loses the edit nor clears the file.
    assert window.outline.toPlainText() == "" and file.read_text() == "1. Mine\n"
    window.tree.setCurrentItem(item)
    assert window.outline.toPlainText() == "1. Mine\n" and item.text(2) == "outline"
    window.request.setText("--shorter")
    window.revise()
    args = cli.parser().parse_args(window.started[-1])
    assert args.request == "--shorter" and args.folder == window.folder


def test_window_reads_the_book(window, tmp_path):
    from PySide6.QtWidgets import QApplication
    window.settings.setValue("place", str(tmp_path/("a-very-long-folder-name-"*8)))
    viewer, item = window.viewer, beta(window)
    QApplication.processEvents()
    assert window.folder.is_relative_to(tmp_path)
    assert all(dock.minimumSizeHint().width() < 330 for dock in window.docks) and window.minimumSizeHint().width() < 1100
    assert viewer.page.value() == 3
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
    window.mark(first=2)
    assert window.choice()[0] == "2-4"
    window.mark(last=1)
    assert window.choice()[0] == "1-1"
    window.tree.setCurrentItem(window.tree.topLevelItem(0).child(0))
    assert window.choice()[1] == "1.1 Alpha"    # Choosing a section replaces the typed pages.
    window.search.setText("beta")
    assert not item.isHidden() and not item.parent().isHidden() and window.tree.topLevelItem(1).isHidden()
    window.search.clear()
    assert not window.tree.topLevelItem(1).isHidden() and window.recents() == [str(window.pdf)]


def test_window_inspects_and_edits_slides(window):
    item, folder = beta(window), window.folder
    call = dict(when="now", step="write", connection="OpenAI API", model="m", effort="low", cost=None, used="5 tokens in", note="<b>x")
    job_file(folder, "done", calls=[call], captions={"p1f1": "Figure 1.1"})
    for name in ("preview", "figures", "history"):
        (folder/name).mkdir()
    for path in ("preview/001.png", "preview/002.png", "figures/p1f1.png"):
        (folder/path).write_bytes(mathtext.display("x")[0])
    (folder/"deck.json").write_text(deck(slide("A"), slide("B", notes="Old words", pages=(2,))).model_dump_json())
    shutil.copy(folder/"deck.json", folder/"history"/"deck-01.json")
    (folder/"lecture.pptx").write_bytes(b"x")
    os.utime(folder/"deck.json", (1, 1))
    window.selected()
    assert item.text(2) == "ready" and window.slides.count() == 2 and window.tabs.currentWidget() is window.slides
    assert not window.update_action.isEnabled() and window.check.isEnabled()
    record = window.record.toPlainText()
    assert "5 tokens in" in record and "<b>x" in record and "deck-01.json" in record and "OpenAI usage" in record

    window.slides.setCurrentRow(1)
    assert window.notes.toPlainText() == "Old words" and window.viewer.page.value() == 4
    window.notes.setPlainText("New words")
    saved = lambda: [(s.title, s.notes) for s in Job(folder).deck().slides]
    assert saved() == [("A", "Spoken words."), ("B", "New words")] and window.update_action.isEnabled()
    text = window.source.toPlainText()
    window.source.setPlainText(text.replace('"B"', '"Better"'))
    assert saved()[1] == ("Better", "New words")
    for broken in ("{", "[]", text.replace('"content"', '"poster"')):
        window.source.setPlainText(broken)
        assert "Not saved" in window.fault.text() and saved()[1][0] == "Better"
    window.refresh()    # Keeps the selected slide, and showing it is not an edit.
    assert window.slides.currentRow() == 1 and saved()[1] == ("Better", "New words")

    window.figures.setCurrentRow(0)
    assert window.viewer.page.value() == 3
    window.figures.itemDoubleClicked.emit(window.figures.item(0))
    assert "p1f1" in window.request.text()
    window.restore("deck-01.json")
    assert window.started[-1] == ["restore", str(folder), "deck-01.json"]
    window.start("outline")
    assert cli.parser().parse_args(window.started[-1]).redo


def test_connection_dialog(window, ring, monkeypatch):
    from bookdeck.connection import Connection
    dialog = Connection(window, "openai", window.session)
    dialog.key.setText("sk-ant-wrong")
    dialog.store()
    assert "another company" in dialog.status.text() and not (ring/"OPENAI_API_KEY").exists()
    dialog.key.setText("sk-good")
    dialog.store()
    assert (ring/"OPENAI_API_KEY").read_text() == "sk-good" and dialog.key.text() == ""
    dialog.choices["api"].setChecked(True)
    assert "No key yet" in dialog.status.text()
    dialog.key.setText("sk-ant-session")
    dialog.hold()
    assert window.session == {"ANTHROPIC_API_KEY": "sk-ant-session"}
    window.use_connection("openai", ["gpt-9", "gpt-8"])
    beta(window)
    window.start("outline")
    args = cli.parser().parse_args(window.started[-1])
    assert args.backend == "openai" and args.model == "gpt-9"
    assert "session" not in " ".join(window.started[-1])
    assert window.process.processEnvironment().value("ANTHROPIC_API_KEY") == "sk-ant-session"
    dialog.reject()


def test_six_steps_and_the_guide(window):
    window.tree.setCurrentItem(None)
    now = lambda: ([b.isEnabled() for b in window.steps].count(True), window.step)
    assert now() == (2, 2) and window.steps[0].text() == "✓ Step 1 · Import"
    window.guide()
    guide = window.wizard
    assert guide.isVisible() and "Step 2 of 6" in guide.where.text() and not guide.main.isEnabled()

    names = [guide.section.itemText(i).strip() for i in range(guide.section.count())]
    assert names == ["1 First  (1–4)", "1.1 Alpha  (1–3)", "1.2 Beta  (3–4)", "2 Second  (5–6)"]
    guide.section.setCurrentIndex(2)
    guide.section.activated.emit(2)
    assert window.choice() == ("3-4", "1.2 Beta") and guide.main.isEnabled()
    guide.range.setText("2-3")
    guide.range.textEdited.emit("2-3")
    assert window.choice()[0] == "2-3" and guide.section.currentIndex() == -1
    window.tree.itemClicked.emit(beta(window), 0)    # Choosing in the main window shows in the guide.
    assert guide.section.currentIndex() == 2 and guide.range.text() == ""
    guide.minutes.setValue(15)
    guide.ask.setPlainText("- one quiz")
    guide.main.click()
    args = cli.parser().parse_args(window.started[-1])
    assert (args.command, args.minutes, args.ask, args.pages) == ("outline", 15, "- one quiz", "3-4")

    job_file(window.folder, "outlined")
    (window.folder/"outline.md").write_text("# T\n1. A\n   x\n2. B\n")
    window.finished(0)    # The guide moves on with the work.
    assert now() == (3, 3) and "2 slides planned for 25 minutes" in guide.proposal.text()
    guide.back.click()
    assert window.step == 2 and "already has an outline" in guide.planning.text() and not guide.main.isEnabled()
    guide.next.click()
    guide.change.setText("add a proof")
    guide.changed.click()
    assert window.started[-1][0] == "revise" and window.started[-1][-1] == "add a proof"
    guide.main.click()
    assert window.started[-1][0] == "write"

    job_file(window.folder, "written")
    window.finished(1)
    assert now() == (4, 4) and guide.main.text() == "Continue writing" and guide.main.isEnabled()
    job_file(window.folder, "done", summary="All good.")
    (window.folder/"lecture.pptx").write_bytes(b"x")
    window.finished(0)
    assert now() == (6, 5) and guide.verdict.toPlainText() == "All good."
    guide.main.click()
    assert window.step == 6 and guide.main.text() == "Open PowerPoint"
    guide.close()
    window.steps[1].click()
    assert guide.isVisible() and window.step == 2
    guide.auto.setChecked(False)
    guide.close()
    window.steps[4].click()
    window.finished(0)
    assert not guide.isVisible() and window.step == 5


@pytest.fixture
def project(book, tmp_path):
    made = Project(tmp_path/"course", Course(title="My course", book=str(book), audience="seniors", weeks=2, per_week=2, minutes=50))
    for title, pages in (("One", "1-2"), ("Two", "3-4"), ("Three", "5-6")):
        made.add(title, pages, 50)
    return made


def test_course_order_and_memory(project):
    one, two, three = project.course.lectures
    job_file(project.path(one), "done")
    (project.path(one)/"deck.json").write_text(deck(slide("Opening", "title"), slide("Perplexity measures surprise")).model_dump_json())
    text = project.context(two)
    taught, later = text.split("## Comes later")
    assert "lecture 2 of 3" in taught and "- Perplexity measures surprise" in taught and "Opening" not in taught and "- Three" in later
    assert "first lecture" in project.context(one)
    project.move(three, -1)
    assert [l.title for l in Project(project.folder).course.lectures] == ["One", "Three", "Two"]
    assert "not written yet" in project.context(two)
    assert project.add("One", "1-1", 50).folder == "lectures/one-2"    # Two lectures never share a folder.
    with pytest.raises(ValueError, match="readable course"):
        Project(project.folder/"nowhere")


def test_course_plan_keeps_started_lectures(project):
    job_file(project.path(project.course.lectures[1]), "outlined")
    slot = lambda week, title, last=6: Slot(week=week, title=title, first=1, last=last)
    model = Model(Plan(lectures=[slot(1, "X", 99)], existing_weeks=[1]), Plan(lectures=[slot(2, "B"), slot(1, "A"), slot(2, "C")], existing_weeks=[2]))
    project.course.one_sitting = True
    count, cost = project.plan(model, "midterm in week 1")
    prompt = model.calls[0][0]
    assert "1.2 Beta: 3-4" in prompt and "midterm" in prompt and "Return 3 lectures" in prompt and "week 1: Two" in prompt and "single class" in prompt
    assert "pages 1 to 6" in model.calls[1][0] and (count, cost) == (3, 1)
    assert [(l.week, l.title) for l in Project(project.folder).course.lectures] == [(1, "A"), (2, "B"), (2, "C"), (2, "Two")]


def test_lecture_is_told_what_the_course_covered(project, book, monkeypatch, tmp_path):
    one, two, _ = project.course.lectures
    model = Model(plan())
    monkeypatch.setattr(author, "backend", lambda *_: model)
    assert cli.main(["outline", str(book), "--pages", "3-4", "--name", "Two", "--out", str(project.path(two)), "--course", str(project.folder)]) == 0
    prompt, files = model.calls[0]
    assert "course.md" in files and "already taught" in prompt and "### Lecture 1: One" in (project.path(two)/"course.md").read_text()


def test_backup_and_restore(project):
    one = project.path(project.course.lectures[0])
    job_file(one, "outlined", built="x")
    (one/"outline.md").write_text("mine")
    (one/"source.pdf").write_bytes(b"big")
    (one/"lecture.pptx").write_bytes(b"edited by hand")
    first = backup(project.folder)
    import zipfile
    assert set(zipfile.ZipFile(first).namelist()) == {"course.json", "lectures/one/job.json", "lectures/one/outline.md", "lectures/one/lecture.pptx"}
    assert backup(project.folder) is None    # Nothing changed.
    (one/"outline.md").write_text("spoiled")
    os.utime(one/"outline.md", (4e9, 4e9))
    assert restore(project.folder, first) == 4 and (one/"outline.md").read_text() == "mine"
    kept = sorted((project.folder/"backups").glob("*.zip"))
    assert any(zipfile.ZipFile(k).read("lectures/one/outline.md") == b"spoiled" for k in kept)    # The spoiled state is not lost either.
    bad = project.folder/"backups"/"backup-bad.zip"
    with zipfile.ZipFile(bad, "w") as file:
        file.writestr("../job.json", "x")
    with pytest.raises(ValueError):
        restore(project.folder, bad)


def test_window_course(window, project, tmp_path, book):
    window.open_course(project.folder)
    table = window.plan_table
    assert table.topLevelItemCount() == 3 and "My course" in window.windowTitle() and window.audience.text() == "seniors"
    window.entry_chosen(table.topLevelItem(1))
    lectures = window.project.course.lectures
    assert window.choice() == ("3-4", "Two") and window.folder == project.folder/"lectures/two" and window.viewer.page.value() == 3
    window.minutes.setValue(65)
    assert Project(project.folder).course.lectures[1].minutes == 65 and Project(project.folder).course.current == 1

    for column, text, ok in ((2, "2-3", True), (2, "9-99", False), (0, "2", True), (0, "x", False), (1, "Second", True)):
        item = next(table.topLevelItem(i) for i in range(3) if window.lecture_at(table.topLevelItem(i)) is window.entry)
        item.setText(column, text)
        from PySide6.QtWidgets import QApplication
        QApplication.processEvents()
        assert ("Not changed" in window.state.text()) != ok or ok
    entry = window.entry
    assert (entry.week, entry.title, entry.pages) == (2, "Second", "2-3") and lectures[-1] is entry

    window.project.course.style = "Bold vectors."
    window.start("outline")
    args = cli.parser().parse_args(window.started[-1])
    assert args.course == project.folder and args.ask == "Bold vectors." and args.out == project.folder/"lectures/two" and args.minutes == 65
    window.tree.itemClicked.emit(beta(window), 0)    # A lecture made from the chapter list joins the course.
    assert window.entry is None
    window.start("outline")
    assert [l.title for l in Project(project.folder).course.lectures][-1] == "1.2 Beta"

    window.show_entry(lectures[0])
    job_file(window.folder, "outlined")
    (window.folder/"outline.md").write_text("1. A\n")
    window.entry.title = "Renamed"
    window.project.save()    # A new title must not stop a started lecture from continuing.
    job_file(window.folder, "prepared")
    window.start("outline")
    assert cli.parser().parse_args(window.started[-1]).name == "1.2 Beta"
    window.close_course()
    assert window.project is None and list((project.folder/"backups").glob("*.zip"))
    window.open_course(project.folder)
    assert window.entry.title == "Renamed"    # Reopening returns to the same lecture.


def test_new_course_and_schedules(window, tmp_path):
    from bookdeck.course import SCHEDULES
    beta(window)
    job_file(window.folder, "done", labels=["3", "4"])
    old = window.folder
    course = Course(title="AI Engineering", book=str(window.pdf))
    rows, store = window.schedule_rows(course)
    kind, weeks, each, minutes = (widget for _, widget in rows)
    assert kind.currentText() == "Twice a week, 70 minutes" and weeks.value() == 14 and not each.isEnabled()
    for name, expected in SCHEDULES.items():
        kind.setCurrentText(name)
        store(course)
        assert (course.weeks, course.per_week, course.minutes, course.one_sitting) == (14, *expected)
    kind.setCurrentText("Other")
    assert each.isEnabled()
    window.create_course(tmp_path, course, [old])
    assert window.project.folder == tmp_path/"ai-engineering" and window.project.course.lectures[0].title == "1.2 Beta"
    assert (window.project.path(window.project.course.lectures[0])/"job.json").exists() and (old/"job.json").exists()
    assert window.course_title.text().endswith("1 of 1 lectures ready")


def test_closing_asks_first(window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    beta(window)
    job_file(window.folder, "outlined")
    monkeypatch.setattr(QMessageBox, "question", lambda *a: window.answers.append(a[1:3]) or QMessageBox.StandardButton.No)
    assert not window.close() and window.isVisible() and "sure" in window.answers[0][0]
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    assert window.close() and list(window.backup_folder().glob("backups/*.zip"))
    from bookdeck.window import Window
    again = Window(window.settings)    # Reopens the book at the same section.
    assert again.choice() == ("3-4", "1.2 Beta") and again.info()["stage"] == "outlined"
    again.close()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux menu entry")
def test_menu_entry(tmp_path, monkeypatch):
    from bookdeck import menu
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path/"my data"))
    monkeypatch.setenv("PATH", "/a b:/50%$x")
    entry = menu.install()
    text = entry.read_text()
    assert entry.name == "bookdeck.desktop" and "StartupWMClass=bookdeck\n" in text and '"PATH=/a b:/50%%\\\\$x"' in text
    assert (tmp_path/"my data/icons/bookdeck.svg").read_bytes() == menu.ICON.read_bytes()
