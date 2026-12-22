"""Preview a lecture quality review and optional exact-content slide consolidation."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog,QVBoxLayout,QListWidget,QListWidgetItem,QPlainTextEdit,QCheckBox
from b2s_gui import box,label,button
from b2s_studio import Canvas
from b2s_optimize import candidates,review,apply,proposal

class Optimize(QDialog):
    def __init__(self,editor):
        super().__init__(editor)
        self.setWindowTitle("Preview and optimize lecture")
        self.setWindowFlags(Qt.Window)
        self.resize(1230,760)
        self.setObjectName("base")
        self.editor=editor
        self.rows=editor.session.rows
        self.chosen=set()
        self.plans=candidates(self.rows,editor.blocks,editor.visuals)
        # Only offer candidates that also render in the actual slide layout.
        for i,row in list(self.plans.items()):
            try:
                editor.render(i,override=row,count=len(self.rows)-1)
            except (ValueError,OSError):
                del self.plans[i]
        self.report=review(self.rows,editor.blocks,editor.wpm,editor.target_words)
        layout=QVBoxLayout(self)
        header=box(layout,horizontal=True)
        header.addWidget(label("Preview and optimize","heading"),1)
        self.count=label("","section"); header.addWidget(self.count)
        layout.addWidget(label("Local advisory checks · no API calls · speaker notes and citations are retained when merging.","muted",True))
        body=box(layout,horizontal=True,stretch=1,gap=12)
        left=box(body,"card",stretch=3,pad=10)
        left.addWidget(label("LECTURE SLIDES","eyebrow"))
        self.list=QListWidget(); left.addWidget(self.list,1)
        for i,row in enumerate(self.rows):
            item=QListWidgetItem()
            self.list.addItem(item)
            self.update_item(i)
        center=box(body,stretch=8)
        previews=box(center,horizontal=True,stretch=1,gap=10)
        original=box(previews,stretch=1)
        original.addWidget(label("CURRENT SLIDE","eyebrow"))
        self.before=Canvas(); original.addWidget(self.before,1)
        proposed=box(previews,stretch=1)
        self.caption=label("NEXT SLIDE / PROPOSAL","eyebrow"); proposed.addWidget(self.caption)
        self.after=Canvas(); proposed.addWidget(self.after,1)
        self.include=QCheckBox("Consolidate this slide with the next (keep all content and narration)")
        self.include.clicked.connect(self.toggle); center.addWidget(self.include)
        self.details=QPlainTextEdit(); self.details.setReadOnly(True)
        center.addWidget(self.details,1)
        bottom=box(layout,horizontal=True)
        self.status=label("Review flags are not a mathematical proof. Saved slides are unchanged until Save in the studio.","muted",True)
        bottom.addWidget(self.status,1)
        bottom.addWidget(button("Close",self.reject))
        self.confirm=button("Apply selected",self.commit,"main"); bottom.addWidget(self.confirm)
        self.list.currentRowChanged.connect(self.show_slide)
        self.list.setCurrentRow(editor.session.index)
        self.refresh()

    def update_item(self,i):
        n=len(self.report["slides"][i]["flags"])
        state="Selected merge" if i in self.chosen else ("Merge available" if i in self.plans else f"{n} review flags")
        self.list.item(i).setText(f"{i+1:02}  {self.rows[i]['title']}\n{state}")

    def refresh(self):
        self.count.setText(f"{len(self.rows)} → {len(self.rows)-len(self.chosen)} slides")
        self.confirm.setText(f"Apply selected ({len(self.chosen)})")
        self.confirm.setEnabled(bool(self.chosen))

    def show_slide(self,i):
        if i<0: return
        from PySide6.QtGui import QPixmap
        self.include.setChecked(i in self.chosen)
        self.include.setEnabled(i in self.plans and not ({i-1,i+1}&self.chosen))
        try:
            self.before.update_slide(self.editor.render(i),{})
            self.after.update_slide(self.editor.render(i,override=self.plans[i],count=len(self.rows)-1) if i in self.plans else QPixmap(),{})
        except (ValueError,OSError):
            self.before.update_slide(QPixmap(),{}); self.after.update_slide(QPixmap(),{})
        self.caption.setText("PROPOSED COMBINED SLIDE" if i in self.plans else "NO SAFE MERGE PROPOSED")
        flags=self.report["slides"][i]["flags"]
        lines=[f"{f['kind']} · {f['message']}" for f in flags] or ["No local flags detected. Verify content against the source."]
        if i in self.plans:
            lines += ["",f"Combines slides {i+1} and {i+2}.","All unique body lines and both spoken scripts retained.","Combined narration:",self.plans[i]["notes"]]
        self.details.setPlainText("\n".join(lines))

    def toggle(self,checked):
        i=self.list.currentRow()
        if checked:
            try:
                proposal(self.rows,self.chosen|{i})
                self.chosen.add(i)
            except ValueError as exc:
                self.status.setText(str(exc))
        else:
            self.chosen.discard(i)
        self.update_item(i); self.show_slide(i); self.refresh()

    def commit(self):
        try:
            rows = proposal(self.rows,self.chosen)
            for i,row in enumerate(rows):
                self.editor.render(i,override=row,count=len(rows))
            apply(self.editor.session,self.chosen,self.editor.blocks,self.editor.visuals)
        except (OSError,ValueError) as exc:
            self.status.setText(str(exc)); return
        self.accept()
