"""Interactive lecture workflow and review canvas."""
from html import escape
import json
import sys
from PySide6.QtCore import Qt,QRectF,QPointF,QProcess,QUrl
from PySide6.QtGui import QColor,QPainter,QPen,QPainterPath,QFont,QDesktopServices
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QWidget,QMessageBox,QPlainTextEdit,QLabel,
    QComboBox,QLineEdit,QTextBrowser,QTabWidget,QProgressBar,QDoubleSpinBox)
import b2s_agents as a
from b2s_agents import ROLES,NAMES,DEPS,price,claude,encode
from b2s_gui import label,button,box,logo,cloud_environment

COLORS=["#007d71","#2964c4","#8054bc","#b25529","#087994","#506080"]
DETAILS=["Plan the lesson","Build the deck","Write speaker notes","Draw diagrams","Quiz & flashcards","Check the package"]
POSITIONS=[(12,185),(254,185),(496,15),(496,185),(496,355),(738,185)]
STYLE="""
QTabWidget::pane {border:0;background:white}
QTabBar::tab {padding:10px 9px;color:#62748b;border-bottom:2px solid #e6edf4;font-size:13px}
QTabBar::tab:selected {color:#00746c;border-bottom:2px solid #00746c;font-weight:bold}
QTextBrowser {border:0;background:white;font-size:14px}
#mast {color:white;font-size:20px;font-weight:700}
#light {color:#bde9e1;font-size:13px}
#summary {font-size:19px;font-weight:700}
#base QPushButton {padding:8px 11px}
"""


class Map(QWidget):
    def __init__(self,studio):
        super().__init__()
        self.host=studio
        self.setMinimumSize(490,300)
        self.setMouseTracking(True)
        self.rects={}

    def mouseMoveEvent(self,e):
        self.setCursor(Qt.PointingHandCursor if any(r.contains(e.position()) for r in self.rects.values()) else Qt.ArrowCursor)

    def mousePressEvent(self,e):
        if not self.host.proc:
            for key,rect in self.rects.items():
                if rect.contains(e.position()):
                    self.host.select(key)

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(),"#f3f7fa")
        p.setPen(QPen(QColor("#d6e1e9"),1.6))
        for x in range(10,self.width(),20):
            for y in range(10,self.height(),20):
                p.drawPoint(x,y)
        ratio=min(self.width()/944,self.height()/520)
        p.translate((self.width()-944*ratio)/2,(self.height()-520*ratio)/2)
        p.scale(ratio,ratio)
        h=self.host
        self.rects={}
        def text(x,y,value,size,color,bold=False):
            f=QFont("DejaVu Sans")
            f.setPixelSize(size)
            f.setBold(bold)
            p.setFont(f)
            p.setPen(QColor(color))
            p.drawText(QPointF(x,y),p.fontMetrics().elidedText(value,Qt.ElideRight,168))
        for i,j in [(0,1),(1,2),(1,3),(1,4),(2,5),(3,5),(4,5)]:
            x,y=POSITIONS[i]
            u,v=POSITIONS[j]
            path=QPainterPath(QPointF(x+194,y+74))
            path.cubicTo(x+229,y+74,u-35,v+74,u,v+74)
            p.setPen(QPen(QColor("#44a997" if ROLES[i] in h.team.results else "#b2c2d3"),3))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
        for i,key in enumerate(ROLES):
            x,y=POSITIONS[i]
            rect=QRectF(x,y,194,148)
            self.rects[key]=p.transform().mapRect(rect)
            selected=h.role==key
            tint=COLORS[i]
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#dae4ec"))
            p.drawRoundedRect(rect.translated(0,4),14,14)
            p.setPen(QPen(QColor(tint if selected else "#cad7e3"),3 if selected else 1))
            p.setBrush(QColor("white"))
            p.drawRoundedRect(rect,14,14)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(tint))
            p.drawRoundedRect(QRectF(x+14,y+14,35,29),8,8)
            text(x+21,y+34,f"{i+1:02}",15,"white",True)
            status=h.status_for(key)
            color={"Done":"#007a65","Running":"#2763b7","Check":"#b74b17","Failed":"#aa3040"}.get(status,"#61728a")
            text(x+108,y+34,status,15,color,True)
            text(x+14,y+70,NAMES[key],18,"#142f48",True)
            text(x+14,y+94,DETAILS[i],15,"#597187")
            p.setPen(QColor("#e4eaf0"))
            p.drawLine(x+14,y+107,x+180,y+107)
            model=h.team.route(key)["model"]
            text(x+14,y+132,model.split("/")[-1],15,tint,True)
        p.end()


