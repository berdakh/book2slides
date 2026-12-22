"""Lecture-level preferences and per-slide narration review."""
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QComboBox, QSpinBox, QCheckBox,
                               QListWidget, QPlainTextEdit, QMessageBox)
from PySide6.QtCore import Qt
from b2s_gui import box, label, button
from b2s_lesson import quality, report, clock, budget, DENSITIES, slide_range


class Brief(QDialog):
    def __init__(self,studio):
        super().__init__(studio)
        self.team=studio.team
        self.setObjectName("base")
        self.setWindowTitle("Teaching brief")
        self.resize(840,570)
        outer=QVBoxLayout(self)
        header=box(outer,"header",True,18)
        header.addWidget(label("Teaching brief","mast"),1)
        header.addWidget(label("AGENT STUDIO    /    2.1","light"))
        main=box(outer,horizontal=True,stretch=1)
        left=box(main,"card",pad=18,stretch=6)
        right=box(main,"card",pad=18,stretch=5)
        left.addWidget(label("LECTURE SETTINGS","eyebrow"))
        self.controls={}
        for key,title,keys in [("level","Academic level",quality.LEVELS),("style","Teaching style",quality.STYLES),("density","Slide density",DENSITIES)]:
            row=box(left,horizontal=True)
            row.addWidget(label(title),1)
            selector=self.controls[key]=QComboBox()
            for k in keys:
                selector.addItem("Approved audience" if k=="audience" else k.title(),k)
            selector.setCurrentIndex(selector.findData(self.team.brief[key]))
            row.addWidget(selector)
        self.slides=QComboBox()
        self.slides.addItem("Automatic",0)
        for i in range(2,11):
            self.slides.addItem(str(i),i)
        self.slides.setCurrentIndex(self.slides.findData(self.team.brief["slides"]))
        self.controls["slides"]=self.slides
        self.slides.currentIndexChanged.connect(self.update_budget)
        self.controls["density"].currentIndexChanged.connect(self.update_budget)
        for key,title,control in [("slides","Slide target",self.slides),("minutes","Speaking time",QSpinBox()),
                                  ("wpm","Speaking pace",QSpinBox())]:
            row=box(left,horizontal=True)
            row.addWidget(label(title),1)
            if key!="slides":
                self.controls[key]=control
                control.setRange(*( (0,20) if key=="minutes" else (60,200) ))
                control.setSuffix(" min" if key=="minutes" else " wpm")
                if key=="minutes":
                    control.setSpecialValueText("Automatic")
                control.setValue(self.team.brief[key])
                control.valueChanged.connect(self.update_budget)
            row.addWidget(control)
        for key,text in [("worked_example","Add an intuitive example where helpful"),
                         ("questions","Ask opening and comprehension questions")]:
            check=self.controls[key]=QCheckBox(text)
            check.setChecked(self.team.brief[key])
            left.addWidget(check)
        left.addStretch()
        self.budget=label("","badge",True)
        left.addWidget(self.budget)
        self.update_budget()
        right.addWidget(label("APPROVED LECTURE","eyebrow"))
        right.addWidget(label(self.team.lesson["title"],"section",True))
        right.addWidget(label(self.team.plan["audience"],"muted",True))
        right.addWidget(label("Learning objectives","section"))
        view=QPlainTextEdit("\n\n".join(f"{i}. {o}" for i,o in enumerate(self.team.lesson["objectives"],1)))
        view.setReadOnly(True)
        right.addWidget(view,1)
        right.addWidget(label("All six agents receive this brief. Targets guide generation. The narration desk shows the actual word counts.","muted",True))
        buttons=box(outer,horizontal=True,pad=5)
        if (self.team.folder/"previous-brief.json").exists():
            buttons.addWidget(button("Restore previous draft",self.restore))
        buttons.addStretch()
        buttons.addWidget(button("Cancel",self.reject))
        buttons.addWidget(button("Save brief",self.commit,"main"))

    def restore(self):
        if QMessageBox.question(self,"Restore this lecture?",
                "Swap the current brief, agent outputs and canvas with the previous draft?",
                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
            self.team.restore_brief()
            self.accept()

    def update_budget(self):
        minutes=self.controls["minutes"].value()
        wpm=self.controls["wpm"].value()
        slides=self.slides.currentData()
        lo,hi,_=slide_range({"slides":slides,"density":self.controls["density"].currentData()})
        words=budget(minutes,wpm,self.team.lesson["estimated_seconds"],slides or 6)
        hint=f" · {lo}–{hi} slides" if lo!=hi else f" · {hi} slides"
        self.budget.setText(f"{clock(round(words*60/wpm))} speaking time   ·   {words:,} target words"+hint)

    def commit(self):
        values={k:c.currentData() if isinstance(c,QComboBox) else c.value() if isinstance(c,QSpinBox)
                else c.isChecked() for k,c in self.controls.items()}
        if self.team.results and values!=self.team.brief:
            if QMessageBox.question(self,"Start a new draft?",
                "Changing the brief archives this lecture’s current agent outputs and canvas edits, then clears the active draft. Existing exported files stay intact. Continue?",
                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
                return
        self.team.set_brief(values)
        self.accept()


class Narration(QDialog):
    def __init__(self,studio):
        super().__init__(studio)
        self.team=studio.team
        self.rows=self.team.scripts()
        self.original=[r["notes"] for r in self.rows]
        self.setWindowTitle("Narration desk")
        self.setObjectName("base")
        self.resize(1200,740)
        outer=QVBoxLayout(self)
        outer.setContentsMargins(14,14,14,14)
        top=box(outer,"header",True,18)
        top.addWidget(label("Narration desk","mast"))
        top.addWidget(label(self.team.lesson["title"][:46],"light"),1)
        self.total=label("","badge")
        top.addWidget(self.total)
        main=box(outer,horizontal=True,stretch=1)
        left=box(main,"card",pad=15,stretch=3)
        left.addWidget(label("SLIDE ORDER","eyebrow"))
        self.list=QListWidget()
        self.list.setWordWrap(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        left.addWidget(self.list,1)
        self.alignment=label("","muted",True)
        left.addWidget(self.alignment)
        center=box(main,"card",pad=18,stretch=5)
        self.stage=label("","eyebrow")
        center.addWidget(self.stage)
        self.title=label("","heading",True)
        self.body=label("","muted",True)
        center.addWidget(self.title)
        center.addWidget(self.body)
        center.addSpacing(6)
        center.addWidget(label("PowerPoint speaker notes","section"))
        self.text=QPlainTextEdit()
        self.text.setStyleSheet("font-size:17px;padding:12px")
        center.addWidget(self.text,1)
        self.timing=label("","badge",True)
        center.addWidget(self.timing)
        self.pace=label("","muted",True)
        center.addWidget(self.pace)
        self.coach=label("","muted",True)
        center.addWidget(self.coach)
        right=box(main,"card",pad=16,stretch=3)
        right.addWidget(label("LEARNING OBJECTIVES","eyebrow"))
        self.objectives=QPlainTextEdit()
        self.objectives.setReadOnly(True)
        right.addWidget(self.objectives,2)
        right.addWidget(label("CITED PASSAGES","eyebrow"))
        self.citations=QPlainTextEdit()
        self.citations.setReadOnly(True)
        right.addWidget(self.citations,3)
        bottom=box(outer,horizontal=True,pad=5)
        self.status=label("Edits stay local. Save changes and rerun the reviewer before export.","muted",True)
        bottom.addWidget(self.status,1)
        bottom.addWidget(button("Cancel",self.reject))
        bottom.addWidget(button("Save notes",self.commit,"main"))
        for _ in self.rows:
            self.list.addItem("")
        self.list.currentRowChanged.connect(self.select)
        self.text.textChanged.connect(self.change)
        self.list.setCurrentRow(0)

    def select(self,i):
        if i<0:
            return
        row=self.rows[i]
        self.title.setText(row["title"])
        self.body.setText(row["body"])
        self.text.blockSignals(True)
        self.text.setPlainText(row["notes"])
        self.text.setReadOnly(row["locked"])
        self.text.blockSignals(False)
        blocks=[self.team.blocks[k] for k in row["source_ids"]]
        self.citations.setPlainText("\n\n".join(
            f'{b["file"]}  ·  {"page" if b["file"].lower().endswith(".pdf") else "line"} {b["start"]}\n{b["text"]}'
            for b in blocks))
        self.change()

    def change(self):
        i=self.list.currentRow()
        self.rows[i]["notes"]=self.text.toPlainText()
        data=report(self.team,self.rows)
        self.total.setText(f'{clock(data["seconds"])} estimated   ·   {data["words"]:,} words   ·   {data["wpm"]} wpm')
        for n,s in enumerate(data["slides"]):
            self.list.item(n).setText(f'{n+1:02}    {s["title"]}\n         {clock(s["seconds"])}   ·   {s["words"]} words')
        info=data["slides"][i]
        self.stage.setText(f'SLIDE   {i+1:02}    /    {info["purpose"].upper()}')
        self.timing.setText(f'{clock(info["seconds"])} estimated   ·   {info["words"]} words   ·   Target {info["target"]}')
        hint=next(quality.read_aloud(self.rows[i]["notes"],self.rows[i]["body"]),None)
        if not hint and info["short"]:
            hint=("Narration","Expand the reasoning or add a short intuitive example.")
        self.coach.setText("Read aloud  ·  "+hint[1] if hint else "")
        self.coach.setVisible(bool(hint))
        delta=info["words"]-info["target"]
        self.pace.setText("Locked in the slide canvas." if self.rows[i]["locked"] else
            "Within the timing target." if abs(delta)<=max(2,info["target"]*.2) else
            f'{abs(delta)} words {"above" if delta>0 else "below"} the target. Check pacing.')
        self.objectives.setPlainText("\n\n".join(
            f'{j}. {o["objective"]}\nSlides · '+(", ".join(map(str,o["slides"])) or "Check alignment")
            for j,o in enumerate(data["coverage"],1)))
        covered=sum(bool(o["slides"]) for o in data["coverage"])
        self.alignment.setText(f'{covered} of {len(data["coverage"])} objectives mapped\n{data["target"]:,} target words overall')

    def commit(self):
        try:
            self.team.save_scripts([r["notes"].strip() for r in self.rows])
        except (ValueError,OSError) as exc:
            self.status.setText(str(exc))
            return
        self.accept()

    def reject(self):
        if self.original!=[r["notes"] for r in self.rows] and QMessageBox.question(
                self,"Discard changes?","Discard unsaved narration edits?")!=QMessageBox.Yes:
            return
        super().reject()
