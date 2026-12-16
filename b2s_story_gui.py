"""Preview all four attention scenes before committing a single editor action."""
from PySide6.QtWidgets import QDialog, QVBoxLayout, QPlainTextEdit
from PySide6.QtGui import QPixmap
from b2s_gui import box, label, button
from b2s_studio import Canvas
from b2s_story import STEPS, EXAMPLE, compute
from b2s_science import template
from b2s_evidence import assign


def sequence(rows, values):
    if len(rows)!=4:
        raise ValueError("Choose a starting slide with three slides after it.")
    compute(values)
    result=[]
    for row,kind in zip(rows,STEPS):
        spec=dict(template(kind),values=values.copy())
        if row.get("science",{}).get("kind")==kind:
            spec["note"]=row["science"]["note"]
        result.append(assign(row,dict(science=spec)))
    return result


class Story(QDialog):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor=editor
        self.setWindowTitle("Visual story · Self-attention")
        self.setObjectName("base")
        self.resize(1310,770)
        self.start=editor.session.index
        rows=editor.session.rows
        spec=rows[self.start].get("science",{})
        kinds=list(STEPS)
        self.index=0
        if spec.get("kind") in STEPS:
            offset=kinds.index(spec["kind"])
            first=self.start-offset
            if first>=0 and [r.get("science",{}).get("kind") for r in rows[first:first+4]]==kinds:
                self.index=offset
                self.start=first
        self.rows=rows[self.start:self.start+4]
        layout=QVBoxLayout(self)
        layout.setContentsMargins(22,18,22,18)
        layout.setSpacing(14)
        top=box(layout,horizontal=True)
        top.addWidget(label("Visual story","heading"))
        top.addWidget(label("SELF-ATTENTION    /    4 SCENES","eyebrow"),1)
        top.addWidget(label("Book2Slides  3.0","badge"))
        body=box(layout,horizontal=True,stretch=1,gap=16)
        left=box(body,"card",pad=18,stretch=3)
        left.addWidget(label("SHARED INPUT","eyebrow"))
        left.addWidget(label("Tokens and scores","section"))
        left.addWidget(label("Enter 3–5 rows. Each needs a token, one scaled score per key and a scalar value. The last token is the focus.","muted",True))
        self.data=QPlainTextEdit()
        self.data.setStyleSheet("font: 15px 'DejaVu Sans Mono'; padding: 8px")
        self.data.setPlainText("\n".join(spec["values"] if spec.get("kind") in STEPS else EXAMPLE))
        self.data.setMaximumHeight(148)
        left.addWidget(self.data)
        left.addWidget(button("Load illustrative example",lambda:self.data.setPlainText("\n".join(EXAMPLE))))
        left.addSpacing(8)
        left.addWidget(label("CALCULATED LOCALLY","eyebrow"))
        self.result=label("","",True)
        left.addWidget(self.result)
        left.addStretch()
        left.addWidget(label("Verify the numbers against your source. Review the narration after editing inputs.","muted",True))
        right=box(body,stretch=8)
        tabs=box(right,horizontal=True,gap=8)
        self.tabs=[]
        for i,(name,_) in enumerate(STEPS.values()):
            tab=button(name,lambda i=i:self.show_step(i))
            self.tabs.append(tab)
            tabs.addWidget(tab,1)
        self.canvas=Canvas()
        right.addWidget(self.canvas,1)
        self.script=label("","muted",True)
        right.addWidget(self.script)
        bottom=box(layout,horizontal=True)
        self.status=label("","",True)
        bottom.addWidget(self.status,1)
        bottom.addWidget(button("Cancel",self.reject))
        self.apply=button("Replace four visuals",self.accept,"main")
        bottom.addWidget(self.apply)
        self.data.textChanged.connect(self.refresh)
        self.refresh()

    def show_step(self,index):
        self.index=index
        for i,b in enumerate(self.tabs):
            b.setObjectName("dark" if i==index else "")
            b.style().unpolish(b)
            b.style().polish(b)
        if self.edited:
            self.canvas.update_slide(self.previews[index],{})
            note=self.edited[index]["notes"]
            self.script.setText("Narration   ·   "+note[:220]+("…" if len(note)>220 else ""))

    def refresh(self):
        self.edited=[]
        try:
            values=self.data.toPlainText().strip().splitlines()
            rows=sequence(self.rows,values)
            names,_,_,_,weights,outputs=compute(values)
            self.previews=[self.editor.render(self.start+i,override=r) for i,r in enumerate(rows)]
            self.edited=rows
            winner=max(range(len(names)),key=weights[-1].__getitem__)
            self.result.setText(f"Query   ·   {names[-1]}\nStrongest key   ·   {names[winner]}   {weights[-1][winner]:.1%}\nOutput   ·   {outputs[-1]:.3f}")
            self.status.setText(f"Slides {self.start+1}–{self.start+4}   ·   Keeps slide text, speaker notes and citations.")
        except (ValueError,OSError) as exc:
            self.status.setText(str(exc))
            self.result.clear()
            self.script.clear()
            self.canvas.update_slide(QPixmap(),{})
        self.apply.setEnabled(bool(self.edited))
        self.show_step(self.index)
