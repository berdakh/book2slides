"""Scientific visual editor with a preview of the current slide."""
from pathlib import Path
import json
import sys
from PySide6.QtCore import QProcess,QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QListWidget,QPlainTextEdit,QSpinBox,
                               QMessageBox,QFileDialog,QPushButton,QWidget)
from b2s_gui import label,button,box
from b2s_studio import Canvas
from b2s_science import template,validate,TEMPLATES,DIAGRAMS,LABELS
import b2s_edit
import b2s_claude as claude
from b2s_gui import cloud_environment
from b2s_connection import OPENAI


class Lab(QDialog):
    def __init__(self,editor):
        super().__init__(editor)
        self.editor = editor
        self.row = editor.session.current
        self.proc = None
        self.loading = False
        self.drafts = {}
        self.setWindowTitle("Scientific visuals")
        self.resize(1370,800)
        self.setObjectName("base")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(19,16,19,16)
        header = box(outer,horizontal=True)
        header.addWidget(label("Scientific visuals","heading"))
        header.addWidget(label("Slide "+str(editor.session.index+1)+"    /    "+self.row["title"],"muted"),1)
        self.open_btn = button("Open visual…",self.open_spec)
        header.addWidget(self.open_btn)
        self.svg_btn = button("Export SVG",self.save_svg)
        header.addWidget(self.svg_btn)
        self.save_btn = button("Save visual…",self.save_spec)
        header.addWidget(self.save_btn)
        self.workspace = QWidget()
        outer.addWidget(self.workspace,1)
        main = QVBoxLayout(self.workspace)
        main.setContentsMargins(0,8,0,8)
        body = box(main,horizontal=True,stretch=1)
        left = box(body,"card",pad=14,stretch=3)
        left.addWidget(label("TEMPLATE LIBRARY","eyebrow"))
        self.list = QListWidget()
        self.list.setStyleSheet("QListWidget::item {padding:9px 6px}")
        self.list.addItems([v[0] for v in TEMPLATES.values()])
        left.addWidget(self.list,1)
        left.addWidget(label("Editable PowerPoint diagrams · SVG copies and plot data included in exports.","muted",True))
        center = box(body,stretch=10)
        center.addWidget(label("LIVE SLIDE PREVIEW","eyebrow"))
        self.canvas = Canvas()
        center.addWidget(self.canvas,1)
        sources = box(center,"card",pad=14,gap=7)
        sources.addWidget(label("CITED PASSAGES","eyebrow"))
        self.passages = [editor.blocks[k]["text"] for k in self.row["source_ids"]]
        source = QPlainTextEdit("\n\n".join(self.passages))
        source.setReadOnly(True)
        source.setFixedHeight(102)
        sources.addWidget(source)
        side = box(body,"card",pad=15,stretch=4,gap=10)
        self.title = label("","section")
        side.addWidget(self.title)
        self.help = label("","muted",True)
        side.addWidget(self.help)
        self.values = QPlainTextEdit()
        self.values.setFixedHeight(125)
        side.addWidget(self.values)
        self.window = QSpinBox()
        self.window.setRange(2,128)
        self.window.setPrefix("Window size    ")
        side.addWidget(self.window)
        side.addWidget(label("Annotation","section"))
        self.note = QPlainTextEdit()
        self.note.setFixedHeight(109)
        side.addWidget(self.note)
        side.addWidget(button("Reset template",lambda:self.fill(template(self.kind))))
        side.addStretch()
        self.ai = button("Suggest from sources",self.suggest,"dark")
        side.addWidget(self.ai)
        self.hint = label("","muted",True)
        side.addWidget(self.hint)
        bottom = box(outer,horizontal=True)
        self.status = label("","muted",True)
        bottom.addWidget(self.status,1)
        self.stop = button("Stop",self.cancel)
        self.stop.hide()
        bottom.addWidget(self.stop)
        bottom.addWidget(button("Cancel",self.reject))
        self.apply = button("Apply to slide",self.accept,"main")
        bottom.addWidget(self.apply)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.refresh)
        for item in self.findChildren(QPushButton):
            item.setAutoDefault(False)
        self.list.currentRowChanged.connect(self.switch)
        self.values.textChanged.connect(self.changed)
        self.note.textChanged.connect(self.changed)
        self.window.valueChanged.connect(self.changed)
        initial = self.row.get("science",template("flow"))
        self.list.setCurrentRow(list(TEMPLATES).index(initial["kind"]))
        if "science" in self.row:
            self.fill(initial)

    def switch(self,i):
        if hasattr(self,"kind"):
            self.drafts[self.kind] = self.values.toPlainText(),self.note.toPlainText(),self.window.value()
        self.kind = list(TEMPLATES)[i]
        self.fill(template(self.kind),self.drafts.get(self.kind))

    def fill(self,spec,draft=None):
        self.loading = True
        k = self.kind
        diagram = k in DIAGRAMS
        self.title.setText(TEMPLATES[k][0])
        self.help.setText({"network":"Layer widths from input to output, separated by commas. Use 2–6 layers with 1–6 units each.",
            "lstm":"One label per line for forget, input, candidate and output. Keep the gate order fixed.",
            "activation":"One per line. Choose sigmoid, tanh or ReLU. Calculated locally for x from −4 to 4.",
            "map":"Root concept first, then one branch per line.",
            "average":"Enter samples separated by commas. Each mean ends at the current sample.",
            "wave":"Frequencies in Hz, separated by commas. Simulated at 256 Hz for one second.",
            "spectrum":"Frequencies in Hz. One-sided FFT of a one-second signal sampled at 256 Hz.",
            "quantile":"Probability q between 0 and 1; illustration uses a Uniform(0,1) CDF, not source data.",
            "quadratic":"Coefficients a, b, c for f(x) = ax² + bx + c."}.get(k,"One label per line. Use two to four steps in order."))
        from b2s_story import STEPS
        if k in STEPS:
            self.help.setText("One token, one score per key and one scalar value per line, separated by commas. Last token is the query.")
        from b2s_motion import SCENES
        if k in SCENES:
            self.help.setText("Enter in order, separated by commas. "+" · ".join(f"{n} ({lo}–{hi})" for n,lo,hi,_,_ in SCENES[k][2]))
        sep = "\n" if k in LABELS else ", "
        v,n,w = draft or (sep.join(map(str,spec["values"])),spec["note"],spec.get("window",3))
        self.values.setPlainText(v)
        self.note.setPlainText(n)
        self.window.setValue(w)
        self.window.setVisible(k=="average")
        self.ai.setVisible(diagram)
        enabled = not self.row["locked"] and self.row["model"] not in ("offline-fixture","agent-team") and bool(self.passages)
        self.ai.setEnabled(enabled)
        hint = self.row["model"] if enabled else "Requires an unlocked AI slide with citations."
        if self.row["model"]=="agent-team":
            hint="Use Visual designer in Agent Studio for AI proposals."
        self.hint.setText(hint if diagram else "Calculated locally. Check data and units before applying.")
        self.loading = False
        self.refresh()

    def changed(self):
        if not self.loading:
            self.apply.setEnabled(False)
            self.svg_btn.setEnabled(False)
            self.save_btn.setEnabled(False)
            self.timer.start(175)

    def refresh(self):
        self.timer.stop()
        try:
            spec = template(self.kind)
            text = self.values.toPlainText()
            if self.kind in LABELS:
                spec["values"] = [s.strip() for s in text.splitlines()]
            else:
                try:
                    parse=int if self.kind=="network" else float
                    spec["values"] = [parse(s) for s in text.split(",")]
                except ValueError:
                    raise ValueError("Use comma-separated numbers.")
            if self.kind=="average":
                spec["window"] = self.window.value()
            spec["note"] = self.note.toPlainText().strip()
            self.edited = dict(self.row,science=validate(spec),visual=None)
            for key in ("layout","figure_view","equation_edit"):
                self.edited.pop(key,None)
            e = self.editor
            pix = e.render(e.session.index,override=self.edited)
            self.status.setText("Check labels and annotation against the source. Applying replaces the current visual.")
        except (ValueError,OverflowError) as exc:
            self.status.setText(str(exc))
            pix = QPixmap()
        self.canvas.update_slide(pix,{})
        self.apply.setEnabled(not pix.isNull() and not self.proc)
        self.save_btn.setEnabled(self.apply.isEnabled())
        self.svg_btn.setEnabled(self.apply.isEnabled())

    def open_spec(self):
        if self.proc:
            return
        name,_ = QFileDialog.getOpenFileName(self,"Open visual","","Visual (*.json)")
        if name:
            try:
                path = Path(name)
                if path.stat().st_size>32768:
                    raise ValueError("Visual file exceeds 32 KB.")
                spec = validate(json.loads(path.read_text(encoding="utf8")))
                self.list.setCurrentRow(list(TEMPLATES).index(spec["kind"]))
                self.fill(spec)
            except (ValueError,OSError,RecursionError) as exc:
                self.status.setText(str(exc)[:140])

    def save_svg(self):
        from b2s_vectors import svg
        from b2s_theme import THEMES
        if self.proc:
            return
        name,_=QFileDialog.getSaveFileName(self,"Export vector visual",self.kind+".svg","SVG (*.svg)")
        if name:
            try:
                Path(name).write_bytes(svg(self.edited["science"],THEMES[self.editor.design.theme]))
                self.status.setText("Saved "+Path(name).name)
            except (ValueError,OSError) as exc:
                self.status.setText(str(exc))

    def save_spec(self):
        name,_ = QFileDialog.getSaveFileName(self,"Save visual",self.kind+".json","Visual (*.json)")
        if name:
            try:
                Path(name).write_text(json.dumps(self.edited["science"],indent=2,ensure_ascii=False),encoding="utf8")
            except OSError as exc:
                self.status.setText(str(exc))

    def suggest(self):
        self.job = dict(task="diagram",kind=self.kind,model=self.row["model"],title=self.row["title"],sources=self.passages)
        self.run()

    def run(self):
        self.timer.stop()
        self.open_btn.setEnabled(False)
        self.workspace.setEnabled(False)
        self.apply.setEnabled(False)
        self.save_btn.setEnabled(False)
        self.stop.show()
        self.status.setText("Designing a diagram with "+self.job["model"]+"…")
        p = self.proc = QProcess(self)
        provider = claude.KEY if claude.active(self.job["model"]) else OPENAI
        cloud_environment(p,self.editor.parent(),provider if self.job.get("consent") else None)
        def send():
            p.write(json.dumps(self.job).encode())
            p.closeWriteChannel()
        p.started.connect(send)
        p.finished.connect(lambda *args:self.finish(p))
        p.errorOccurred.connect(lambda e:self.finish(p) if e==QProcess.FailedToStart else None)
        p.start(sys.executable,["-u",str(Path(b2s_edit.__file__).resolve())])

    def reset(self):
        self.proc = None
        self.open_btn.setEnabled(True)
        self.workspace.setEnabled(True)
        self.stop.hide()
        self.refresh()

    def cancel(self):
        if self.proc:
            p = self.proc
            self.proc = None
            p.kill()
            p.waitForFinished(1500)
            p.deleteLater()
            self.reset()
            self.status.setText("Generation stopped.")

    def reject(self):
        self.cancel()
        super().reject()

    def finish(self,p):
        if self.proc is not p:
            return
        self.reset()
        p.deleteLater()
        try:
            result = json.loads(bytes(p.readAllStandardOutput()))
        except ValueError:
            self.status.setText(bytes(p.readAllStandardError()).decode(errors="replace")[-165:] or "Generation failed.")
            return
        if "preview" in result:
            prompt = QMessageBox(self)
            prompt.setWindowTitle("Confirm cloud request")
            prompt.setText("Send the slide title and cited passages to "+claude.provider(self.job["model"])+" using "+self.job["model"]+"? See details for the full selection.")
            prompt.setInformativeText("Estimated cost    "+result["estimate"]+"\nActual cost varies with output and retries.")
            prompt.setDetailedText(json.dumps(result["preview"],indent=2,ensure_ascii=False))
            prompt.setStandardButtons(QMessageBox.Yes|QMessageBox.No)
            prompt.setDefaultButton(QMessageBox.No)
            if prompt.exec()==QMessageBox.Yes:
                if not self.editor.parent().ensure_key(claude.KEY if claude.active(self.job["model"]) else OPENAI):
                    self.status.setText("Cancelled before sending.")
                    return
                self.job["consent"] = result["code"]
                self.run()
            return
        self.fill(result["science"])
        if self.apply.isEnabled():
            self.status.setText("AI proposal   ·   Verify each label and edit the annotation before applying.")


