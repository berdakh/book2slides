"""Local SlideStudio integration. Run the adapter in SlideStudio's own runtime."""
import json
import os
from pathlib import Path
import signal
import sys
import time

from PySide6.QtCore import QProcess, QSettings, QTimer, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QComboBox, QDoubleSpinBox, QCheckBox,
                               QListWidget, QProgressBar, QFileDialog, QPlainTextEdit)

from b2s_gui import button, label, box, Preview, cloud_environment

WORKER = Path(__file__).with_name("b2s_video_worker.py")


def runtime(saved=""):
    # Resolving a venv's python symlink would discard the virtual environment.
    data = Path(os.getenv("XDG_DATA_HOME") or Path.home()/".local/share")/"slidestudio"
    candidates = [os.getenv("BOOK2SLIDES_SLIDESTUDIO_PYTHON"),saved,
                  data/"app-2.2.0/bin/python",Path.home()/"slidestudio/.venv/bin/python"]
    return next((str(Path(p).absolute()) for p in candidates
                 if p and Path(p).is_file() and os.access(p,os.X_OK)),"")


def course_items(root,course):
    if course["status"]!="Published":
        raise ValueError("Approve and export the course before producing a video.")
    items=[]
    for row in course["lectures"]:
        deck=(root/row["deck"]).resolve()
        if not deck.is_relative_to(root.resolve()) or deck.suffix.lower()!=".pptx" or not deck.is_file():
            raise ValueError("Missing published deck. Check the export folder.")
        items.append(dict(path=str(deck),title=row["title"],id=f'lecture-{row["number"]:03}',
                          cover=str(root/row["folder"]/"preview/001.png"),slides=row["slides"]))
    return items


def process(parent,python,project=None):
    p=QProcess(parent)
    cloud_environment(p,parent)
    env=p.processEnvironment()
    for name in ("PYTHONHOME","PYTHONPATH","VIRTUAL_ENV","QT_PLUGIN_PATH","QT_QPA_PLATFORM_PLUGIN_PATH"):
        env.remove(name)
    if not project:
        env.insert("QT_QPA_PLATFORM","offscreen")
    p.setProcessEnvironment(env)
    p.setProgram(python)
    p.setArguments(["-I","-B","-u",str(WORKER)]+([str(project)] if project else []))
    return p


