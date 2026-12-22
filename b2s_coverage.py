"""Instructor review of lecture-wide visual suggestions."""
import json
from pathlib import Path
import sys
from PySide6.QtCore import QProcess,Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QListWidget,QListWidgetItem,QPlainTextEdit,
                               QPushButton,QProgressBar,QCheckBox,QInputDialog)
import b2s_edit
from b2s_gui import box,label,button
from b2s_ollama import local
from b2s_recommend import apply_batch,illustrated,protected,recommend
from b2s_science import TEMPLATES,series
from b2s_studio import Canvas


class Coverage(QDialog):
    def __init__(self,editor):
        super().__init__(editor)
        self.setWindowTitle("Visual coverage")
        self.setObjectName("base")
        self.resize(1360,810)
        self.editor = editor
        self.rows = editor.session.rows
        self.plans = [recommend(row,editor.blocks) for row in self.rows]
        self.existing = sum(map(protected,self.rows))
        self.chosen = set()
        self.proc = None
        self.ocr_proc = None
        self.ocr_cache = {}
        self.queue = []
        self.cache = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18,16,18,16)
        layout.setSpacing(12)
        header = box(layout,horizontal=True)
        header.addWidget(label("Visual coverage","heading"))
        header.addWidget(label(editor.lesson_title[:60],"muted"),1)
        self.ai = button("Generate diagrams with Ollama",self.generate,"dark")
        header.addWidget(self.ai)
        self.stop = button("Stop",self.cancel)
        header.addWidget(self.stop)
        self.stop.hide()
        summary = box(layout,"card",horizontal=True,pad=15,gap=22)
        self.totals = label("","section")
        summary.addWidget(self.totals)
        self.progress = QProgressBar()
        self.progress.setRange(0,len(self.rows))
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(10)
        self.progress.setStyleSheet("QProgressBar{background:#e2ecee;border:0;border-radius:5px}"
                                   "QProgressBar::chunk{background:#008579;border-radius:5px}")
        summary.addWidget(self.progress,1)
        self.stats = label("","muted")
        summary.addWidget(self.stats)
        body = box(layout,horizontal=True,stretch=1,gap=12)
        left = box(body,"card",stretch=4,pad=12)
        left.addWidget(label("LECTURE SLIDES","eyebrow"))
        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setStyleSheet("QListWidget::item {padding:12px 6px}")
        left.addWidget(self.list,1)
        for i in range(len(self.rows)):
            self.list.addItem(QListWidgetItem())
            self.update_item(i)
        left.addWidget(label("Locked slides and existing visuals are preserved.","muted",True))
        middle = box(body,stretch=10,gap=9)
        self.preview_title = label("","eyebrow")
        middle.addWidget(self.preview_title)
        self.canvas = Canvas()
        middle.addWidget(self.canvas,1)
        cited = box(middle,"card",pad=12,gap=6)
        cited_head = box(cited,horizontal=True)
        cited_head.addWidget(label("CITED PASSAGES","eyebrow"),1)
        self.ocr = button("Recover cited text (local OCR)",self.recover)
        cited_head.addWidget(self.ocr)
        self.sources = QPlainTextEdit()
        self.sources.setReadOnly(True)
        self.sources.setFixedHeight(150)
        cited.addWidget(self.sources)
        side = box(body,"card",stretch=4,pad=16,gap=12)
        side.addWidget(label("RECOMMENDATION","eyebrow"))
        self.name = label("","section",True)
        side.addWidget(self.name)
        self.reason = label("","muted",True)
        side.addWidget(self.reason)
        side.addWidget(label("VISUAL DETAILS","eyebrow"))
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setMaximumHeight(180)
        side.addWidget(self.details,1)
        self.compare = button("Compare original suggestion",self.swap)
        side.addWidget(self.compare)
        self.include = QCheckBox("Include this visual")
        self.include.clicked.connect(self.toggle)
        side.addWidget(self.include)
        side.addStretch()
        side.addWidget(label("QUALITY CHECK","eyebrow"))
        self.hint = label("","muted",True)
        side.addWidget(self.hint)
        bottom = box(layout,horizontal=True)
        self.status = label("","muted",True)
        bottom.addWidget(self.status,1)
        bottom.addWidget(button("Cancel",self.reject))
        self.apply = button("Apply selected",self.commit,"main")
        bottom.addWidget(self.apply)
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        self.list.currentRowChanged.connect(self.show_slide)
        self.list.setCurrentRow(editor.session.index)
        self.status.setText("Select suggestions to review in the studio. Your original slides stay unchanged until you save.")
        self.summary()

    def eligible(self):
        return [i for i,p in enumerate(self.plans) if "kind" in p and i not in self.chosen
                and local(self.rows[i]["model"]) and not p.get("generated")]

    def summary(self):
        n = len(self.rows)
        count = self.existing+len(self.chosen)
        self.totals.setText(f"Projected coverage    {count} / {n}    ·    {count/n:.0%}")
        self.progress.setValue(count)
        ready = sum("science" in p for p in self.plans)
        self.stats.setText(f"{self.existing} existing     ·     {ready} suggested     ·     {len(self.chosen)} selected")
        self.apply.setEnabled(bool(self.chosen) and not self.proc)
        self.apply.setText(f"Apply selected ({len(self.chosen)})")
        self.ai.setEnabled(bool(self.eligible()) and not self.proc)
        self.ai.setToolTip("Runs locally on unselected diagram candidates from Ollama lectures. Numeric plots are preserved.")
        self.compare.setEnabled(not self.proc)
        self.include.setEnabled("science" in self.plans[self.list.currentRow()] and not self.proc)

    def update_item(self,i):
        p = self.plans[i]
        state = "✓  Selected" if i in self.chosen else p["status"]
        if "science" in p:
            state += "   ·   "+TEMPLATES[p["science"]["kind"]][0]
        title = self.rows[i]["title"]
        short = title if len(title)<=25 else title[:24]+"…"
        item = self.list.item(i)
        item.setText(f"{i+1:02}   {short}\n{state}")
        item.setToolTip(title+"\n"+state)

    def swap(self):
        i = self.list.currentRow()
        p = self.plans[i]
        self.chosen.discard(i)
        for key in ("status","reason","science"):
            p[key],p["other"][key] = p["other"][key],p[key]
        self.cache.pop(i,None)
        self.update_item(i)
        self.show_slide(i)

    def toggle(self,checked):
        i = self.list.currentRow()
        if checked:
            self.chosen.add(i)
        else:
            self.chosen.discard(i)
        self.update_item(i)
        self.summary()

    def show_slide(self,i):
        if i<0:
            return
        row,p = self.rows[i],self.plans[i]
        spec = p.get("science")
        try:
            if i not in self.cache:
                self.cache[i] = self.editor.render(i,override=illustrated(row,spec) if spec else row)
            pix = self.cache[i]
        except (ValueError,OSError) as exc:
            p.pop("science",None)
            p.update(status="Check layout",reason=str(exc)[:150])
            self.chosen.discard(i)
            self.update_item(i)
            pix,spec = QPixmap(),None
        self.canvas.update_slide(pix,{})
        self.preview_title.setText(("PROPOSED VISUAL" if spec else "CURRENT SLIDE")+f"     /     {i+1:02}")
        refs = []
        for k in row["source_ids"]:
            b = self.editor.blocks[k]
            unit = "page" if b["file"].lower().endswith(".pdf") else "line"
            refs.append(f'{b["file"]} · {unit} {b["start"]}\n{b["text"]}')
        if spec and spec["kind"] in ("average","wave","spectrum","quadratic"):
            refs.sort(key=lambda ref:not any(c.isdigit() for c in ref.split("\n",1)[1]))
        previews = [self.ocr_cache[page] for page in self.cited_pages() if page in self.ocr_cache]
        self.sources.setPlainText("\n\n".join(previews + (["ORIGINAL SAVED CITATIONS"] if previews else []) + refs))
        self.ocr.setEnabled(bool(self.cited_pages()) and not self.ocr_proc)
        self.name.setText(TEMPLATES[spec["kind"]][0] if spec else p["status"])
        self.reason.setText(p["reason"])
        self.compare.setVisible("other" in p and bool(spec))
        self.compare.setText("Show original diagram" if p["status"]=="AI proposal" else "Show AI diagram")
        self.include.setChecked(i in self.chosen)
        data = spec or row.get("science")
        if data:
            k = data["kind"]
            values = data["values"]
            if k=="average":
                details = "Samples    "+", ".join(f"{v:g}" for v in values)+f'\nWindow    {data["window"]}'
                details += "\nMeans    "+", ".join(f"{v:g}" for v in series(data)[2])
            elif k in ("wave","spectrum"):
                details = "Tones    "+", ".join(f"{v:g} Hz" for v in values)+"\nSampling    256 Hz · 1 s"
            elif k=="quadratic":
                details = "\n".join(f"{a} = {v:g}" for a,v in zip("abc",values))
            else:
                details = "\n".join(f"{j:02}   {v}" for j,v in enumerate(values,1))
            details += "\n\n"+data["note"]
        else:
            details = row.get("equation_edit") or row["visual"] or "No visual added."
        self.details.setPlainText(details)
        if spec:
            hint = "Compare the labels, units and sequence with the cited passage before including this visual."
            if any(j!=i and (q.get("science")==spec or self.rows[j].get("science")==spec)
                   for j,q in enumerate(self.plans)):
                hint = "Repeated visual. Check whether this slide needs the same illustration."
        elif "kind" in p:
            hint = ("Try a local AI diagram or leave this slide as text." if local(row["model"]) else
                    "Review manually in Scientific visuals. Batch AI requires a local Ollama slide.")
        else:
            hint = "No automatic changes. Check the slide in the studio."
        self.hint.setText(hint)
        self.summary()

    def cited_pages(self):
        i = self.list.currentRow()
        if i < 0 or self.editor.source.suffix.lower()!=".pdf":
            return []
        return sorted({self.editor.blocks[k]["start"] for k in self.rows[i]["source_ids"]
                       if self.editor.blocks[k]["file"].lower().endswith(".pdf")})

    def recover(self):
        if self.ocr_proc:
            return
        pages = self.cited_pages()
        if not pages:
            return
        if len(pages)>1:
            value,ok = QInputDialog.getItem(self,"Recover cited text","Physical PDF page",
                                          list(map(str,pages)),0,False)
            if not ok: return
            page=int(value)
        else:
            page=pages[0]
        try:
            manifest=json.loads((self.editor.host.root/"textbook.json").read_text())
            expected=manifest["pdf_sha256"]
            if not expected:
                raise ValueError("No verified PDF checksum")
        except (ValueError,OSError,KeyError):
            self.status.setText("No verified original PDF checksum. OCR preview is unavailable for this project.")
            return
        proc=QProcess(self)
        self.ocr_proc=proc
        self.ocr.setEnabled(False)
        self.status.setText(f"Recovering cited page {page} locally. Saved citations are unchanged.")
        def complete(code,status):
            if self.ocr_proc is not proc: return
            self.ocr_proc=None
            try:
                if code:
                    raise ValueError(bytes(proc.readAllStandardError()).decode("utf8","replace").strip()[:240])
                data=json.loads(bytes(proc.readAllStandardOutput()))
                self.ocr_cache[page]=f"READ-ONLY OCR PREVIEW · page {page} · {data['confidence']:g}% mean word confidence\n{data['text']}\nVerify equations in the original PDF. Saved citations were not changed."
                self.status.setText("OCR preview ready. Saved citations and checkpoints are unchanged.")
            except (ValueError,KeyError) as exc:
                self.status.setText("OCR preview unavailable: "+str(exc))
            proc.deleteLater()
            self.show_slide(self.list.currentRow())
        proc.finished.connect(complete)
        proc.errorOccurred.connect(lambda error: complete(1,None) if self.ocr_proc is proc else None)
        proc.start(sys.executable,["-m","b2s_prose_preview",str(self.editor.source),expected,str(page)])

    def stop_ocr(self):
        if self.ocr_proc:
            proc=self.ocr_proc
            self.ocr_proc=None
            proc.kill()
            proc.waitForFinished(1500)
            proc.deleteLater()

    def commit(self):
        if self.proc or not self.chosen:
            return
        choices = {i:self.plans[i]["science"] for i in self.chosen}
        apply_batch(self.editor.session,choices)
        self.stop_ocr()
        self.accept()

    def generate(self):
        self.queue = self.eligible()
        self.total = len(self.queue)
        self.failed = 0
        self.next_job()

    def next_job(self):
        if not self.queue:
            self.stop.hide()
            self.status.setText(f"Generated {self.total-self.failed} diagrams. {self.failed} failed. Review each proposal before applying.")
            self.summary()
            return
        i = self.queue.pop(0)
        row = self.rows[i]
        job = dict(task="diagram",kind=self.plans[i]["kind"],model=row["model"],title=row["title"],
                   sources=[self.editor.blocks[k]["text"] for k in row["source_ids"]])
        p = self.proc = QProcess(self)
        self.summary()
        self.stop.show()
        self.status.setText(f'Ollama   ·   {row["model"]}   ·   Diagram {self.total-len(self.queue)} of {self.total}   ·   Slide {i+1}')
        def send():
            p.write(json.dumps(job).encode())
            p.closeWriteChannel()
        p.started.connect(send)
        p.finished.connect(lambda *args:self.finish(p,i))
        p.errorOccurred.connect(lambda e:self.finish(p,i) if e==QProcess.FailedToStart else None)
        p.start(sys.executable,["-u",str(Path(b2s_edit.__file__).resolve())])

    def finish(self,p,i):
        if p is not self.proc:
            return
        self.proc = None
        p.deleteLater()
        try:
            spec = json.loads(bytes(p.readAllStandardOutput()))["science"]
            self.cache[i] = self.editor.render(i,override=illustrated(self.rows[i],spec))
            if "science" in self.plans[i]:
                self.plans[i]["other"] = self.plans[i].copy()
            self.plans[i].update(science=spec,status="AI proposal",generated=True,
                                 reason="Ollama generated this diagram from the slide title and cited passages.")
        except (ValueError,KeyError,TypeError,OSError) as exc:
            self.failed += 1
            message = bytes(p.readAllStandardError()).decode(errors="replace").strip() or str(exc)
            self.plans[i]["reason"] = "AI proposal failed. "+message[-130:]
        self.update_item(i)
        self.show_slide(self.list.currentRow())
        self.next_job()

    def cancel(self):
        self.queue.clear()
        if self.proc:
            p = self.proc
            self.proc = None
            p.kill()
            p.waitForFinished(1500)
            p.deleteLater()
        self.stop.hide()
        self.status.setText("Stopped. Completed proposals are available for review.")
        self.summary()

    def reject(self):
        self.stop_ocr()
        self.cancel()
        super().reject()