class Library(QDialog):
    """Preview assets derived only from the current slide's citations."""
    def __init__(self,editor):
        super().__init__(editor)
        from b2s_evidence import options
        self.editor=editor
        self.row=editor.session.current
        self.setWindowTitle("Cited visuals")
        self.resize(1240,760)
        self.setObjectName("base")
        main=QVBoxLayout(self)
        top=box(main,"header",True,16)
        top.addWidget(label("Cited visuals","brand"))
        top.addWidget(label(f'    /    Slide {editor.session.index+1}    ·    {self.row["title"]}',"project"),1)
        top.addWidget(label("LOCAL PREVIEW","badge"))
        middle=box(main,horizontal=True,pad=8,stretch=1)
        left=box(middle,"card",pad=14,stretch=3)
        left.addWidget(label("AVAILABLE FROM SOURCES","eyebrow"))
        self.items=options(self.row["source_ids"],editor.blocks,editor.visuals)
        self.list=QListWidget()
        self.list.setWordWrap(True)
        self.list.setStyleSheet("QListWidget::item{padding:16px 10px;margin:3px 0}")
        for item in self.items:
            self.list.addItem(item["kind"]+"\n"+item["detail"][:64])
        left.addWidget(self.list,1)
        left.addWidget(label("Only figures, equations and templates associated with this slide’s cited text appear here. Check each match before use.","muted",True))
        right=box(middle,stretch=8)
        self.preview=Canvas()
        right.addWidget(self.preview,1)
        evidence=box(right,"card",pad=14,gap=6)
        self.check=label("","eyebrow",True)
        evidence.addWidget(self.check)
        self.cites=QPlainTextEdit()
        self.cites.setReadOnly(True)
        self.cites.setFixedHeight(100)
        evidence.addWidget(self.cites)
        bottom=box(main,horizontal=True,pad=8)
        self.status=label("No matches found. Try Scientific visuals or choose another source.","muted",True)
        bottom.addWidget(self.status,1)
        bottom.addWidget(button("Cancel",self.reject))
        self.use=button("Apply to slide",self.accept,"main")
        self.use.setEnabled(False)
        bottom.addWidget(self.use)
        self.list.currentRowChanged.connect(self.select)
        if self.items:
            self.list.setCurrentRow(0)

    def select(self,index):
        from b2s_evidence import assign
        item=self.items[index]
        e=self.editor
        self.use.setEnabled(False)
        self.check.setText(item["check"])
        ids=[e.visuals[item["visual"]]["source"]] if item.get("visual") else self.row["source_ids"]
        blocks=[e.blocks[k] for k in ids]
        self.cites.setPlainText("\n\n".join(f'{b["file"]}  ·  {"page" if b["file"].lower().endswith(".pdf") else "line"} {b["start"]}\n{b["text"]}' for b in blocks))
        try:
            self.edited=assign(self.row,item)
            self.preview.update_slide(e.render(e.session.index,override=self.edited),{})
            self.status.setText("Applying replaces only the visual. Speaker notes and citations stay unchanged.")
            self.use.setEnabled(True)
        except (ValueError,OSError) as exc:
            self.preview.update_slide(QPixmap(),{})
            self.status.setText(str(exc))
