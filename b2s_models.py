"""Nonblocking Ollama management window. All requests run in a CLI child."""
import json
from pathlib import Path
import sys

from PySide6.QtCore import QProcess, Qt, QSettings
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QListWidget,QListWidgetItem,
                               QLineEdit,QMessageBox,QProgressBar)
import book2slides
from b2s_ollama import memory, name


def preference():
    return QSettings("Book2Slides","Desktop").value("localModel","",type=str)


def capacity(n):
    if not n:
        return "Unavailable"
    return f"{n/2**30:.1f} GiB" if n>=2**30 else f"{n/2**20:.0f} MiB"


class Models(QDialog):
    def __init__(self,parent,current=""):
        from b2s_gui import box,button,label
        super().__init__(parent)
        self.setWindowTitle("Local models")
        self.setObjectName("base")
        self.resize(880,625)
        self.proc = None
        self.choice = current or preference()
        self.connected = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22,18,22,18)
        layout.setSpacing(14)
        top = box(layout,horizontal=True)
        top.addWidget(label("Local models","heading"),1)
        self.refresh = button("Refresh connection",lambda:self.start("list"))
        top.addWidget(self.refresh)
        stats = box(layout,horizontal=True)
        ram = memory()
        for title,attr,value in [("OLLAMA","service","Connecting…"),("AVAILABLE RAM","available",capacity(ram.get("MemAvailable"))),
                                 ("TOTAL RAM","total",capacity(ram.get("MemTotal")))]:
            card = box(stats,"card",pad=16,stretch=1,gap=6)
            card.addWidget(label(title,"eyebrow"))
            field = label(value,"section")
            setattr(self,attr,field)
            card.addWidget(field)
        body = box(layout,horizontal=True,stretch=1)
        left = box(body,"card",pad=16,stretch=6,gap=8)
        row = box(left,horizontal=True)
        row.addWidget(label("Installed models","section"),1)
        self.count = label("","muted")
        row.addWidget(self.count)
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self.update_buttons)
        left.addWidget(self.list,1)
        actions = box(left,horizontal=True)
        self.test = button("Test generation",lambda:self.start("test",self.tag()))
        self.remove = button("Remove",self.confirm_remove)
        actions.addWidget(self.test)
        actions.addWidget(self.remove)
        actions.addStretch()
        right = box(body,"card",pad=16,stretch=4,gap=10)
        right.addWidget(label("Download a model","section"))
        right.addWidget(label("Enter an Ollama model tag. Downloads require internet access and may be several GB.","muted",True))
        self.input = QLineEdit()
        self.input.setPlaceholderText("e.g. qwen2.5:3b")
        right.addWidget(self.input)
        self.pull = button("Download or update",self.download)
        right.addWidget(self.pull)
        right.addStretch()
        right.addWidget(label("LOCAL INFERENCE","eyebrow"))
        right.addWidget(label("127.0.0.1:11434  ·  No API key\nTests use a short arithmetic prompt without textbook content.","muted",True))
        self.status = label("","muted",True)
        layout.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        layout.addWidget(self.progress)
        footer = box(layout,horizontal=True)
        self.stop = button("Stop",self.cancel)
        footer.addWidget(self.stop)
        footer.addStretch()
        footer.addWidget(button("Close",self.reject))
        self.use = button("Use selected model",self.choose,"main")
        footer.addWidget(self.use)
        for widget in (self.refresh,self.test,self.remove,self.pull,self.stop,self.use):
            widget.setAutoDefault(False)
        self.input.returnPressed.connect(self.download)
        self.start("list")

    def tag(self):
        item = self.list.currentItem()
        return item.data(Qt.UserRole) if item else ""

    def update_buttons(self):
        free = self.proc is None
        for widget in (self.use,self.remove,self.test):
            widget.setEnabled(free and self.connected and bool(self.tag()))
        self.pull.setEnabled(free and self.connected)
        self.refresh.setEnabled(free)
        self.input.setEnabled(free)
        self.list.setEnabled(free)
        self.stop.setVisible(not free)
        self.progress.setVisible(not free)

    def choose(self):
        self.choice = self.tag()
        QSettings("Book2Slides","Desktop").setValue("localModel",self.choice)
        self.accept()

    def confirm_remove(self):
        tag = self.tag()
        if QMessageBox.question(self,"Remove local model",f"Delete {tag} from Ollama on this computer?",
                                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
            self.start("remove",tag)

    def download(self):
        if not self.pull.isEnabled():
            return
        try:
            self.start("pull",name(self.input.text().strip()))
        except ValueError as exc:
            self.status.setText(str(exc))

    def start(self,action,tag=""):
        if self.proc:
            return
        proc = self.proc = QProcess(self)
        self.stopping = False
        self.progress.setRange(0,0)
        self.update_buttons()
        self.status.setText({"list":"Checking local service…","pull":"Downloading "+tag+"…",
                             "remove":"Removing "+tag+"…","test":"Loading "+tag+" and testing generation…"}[action])
        args = ["-u",str(Path(book2slides.__file__).resolve()),"models",action]
        if tag:
            args.append(tag)
        if action=="remove":
            args.append("--yes")
        def drain():
            while proc.canReadLine():
                event = json.loads(bytes(proc.readLine()))
                self.status.setText(str(event["status"]))
                if event.get("total"):
                    self.progress.setRange(0,100)
                    self.progress.setValue(int(100*(event.get("completed") or 0)/event["total"]))
        if action=="pull":
            proc.readyReadStandardOutput.connect(drain)
        def finish(code):
            if self.proc is not proc:
                return
            self.proc = None
            out = bytes(proc.readAllStandardOutput()).decode(errors="replace").strip()
            error = bytes(proc.readAllStandardError()).decode(errors="replace")
            proc.deleteLater()
            if self.stopping:
                self.status.setText("Stopped. Refresh to check installed models.")
            elif code:
                if action=="list":
                    self.connected = False
                    self.service.setText("Disconnected")
                    self.list.clear()
                    self.count.clear()
                self.status.setText(error.split("error: ")[-1].strip()[-350:] or "Local command failed.")
            elif action=="list":
                data = json.loads(out)
                self.connected = True
                self.service.setText("Connected")
                self.available.setText(capacity(data["memory"].get("MemAvailable")))
                selected = self.tag() or self.choice
                self.list.clear()
                self.count.setText(str(len(data["models"])))
                current = 0
                for i,m in enumerate(data["models"]):
                    detail = "   ·   ".join(filter(None,[m["parameters"],m["quantization"],capacity(m["size"])]))
                    item = QListWidgetItem(m["name"]+"\n"+detail)
                    item.setData(Qt.UserRole,m["name"])
                    item.setToolTip(m["digest"])
                    self.list.addItem(item)
                    if m["name"] in (selected,selected+":latest"):
                        current = i
                self.list.setCurrentRow(current)
                self.status.setText("Select a model and test generation before drafting." if self.tag()
                                    else "No local models found. Download a model to begin.")
            elif action=="test":
                self.status.setText(tag+"   ·   "+out)
            else:
                if action=="pull":
                    self.list.clear()
                    self.choice = tag
                elif preference()==tag:
                    QSettings("Book2Slides","Desktop").remove("localModel")
                self.start("list")
            self.update_buttons()
        proc.finished.connect(lambda code,status:finish(code))
        proc.errorOccurred.connect(lambda err:finish(1) if err==QProcess.FailedToStart else None)
        proc.start(sys.executable,args)

    def cancel(self):
        if self.proc:
            self.stopping = True
            self.proc.kill()

    def reject(self):
        if self.proc:
            self.cancel()
            if self.proc:
                self.proc.waitForFinished(1500)
        super().reject()