def formatted(role,value):
    parts=[]
    def item(title,body):
        parts.append('<p style="color:#06746c;font-weight:bold">'+escape(str(title))+'</p><p>'+
                     escape(str(body)).replace("\n","<br>")+'</p>')
    if role=="curriculum":
        item("Opening question",value["hook"])
        item("Objectives","\n".join(value["objectives"]))
        item("Teaching sequence","\n".join(value["sequence"]))
        item("Misconception",value["misconception"])
    elif role=="notes":
        for i,note in enumerate(value["notes"],1):
            item(f"Slide {i:02}  /  Speaker notes",note)
    elif role=="slides":
        for i,row in enumerate(value["slides"],1):
            item(f'{i:02}   {row["title"]}',row["body"])
    elif role=="visuals":
        for d in value["diagrams"]:
            if d["kind"]=="equation":
                item(f'Slide {d["slide"]}  /  AI equation',d["expression"]+"\n"+d["note"])
                continue
            if d["kind"]=="asset":
                item(f'Slide {d["slide"]}  /  Cited visual',d["ref"])
                continue
            item(f'Slide {d["slide"]}  /  {d["kind"]}'," → ".join(d["values"])+"\n"+d["note"])
    elif role=="practice":
        for i,q in enumerate(value["questions"],1):
            item(f'Question {i}   /   {q["question"]}',"\n".join(
                ("✓  " if j==q["answer"] else "    ")+c for j,c in enumerate(q["choices"],1))+"\n\n"+q["explanation"])
        for i,c in enumerate(value["cards"],1):
            item(f'Card {i}   /   {c["front"]}',c["back"])
        item("Study guide",value["guide"])
    else:
        item("Review summary",value["summary"])
        for issue in value["issues"]:
            item(NAMES[issue["agent"]],issue["problem"]+"\n"+issue["fix"])
    return "".join(parts)


