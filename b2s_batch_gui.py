"""Plan, resume, review and export a complete course from an approved outline."""
import json
import sys
from base64 import b64encode
from pathlib import Path
from PySide6.QtCore import QProcess,QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QComboBox,QDoubleSpinBox,QLineEdit,QListWidget,
                               QPlainTextEdit,QProgressBar,QMessageBox,QCheckBox)
from b2s_gui import label,box,button,cloud_environment
import b2s_agents as a
import b2s_batch as batch
import b2s_price as price
import b2s_claude as claude


class Production(QDialog):
    def __init__(self,host,plan, *, embedded=False, selected=1, on_update=None):
        super().__init__(host)
        self.host=host
        self.embedded=embedded
        self.on_update=on_update
        self.active_scope=None
        self.pause_requested=False
        self.selected=max(1, min(selected, len(plan["lessons"])))
        self.chapters=batch.book.hierarchy(plan)
        self.chapter_numbers={n:g["lectures"] for g in self.chapters for n in g["lectures"]}
        self.course=batch.Course(host.root,plan)
        self.proc=None
        self.destination=None
        self.setObjectName("base")
        self.setWindowTitle("Course production")
        self.resize(1340,810)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(*((8,8,8,8) if embedded else (20,18,20,18)))
        layout.setSpacing(8 if embedded else 14)
        top=box(layout,horizontal=True)
        top.addWidget(label("Course production","heading"))
        if not embedded:
            top.addWidget(label("BOOK2SLIDES    /    3.0","eyebrow"),1)
            top.addWidget(label(host.design_text(),"badge"))
        else:
            top.addStretch()
        metrics=box(layout,horizontal=True)
        self.metrics=[]
        for name in ("LECTURES","AGENTS COMPLETED","SCOPE CALLS REMAINING" if embedded else "CALLS REMAINING","SCOPE ESTIMATE" if embedded else "ESTIMATED REMAINING","PRODUCTION SPEND"):
            card=box(metrics,"card",pad=6 if embedded else 14,gap=5,stretch=1)
            card.addWidget(label(name,"eyebrow",embedded))
            value=label("","section")
            card.addWidget(value)
            self.metrics.append(value)
        main=box(layout,horizontal=True,stretch=1)
        left=box(main,"card",pad=8 if embedded else 16,stretch=5)
        left.addWidget(label("APPROVED SEQUENCE","eyebrow"))
        self.list=QListWidget()
        if not embedded:
            self.list.setStyleSheet("QListWidget{border:0} QListWidget::item{padding:11px 4px} QListWidget::item:selected{background:#dcf5ec;color:#00675e}")
        left.addWidget(self.list,1)
        if embedded:
            self.scope=QComboBox()
            self.scope.addItems(["Selected lecture", "Selected chapter", "Whole course"])
            self.scope.setCurrentIndex(1)
            left.addWidget(label("Generation scope","eyebrow"))
            left.addWidget(self.scope)
            self.regenerate_btn=button("Reset selected lecture…",self.regenerate_selected)
            left.addWidget(self.regenerate_btn)
        left.addWidget(label("MODEL FOR REMAINING CALLS","eyebrow"))
        self.provider=QComboBox()
        self.provider.addItems(["Agent Studio settings","OpenAI","Claude"])
        self.model=QLineEdit()
        self.model.setPlaceholderText("Model ID")
        left.addWidget(self.provider)
        left.addWidget(self.model)
        self.smart=QCheckBox("Use lower-cost models for planning and assessment")
        left.addWidget(self.smart)
        self.smart.toggled.connect(self.refresh)
        row=box(left,horizontal=True)
        row.addWidget(label("Project production budget · USD","muted"),1)
        self.limit=QDoubleSpinBox()
        self.limit.setDecimals(3)
        self.limit.setRange(0,10000)
        self.limit.setSpecialValueText("No limit")
        self.limit.setValue(self.course.ledger.limit)
        self.limit.valueChanged.connect(self.course.ledger.set_limit)
        row.addWidget(self.limit)
        left.addWidget(label("Budget persists across restarts; production only. Estimates and interrupted reservations may differ from provider bills.","muted",True))
        right=box(main,"card",stretch=8,pad=8 if embedded else 16)
        bar=box(right,horizontal=True)
        self.heading=label("","section",True)
        bar.addWidget(self.heading,1)
        self.studio=button("Inspect in Agent Studio",self.inspect)
        bar.addWidget(self.studio)
        self.stages=[]
        grid=box(right,horizontal=True,gap=5)
        for role in a.ROLES:
            status=label("","muted",True)
            grid.addWidget(status,1)
            self.stages.append(status)
        self.details=QPlainTextEdit()
        self.details.setReadOnly(True)
        if not embedded:
            self.details.setStyleSheet("background:#f4f8fa;border:0;padding:8px;font-size:14px")
        right.addWidget(self.details,1)
        self.findings=label("","muted",True)
        right.addWidget(self.findings)
        bottom=box(layout,"card",pad=12,gap=8)
        self.status=label("Review the plan and cost before sending any requests.","muted",True)
        bottom.addWidget(self.status)
        self.progress=QProgressBar()
        self.progress.setMaximumHeight(14)
        self.progress.setTextVisible(False)
        bottom.addWidget(self.progress)
        actions=box(bottom,horizontal=True)
        self.close_btn=button("Close",self.reject)
        self.cancel=button("Stop",self.stop)
        self.files=button("Open materials",self.open_folder)
        self.run=button("Review and run / resume",self.begin,"main")
        self.pause_btn=button("Pause after call",self.pause)
        if not embedded:
            self.pause_btn.hide()
        self.publish=button("Export course",self.release,"dark")
        self.video=button("Produce videos",self.videos,"main")
        for b in (self.close_btn,self.cancel,self.pause_btn,self.files):
            actions.addWidget(b)
        if embedded:
            self.close_btn.hide()
        actions.addStretch()
        for b in (self.run,self.publish,self.video):
            actions.addWidget(b)
        self.list.currentRowChanged.connect(self.selection_changed)
        if embedded:
            self.scope.currentIndexChanged.connect(self.refresh)
        self.model.editingFinished.connect(self.refresh)
        self.provider.currentIndexChanged.connect(self.route)
        if getattr(host,"provider",None) and host.provider.currentData()=="claude" and not any(t.results for t in self.course.teams):
            self.provider.setCurrentIndex(2)
        else:
            self.route(0)

    def scope_numbers(self):
        if not self.embedded or self.scope.currentIndex()==2:
            return None
        number=max(1,self.list.currentRow()+1 if self.list.count() else self.selected)
        return (number,) if self.scope.currentIndex()==0 else tuple(self.chapter_numbers[number])

    def selection_changed(self,i):
        if i<0:
            return
        previous=self.selected
        self.selected=i+1
        if self.embedded and not self.proc and (
                self.scope.currentIndex()==0 or
                self.scope.currentIndex()==1 and self.chapter_numbers[previous]!=self.chapter_numbers[self.selected]):
            self.refresh()
        else:
            self.select(i)

    def choose_lecture(self, number):
        if not self.proc and 1<=number<=len(self.course.teams):
            self.list.setCurrentRow(number-1)

    def regenerate_selected(self):
        if self.proc or not self.embedded:
            return
        team=self.course.teams[self.selected-1]
        if QMessageBox.question(self,"Regenerate lecture",
              f"Archive the current results for {team.lesson['title']} and reset only this lecture? "
              "New requests will need a separate approval and may incur charges.")!=QMessageBox.Yes:
            return
        backup=team.regenerate()
        self.scope.setCurrentIndex(0)
        self.refresh()
        self.status.setText("Prior results archived; review and approve the new lecture requests."
                            if backup else "This lecture is already unfinished.")

    def pause(self):
        if self.proc and self.task:
            self.pause_requested=True
            self.pause_btn.setEnabled(False)
            self.status.setText("Pausing after the current request completes…")

    def route(self,i):
        self.model.setVisible(bool(i))
        self.model.setText(["","gpt-4o-mini",claude.DEFAULT][i])
        self.refresh()

    def refresh(self):
        if self.proc:
            return
        i=self.provider.currentIndex()
        self.course.model=None if not i else (claude.PREFIX if i==2 else "")+self.model.text().strip()
        self.course.smart=self.smart.isChecked() and bool(i)
        self.estimates=None
        try:
            if i:
                a.provider(self.course.model)
                if i==1 and claude.active(self.course.model):
                    raise ValueError("Choose Claude for this model.")
            self.estimates=self.course.forecast(self.scope_numbers())
        except (ValueError,KeyError,TypeError) as exc:
            self.status.setText(str(exc))
        self.destination=self.course.latest(self.host.design())
        self.update_view()

    def update_view(self):
        teams=self.course.teams
        chapters=batch.book.hierarchy(self.course.plan)
        chapter_by_lecture={n:g["title"] for g in chapters for n in g["lectures"]}
        slide_count=sum(len(t.state.get("edited",t.results.get("slides",{}).get("slides",[]))) for t in teams)
        self.flags=batch.audit(teams)
        coverage=batch.book.coverage(self.course.plan,teams)
        ledger=self.course.ledger.summary()
        self.findings.setText(f'{len(chapters)} chapters · {slide_count} slides · {coverage["covered"]}/{coverage["total"]} passages cited · {sum(map(len,self.flags.values()))} review items · {ledger["uncertain"]} estimated/uncertain calls · {ledger["unknown"]} unpriced calls. Citations are not proof of teaching accuracy.')
        idx=self.selected-1
        self.list.blockSignals(True)
        self.list.clear()
        for t in teams:
            flag="   • Review" if self.flags.get(t.number) else ""
            self.list.addItem(f'{t.number:02}    {t.lesson["title"][:35]}     {len(t.results)}/6{flag}' + ("\n"+chapter_by_lecture[t.number][:48] if self.course.plan.get("model")=="offline-book" else ""))
        self.list.setCurrentRow(idx)
        self.list.blockSignals(False)
        self.select(idx)
        all_left=len(self.course.pending())
        scope=self.active_scope if self.active_scope is not None else self.scope_numbers()
        left=len(self.course.pending(scope))
        total=len(teams)*len(a.ROLES)
        self.progress.setRange(0,total)
        self.progress.setValue(total-all_left)
        remaining=[e for n,r,e in self.estimates or [] if r not in teams[n-1].results]
        for widget,value in zip(self.metrics,[len(teams),f"{total-all_left} / {total}",left,price.total(remaining) if self.estimates is not None else "Check model",price.dollars(self.course.spent)]):
            widget.setText(str(value))
        self.controls()

    def controls(self):
        idle=self.proc is None
        for b in (self.close_btn,self.studio,self.provider,self.model,self.limit,self.smart):
            b.setEnabled(idle)
        if self.embedded:
            for widget in (self.list,self.scope,self.regenerate_btn):
                widget.setEnabled(idle)
            self.pause_btn.setVisible(not idle and bool(self.task))
            self.pause_btn.setEnabled(not self.pause_requested)
        self.run.setEnabled(idle and bool(self.estimates) and bool(self.course.pending(self.scope_numbers())))
        self.publish.setEnabled(idle and not self.course.pending())
        for b in (self.video,self.files):
            b.setEnabled(idle and bool(self.destination))
        self.cancel.setVisible(not idle)
        if self.on_update:
            self.on_update()

    def select(self,i):
        if i<0:
            return
        t=self.course.teams[i]
        self.heading.setText(t.lesson["title"])
        for k,widget in zip(a.ROLES,self.stages):
            done=k in t.results
            widget.setText(("✓ " if done else "○ ")+a.NAMES[k])
            widget.setStyleSheet("background:#ddf5ee;color:#096659;padding:7px;border-radius:6px" if done else "background:#eff4f8;color:#455d73;padding:7px;border-radius:6px")
        parts=["Objectives",*t.lesson["objectives"],"","Prerequisites",*(t.lesson["prerequisites"] or ["None specified"])]
        if self.embedded:
            parts.extend(["","Teaching targets",f"Slides: {t.brief['slides'] or 'Automatic'} · Minutes: {t.brief['minutes'] or 'Automatic'}"])
            prior=batch.book.knowledge(self.course.teams,t)
            if prior:
                parts.extend(["","Relevant earlier generated lectures",*[x["title"]+" · "+", ".join(x["taught"]) for x in prior]])
            if i:
                parts.extend(["","Previous planned lecture",self.course.teams[i-1].lesson["title"]])
        if self.flags.get(i+1):
            parts.extend(["","Review",*self.flags[i+1]])
        if "review" in t.results:
            parts.extend(["",t.results["review"]["summary"]])
        if "practice" in t.results:
            work=t.results["practice"]
            parts.extend(["",f'{len(work["questions"])} quiz questions   ·   {len(work["cards"])} flashcards'])
        if "slides" in t.results:
            slides=t.state.get("edited",t.results["slides"]["slides"])
            parts.extend(["","Slides",*[f'{j:02}   {s["title"]}' for j,s in enumerate(slides,1)]])
        parts.extend(["","Remaining requests",*[f"{a.NAMES[r]}   ·   {e.model}   ·   {price.dollars(e.amount)}" for n,r,e in self.estimates or [] if n==t.number and r not in t.results]])
        self.details.setPlainText("\n".join(parts))

    def inspect(self):
        from b2s_agent_gui import Studio
        Studio(self.host,self.course.plan,self.list.currentRow(),course_managed=self.embedded).exec()
        self.course=batch.Course(self.host.root,self.course.plan)
        self.refresh()

    def begin(self):
        if self.embedded:
            try:
                self.host.check_current()
            except (ValueError,OSError,KeyError) as exc:
                self.status.setText(str(exc))
                return
        self.refresh()
        if not self.estimates:
            return
        scope=self.scope_numbers()
        estimates=[e for _,_,e in self.estimates]
        if self.limit.value() and (any(e.amount is None for e in estimates) or self.course.spent+sum(e.amount for e in estimates)>self.limit.value()):
            self.status.setText("Estimate unknown or over your limit. Review models and budget.")
            return
        d=QDialog(self)
        d.setWindowTitle("Approve course requests")
        d.resize(870,660)
        layout=QVBoxLayout(d)
        layout.addWidget(label(f"{len(estimates)} requests    ·    {price.total(estimates)} estimated","heading"))
        layout.addWidget(label("Listed providers receive cited text, figure descriptions, teaching instructions, relevant earlier outputs and neighboring lecture outlines and slide titles. Generated material may cross providers. Images stay local. Estimates can change with generated content.","muted",True))
        preview=QPlainTextEdit()
        preview.setReadOnly(True)
        preview.setPlainText("\n".join(f"{n:02} · {a.NAMES[r]} · {e.model} · {e.describe()}" for n,r,e in self.estimates))
        layout.addWidget(preview)
        def show_context():
            preview.setPlainText(a.encode([dict(number=t.number,preview=self.course.job(t,r,True)) for t,r in self.course.pending(scope)]))
        row=box(layout,horizontal=True)
        row.addWidget(button("Preview request data",show_context))
        row.addStretch()
        row.addWidget(button("Cancel",d.reject))
        row.addWidget(button("Approve and run",d.accept,"main"))
        if not d.exec():
            return
        for key in dict.fromkeys(a.provider(e.model) for e in estimates):
            if not self.host.ensure_key(key):
                return
        self.active_scope=scope
        self.pause_requested=False
        self.advance()

    def advance(self):
        try:
            if self.pause_requested:
                self.pause_requested=False
                self.active_scope=None
                self.refresh()
                self.status.setText("Paused. Completed results are saved. Review and resume when ready.")
                return
            pending=self.course.next_call(self.limit.value(), self.active_scope)
            if not pending:
                self.active_scope=None
                self.refresh()
                self.status.setText("Selected scope complete. " + ("Inspect reviews before exporting." if not self.course.pending() else "Choose another lecture or chapter."))
                return
            t,job=pending
            self.list.blockSignals(True)
            self.list.setCurrentRow(t.number-1)
            self.selected=t.number
            self.list.blockSignals(False)
            self.select(t.number-1)
            self.status.setText(f'Lecture {t.number}   ·   {a.NAMES[job["role"]]}   ·   {job["model"]}   ·   {price.dollars(self.course.spent)} project total')
            self.course.reserve(t,job,self.limit.value())
            self.start(job,(t,job))
        except (ValueError,KeyError,OSError) as exc:
            self.active_scope=None
            self.refresh()
            self.status.setText(str(exc))

    def start(self,data,task=None):
        self.task=task
        p=self.proc=QProcess(self)
        self.controls()
        cloud_environment(p,self.host,a.provider(task[1]["model"]) if task else None)
        self.output=b""
        def read():
            self.output+=bytes(p.readAllStandardOutput())
            while b"\n" in self.output and not task:
                line,self.output=self.output.split(b"\n",1)
                try:
                    obj=json.loads(line)
                except ValueError:
                    continue
                if "completed" in obj:
                    self.status.setText(f'Exported {obj["completed"]} of {len(self.course.teams)} lectures')
                else:
                    self.output=line+b"\n"+self.output
                    break
        p.readyReadStandardOutput.connect(read)
        p.readyReadStandardError.connect(lambda:p.readAllStandardError())
        def finish(*args):
            if self.proc!=p:
                return
            read()
            self.proc=None
            p.deleteLater()
            try:
                reply=json.loads(self.output)
                if task:
                    self.course.record(*task,reply)
                    self.update_view()
                    self.advance()
                else:
                    if "error" in reply:
                        raise ValueError(reply["error"])
                    self.refresh()
                    self.status.setText("Exported slides, batch QA, knowledge index, study materials, Moodle XML and IMS course. Choose Produce videos for narration.")
            except (ValueError,OSError,KeyError,TypeError,IndexError) as exc:
                if task:
                    self.course.abandon(task[1])
                self.refresh()
                self.status.setText("Paused · "+str(exc)[:240]+" · Completed work is saved.")
        p.finished.connect(finish)
        p.errorOccurred.connect(lambda code:finish() if code==QProcess.FailedToStart else None)
        p.start(sys.executable,["-m","b2s_agents" if task else "b2s_batch"])
        p.write(a.encode(data).encode())
        p.closeWriteChannel()

    def stop(self):
        if self.proc:
            p,self.proc=self.proc,None
            if self.task:
                self.course.abandon(self.task[1])
            p.kill()
            if p.waitForFinished(2000) or p.state()==QProcess.NotRunning:
                p.deleteLater()
            else:
                p.finished.connect(p.deleteLater)
            self.active_scope=None
            self.pause_requested=False
            self.refresh()
            self.status.setText("Stopped. Resume from the first unfinished step. An in-flight request may be billed; its estimate remains reserved.")

    def reject(self):
        if not self.proc:
            super().reject()

    def release(self):
        if QMessageBox.question(self,"Approve course export",f"{sum(map(len,self.flags.values()))} review items. Export all lectures with one design, quizzes, flashcards and speaker notes?")!=QMessageBox.Yes:
            return
        design=self.host.design()
        self.status.setText("Exporting the reviewed course…")
        self.start(dict(root=str(self.host.root),source=self.host.data["source"],revision=self.course.plan["revision"],
                        snapshot=self.course.snapshot(),theme=design.theme,mode=design.mode,brand=design.brand,
                        logo=b64encode(design.logo).decode()))

    def open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.destination)))

    def videos(self):
        from b2s_video import course_items,open_queue
        folder=self.destination
        items=course_items(folder,a.draft.load(folder/"course.json"))
        active=getattr(self.host,"video_queue",None)
        if active and active.proc:
            self.status.setText("Finish the current video queue before starting another.")
            return
        if active:
            active.close()
        if not self.embedded:
            self.accept()
        queue=open_queue(self.host,items,folder/"videos")
        queue.bundle_folder=folder