class Video(QDialog):
    def __init__(self,parent,items,output,selected=0):
        super().__init__(parent)
        self.setObjectName("base")
        self.setWindowTitle("Book2Slides • Video production")
        self.resize(1110,760)
        self.settings=QSettings("Book2Slides","Desktop")
        self.python=runtime(self.settings.value("videoPython","",type=str))
        self.items,self.output=items,output
        self.proc=None
        self.ready=False
        self.tracking=False
        self.results={}
        self.states=["Ready"]*len(items)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(14,14,14,14)
        layout.setSpacing(12)
        header=box(layout,"header",True,pad=17)
        header.addWidget(label("Video production","brand"))
        header.addWidget(label(" /  SlideStudio","project"),1)
        self.health=label("Checking local installation…","badge")
        header.addWidget(self.health)
        self.locate=button("Locate Python…",self.locate_runtime,"dark")
        header.addWidget(self.locate)
        body=box(layout,horizontal=True,stretch=1,gap=14)
        left=box(body,"card",pad=16,stretch=6,gap=8)
        bar=box(left,horizontal=True)
        bar.addWidget(label("LECTURE QUEUE","eyebrow"),1)
        bar.addWidget(label(f"{len(items)} exported","muted"))
        self.queue=QListWidget()
        self.queue.setMinimumHeight(76)
        self.queue.setStyleSheet("QListWidget::item {padding:7px}")
        for i in range(len(items)):
            self.queue.addItem("")
            self.update_row(i)
        left.addWidget(self.queue,2)
        self.direction=dict(director=True,think=True,cinema=True)
        self.plan=button("Lecture Director   ·   Review timing and calculations",self.direct,"dark")
        left.addWidget(self.plan)
        self.cover=Preview()
        left.addWidget(self.cover,4)
        buttons=box(left,horizontal=True,gap=6)
        self.play=button("Play video",lambda:self.show_file("lecture.mp4"),"main")
        self.open=button("Open in SlideStudio",self.open_project)
        self.folder=button("Files",lambda:self.show_file(""))
        for b in (self.play,self.open,self.folder):
            buttons.addWidget(b)
        buttons.addStretch()
        right=box(body,"card",pad=17,stretch=5,gap=10)
        right.addWidget(label("NARRATION","eyebrow"))
        right.addWidget(label("Use PowerPoint speaker notes","section"))
        right.addWidget(label("Keep the approved script and slide titles. No AI rewriting.","muted",True))
        self.voice=QComboBox()
        self.speed=QDoubleSpinBox()
        self.speed.setRange(.7,1.4)
        self.speed.setSingleStep(.05)
        self.speed.setValue(1)
        self.speed.setSuffix(" ×")
        def control(title,field):
            line=box(right,horizontal=True)
            line.addWidget(label(title),2)
            line.addWidget(field,3)
        control("Kokoro voice",self.voice)
        control("Speech speed",self.speed)
        self.preview=button("Preview first 38 words",lambda:self.run("preview"))
        right.addWidget(self.preview)
        right.addSpacing(4)
        right.addWidget(label("VIDEO & MOTION","eyebrow"))
        self.size=QComboBox()
        for n in (1080,720,2160):
            self.size.addItem(f"{n}p  ·  MP4",n)
        control("Resolution",self.size)
        self.encoder=QComboBox()
        self.encoder.addItem("Auto · GPU or CPU","auto")
        self.encoder.addItem("CPU · x264","cpu")
        control("Encoder",self.encoder)
        self.focus=QCheckBox("Match pointer to narration")
        self.zoom=QCheckBox("Zoom to the pointer")
        self.story=QCheckBox("Animate simulations and diagrams")
        self.story.setChecked(True)
        self.focus.toggled.connect(self.update_controls)
        self.reuse=QCheckBox("Reuse completed work")
        self.reuse.setChecked(True)
        self.editable=QCheckBox("Use simplified editable slides")
        self.editable.setToolTip("Leave off for rendered PowerPoint fidelity.")
        for field in (self.focus,self.zoom,self.story,self.reuse,self.editable):
            right.addWidget(field)
        right.addStretch()
        right.addWidget(label("Includes selectable captions, transcript, chapters and a SlideStudio project.","muted",True))
        bottom=box(layout,"card",pad=14,gap=8)
        info=box(bottom,horizontal=True)
        self.status=label("Checking SlideStudio…","section",True)
        info.addWidget(self.status,1)
        self.elapsed=label("","muted")
        info.addWidget(self.elapsed)
        self.bar=QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setValue(0)
        bottom.addWidget(self.bar)
        actions=box(bottom,horizontal=True,gap=8)
        self.log=QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(112)
        self.log.hide()
        self.log_toggle=button("Run log",lambda:self.log.setVisible(self.log.isHidden()))
        actions.addWidget(self.log_toggle)
        self.browse=button("Output folder",lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(getattr(self,"browse_folder",self.output)))))
        actions.addWidget(self.browse)
        actions.addStretch()
        self.close_btn=button("Close",self.reject)
        self.stop_btn=button("Stop",self.stop)
        self.single=button("Generate selected",lambda:self.run("render"),"dark")
        self.all=button("Generate all",lambda:self.run("render",True),"main")
        for b in (self.close_btn,self.stop_btn,self.single,self.all):
            actions.addWidget(b)
        bottom.addWidget(self.log)
        self.queue.currentRowChanged.connect(self.select)
        self.queue.setCurrentRow(selected)
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.run("check")

    def update_row(self,i):
        item=self.items[i]
        self.queue.item(i).setText(f'{i+1:02}   {item["title"]}   ·   {item["slides"]} slides   /   {self.states[i]}')

    def select(self,i):
        if i>=0:
            item=self.items[i]
            self.cover.display(Path(item["cover"]),item["title"])
        self.update_controls()

    def update_controls(self):
        idle=self.proc is None
        self.browse.setEnabled(self.output.is_dir())
        for b in (self.plan,self.voice,self.speed,self.size,self.encoder,self.story,self.reuse,self.editable,self.locate,self.close_btn):
            b.setEnabled(idle)
        for b in (self.single,self.all,self.preview):
            b.setEnabled(idle and self.ready)
        self.focus.setEnabled(idle and self.tracking)
        self.zoom.setEnabled(idle and self.tracking and self.focus.isChecked())
        self.focus.setToolTip("" if self.tracking else "Install MiniLM in SlideStudio to use pointer tracking.")
        self.all.setVisible(len(self.items)>1)
        self.stop_btn.setVisible(not idle)
        for b in (self.play,self.open,self.folder):
            b.setEnabled(idle and self.queue.currentRow() in self.results)

    def direct(self):
        from b2s_director_gui import Director
        try:
            dialog=Director(self)
        except Exception as exc:
            self.status.setText("Cannot review this deck · "+str(exc))
            return
        if dialog.exec():
            self.direction=dialog.options()
            self.plan.setText("Lecture Director   ·   "+("Enabled" if self.direction["director"] else "Disabled"))
        dialog.deleteLater()

    def locate_runtime(self):
        name=QFileDialog.getOpenFileName(self,"Select the trusted SlideStudio environment’s bin/python",
                                         str(Path.home()/".local/share/slidestudio"))[0]
        if name:
            self.python=name
            self.run("check")

    def show_file(self,name):
        target=self.results[self.queue.currentRow()]/name
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(target))):
            self.status.setText("Open manually • "+str(target))

    def open_project(self):
        path=self.results[self.queue.currentRow()]/"manifest.json"
        p=process(self,self.python,path)
        if not p.startDetached()[0]:
            self.status.setText("Open manifest.json in SlideStudio from Files.")
        p.deleteLater()

    def tick(self):
        elapsed=int(time.monotonic()-self.started)
        self.elapsed.setText(f"{self.bar.value()}%   ·   {elapsed//60:02}:{elapsed%60:02} elapsed")

    def run(self,action,batch=False):
        if self.proc:
            return
        self.action=action
        if action=="check":
            self.ready=False
            if not self.python:
                self.health.setText("Setup needed")
                self.status.setText("Launch SlideStudio once after installing it, then reopen this window or locate its Python.")
                self.update_controls()
                return
        self.pending=b""
        self.stopping=False
        self.received=False
        self.errors=[]
        self.done_count=0
        self.indices=list(range(len(self.items))) if batch else [self.queue.currentRow()]
        self.active=None
        self.started=time.monotonic()
        self.elapsed.clear()
        self.bar.setValue(0)
        self.status.setText("Checking SlideStudio…" if action=="check" else "Starting local production…")
        self.log.clear()
        p=self.proc=process(self,self.python)
        self.update_controls()
        if action!="check":
            self.timer.start(500)
        options=dict(voice=self.voice.currentData(),speed=self.speed.value(),mode=self.encoder.currentData(),
                     height=self.size.currentData(),focus=self.focus.isChecked(),
                     story=self.story.isChecked(),**self.direction,
                     zoom=self.focus.isChecked() and self.zoom.isChecked(),
                     reuse=self.reuse.isChecked(),editable=self.editable.isChecked())
        if options["mode"]=="cpu":
            env=p.processEnvironment()
            env.insert("SLIDESTUDIO_AI","cpu")
            p.setProcessEnvironment(env)
        request=dict(action=action,items=[self.items[i] for i in self.indices],output=str(self.output),options=options)
        p.readyReadStandardOutput.connect(lambda:self.drain(p))
        p.readyReadStandardError.connect(lambda:p.readAllStandardError())
        p.finished.connect(lambda code,status:self.finish(p,code))
        p.errorOccurred.connect(lambda err:self.finish(p,1) if err==QProcess.FailedToStart else None)
        p.start()
        p.write(json.dumps(request).encode())
        p.closeWriteChannel()

    def drain(self,p):
        self.pending+=bytes(p.readAllStandardOutput())
        while b"\n" in self.pending:
            line,self.pending=self.pending.split(b"\n",1)
            if line.startswith(b"B2S_VIDEO "):
                self.message(json.loads(line[10:]))

    def message(self,data):
        kind=data["event"]
        if kind=="ready":
            self.received=True
            self.tracking=data["focus"]
            self.focus.setChecked(self.tracking)
            self.zoom.setChecked(False)
            self.voice.clear()
            for v in data["voices"]:
                self.voice.addItem(v.split("_")[-1].title()+"  ·  "+v,v)
            self.settings.setValue("videoPython",self.python)
            self.ready=not data["missing"]
            self.health.setText("SlideStudio connected" if self.ready else "Setup needed")
            self.status.setText(("Ready for local production" if self.tracking else "Ready • install MiniLM for pointer tracking") if self.ready
                                else "Install missing components • "+", ".join(data["missing"]))
        elif kind=="start":
            self.active=self.indices[data["index"]]
            self.queue.setCurrentRow(self.active)
            self.states[self.active]="Working"
            self.update_row(self.active)
            self.status.setText(f"Lecture {self.active+1} · Checking previous work")
        elif kind=="stage":
            name=data["name"]
            if "current" in data:
                f=(data["current"]-1)/data["total"]
                self.progress(5*f if name=="Importing" else 5+45*f)
                name+=f' slide {data["current"]} of {data["total"]}'
            self.status.setText(name)
        elif kind=="encoder":
            self.status.setText("Rendering MP4 · "+data["name"])
        elif kind=="frames":
            self.progress(50+.49*data["percent"])
            return
        elif kind=="preview":
            self.received=True
            self.status.setText("Voice preview ready")
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(data["path"])):
                self.status.setText("Preview saved • "+data["path"])
        elif kind in ("failed","error"):
            self.errors.append(data["message"])
            self.status.setText(data["message"])
            if self.active is not None:
                self.states[self.active]="Failed"
                self.update_row(self.active)
                self.active=None
            if self.action=="check":
                self.health.setText("Setup needed")
        elif kind=="complete":
            i=self.indices[data["index"]]
            self.results[i]=Path(data["path"])
            self.states[i]="Reused" if data["cached"] else "Complete"
            self.update_row(i)
            self.status.setText(f'Lecture {i+1} ready · {data["reused"]} of {data["slides"]} slides reused')
            self.done_count+=1
            self.progress(0)
            self.active=None
        self.log.appendPlainText(self.status.text())

    def progress(self,value):
        self.bar.setValue(min(100,int((100*self.done_count+value)/len(self.indices))))

    def finish(self,p,code):
        if self.proc is not p:
            return
        self.drain(p)
        self.proc=None
        self.timer.stop()
        p.deleteLater()
        if self.active is not None:
            self.states[self.active]="Stopped" if self.stopping else "Failed"
            self.update_row(self.active)
        if self.stopping:
            self.status.setText("Stopped. Completed lectures are available for reuse.")
        elif self.errors:
            self.status.setText(f"{len(self.errors)} failed · "+self.errors[0])
        elif code or (not self.received and self.done_count!=len(self.indices)):
            self.status.setText("SlideStudio worker could not finish. Check the runtime, models and available memory.")
            if self.action=="check":
                self.health.setText("Setup needed")
        elif self.action=="render":
            self.bar.setValue(100)
            if hasattr(self,"bundle_folder") and len(self.results)==len(self.items):
                self.assemble()
                return
            self.status.setText(f'{self.done_count} lecture{"s" if self.done_count!=1 else ""} ready · MP4, captions and project saved')
        if self.action!="check":
            self.tick()
        self.update_controls()

    def assemble(self):
        self.status.setText("Packing lectures, captions and study materials…")
        p=self.proc=QProcess(self)
        cloud_environment(p,self.parent())
        self.update_controls()
        def finish(*args):
            if p!=self.proc:
                return
            self.proc=None
            p.deleteLater()
            try:
                reply=json.loads(bytes(p.readAllStandardOutput()))
                if "error" in reply:
                    raise ValueError(reply["error"])
                name=Path(reply["path"]).name
                self.status.setText(f"{len(self.items)} lectures complete · {name} saved in the course folder")
                self.browse.setText("Course folder")
                self.browse_folder=self.bundle_folder
            except (ValueError,KeyError) as exc:
                self.status.setText("MP4 files saved. Packaging stopped." if self.stopping else "Packaging failed · "+str(exc)[:150])
            self.update_controls()
        p.finished.connect(finish)
        p.errorOccurred.connect(lambda err:finish() if err==QProcess.FailedToStart else None)
        p.start(sys.executable,["-m","b2s_batch"])
        p.write(json.dumps(dict(folder=str(self.bundle_folder),videos=[str(self.results[i]) for i in range(len(self.items))])).encode())
        p.closeWriteChannel()

    def stop(self):
        if not self.proc:
            return
        self.stopping=True
        self.status.setText("Stopping…")
        p=self.proc
        pid=p.processId()
        if sys.platform == "win32":
            p.kill()
            return
        def interrupt(sig):
            if self.proc is not p:
                return
            try:
                if pid and os.getpgid(pid)==pid:
                    os.killpg(pid,sig)
                else:
                    p.kill()
            except ProcessLookupError:
                pass
        interrupt(signal.SIGINT)
        QTimer.singleShot(5000,lambda:interrupt(signal.SIGKILL))

    def reject(self):
        if not self.proc:
            super().reject()
        else:
            self.stop()


def open_queue(parent,items,output,selected=0):
    """Keep one active nonmodal course queue alive while editing other lectures."""
    current=getattr(parent,"video_queue",None)
    if current and (current.isVisible() or current.proc):
        current.showNormal()
        current.raise_()
        current.activateWindow()
        return current
    if current:
        current.deleteLater()
    parent.video_queue=Video(parent,items,output,selected)
    parent.video_queue.show()
    return parent.video_queue