class Studio(QDialog):
    def __init__(self,parent,approved,index=0, *, course_managed=False):
        super().__init__(parent)
        self.host=parent
        self.course_managed=course_managed
        self.plan=approved
        self.setWindowTitle("Book2Slides 3.0 · Agent Studio")
        self.setObjectName("base")
        self.setStyleSheet(STYLE)
        self.resize(1390,835)
        self.proc=None
        self.role="curriculum"
        self.queue=[]
        layout=QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(0)
        head=box(layout,"header",True,16)
        mark=QLabel()
        mark.setPixmap(logo().scaled(34,34,Qt.KeepAspectRatio,Qt.SmoothTransformation))
        head.addWidget(mark)
        head.addWidget(label("Agent Studio","mast"))
        head.addWidget(label("BOOK2SLIDES   /   3.0","light"),1)
        self.lesson=QComboBox()
        self.lesson.setMinimumContentsLength(22)
        self.lesson.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        for i,l in enumerate(approved["lessons"],1):
            self.lesson.addItem(f'{i:02}   {l["title"]}')
        self.lesson.setCurrentIndex(index)
        head.addWidget(self.lesson,2)
        head.addStretch()
        head.addWidget(button("Back to project",self.reject,"dark"))
        main=box(layout,horizontal=True,pad=16,stretch=1)
        left=box(main,"card",pad=15,stretch=7)
        row=box(left,horizontal=True)
        row.addWidget(label("Workflow canvas","heading"),1)
        self.count=label("","badge")
        row.addWidget(self.count)
        self.brief=button("Teaching brief",self.preferences)
        self.scripts=button("Narration desk",self.narration)
        row.addWidget(self.brief)
        row.addWidget(self.scripts)
        self.description=label("","muted",True)
        left.addWidget(self.description)
        self.graph=Map(self)
        left.addWidget(self.graph,1)
        self.progress=QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setRange(0,len(ROLES))
        left.addWidget(self.progress)
        self.notice=label("","muted",True)
        left.addWidget(self.notice)
        actions=box(left,horizontal=True,gap=7)
        self.run=button("Run team",lambda:self.start(False),"main")
        self.stop=button("Stop",self.cancel)
        self.canvas=button("Slide canvas",self.editor)
        self.export=button("Export package",self.publish)
        self.video=button("Create video",lambda:self.publish(True),"main")
        actions.addWidget(self.run)
        actions.addWidget(self.stop)
        actions.addStretch()
        actions.addWidget(self.canvas)
        actions.addWidget(self.export)
        actions.addWidget(self.video)
        right=box(main,"card",pad=16,stretch=3)
        self.tag=label("","eyebrow")
        self.title=label("","summary")
        right.addWidget(self.tag)
        right.addWidget(self.title)
        self.tabs=QTabWidget()
        right.addWidget(self.tabs,1)
        self.output=QTextBrowser()
        self.output.setOpenLinks(False)
        self.tabs.addTab(self.output,"Output")
        settings=QWidget()
        config=QVBoxLayout(settings)
        config.setContentsMargins(5,5,5,5)
        config.setSpacing(7)
        self.tabs.addTab(settings,"Settings")
        config.addWidget(label("API provider"))
        self.api=QComboBox()
        self.api.addItems(["OpenAI","Claude"])
        config.addWidget(self.api)
        self.model=QLineEdit()
        config.addWidget(self.model)
        self.api.currentIndexChanged.connect(lambda i:self.model.setText(claude.DEFAULT if i else "gpt-4o-mini"))
        config.addWidget(label("Additional instructions"))
        self.instructions=QPlainTextEdit()
        self.instructions.setPlaceholderText("Example: Use a worked example before the formula.")
        config.addWidget(self.instructions,1)
        config.addWidget(button("Save agent settings",lambda:self.configure(False)))
        config.addWidget(button("Use this model for all six",lambda:self.configure(True)))
        config.addWidget(label("Estimated spend limit per run · USD","muted",True))
        self.limit=QDoubleSpinBox()
        self.limit.setRange(0,10000)
        self.limit.setDecimals(2)
        self.limit.setSpecialValueText("No limit")
        config.addWidget(self.limit)
        self.log=QTextBrowser()
        self.tabs.addTab(self.log,"Activity")
        self.revisions=QComboBox()
        self.revisions.setMinimumContentsLength(15)
        self.revisions.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.revisions.activated.connect(self.revise)
        right.addWidget(self.revisions)
        self.cost=label("","muted",True)
        right.addWidget(self.cost)
        buttons=box(right,horizontal=True,gap=6)
        self.edit=button("Edit output",self.repair)
        self.single=button("Run agent",lambda:self.start(True),"main")
        buttons.addWidget(self.edit,1)
        buttons.addWidget(self.single,1)
        self.lesson.currentIndexChanged.connect(self.open_lesson)
        self.open_lesson(index)

    def revise(self,index):
        role=self.revisions.itemData(index)
        if role:
            self.select(role)
            self.notice.setText("Reviewer feedback is included in the next call. Select Run again to preview.")

    def open_lesson(self,index):
        self.team=a.Team(self.host.root,self.plan,index+1)
        repaired=self.team.repair_saved()
        if not self.team.state["routes"] and not self.team.results:
            prefer_claude=(self.host.stage==2 and self.host.provider.currentData()=="claude") or (
                self.host.keys.get(claude.KEY) and not self.host.keys.get(a.OPENAI))
            if prefer_claude:
                for role in ROLES:
                    self.team.state["routes"][role]=dict(model=claude.PREFIX+claude.DEFAULT,instruction="")
        self.description.setText(self.team.lesson["title"]+"    /    "+str(len(self.team.source))+" passages    /    "+self.plan["audience"])
        self.limit.setValue(self.team.state.get("limit",0))
        self.notice.setText(f"Automatically repaired {len(repaired)} saved stage(s). No additional API calls." if repaired else "Select an agent to inspect its work or change its model in Settings.")
        self.select(next((k for k in ROLES if k not in self.team.results),"review"))

    def status_for(self,k):
        if self.proc and not self.exporting and self.role==k:
            return "Running"
        if "failed_"+k in self.team.state:
            return "Failed"
        if k in self.team.results:
            return "Check" if k=="review" and self.team.results[k]["issues"] else "Done"
        return "Ready" if all(d in self.team.results for d in DEPS[k]) else "Waiting"

    def select(self,role):
        self.role=role
        self.tabs.setCurrentIndex(0)
        route=self.team.route(role)
        self.api.setCurrentIndex(int(claude.active(route["model"])))
        self.model.setText(route["model"].split("/")[-1])
        self.instructions.setPlainText(route["instruction"])
        self.refresh()

    def refresh(self):
        team,r=self.team,self.role
        results=team.results
        working=bool(self.proc)
        self.tag.setText(f"AGENT   {ROLES.index(r)+1:02}    /    "+self.status_for(r).upper()+(" · AUTO-REPAIRED" if team.repair_notice(r) else ""))
        self.title.setText(NAMES[r])
        self.count.setText(f"{len(results)} of 6 complete")
        self.progress.setValue(len(results))
        self.graph.update()
        error=team.state.get("failed_"+r)
        if error:
            self.output.setPlainText(error["reason"]+"\n\nUse Edit output to correct the saved response or run the agent again. Prior completed work is preserved.")
        elif r in results:
            if "edited" in team.state and r in ("slides","notes","visuals"):
                edited=team.state["edited"]
                summary=a.teaching.visual_summary(edited)+"\n\n" if r=="visuals" else ""
                self.output.setPlainText(summary+"Slide canvas edits are active. Export and review use the saved canvas.\n\n"+
                    "\n\n".join(str(i)+"  ·  "+row["title"]+"\n"+(
                        row["notes"] if r=="notes" else row["body"] if r=="slides" else
                        encode(row.get("science") or row.get("equation_edit") or row.get("visual") or "Text only"))
                        for i,row in enumerate(edited,1)))
            elif r=="visuals":
                choices=team.visual_options(results["slides"]["slides"])
                desc=[]
                for diagram in results[r]["diagrams"]:
                    item=choices.get(diagram.get("ref"))
                    if diagram["kind"]=="equation":
                        desc.append(f'Slide {diagram["slide"]}  /  AI equation · verify against source\n'+diagram["expression"]+"\n"+diagram["note"])
                    elif item:
                        desc.append(f'Slide {item["slide"]}  /  {item["kind"]}\n{item["detail"]}\n{item["check"]}')
                    else:
                        desc.append(f'Slide {diagram["slide"]}  /  {diagram["kind"]}\n'+" → ".join(diagram["values"])+"\n"+diagram["note"])
                summary=a.teaching.visual_summary(team.scripts())
                self.output.setPlainText("\n\n".join([summary,*desc]))
            else:
                self.output.setHtml(formatted(r,results[r]))
        else:
            self.output.setPlainText(a.PROMPTS[r].split("Return {")[0].strip()+"\n\n"+(
                "Uses  ·  "+", ".join(NAMES[x] for x in DEPS[r]) if DEPS[r] else "Uses the approved lecture and its source passages."))
        self.revisions.clear()
        self.revisions.addItem("Address a review finding…")
        for issue in results.get("review",{}).get("issues",[]):
            self.revisions.addItem(NAMES[issue["agent"]]+" · "+issue["problem"],issue["agent"])
        self.revisions.setVisible(not working and r=="review" and self.revisions.count()>1)
        self.cost.setText("Next call  ·  "+a.estimate(team.job(r,True)).describe())
        history=[]
        for event in team.state["history"]:
            n,m=event["tokens"]
            cost=price.dollars(price.cost(event["model"],n,m)) if n+m else "unreported"
            history.append(f'{NAMES[event["role"]]}   /   {event["model"]}\n{n} in · {m} out · {cost}')
        self.log.setPlainText("\n\n".join(history) or "No calls recorded for this lecture.")
        self.lesson.setDisabled(working)
        self.tabs.setTabEnabled(1,not working)
        self.stop.setVisible(working)
        self.run.setEnabled(not self.course_managed and not working and len(results)<6)
        self.run.setText("Team complete" if len(results)==6 else "Resume team" if results else "Run team")
        self.single.setText("Run again" if r in results else "Run agent")
        self.single.setEnabled(not self.course_managed and not working and all(k in results for k in DEPS[r]))
        self.edit.setEnabled(not working and (r in results or bool(error and "result" in error)))
        self.edit.setText("Edit canvas" if "edited" in team.state and r in ("slides","notes","visuals") and not error else "Edit output")
        self.brief.setDisabled(working)
        self.scripts.setEnabled(not working and "notes" in results)
        self.canvas.setEnabled(not working and all(k in results for k in ("slides","notes","visuals")))
        self.export.setEnabled(not working and len(results)==6)
        self.video.setEnabled(self.export.isEnabled())
        if self.course_managed:
            self.run.setText("Run from course production")
            self.single.setToolTip("Use course production for budgeted API calls.")

    def configure(self,all_roles):
        model=(claude.PREFIX if self.api.currentIndex() else "")+self.model.text().strip()
        try:
            a.provider(model)
        except ValueError as e:
            self.notice.setText(str(e))
            return
        for k in ROLES if all_roles else [self.role]:
            settings=self.team.route(k)
            settings["model"]=model
            if k==self.role:
                settings["instruction"]=self.instructions.toPlainText().strip()
            self.team.state["routes"][k]=settings
        self.team.state["limit"]=self.limit.value()
        self.team.save()
        self.notice.setText("Saved for future calls in this lecture. Completed outputs stay in place until rerun.")
        self.refresh()

    def repair(self):
        r=self.role
        if self.edit.text()=="Edit canvas":
            return self.editor()
        data=self.team.state.get("failed_"+r,{}).get("result",self.team.results.get(r))
        dialog=QDialog(self)
        dialog.setWindowTitle("Edit "+NAMES[r])
        dialog.resize(720,580)
        layout=QVBoxLayout(dialog)
        layout.addWidget(label("Saving changes resets dependent agents and any affected slide canvas edits.","muted",True))
        text=QPlainTextEdit(encode(data))
        layout.addWidget(text)
        status=label("","muted",True)
        layout.addWidget(status)
        def commit():
            try:
                self.team.store(r,json.loads(text.toPlainText()))
            except (ValueError,TypeError,KeyError) as e:
                status.setText(str(e))
                return
            dialog.accept()
            self.refresh()
        layout.addWidget(button("Validate and save",commit,"main"))
        dialog.exec()

    def start(self,single):
        if self.course_managed:
            self.notice.setText("Return to course production for budgeted generation.")
            return
        if self.tabs.currentIndex()==1:
            self.configure(False)
            if self.team.route(self.role)["model"]!=((claude.PREFIX if self.api.currentIndex() else "")+self.model.text().strip()):
                return
        roles=[self.role] if single else [k for k in ROLES if k not in self.team.results]
        jobs=[self.team.job(k,True) for k in roles]
        estimates=[a.estimate(j) for j in jobs]
        limit=self.limit.value()
        if limit and (any(e.amount is None for e in estimates) or sum(e.amount for e in estimates)>limit):
            self.notice.setText("Estimate unavailable or above this run’s limit. Check Settings.")
            return
        dialog=QDialog(self)
        dialog.setWindowTitle("Approve agent requests")
        dialog.resize(780,630)
        layout=QVBoxLayout(dialog)
        layout.addWidget(label(f"{len(roles)} calls   /   Estimated {price.total(estimates)} USD","heading"))
        layout.addWidget(label("Listed providers receive the passages and relevant earlier outputs, including generated outputs and cited figure captions. Image files stay local. Prices are estimates. The limit checks estimates only. Changed outputs reset dependent work and affected slide edits.","muted",True))
        text=QPlainTextEdit()
        text.setReadOnly(True)
        text.setPlainText("\n".join(f'{NAMES[j["role"]]} · {claude.provider(j["model"])} · {j["model"]} · {est.describe()}' for j,est in zip(jobs,estimates))+
            "\n\n"+encode(dict(context=jobs[0]["payload"],existing_outputs=self.team.results,edited=self.team.state.get("edited"),
                              visual_inputs={j["role"]:{k:v for k,v in j["payload"].items() if k in ("source_visuals","visual_choices","selected_assets")} for j in jobs},
                              instructions={j["role"]:j["prompt"] for j in jobs})))
        layout.addWidget(text)
        row=box(layout,horizontal=True)
        row.addWidget(button("Cancel",dialog.reject))
        row.addWidget(button("Approve and run",dialog.accept,"main"))
        if not dialog.exec():
            return
        for key in dict.fromkeys(a.provider(j["model"]) for j in jobs):
            if not self.host.ensure_key(key):
                return
        self.queue=roles
        self.spent=0
        self.advance()

    def advance(self):
        if not self.queue:
            self.notice.setText("Run complete. Inspect agent outputs and check the slide canvas before exporting."
                                if len(self.team.results)==6 else "Agent saved. Resume the team to finish the remaining work.")
            self.refresh()
            return
        self.select(self.queue.pop(0))
        job=self.team.job(self.role)
        estimate=a.estimate(job)
        if self.limit.value() and (estimate.amount is None or self.spent+estimate.amount>self.limit.value()):
            self.queue=[]
            self.notice.setText("Paused before the next request. The updated estimate exceeds the run limit.")
            return
        self.spent+=estimate.amount or 0
        self.pending=job
        self.exporting=False
        self.notice.setText("Running "+NAMES[self.role]+"   /   "+claude.provider(job["model"])+"   ·   Completed agents are saved.")
        self.proc=p=QProcess(self)
        cloud_environment(p,self.host,a.provider(job["model"]))
        p.finished.connect(lambda *args:self.finish(p))
        p.errorOccurred.connect(lambda code:self.finish(p) if code==QProcess.FailedToStart else None)
        self.refresh()
        p.start(sys.executable,["-m","b2s_agents"])
        p.write(encode(job).encode())
        p.closeWriteChannel()

    def finish(self,p):
        if p!=self.proc:
            return
        self.proc=None
        result=None
        try:
            reply=json.loads(bytes(p.readAllStandardOutput()))
            if "tokens" in reply:
                self.team.state["history"].append(dict(role=self.role,model=self.pending["model"],tokens=reply["tokens"]))
            if "error" in reply:
                raise ValueError(reply["error"])
            result=reply["result"]
            self.team.store(self.role,result)
            actual=price.cost(self.pending["model"],*reply["tokens"])
            if actual:
                self.spent+=actual-(a.estimate(self.pending).amount or 0)
        except (ValueError,KeyError,TypeError,IndexError,OSError) as e:
            self.queue=[]
            failure=dict(reason=str(e)[:240])
            if result is not None:
                failure["result"]=result
            self.team.state["failed_"+self.role]=failure
            self.team.save()
            self.notice.setText("Stopped at "+NAMES[self.role]+" · "+failure["reason"])
            self.refresh()
            return
        finally:
            p.deleteLater()
        self.advance()

    def cancel(self):
        if self.proc:
            p,self.proc=self.proc,None
            p.kill()
            p.waitForFinished(1000)
            p.deleteLater()
            self.queue=[]
            self.notice.setText("Export stopped." if self.exporting else "Stopped. Completed agents are saved. A submitted call may still be billed.")
            self.refresh()

    def reject(self):
        self.cancel()
        super().reject()

    def preferences(self):
        from b2s_teaching_gui import Brief
        if Brief(self).exec():
            self.open_lesson(self.team.number-1)
            self.notice.setText("Teaching brief saved for this lecture.")

    def narration(self):
        from b2s_teaching_gui import Narration
        if Narration(self).exec():
            self.select("notes")
            self.notice.setText("Notes saved locally. Run the reviewer again if you changed a script.")

    def editor(self):
        from b2s_studio import Editor
        editor=Editor(self.host,self.team.board(),0)
        editor.wpm=self.team.brief["wpm"]
        editor.refresh()
        if editor.exec():
            self.team.edit(editor.session.rows)
            self.notice.setText("Canvas saved. Run the reviewer again if you changed the deck.")
            self.refresh()

    def publish(self,video=False):
        review=self.team.results["review"]
        if QMessageBox.question(self,"Approve learning package",
                f'{len(review["issues"])} reviewer concerns. Approve this version for export with native PowerPoint notes, study guide, flashcards and Canvas quiz?')!=QMessageBox.Yes:
            return
        from base64 import b64encode
        design=self.host.design()
        info=dict(root=str(self.host.root),source=self.host.data["source"],
                  revision=self.plan["revision"],number=self.team.number,digest=a.digest(self.team.state),
                  theme=design.theme,mode=design.mode,brand=design.brand,logo=b64encode(design.logo).decode())
        self.exporting=True
        self.proc=p=QProcess(self)
        cloud_environment(p,self.host)
        def done():
            if p!=self.proc:
                return
            self.proc=None
            try:
                reply=json.loads(bytes(p.readAllStandardOutput()))
                if "path" in reply:
                    self.notice.setText("Exported to "+reply["path"])
                    if video:
                        from b2s_video import Video
                        from pathlib import Path
                        folder=Path(reply["path"])
                        item=dict(title=self.team.lesson["title"],id=f"agent-{self.team.number:03}",
                                  path=str(folder/"lecture.pptx"),cover=str(folder/"preview/001.png"),
                                  slides=len(self.team.board()["slides"]))
                        Video(self,[item],self.host.root/"videos").exec()
                    else:
                        QDesktopServices.openUrl(QUrl.fromLocalFile(reply["path"]))
                else:
                    self.notice.setText(reply["error"])
            except (ValueError,KeyError):
                self.notice.setText("Could not complete export. Check the project and available storage.")
            p.deleteLater()
            self.refresh()
        p.finished.connect(done)
        p.errorOccurred.connect(lambda code:done() if code==QProcess.FailedToStart else None)
        self.notice.setText("Exporting learning materials and checking native PowerPoint notes…")
        self.refresh()
        p.start(sys.executable,["-m","b2s_agents","export"])
        p.write(encode(info).encode())
        p.closeWriteChannel()
