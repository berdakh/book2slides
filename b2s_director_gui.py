"""Read-only narration and style review for the published video queue."""
import hashlib
import json
from pathlib import Path
from pptx import Presentation
from PySide6.QtWidgets import QCheckBox,QDialog,QVBoxLayout,QListWidget,QTextBrowser
from html import escape
from b2s_gui import box,button,label,Preview
from b2s_director import report,lines_of
from b2s_evidence import arithmetic


def timing_for(file,output):
    """Display cue times only for the exact exported deck that was rendered."""
    if not output:
        return []
    try:
        output=Path(output)
        handoff=json.loads((output/"handoff.json").read_text())
        raw=(output/"director.json").read_bytes()
        if (hashlib.sha256(raw).hexdigest()!=handoff["files"]["director.json"] or
                hashlib.sha256(file.read_bytes()).hexdigest()!=handoff.get("deck_sha256")):
            return []
        return json.loads(raw)
    except (OSError,KeyError,TypeError,ValueError):
        return []


def review(items,results=None):
    styles=set()
    unknown=0
    rows=[]
    for number,item in enumerate(items,1):
        file=Path(item["path"])
        try:
            design=json.loads(file.with_name("design.json").read_text(encoding="utf8"))
            styles.add(tuple(design.get(k) for k in ("theme","mode","brand","logo_sha256")))
        except (OSError,ValueError,TypeError,AttributeError):
            unknown+=1
        times=timing_for(file,(results or {}).get(number-1))
        deck=Presentation(str(file))
        for index,page in enumerate(deck.slides,1):
            notes=page.notes_slide.notes_text_frame.text if page.has_notes_slide else ""
            title=next((s.text for s in page.shapes if s.name=="Title" and s.has_text_frame),f"Slide {index}")
            info=report(page,notes)
            if index<=len(times):
                info["timing"]=times[index-1]
            if not notes.strip():
                info["issues"].append("Add speaker notes before rendering.")
            for shape in page.shapes:
                if shape.name=="Formula" and shape.has_text_frame:
                    status=arithmetic(shape.text)
                    if status.startswith("Check"):
                        info["issues"].append(status)
                    info["equation"]=status
            rows.append(dict(info,lecture=number,index=index,title=title,notes=notes,
                             preview=file.parent/"preview"/f"{index:03}.png"))
    summary="Mixed styles · check theme, mode and branding" if len(styles)>1 else (
        "Some design files unavailable" if unknown else "Consistent theme and branding")
    return rows,summary


class Director(QDialog):
    def __init__(self,video):
        super().__init__(video)
        self.setObjectName("base")
        self.setWindowTitle("Lecture Director")
        self.resize(1340,825)
        self.rows,style=review(video.items,video.results)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(20,18,20,18)
        layout.setSpacing(14)
        top=box(layout,horizontal=True)
        top.addWidget(label("Lecture Director","heading"))
        top.addWidget(label("BOOK2SLIDES   /   2.8","eyebrow"),1)
        top.addWidget(label(style,"badge"))
        main=box(layout,horizontal=True,stretch=1)
        left=box(main,"card",pad=14,stretch=4)
        left.addWidget(label("COURSE    /    SLIDE REVIEW","eyebrow"))
        self.list=QListWidget()
        self.list.setStyleSheet("QListWidget{border:0} QListWidget::item{padding:12px 4px} QListWidget::item:selected{background:#dcf5ec;color:#00675e}")
        for r in self.rows:
            self.list.addItem(f'{r["lecture"]:02}.{r["index"]:02}   {r["title"][:33]}'+("   !" if r["issues"] else ""))
        left.addWidget(self.list,1)
        left.addWidget(label("PRODUCTION SETTINGS","eyebrow"))
        self.enabled=QCheckBox("Direct timing and equation reveals")
        self.think=QCheckBox("Pause after a question")
        self.zoom=QCheckBox("Focus on figures and equations")
        for field,key in ((self.enabled,"director"),(self.think,"think"),(self.zoom,"cinema")):
            field.setChecked(video.direction[key])
            left.addWidget(field)
        self.enabled.toggled.connect(self.dependencies)
        self.dependencies(self.enabled.isChecked())
        left.addWidget(label("The first supported English question gets a 0.8 second pause. Explicit pause cues take priority.","muted",True))
        right=box(main,"card",pad=14,stretch=9,gap=8)
        self.summary=label("","section",True)
        right.addWidget(self.summary)
        self.preview=Preview()
        right.addWidget(self.preview,5)
        self.check=label("","eyebrow",True)
        right.addWidget(self.check)
        self.script=QTextBrowser()
        self.script.setStyleSheet("border:0; background:#f5f8fa; padding:6px")
        right.addWidget(self.script,3)
        foot=box(layout,horizontal=True)
        flags=sum(bool(row['issues']) for row in self.rows)
        foot.addWidget(label(f"{len(video.items)} lectures   ·   {len(self.rows)} slides   ·   {flags} flagged   ·   Number checks cover supported phrases only.","muted",True),1)
        foot.addWidget(button("Cancel",self.reject))
        foot.addWidget(button("Apply to queue",self.accept,"main"))
        self.list.currentRowChanged.connect(self.select)
        self.list.setCurrentRow(next((j for j,r in enumerate(self.rows) if r["lecture"]==video.queue.currentRow()+1),0))

    def dependencies(self,on):
        self.think.setEnabled(on)
        self.zoom.setEnabled(on)

    def options(self):
        return dict(director=self.enabled.isChecked(),think=self.think.isChecked(),cinema=self.zoom.isChecked())

    def select(self,i):
        if i<0:
            return
        r=self.rows[i]
        self.preview.display(r["preview"],r["title"])
        count=r["steps"]
        action=f"{count} animation steps" if count else "Equation reveal" if r["kind"] in ("Formula","Equation") else "Visual overview"
        def counted(n,word):
            return f"{n} {word}"+("" if n==1 else "s")
        timing=r.get("timing",{})
        starts=timing.get("sentence_frames",[])
        steps=timing.get("step_frames",[])[:-1]
        reveals=timing.get("reveal_frames",[])
        self.summary.setText("    ·    ".join([action,counted(r["sentences"],"sentence"),
                             counted(r["questions"],"question")]+([f'{timing["frames"]/30:.1f} s'] if timing else [])))
        computed="     /     ".join(f"{k.upper()}  {v:.4g}" for k,v in r["expected"].items())
        self.check.setText("   ·   ".join(r["issues"]) or computed or r.get("equation","NARRATION    /    SENTENCE ORDER"))
        self.check.setStyleSheet("color:#a84221" if r["issues"] else "")
        content=[]
        for n,s in enumerate(lines_of(r["notes"]),1):
            tag="    QUESTION" if s.endswith("?") else ""
            marker=f"{n:02}"
            if len(starts)==r["sentences"]:
                frame=starts[n-1]
                marker=f"{frame/30:05.2f} s"
                if frame in steps:
                    tag+=f"   STEP {steps.index(frame)+1}"
                if frame in reveals:
                    tag+="   REVEAL"
            content.append(f'<p><b style="color:#00746c">{marker}{tag}</b> &nbsp; {escape(s)}</p>')
        self.script.setHtml("".join(content))
