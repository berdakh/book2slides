"""Native Book2Slides authoring window. All expensive work runs in a child."""
import json
from io import BytesIO
from hashlib import sha256
from b2s_theme import Design, THEMES, MODES, load_logo
import os
from pathlib import Path
import re
import shutil
import signal
import sys
import tempfile
import uuid
from math import ceil

from PySide6.QtCore import Qt, QSize, QProcess, QTimer, QUrl, QPointF, QSettings
from PySide6.QtGui import (QColor, QDesktopServices, QIcon, QPainter, QPixmap,
                           QPolygonF, QFontDatabase)
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QDoubleSpinBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QVBoxLayout, QWidget)
import book2slides
import b2s_claude as claude
from b2s_connection import ConnectionDialog, OPENAI, PROVIDERS, keyring
import b2s_progress as progress
from PySide6.QtCore import QProcessEnvironment
import b2s_quality as quality
from b2s_models import Models, preference
from b2s_course import atomic
from b2s_figures import catalog, checked_path, figure_entry, place, settings, PLACEMENTS, AUTO_FLAG
from b2s_draft import check, lesson_data, load
from b2s_plan import encode, numbers, number_issues, update_number_warnings
from b2s_reader import Block, select
from b2s_layout import compose
from pptx import Presentation

STYLE = """
QWidget {color:#182e43; font-size:14px;}
QMainWindow, #base {background:#f4f6f9}
#header {background:#102d42}
#brand {font-weight:700;font-size:21px;color:white}
#project {font-size:14px;color:#d1e3ec}
#nav, #bottom, #card {background:white}
#card {border:1px solid #dce3eb;border-radius:12px}
#heading {font-size:26px;font-weight:700;letter-spacing:-0.6px}
#section {font-size:17px;font-weight:650}
#muted {color:#53697d;font-size:13px}
#eyebrow {color:#00746c;font-weight:700;font-size:12px;letter-spacing:1px}
#badge {color:#00675e;background:#dcf5ec;border-radius:10px;padding:6px 12px;font-weight:600;font-size:12px}
QPushButton {border:1px solid #cad6e1;background:white;border-radius:7px;padding:8px 14px;font-weight:600}
QPushButton:hover {background:#edf5f7;border-color:#75b8b0}
QPushButton:disabled {color:#879aa7;background:#edf1f4;border-color:#e1e7ef}
QPushButton#main {background:#00736b;color:white;border:1px solid #00736b;padding:10px 19px}
QPushButton#main:hover {background:#005e57}
QPushButton#main:disabled {background:#adbfbe;border-color:#adbfbe}
QPushButton#dark {background:#1f4056;color:white;border:1px solid #426174;padding:7px 12px}
QPushButton#dark:hover {background:#31556b}
QPushButton#step {border:none;border-radius:0;padding:15px 20px;color:#597184;border-bottom:3px solid white}
QPushButton#step:checked {color:#00736b;background:#f2fbf8;border-bottom:3px solid #00736b}
QPushButton#step:disabled {background:white;color:#92a1ae}
QPushButton#step:hover {background:#f0f7fa}
QLineEdit,QComboBox,QSpinBox,QDoubleSpinBox,QPlainTextEdit {background:white;border:1px solid #cfd9e3;border-radius:6px;padding:8px;selection-background-color:#00736b}
QPlainTextEdit {font-size:15px}
QLineEdit:focus,QPlainTextEdit:focus,QComboBox:focus {border-color:#008d80}
QListWidget {border:none;background:white;outline:0}
QListWidget::item {border:1px solid transparent;border-radius:7px;padding:10px;margin:2px 0}
QListWidget::item:selected {color:#005f57;background:#e7f6f1;border-color:#8bcec2}
QListWidget::item:hover {background:#f0f6f7}
#canvas {background:#e5ebf0;border-radius:8px}
QProgressBar {border:none;background:#dce7ea;max-height:6px}
QProgressBar::chunk {background:#149584}
"""


def label(text, style="", wrap=False):
    w = QLabel()
    w.setTextFormat(Qt.PlainText)
    w.setText(str(text))
    w.setObjectName(style)
    w.setWordWrap(wrap)
    return w


def button(text, fn, style=""):
    b = QPushButton(text)
    b.setObjectName(style)
    b.clicked.connect(lambda checked=False: fn())
    return b


def box(parent, style="", horizontal=False, pad=0, gap=12, stretch=0):
    w = QFrame()
    w.setObjectName(style)
    layout = (QHBoxLayout if horizontal else QVBoxLayout)(w)
    layout.setContentsMargins(pad,pad,pad,pad)
    layout.setSpacing(gap)
    if parent is not None:
        parent.addWidget(w, stretch)
    return layout


def logo():
    pix = QPixmap(80,80)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    for color, points in [("#59d4bd", [(4,13),(36,24),(36,70),(4,59)]),
                          ("#ffffff", [(43,24),(75,13),(75,59),(43,70)]),
                          ("#ffba60", [(43,12),(66,4),(66,11),(43,19)])]:
        p.setBrush(QColor(color))
        p.drawPolygon(QPolygonF([QPointF(x,y) for x,y in points]))
    p.end()
    return pix


class Preview(QLabel):
    def __init__(self):
        super().__init__()
        self.setObjectName("canvas")
        self.setAlignment(Qt.AlignCenter)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.setMinimumHeight(180)
        self.setTextFormat(Qt.PlainText)
        self.setWordWrap(True)
        self.image = QPixmap()

    def display(self, path, fallback):
        self.image = QPixmap(str(path))
        if self.image.isNull():
            self.setText(fallback)
        else:
            self.scale_image()

    def pdf(self,path,number):
        from b2s_pdf import render_page
        self.image = QPixmap()
        self.image.loadFromData(render_page(Path(path),number))
        self.scale_image()

    def scale_image(self):
        if not self.image.isNull():
            self.setPixmap(self.image.scaled(self.size()-QSize(18,18),
                                             Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.scale_image()


def textbook():
    return sample().parent/"textbook/book.tex"


def sample():
    local = Path(__file__).resolve().parent/"examples/course.md"
    return local if local.is_file() else Path(sys.prefix)/"share/book2slides/course.md"


def reveal(path):
    if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve()))):
        raise OSError(f"Could not open {path}")


def thumbnail(design, row, number=1, count=6, root=None):
    image = compose(None,row,number,count,root or Path.cwd(),design)
    data = BytesIO()
    image.save(data,"PNG")
    pix = QPixmap()
    pix.loadFromData(data.getvalue())
    return pix


class ThemeDialog(QDialog):
    """Preview the same geometry and typography as the PowerPoint renderer."""
    def __init__(self, parent, design, opening=None):
        super().__init__(parent)
        self.setWindowTitle("Slide design")
        self.resize(1060,665)
        self.setObjectName("base")
        self.logo_bytes = design.logo
        self.opening = opening or dict(title="How a moving average works",
                                     body="What changes when a new sample enters the window?")
        self.opening = dict(self.opening,layout="title")
        self.design = design
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20,20,20,16)
        layout.setSpacing(14)
        layout.addWidget(label("Slide design","heading"))
        body = box(layout,horizontal=True,stretch=1,gap=16)
        left = box(body,"card",pad=14,stretch=3)
        left.addWidget(label("ACADEMIC THEMES","eyebrow"))
        self.list = QListWidget()
        self.list.setIconSize(QSize(122,69))
        self.list.setMinimumWidth(232)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for key, palette in THEMES.items():
            pic = thumbnail(Design(key),dict(title="Lecture title",body="A question to explore"))
            entry = QListWidgetItem(QIcon(pic),palette.name)
            entry.setData(Qt.UserRole,key)
            self.list.addItem(entry)
        self.list.setCurrentRow(list(THEMES).index(design.theme))
        left.addWidget(self.list)
        right = box(body,"card",pad=16,stretch=8,gap=10)
        bar = box(right,horizontal=True)
        self.heading = label("","section")
        bar.addWidget(self.heading,1)
        self.slide_type = QComboBox()
        self.slide_type.addItems(["Opening","Concept","Equation","Recap"])
        bar.addWidget(self.slide_type)
        self.mode = QComboBox()
        for value in MODES:
            self.mode.addItem(value.title(),value)
        self.mode.setCurrentIndex(MODES.index(design.mode))
        bar.addWidget(self.mode)
        self.preview = Preview()
        right.addWidget(self.preview,1)
        right.addWidget(label("Institution or course name","muted"))
        line = box(right,horizontal=True,gap=6)
        self.brand = QLineEdit(design.brand)
        self.brand.setPlaceholderText("Optional header on every slide")
        self.brand.setMaxLength(40)
        line.addWidget(self.brand,1)
        line.addWidget(button("Choose logo",self.choose))
        self.remove = button("Remove",self.clear_logo)
        line.addWidget(self.remove)
        bottom = box(layout,horizontal=True)
        self.info = label("","muted",True)
        bottom.addWidget(self.info,1)
        bottom.addWidget(button("Cancel",self.reject))
        self.apply = button("Apply to course",self.accept,"main")
        bottom.addWidget(self.apply)
        self.list.currentRowChanged.connect(self.refresh)
        self.slide_type.currentIndexChanged.connect(self.refresh)
        self.mode.currentIndexChanged.connect(self.refresh)
        self.brand.textChanged.connect(self.refresh)
        self.refresh()

    def choose(self):
        path = QFileDialog.getOpenFileName(self,"Choose a local logo","","Image (*.png *.jpg *.jpeg)")[0]
        if path:
            try:
                self.logo_bytes = load_logo(path)
            except ValueError as exc:
                self.parent().problem(exc)
                return
            self.refresh()

    def clear_logo(self):
        self.logo_bytes = b""
        self.refresh()

    def refresh(self):
        key = self.list.currentItem().data(Qt.UserRole)
        self.heading.setText(THEMES[key].name+"   ·   "+("Serif" if THEMES[key].serif else "Sans serif"))
        self.remove.setVisible(bool(self.logo_bytes))
        try:
            self.design = Design(key,self.mode.currentData(),self.brand.text().strip(),self.logo_bytes)
            row = [self.opening,
                   dict(layout="concept",title="Choose a window",body="Give each sample inside the window the same weight."),
                   dict(layout="equation",title="Average the samples",body="Divide the sum by the window length.",
                        equation=r"m = \frac{1}{N}\sum_{i=1}^{N} x_i"),
                   dict(layout="recap",title="What changes?",body="Predict the mean as the window moves forward.")
                   ][self.slide_type.currentIndex()]
            self.preview.image = thumbnail(self.design,row)
            self.preview.scale_image()
            self.info.setText("Layout preview   ·   Mixed uses dark opening and recap slides. Branding stays local.")
            self.apply.setEnabled(True)
        except ValueError as exc:
            self.info.setText(str(exc))
            self.apply.setEnabled(False)


class FigureDialog(QDialog):
    def __init__(self, parent, root, images, row, number, count, design):
        super().__init__(parent)
        self.setWindowTitle("Textbook figures")
        self.resize(1080,620)
        self.setObjectName("base")
        self.root, self.images, self.row = root, images, row
        self.number, self.count, self.design = number, count, design
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22,18,22,18)
        header = box(layout,horizontal=True)
        header.addWidget(label("Textbook figures","heading"),1)
        header.addWidget(label(f"Slide {number}    /    {row['title']}","muted"))
        main = box(layout,horizontal=True,stretch=1)
        left = box(main,"card",pad=16,gap=8,stretch=3)
        left.addWidget(label("LECTURE FIGURES","eyebrow"))
        self.list = QListWidget()
        self.list.setIconSize(QSize(84,54))
        self.list.setWordWrap(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        left.addWidget(self.list,1)
        current = 0
        for i,(key,item) in enumerate(images.items()):
            try:
                pixmap = QPixmap()
                pixmap.loadFromData(checked_path(root,item)[1])
                icon = QIcon(pixmap)
            except (OSError,ValueError):
                icon = QIcon()
            entry = QListWidgetItem(icon,Path(item["path"]).name+"\n"+item["label"] if item["label"] else Path(item["path"]).name)
            entry.setData(Qt.UserRole,key)
            entry.setToolTip(item["caption"])
            self.list.addItem(entry)
            if key == row["visual"]:
                current = i
        self.list.setCurrentRow(current)
        left.addWidget(label("Placement","section"))
        self.mode = QComboBox()
        self.mode.addItems(["Automatic","Side by side","Wide · below text","Full screen · figure only"])
        left.addWidget(self.mode)
        controls = box(left,horizontal=True)
        controls.addWidget(label("Crop edges","section"),1)
        controls.addWidget(button("Reset",self.reset))
        self.edges = []
        for pair in [("Left","Top"),("Right","Bottom")]:
            line = box(left,horizontal=True,gap=5)
            for name in pair:
                control = QSpinBox()
                control.setRange(0,95)
                control.setSuffix("%")
                control.setAccessibleName(name)
                line.addWidget(label(name),1)
                line.addWidget(control)
                self.edges.append(control)
        line = box(left,horizontal=True)
        line.addWidget(label("Figure size","section"),1)
        self.scale = QSpinBox()
        self.scale.setRange(25,100)
        self.scale.setSuffix("%")
        line.addWidget(self.scale)
        right = box(main,stretch=7)
        self.preview = Preview()
        right.addWidget(self.preview,1)
        info = box(right,"card",pad=14,gap=6)
        self.ref = label("","eyebrow",True)
        self.caption = label("","",True)
        self.caption.setMaximumHeight(60)
        info.addWidget(self.ref)
        info.addWidget(self.caption)
        bar = box(layout,horizontal=True)
        if row["visual"] in images:
            bar.addWidget(button("Remove figure",self.remove))
        self.hint = label("","muted")
        bar.addWidget(self.hint,1)
        bar.addWidget(button("Cancel",self.reject))
        self.apply = button("Apply figure",self.accept,"main")
        bar.addWidget(self.apply)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.refresh)
        self.list.currentRowChanged.connect(self.select)
        self.mode.currentIndexChanged.connect(self.schedule)
        for control in [*self.edges,self.scale]:
            control.valueChanged.connect(self.schedule)
        self.select()

    def schedule(self):
        self.apply.setEnabled(False)
        self.timer.start(90)

    def reset(self):
        for edge in self.edges:
            edge.setValue(0)
        self.scale.setValue(100)

    def select(self):
        key = self.list.currentItem().data(Qt.UserRole)
        view = settings(self.row.get("figure_view",{}) if key == self.row["visual"] else {})
        self.mode.setCurrentIndex(PLACEMENTS.index(view["placement"]))
        for edge,value in zip(self.edges,view["crop"]):
            edge.setValue(value)
        self.scale.setValue(view["scale"])
        self.refresh()

    def remove(self):
        self.edited = dict(self.row,visual=None)
        self.edited.pop("figure_view",None)
        if self.edited.get("layout") == "figure":
            self.edited.pop("layout")
        self.accept()

    def refresh(self):
        self.timer.stop()
        key = self.list.currentItem().data(Qt.UserRole)
        item = self.images[key]
        self.ref.setText(item["reference"]+"    /    "+Path(item["path"]).name)
        self.caption.setText(item["caption"])
        self.caption.setToolTip(item["caption"])
        try:
            _,image_data = checked_path(self.root,item)
            view = dict(placement=PLACEMENTS[self.mode.currentIndex()],
                        crop=[edge.value() for edge in self.edges],scale=self.scale.value())
            self.hint.setText("Check that the crop still matches the caption." if any(view["crop"]) else "")
            if key==self.row["visual"]:
                old = settings(self.row.get("figure_view",{}))
                view.update(x=old["x"],y=old["y"])
            self.edited = place(self.row,key,item,view)
            entry = {k:self.edited[k] for k in ("title","body","layout") if k in self.edited}
            entry.update(figure_entry(self.edited,item))
            if "pdf" in item:
                entry["_pdf_bytes"] = image_data
            self.preview.image = thumbnail(self.design,entry,self.number,self.count,self.root)
            self.preview.scale_image()
            self.apply.setEnabled(True)
        except (ValueError,OSError) as exc:
            self.preview.image = QPixmap()
            self.preview.setText(str(exc))
            self.apply.setEnabled(False)


def provider_flag(data):
    if data.get("local"):
        return "--ollama"
    return "--claude" if data.get("claude") else "--model"


def cloud_environment(proc,studio,provider=None):
    env = QProcessEnvironment.systemEnvironment()
    for variable in PROVIDERS:
        env.remove(variable)
    if provider and studio.keys.get(provider):
        env.insert(provider,studio.keys[provider])
    proc.setProcessEnvironment(env)


class Studio(QMainWindow):
    steps = ["Import", "Plan", "Generate", "Review", "Export"]

    def __init__(self, *, session_settings=None):
        super().__init__()
        self.session_settings = (session_settings if session_settings is not None
                                 else QSettings("Book2Slides", "Book2Slides"))
        self.setWindowTitle("Book2Slides")
        self.setWindowIcon(QIcon(logo()))
        self.resize(1280, 850)
        self.setMinimumSize(960, 690)
        self.setAcceptDrops(True)
        self.setStyleSheet(STYLE)
        self.proc = None
        self.root = None
        self.data = {}
        self.blocks = []
        self.course = None
        self.selected = 0
        self.parent_dir = self.last_directory("project_location", Path.home() / "Book2Slides")
        base = QWidget()
        base.setObjectName("base")
        self.setCentralWidget(base)
        self.stack = QVBoxLayout(base)
        self.stack.setContentsMargins(0,0,0,0)
        self.stack.setSpacing(0)
        head = box(self.stack, "header", True, 13)
        head.addSpacing(7)
        icon = QLabel()
        icon.setPixmap(logo().scaled(35,35,Qt.KeepAspectRatio,Qt.SmoothTransformation))
        head.addWidget(icon)
        head.addWidget(label("Book2Slides","brand"))
        self.caption = label("","project")
        head.addWidget(self.caption,1)
        self.new_btn = button("New project", self.reset, "dark")
        self.open_btn = button("Open project", self.open_project, "dark")
        self.recent_btn = QPushButton("Recent projects")
        self.recent_btn.setObjectName("dark")
        self.recent_menu = QMenu(self.recent_btn)
        self.recent_btn.setMenu(self.recent_menu)
        self.recent_menu.aboutToShow.connect(self.refresh_recent_projects)
        self.models_btn = button("Local models",self.manage_models,"dark")
        self.keys = {variable:os.environ.get(variable,"").strip() for variable in PROVIDERS}
        self.saved_keys=set()
        self.key_errors=set()
        self.loading_keys=set()
        self.openai_btn = button("OpenAI API",lambda:self.configure_api(OPENAI),"dark")
        head.addWidget(self.openai_btn)
        self.claude_btn = button("Claude API",lambda:self.configure_api(claude.KEY),"dark")
        head.addWidget(self.claude_btn)
        head.addWidget(self.models_btn)
        head.addWidget(self.new_btn)
        head.addWidget(self.open_btn)
        head.addWidget(self.recent_btn)
        head.addSpacing(7)
        nav = box(self.stack,"nav",True,gap=0)
        nav.addStretch()
        self.tabs = []
        for i, title in enumerate(self.steps):
            b = button("", lambda i=i: self.page(i),"step")
            b.setCheckable(True)
            self.tabs.append(b)
            nav.addWidget(b)
        nav.addStretch()
        self.busy = QProgressBar()
        self.busy.setRange(0,100)
        self.busy.setTextVisible(False)
        self.busy.hide()
        self.stack.addWidget(self.busy)
        self.center = box(self.stack,pad=22,gap=15,stretch=1)
        bottom = box(self.stack,"bottom",True,13)
        self.back = button("Back",lambda: self.page(self.stage-1))
        bottom.addWidget(self.back)
        self.status = label("","muted",True)
        bottom.addWidget(self.status,1)
        self.run_info = None
        self.log_button = button("Run log",self.show_log)
        self.log_button.setEnabled(False)
        bottom.addWidget(self.log_button)
        bottom.addWidget(button("Developer Workspace", self.open_developer_workspace))
        self.cancel = button("Stop",self.stop)
        self.cancel.hide()
        bottom.addWidget(self.cancel)
        self.next = button("",lambda: self.action(),"main")
        bottom.addWidget(self.next)
        self.reset()

    def restore_keys(self):
        def loaded(provider,ok,value):
            self.loading_keys.discard(provider)
            if not ok:
                self.key_errors.add(provider)
            elif value:
                self.keys[provider]=value
                self.saved_keys.add(provider)
                if self.stage==2:
                    self.provider_hint()
        for provider in PROVIDERS:
            self.loading_keys.add(provider)
            keyring(self,provider,"lookup",lambda ok,value,p=provider:loaded(p,ok,value))

    def ensure_key(self,provider):
        if provider in self.loading_keys:
            self.status.setText("Waiting for your login keyring. Try again after it unlocks.")
            return False
        if not self.keys[provider]:
            self.configure_api(provider)
        return bool(self.keys[provider])

    def configure_api(self,provider):
        if provider in self.loading_keys:
            self.status.setText("Waiting for your login keyring. Try again after it unlocks.")
            return
        dialog = ConnectionDialog(self,provider,self.keys[provider],provider in self.saved_keys,
                                  provider in self.key_errors)
        result = dialog.exec()
        if result:
            name = PROVIDERS[provider][0]
            if result==2:
                self.saved_keys.discard(provider)
                self.keys[provider]=""
                message=" key cleared." if provider not in self.key_errors else " session cleared. Keyring unavailable."
            else:
                self.keys[provider]=dialog.key.text().strip() or dialog.current
                message=" key set for this session."
                if result==3:
                    self.saved_keys.add(provider)
                    self.key_errors.discard(provider)
                    message=" key saved in your desktop keyring."
            self.status.setText(name+message)
            if self.stage==2:
                self.provider_hint()
        dialog.current = ""
        dialog.key.clear()
        dialog.deleteLater()

    def manage_models(self):
        current = ""
        if self.stage==0 and self.planner.currentIndex()==2:
            current = self.outline_model.text()
        elif self.stage==2 and self.provider.currentData()=="ollama":
            current = self.model.text()
        dialog = Models(self,current)
        if dialog.exec():
            if self.stage==0:
                self.planner.setCurrentIndex(2)
                self.outline_model.setText(dialog.choice)
            elif self.stage==2 and self.provider.isEnabled():
                self.provider.setCurrentIndex(self.provider.findData("ollama"))
                self.model.setText(dialog.choice)
            else:
                self.status.setText("Default local model saved for future drafts · "+dialog.choice)

    def reset(self):
        self.data = {"stage":0, "demo":False, "audience":"Engineering students", "wpm":135}
        self.blocks = []
        self.root = self.course = None
        self.selected = 0
        self.page(0)

    def page(self, stage):
        if self.proc:
            return
        self.stage = stage
        while self.center.count():
            w = self.center.takeAt(0).widget()
            w.hide()
            w.deleteLater()
        self.caption.setText("    /    " + self.data.get("name","New course")[:55])
        for i,b in enumerate(self.tabs):
            b.setText(("✓" if i < stage else str(i+1))+"   "+self.steps[i])
            b.setChecked(i==stage)
            b.setEnabled(i<=self.data["stage"])
        self.back.setVisible(stage>0)
        self.next.setEnabled(True)
        self.status.setText("")
        [self.import_page,self.plan_page,self.generate_page,self.review_page,self.export_page][stage]()

    def title(self, text, info):
        bar = box(self.center,horizontal=True)
        bar.addWidget(label(text,"heading"),1)
        bar.addWidget(label(info,"badge"))
        return bar

    def proceed(self, text, fn, status):
        self.next.setText(text)
        self.action = fn
        self.status.setText(status)

    def save(self, stage):
        self.data["stage"] = stage
        path = self.root / "project.b2s"
        atomic(path, encode(self.data))
        self.remember_project(path)

    def last_directory(self, key, default=None):
        location = self.session_settings.value(f"directories/{key}", "", type=str)
        return Path(location) if location and Path(location).is_dir() else (default or Path.home())

    def remember_directory(self, key, path):
        self.session_settings.setValue(f"directories/{key}", str(path.resolve()))

    def recent_projects(self):
        paths = self.session_settings.value("projects/recent", [], type=list)
        return [Path(path) for path in paths if isinstance(path, str) and path]

    def remember_project(self, path):
        path = path.resolve()
        recent = [path] + [previous for previous in self.recent_projects() if previous != path]
        self.session_settings.setValue("projects/recent", [str(p) for p in recent[:10]])
        self.remember_directory("project", path.parent)

    def refresh_recent_projects(self):
        self.recent_menu.clear()
        for path in self.recent_projects():
            action = self.recent_menu.addAction(str(path.parent).replace("&", "&&"))
            action.setEnabled(path.is_file())
            if not action.isEnabled():
                action.setText(action.text() + " (unavailable)")
            action.triggered.connect(lambda checked=False, project=path: self.try_restore(project))
        if self.recent_menu.isEmpty():
            self.recent_menu.addAction("No recent projects").setEnabled(False)

    def try_restore(self, path):
        try:
            self.restore(path)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self.problem(str(exc))

    def open_project(self):
        path = QFileDialog.getOpenFileName(self,"Open a project",str(self.last_directory("project", self.parent_dir)),
                                          "Book2Slides (project.b2s)")[0]
        if path:
            self.try_restore(Path(path))

    def restore(self, path):
        data = load(path)
        if not Path(data["source"]).exists():
            raise ValueError("Restore the original source before reopening.")
        if not 1 <= data["stage"] <= 4:
            raise ValueError("Invalid project stage")
        root = path.resolve().parent
        blocks = load(root / "blocks.json")
        course = load(root / "course/course.json") if data["stage"] >= 3 else None
        self.root, self.data = root, data
        self.parent_dir = root.parent
        self.blocks = blocks
        self.selected = 0
        self.course = course
        self.page(data["stage"])
        self.remember_project(path)

    def working(self, yes):
        for widget in [self.next,self.back,self.open_btn,self.recent_btn,self.new_btn,self.models_btn,self.claude_btn,self.openai_btn,self.center.parentWidget()]:
            widget.setEnabled(not yes)
        for i,b in enumerate(self.tabs):
            b.setEnabled(not yes and i<=self.data["stage"])
        self.cancel.setVisible(yes)
        self.busy.setVisible(yes)

    def show_log(self):
        if not self.run_info:
            return
        run = self.run_info
        dialog = QDialog(self)
        dialog.setWindowTitle("Book2Slides run log")
        dialog.resize(760,490)
        form = QVBoxLayout(dialog)
        form.addWidget(label("Run diagnostics","heading"))
        form.addWidget(label("Review before sharing. The report omits document contents, file paths and API keys.","muted",True))
        content = QPlainTextEdit()
        content.setReadOnly(True)
        form.addWidget(content,1)
        form.addWidget(label(str(run.path) if run.path else "In memory only. Log folder unavailable.","muted",True))
        actions = box(form,horizontal=True)
        if run.path:
            actions.addWidget(button("Open folder",lambda:reveal(run.path.parent)))
        actions.addStretch()
        actions.addWidget(button("Close",dialog.close))
        copy = button("Copy log",lambda:self.copy_log(run),"main")
        actions.addWidget(copy)
        last = -1
        def refresh():
            nonlocal last
            if len(run.lines)!=last:
                last = len(run.lines)
                content.setPlainText("\n".join(run.lines))
                content.verticalScrollBar().setValue(content.verticalScrollBar().maximum())
        refresh()
        timer = QTimer(dialog)
        timer.timeout.connect(refresh)
        timer.start(500)
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.show()

    def copy_log(self,run):
        QApplication.clipboard().setText("\n".join(run.lines))
        self.status.setText("Run log copied. Review it before sharing.")

    def command(self, args, success, message):
        if self.proc:
            return
        proc = self.proc = QProcess(self)
        provider = claude.KEY if "--claude" in args else OPENAI if "--model" in args else None
        cloud_environment(proc,self,provider if "--consent" in args else None)
        env = proc.processEnvironment()
        env.insert("B2S_PROGRESS","1")
        proc.setProcessEnvironment(env)
        run = self.run_info = progress.Run(args)
        self.log_button.setEnabled(True)
        self.busy.setValue(0)
        self.working(True)
        self.status.setText(message)
        def tick():
            if self.proc is proc and not self.stopping:
                self.busy.setValue(run.percent)
                self.status.setText(run.display())
        timer = QTimer(proc)
        timer.timeout.connect(tick)
        timer.start(400)
        self.stopping = False
        proc.setProgram(sys.executable)
        proc.setArguments(["-u", str(Path(book2slides.__file__).resolve()), *map(str,args)])
        proc.setProcessChannelMode(QProcess.SeparateChannels)
        output = bytearray()
        def drain():
            output.extend(bytes(proc.readAllStandardOutput()))
        proc.readyReadStandardOutput.connect(drain)
        errors = []
        pending = bytearray()
        def stderr(final=False):
            pending.extend(bytes(proc.readAllStandardError()))
            while b"\n" in pending or (final and pending):
                line,_,tail = pending.partition(b"\n")
                pending[:] = tail
                text = line.decode(errors="replace")
                if text.startswith(progress.PREFIX):
                    try:
                        phase,count,total = json.loads(text[len(progress.PREFIX):])
                        run.advance(phase,count,total)
                        tick()
                    except (ValueError,TypeError):
                        pass
                else:
                    errors.append(text)
        proc.readyReadStandardError.connect(stderr)
        def finish(code):
            if self.proc is not proc:
                return
            drain()
            timer.stop()
            stderr(True)
            error = "\n".join(errors) or ("Worker could not start" if proc.error()==QProcess.FailedToStart else "Worker terminated")
            self.proc = None
            self.working(False)
            proc.deleteLater()
            if self.stopping:
                run.finish("Stopped by user")
                self.status.setText("Stopped. Saved drafts are available for the next run.")
            elif code:
                run.finish(f"Failed (exit {code}) · "+progress.safe_error(error))
                self.status.setText("Failed. Open Run log to copy diagnostics.")
                self.problem(error.strip().split("error: ")[-1][-1000:] or "Could not run Book2Slides.")
            else:
                text = output.decode(errors="replace")
                consent = re.search(r"--consent ([0-9a-f]{64})\s*$", text)
                if consent:
                    run.finish("Preview ready · awaiting approval")
                    self.confirm_cloud(text, args, success, message, consent[1])
                else:
                    run.finish("Completed")
                    self.busy.setValue(100)
                    success(text)
        proc.finished.connect(lambda code,status: finish(code))
        proc.errorOccurred.connect(lambda err: finish(1) if err==QProcess.FailedToStart else None)
        proc.start()

    def confirm_cloud(self, text, args, success, message, code):
        dialog = QDialog(self)
        dialog.setWindowTitle("Confirm cloud request")
        dialog.resize(760,590)
        form = QVBoxLayout(dialog)
        form.addWidget(label("Review the selected text before sending","section"))
        provider = "Anthropic (Claude)" if "--claude" in args else "OpenAI"
        estimate = next((line for line in text.splitlines() if line.startswith("Estimated cost    ")),"")
        if estimate:
            form.addWidget(label(estimate,"badge",True))
        form.addWidget(label(provider+" · Approximate standard rates. Output length and retries can change the bill. Image files stay local.","muted",True))
        content = QPlainTextEdit()
        content.setPlainText(text.rstrip().rsplit("\n",1)[0].replace(estimate+"\n","",1) if estimate else text.rstrip().rsplit("\n",1)[0])
        content.setReadOnly(True)
        form.addWidget(content)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        buttons.addButton("Send to "+provider,QDialogButtonBox.AcceptRole)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addWidget(buttons)
        if dialog.exec() and self.ensure_key(claude.KEY if "--claude" in args else OPENAI):
            self.command([*args,"--consent",code],success,message)
        else:
            self.status.setText("Cancelled before sending.")

    def stop(self):
        if self.proc and self.proc.processId():
            self.stopping = True
            self.status.setText("Stopping…")
            try:
                os.kill(self.proc.processId(),signal.SIGINT)
            except ProcessLookupError:
                pass

    def closeEvent(self,event):
        queue=getattr(self,"video_queue",None)
        if queue and queue.proc:
            queue.showNormal()
            queue.raise_()
            queue.status.setText("Stop the video queue or wait for it to finish before closing Book2Slides.")
            event.ignore()
            return
        if self.proc:
            self.stop()
            event.ignore()
        else:
            event.accept()

    def problem(self, text):
        dialog = QMessageBox(QMessageBox.Warning,"Book2Slides","",parent=self)
        dialog.setTextFormat(Qt.PlainText)
        dialog.setText(str(text))
        run = self.run_info
        if run and "Failed (exit" in run.lines[-1]:
            copy = dialog.addButton("Copy log",QMessageBox.ActionRole)
            dialog.addButton(QMessageBox.Close)
            dialog.exec()
            if dialog.clickedButton()==copy:
                self.copy_log(run)
        else:
            dialog.exec()

    def dragEnterEvent(self,event):
        if not self.proc and self.stage==0 and event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self,event):
        if self.stage==0 and not self.proc:
            self.inspect(Path(event.mimeData().urls()[0].toLocalFile()))

    def pdf_sample(self):
        from b2s_pdf_sample import sample_pdf
        self.demo_folder = tempfile.TemporaryDirectory()
        path = Path(self.demo_folder.name)/"Signal-Processing.pdf"
        sample_pdf(path,sample().parent/"window.png")
        self.inspect(path,True)

    def pdf_import(self,right):
        pages = [b for b in self.blocks if b["kind"]=="PDFPage"]
        count = len(pages)
        row = box(right,horizontal=True,gap=8)
        row.addWidget(label("PAGE RANGE","eyebrow"),1)
        self.first, self.last = QSpinBox(), QSpinBox()
        saved = self.data.get("section") or f"pages:1-{count}"
        start,end = map(int,saved[6:].split("-"))
        for name,control,value in (("From",self.first,start),("To",self.last,end)):
            row.addWidget(label(name))
            control.setRange(1,count)
            control.setValue(value)
            control.setAccessibleName(name+" PDF page")
            row.addWidget(control)
        row.addWidget(label(f"of {count}","muted"))
        def prepare_math(first=None,last=None,pilot=False):
            from b2s_prep_gui import Preparation
            dialog = Preparation(self,self.data["source"],first or self.first.value(),last or self.last.value())
            if dialog.exec() and dialog.prepared_source:
                self.data["pilot"] = bool(pilot)
                self.inspect(dialog.prepared_source)
        row.addWidget(button("Prepare equations · Colab",prepare_math,"dark"))
        def pilot():
            from b2s_colab import pilot_range
            anchors=sorted({b["start"] for b in self.blocks if b["level"]})
            first,last=pilot_range(self.first.value(),self.last.value(),anchors,20)
            self.first.setValue(first); self.last.setValue(last)
            prepare_math(first,last,True)
        row.addWidget(button("Test one chapter first",pilot))
        self.pdf_index = QComboBox()
        self.pdf_index.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        headings = {b["start"]:b["title"] for b in self.blocks if b["level"]}
        title = ""
        for p in pages:
            n = p["start"]
            title = headings.get(n,title)
            self.pdf_index.addItem(f"Page {n}    /    {title[:64]}",n)
        right.addWidget(self.pdf_index)
        self.pdf_preview = Preview()
        right.addWidget(self.pdf_preview,1)
        self.summary = label("","muted",True)
        right.addWidget(self.summary)
        def display():
            self.pdf_preview.pdf(self.data["source"],self.pdf_index.currentData())
        def update(first):
            if self.first.value()>self.last.value():
                if first:
                    self.last.setValue(self.first.value())
                else:
                    self.first.setValue(self.last.value())
            a,b = self.first.value(),self.last.value()
            self.scope = f"pages:{a}-{b}"
            selected = pages[a-1:b]
            counts = [fig["pdf"]["kind"] for p in selected for fig in p["figures"]]
            self.status.setText("    ·    ".join([f"{len(selected)} pages selected"]+
                [f"{counts.count(k)} {k.lower()}"+("s" if counts.count(k)!=1 else "")
                 for k in ["Figure","Table","Equation"]]))
            blank = [p["start"] for p in selected if any(w.startswith("No text") for w in p["warnings"])]
            self.next.setEnabled(len(blank)<len(selected))
            self.summary.setText("OCR needed on pages "+", ".join(map(str,blank[:12])) if blank else
                f"Pages {a}–{b}    ·    Check reading order and visual boundaries before approval.")
            self.pdf_index.setCurrentIndex(a-1 if first else b-1)
        self.pdf_index.currentIndexChanged.connect(display)
        self.first.valueChanged.connect(lambda:update(True))
        self.last.valueChanged.connect(lambda:update(False))
        update(True)
        display()

    def compare_pdf(self):
        item,_,board,i,path,_ = self.items[self.selected]
        row = board["slides"][i]
        blocks = load(self.root/"course"/item["folder"]/"sources.json")
        from b2s_colab import cited_pdf_pages, digest
        from b2s_pdf import fingerprint

        source = Path(self.data["source"])
        link = self.data.get("original_pdf")
        if link and digest(source) != link["markdown_sha256"]:
            self.problem("The prepared Markdown changed. Re-export it from the Colab ZIP to restore exact page links.")
            return
        pdf = Path(link["pdf"]) if link else source
        expected = link["pdf_sha256"] if link else self.data.get("pdf_hash")
        if link and not pdf.is_file():
            selected, _ = QFileDialog.getOpenFileName(
                self, "Locate the original PDF", str(self.last_directory("source")), "PDF (*.pdf)")
            if not selected:
                return
            pdf = Path(selected)
        if not pdf.is_file() or (expected and fingerprint(pdf) != expected):
            self.problem("This PDF does not match the original textbook used to prepare the source.")
            return
        selected_blocks = [blocks[key] for key in row["source_ids"] if key in blocks]
        pages = cited_pdf_pages(selected_blocks, link)
        if not pages:
            self.problem("This slide has no citation linked to a PDF page.")
            return
        if link and str(pdf) != link["pdf"]:
            link["pdf"] = str(pdf.resolve())
            self.save(self.data["stage"])
        dialog = QDialog(self)
        dialog.setObjectName("base")
        dialog.setWindowTitle("Compare with textbook")
        dialog.resize(1220,730)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(20,18,20,18)
        header = box(layout,horizontal=True)
        header.addWidget(label("Compare with textbook","heading"),1)
        header.addWidget(label(pdf.name,"muted"))
        body = box(layout,horizontal=True,stretch=1,gap=16)
        left = box(body,"card",pad=14,stretch=4)
        combo = QComboBox()
        for p in pages:
            combo.addItem(f"Original PDF page {p}",p)
        pages_bar = box(left, horizontal=True)
        pages_bar.addWidget(combo, 1)
        zoom = QComboBox()
        zoom.addItem("Fit page", 0)
        zoom.addItem("Actual size", 1)
        zoom.addItem("200% zoom", 2)
        pages_bar.addWidget(zoom)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setAlignment(Qt.AlignCenter)
        original = Preview()
        scroll.setWidget(original)
        left.addWidget(scroll, 1)

        def update_zoom():
            factor = zoom.currentData()
            scroll.setWidgetResizable(not factor)
            if factor:
                original.resize(original.image.size() * factor)

        def display():
            try:
                original.pdf(pdf, combo.currentData())
                update_zoom()
            except (OSError, ValueError, RuntimeError) as exc:
                original.image = QPixmap()
                original.setText(str(exc))

        combo.currentIndexChanged.connect(display)
        zoom.currentIndexChanged.connect(update_zoom)
        display()
        right = box(body,stretch=6)
        right.addWidget(label(f"LECTURE {item['number']:02}    /    SLIDE {i+1:02}","eyebrow"))
        slide = Preview()
        right.addWidget(slide,1)
        slide.display(path,row["title"]+"\n"+row["body"])
        notes = box(right,"card",pad=16)
        notes.addWidget(label("Speaker notes","section"))
        text = QPlainTextEdit(row["notes"])
        text.setReadOnly(True)
        text.setMaximumHeight(100)
        notes.addWidget(text)
        bar = box(layout,horizontal=True)
        bar.addWidget(label("Check the slide and narration against the cited PDF page.","muted"),1)
        bar.addWidget(button("Close",dialog.accept,"main"))
        dialog.exec()

    def import_page(self):
        tex = self.data.get("tex",False)
        self.title("Import a textbook", "LaTeX   ·   Local import" if tex else "PDF, text, Markdown & LaTeX   ·   Local import")
        row = box(self.center,horizontal=True,stretch=1,gap=18)
        left = box(row,"card",pad=22,stretch=5)
        left.addWidget(label("SOURCE DOCUMENT","eyebrow"))
        left.addWidget(label(self.data.get("name","Choose a book or chapter"),"section",True))
        left.addWidget(label("Drop a PDF, .txt, .tex or .md file here. For a multi-file book, choose the main LaTeX file.","muted",True))
        choose = box(left,horizontal=True)
        choose.addWidget(button("Browse files",self.browse))
        choose.addWidget(button("Chapter folder",self.browse_folder))
        left.addWidget(button("Import Colab results", self.import_colab_results))
        examples = box(left,horizontal=True,gap=8)
        examples.addWidget(button("Markdown sample",lambda:self.inspect(sample(),True)))
        examples.addWidget(button("LaTeX sample",lambda:self.inspect(textbook(),True)))
        examples.addWidget(button("PDF sample",self.pdf_sample))
        left.addSpacing(7)
        left.addWidget(label("Audience"))
        self.audience = QLineEdit(self.data["audience"])
        left.addWidget(self.audience)
        left.addWidget(label("Outline method"))
        self.planner = QComboBox()
        self.planner.addItems(["Local   ·   Use chapter headings","OpenAI   ·   Suggest a lecture plan","Ollama   ·   Local AI outline","Claude   ·   Anthropic API","Book mode   ·   Segment textbook locally"])
        left.addWidget(self.planner)
        self.outline_model = QLineEdit()
        self.outline_model.setPlaceholderText("Model name for outline generation")
        self.outline_model.hide()
        def outline_provider(index):
            self.outline_model.setVisible(index in (1,2,3))
            self.outline_model.setText(preference() if index==2 else claude.DEFAULT if index==3 else "")
            self.outline_model.setPlaceholderText("Choose a tag in Local models" if index==2 else "Claude model ID" if index==3 else "OpenAI model name")
        self.planner.currentIndexChanged.connect(outline_provider)
        self.planner.setCurrentIndex(self.data.get("outline_index",0))
        self.outline_model.setText(self.data.get("outline_tag",""))
        left.addWidget(self.outline_model)
        left.addWidget(label("Project location"))
        target = box(left,horizontal=True)
        self.location = QLineEdit(str(self.parent_dir))
        self.location.setReadOnly(True)
        target.addWidget(self.location)
        target.addWidget(button("Choose",self.choose_parent))
        left.addStretch()
        right = box(row,"card",pad=22,stretch=6)
        self.proceed("Create outline  →",self.plan,"No chapter selected")
        if self.data.get("pdf"):
            return self.pdf_import(right)
        self.section = QComboBox()
        self.section.addItem("Entire source",None)
        self.chapters = None
        levels = [b["level"] for b in self.blocks if b["level"]]
        level = 2 if tex and 2 in levels else min(levels,default=1)
        top = [b for b in self.blocks if b["level"] == level]
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setPlaceholderText("Import a textbook to see its chapters, source text and warnings.")
        if len(top)>1:
            bar = box(right,horizontal=True)
            bar.addWidget(label("CHAPTERS","eyebrow"),1)
            bar.addWidget(button("All",lambda:self.tick(True)))
            bar.addWidget(button("None",lambda:self.tick(False)))
            self.chapters = QListWidget()
            self.chapters.setMaximumHeight(212)
            self.chapters.setMinimumHeight(104)
            self.chapters.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            saved = (self.data.get("section") or "").split(",")
            for n,b in enumerate(top,1):
                item = QListWidgetItem(f"{n:02}     {b['title']}     ·     {b['file']}")
                item.setData(Qt.UserRole,b["id"])
                item.setToolTip(b["file"]+"  ·  "+b["title"])
                item.setCheckState(Qt.Checked if not saved[0] or b["id"] in saved else Qt.Unchecked)
                self.chapters.addItem(item)
            self.chapters.itemChanged.connect(self.update_selection)
            right.addWidget(self.chapters,1)
        else:
            right.addWidget(label("CHAPTER CONTENTS","eyebrow"))
            for b in self.blocks:
                if b["level"]:
                    self.section.addItem(f"{b['title']}   ·   line {b['start']}", b["id"])
            self.section.setCurrentIndex(max(0,self.section.findData(self.data.get("section"))))
            self.section.currentIndexChanged.connect(self.update_selection)
            right.addWidget(self.section)
        self.summary = label("","muted",True)
        right.addWidget(self.summary)
        right.addWidget(self.details,1)
        self.update_selection()

    def tick(self,checked):
        self.chapters.blockSignals(True)
        for i in range(self.chapters.count()):
            self.chapters.item(i).setCheckState(Qt.Checked if checked else Qt.Unchecked)
        self.chapters.blockSignals(False)
        self.update_selection()

    def update_selection(self):
        self.scope = self.section.currentData()
        selected = [Block(**b) for b in self.blocks]
        count = ""
        if self.chapters is not None:
            size = self.chapters.count()
            keys = [self.chapters.item(i).data(Qt.UserRole) for i in range(size)
                    if self.chapters.item(i).checkState()==Qt.Checked]
            count = f"{len(keys)} of {size} chapters selected    ·    "
            self.scope = ",".join(keys) if len(keys)<size else None
            if not keys:
                selected = []
        if self.scope and selected:
            selected = select(selected,self.scope)
        warnings = [f"{b.file}:{b.start}   {w}" for b in selected for w in b.warnings]
        preview = [f"{b.file}   ·   {b.start}–{b.end}\n{b.text}" for b in selected[:100]]
        if len(selected)>100:
            preview.append("Showing the first 100 source blocks. All selected blocks will be included.")
        self.details.setPlainText("\n\n".join(warnings+preview))
        self.summary.setText(count+(("1 warning" if len(warnings)==1 else f"{len(warnings)} warnings") if warnings else "No warnings") if self.blocks else "")
        values = [(len(selected),"block"),(sum(len(b.figures) for b in selected),"figure"),
                  (sum(len(b.math) for b in selected),"equation")]
        self.status.setText("    ·    ".join(f"{n} {k}" + ("" if n==1 else "s") for n,k in values)
                            if self.blocks else "No source selected")
        self.next.setEnabled(bool(selected))

    def browse_folder(self):
        name = QFileDialog.getExistingDirectory(self,"Choose a folder of standalone chapters",str(self.last_directory("source")))
        if name:
            self.remember_directory("source", Path(name))
            self.inspect(Path(name))

    def choose_parent(self):
        path = QFileDialog.getExistingDirectory(self,"Choose parent folder",str(self.parent_dir))
        if path:
            self.parent_dir = Path(path)
            self.remember_directory("project_location", self.parent_dir)
            self.location.setText(path)

    def browse(self):
        name = QFileDialog.getOpenFileName(self,"Import a book or chapter",str(self.last_directory("source")),"Textbook (*.pdf *.txt *.tex *.md *.markdown)")[0]
        if name:
            self.remember_directory("source", Path(name).parent)
            self.inspect(Path(name))

    def open_developer_workspace(self):
        from b2s_developer import DeveloperWorkspace
        for window in self.findChildren(DeveloperWorkspace):
            if window.isVisible():
                window.showNormal()
                window.raise_()
                window.activateWindow()
                return
        DeveloperWorkspace(self).show()

    def import_colab_results(self):
        from b2s_prep_gui import Preparation
        archive, _ = QFileDialog.getOpenFileName(
            self, "Open downloaded Colab results", str(self.last_directory("colab_results")), "Colab results (*.zip)")
        if not archive:
            return
        self.last_colab_archive = Path(archive)
        self.remember_directory("colab_results", self.last_colab_archive.parent)
        pdf, _ = QFileDialog.getOpenFileName(
            self, "Choose the original PDF",
            str(self.last_directory("source", Path(archive).parent)), "PDF (*.pdf)")
        if not pdf:
            return
        self.last_colab_pdf = Path(pdf)
        self.remember_directory("source", self.last_colab_pdf.parent)
        try:
            dialog = Preparation(self, pdf)
        except (OSError, ValueError) as exc:
            self.problem(str(exc))
            return
        if dialog.load_archive(archive, use_archive_range=True) and dialog.exec() and dialog.prepared_source:
            self.inspect(dialog.prepared_source)

    def inspect(self,path,demo=False):
        path = path.resolve()
        if not path.is_dir() and (path.suffix.lower() not in (".txt",".md",".markdown",".tex",".pdf") or not path.is_file()):
            raise ValueError("Choose a PDF, text, Markdown or LaTeX file.")
        def ready(text):
            audience = self.audience.text()
            outline_index = self.planner.currentIndex()
            outline_tag = self.outline_model.text()
            self.reset()
            self.data.update(outline_index=outline_index,outline_tag=outline_tag)
            self.blocks = json.loads(text)
            if sum(len(b["text"].split()) for b in self.blocks)>20000 and outline_index==0:
                self.data["outline_index"]=4
            heading = next((b["title"] for b in self.blocks if b["level"]),path.stem)
            tex = path.suffix.lower()==".tex"
            if tex:
                match = re.search(r"\\title\s*\{([^{}]+)\}",path.read_text(encoding="utf8")[:64000])
                if match:
                    heading = match[1]
            pdf = path.suffix.lower()==".pdf"
            self.data.update(source=str(path),pdf=pdf,name=path.name if path.is_dir() or pdf else heading,
                             demo=demo,tex=tex,audience=audience)
            if path.suffix.lower() in (".md", ".markdown"):
                from b2s_colab import read_source_link
                try:
                    original_pdf = read_source_link(path)
                except (OSError, ValueError):
                    original_pdf = None
                if original_pdf:
                    self.data["original_pdf"] = original_pdf
            self.page(0)
        self.command(["inspect",path,"--json"],ready,"Reading chapter and checking figures…")

    def plan(self):
        if not self.audience.text().strip():
            raise ValueError("Enter the intended audience.")
        if self.planner.currentIndex() in (1,2,3) and not self.outline_model.text().strip():
            raise ValueError("Enter a model name for the outline.")
        if self.planner.currentIndex()==3:
            claude.model_id(self.outline_model.text().strip())
        self.parent_dir.mkdir(parents=True,exist_ok=True)
        root = Path(tempfile.mkdtemp(prefix="Course-",dir=self.parent_dir))
        self.data.update(audience=self.audience.text().strip(),section=self.scope)
        if self.data["demo"] and self.data.get("pdf"):
            path = Path(self.data["source"])
            shutil.copyfile(path,root/path.name)
            self.data["source"] = str(root/path.name)
        elif self.data["demo"] and self.data.get("tex"):
            for name in ("book.tex","window.png","chapters/samples.tex","chapters/energy.tex","chapters/rms.tex"):
                (root/name).parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(textbook().parent/name,root/name)
            self.data["source"] = str(root/"book.tex")
        elif self.data["demo"]:
            for name in ("course.md","window.png"):
                shutil.copyfile(sample().parent/name,root/name)
            self.data["source"] = str(root/"course.md")
        args = ["plan",self.data["source"],root/"outline.json","--audience",self.data["audience"]]
        self.data["ai_outline"] = self.planner.currentIndex() in (1,2,3)
        if self.planner.currentIndex()==4:
            args += ["--book"]
        self.data.update(outline_index=self.planner.currentIndex(),outline_tag=self.outline_model.text().strip(),
                         local=self.planner.currentIndex()==2,claude=self.planner.currentIndex()==3,model=None)
        if self.data["ai_outline"]:
            args += [provider_flag(self.data),self.outline_model.text().strip()]
            self.data["model"] = self.outline_model.text().strip()
        if self.data["section"]:
            args += ["--section",self.data["section"]]
        def ready(text):
            if self.data.get("pdf"):
                from b2s_pdf import fingerprint
                self.data["pdf_hash"] = fingerprint(Path(self.data["source"]))
            self.root = root
            self.course = None
            atomic(root/"blocks.json",encode(self.blocks))
            self.save(1)
            self.page(1)
        self.command(args,ready,"Ollama is planning lectures locally…" if self.data["local"] else "Preparing the outline…")

    def plan_page(self):
        self.outline = load(self.root/"outline.json")
        lessons = self.outline["lessons"]
        frozen = (self.root/"course/settings.json").exists()
        total = len(lessons)
        self.chapter_labels={}
        if self.outline.get("model")=="offline-book":
            from b2s_book import hierarchy
            groups=hierarchy(self.outline)
            self.chapter_labels={n-1:g["title"] for g in groups for n in g["lectures"]}
        self.title("Plan your lectures",f"{total} lecture{'s' if total!=1 else ''}   ·   {len(self.outline['sources'])} source blocks")
        body = box(self.center,horizontal=True,stretch=1,gap=18)
        left = box(body,"card",pad=18,stretch=4)
        left.addWidget(label("LECTURE ORDER","eyebrow"))
        self.lessons = QListWidget()
        left.addWidget(self.lessons,1)
        passages = {b["id"]:b["text"] for b in self.outline["sources"]}
        self.supported = [numbers(" ".join(passages[k] for k in l["source_ids"])) for l in lessons]
        self.issues = [number_issues(l,values) for l,values in zip(lessons,self.supported)]
        for i in range(total):
            self.lessons.addItem(self.lesson_label(i))
        arrows = box(left,horizontal=True)
        for text,delta in (("↑   Move up",-1),("↓   Move down",1)):
            mover = button(text,lambda d=delta:self.move(d))
            mover.setDisabled(frozen)
            arrows.addWidget(mover)
        self.number_warning = QPlainTextEdit()
        self.number_warning.setReadOnly(True)
        self.number_warning.setStyleSheet("color:#8b4300;background:#fff4dd;border:1px solid #edca87")
        self.number_warning.setFixedHeight(85)
        left.addWidget(self.number_warning)
        left.addWidget(label("REVIEW NOTES · ONE PER LINE","eyebrow"))
        self.review_notes = QPlainTextEdit()
        self.review_notes.setReadOnly(frozen)
        self.review_notes.setMaximumHeight(94)
        left.addWidget(self.review_notes)
        right = box(body,"card",pad=20,stretch=6,gap=9)
        right.addWidget(label("LESSON DETAILS","eyebrow"))
        self.topic = QLineEdit()
        self.goals = QPlainTextEdit()
        self.prior = QLineEdit()
        self.prior.setPlaceholderText("Separate prerequisites with commas")
        self.passages = QPlainTextEdit()
        self.passages.setReadOnly(True)
        for title,widget,weight in [("Lecture title",self.topic,0),("Learning objectives · one per line",self.goals,1),
                                    ("Prerequisites",self.prior,0),("Source passages",self.passages,2)]:
            right.addWidget(label(title))
            if weight:
                widget.setMinimumHeight(55)
            if frozen:
                widget.setReadOnly(True)
            right.addWidget(widget,weight)
        self.lessons.currentRowChanged.connect(self.show_lesson)
        restored = sum(len(l.get("restored_ids",[])) for l in lessons)
        self.lessons.setCurrentRow(next((i for i,l in enumerate(lessons)
                                          if self.issues[i] or l.get("restored_ids")),0))
        if not frozen:
            self.review_notes.textChanged.connect(self.update_lesson)
            self.topic.textEdited.connect(self.update_lesson)
            self.goals.textChanged.connect(self.update_lesson)
            self.prior.textEdited.connect(self.update_lesson)
        self.proceed("Continue  →" if frozen else "Approve outline  →",
                     (lambda:self.page(2)) if frozen else self.approve,
                     "This outline is in use. Start another project to change it." if frozen else
                     f"Auto-assigned passages to review before approval · {restored}" if restored else
                     "Check objectives and lecture order before approving. Edits are saved locally.")

    def lesson_label(self,i):
        flag = "Check numbers · " if self.issues[i] else ""
        if self.outline["lessons"][i].get("restored_ids"):
            flag += "Check sources · "
        return f"{i+1:02}     {flag}{self.outline['lessons'][i]['title']}" + ("\n"+self.chapter_labels[i] if i in self.chapter_labels else "")

    def show_numbers(self,i):
        issues = self.issues[i]
        messages = ["Missing from cited passages",*issues] if issues else []
        count = len(self.outline["lessons"][i].get("restored_ids",[]))
        if count:
            messages.append(f"Check source placement · {count} added automatically. Review the marked passages on the right.")
        self.number_warning.setVisible(bool(messages))
        self.number_warning.setPlainText("\n".join(messages))

    def show_lesson(self,n):
        if n<0:
            return
        item = self.outline["lessons"][n]
        self.show_numbers(n)
        self.review_notes.blockSignals(True)
        self.review_notes.setPlainText("\n".join(item["review"]))
        self.review_notes.blockSignals(False)
        self.goals.blockSignals(True)
        self.topic.setText(item["title"])
        self.goals.setPlainText("\n".join(item["objectives"]))
        self.prior.setText(", ".join(item["prerequisites"]))
        self.goals.blockSignals(False)
        restored = set(item.get("restored_ids",[]))
        lines = []
        for b in self.outline["sources"]:
            if b["id"] in item["source_ids"]:
                prefix = "AUTO-ASSIGNED · " if b["id"] in restored else ""
                location = f"page {b['start']}" if self.data.get("pdf") else f"{b['start']}–{b['end']}"
                lines.append(f"{prefix}{b['file']}  ·  {location}\n{b['text']}")
        self.passages.setPlainText("\n\n".join(lines))
        if restored:
            self.passages.find("AUTO-ASSIGNED")

    def update_lesson(self):
        i = self.lessons.currentRow()
        if i<0:
            return
        item = self.outline["lessons"][i]
        item["title"] = self.topic.text().strip()
        item["objectives"] = [s.strip() for s in self.goals.toPlainText().splitlines() if s.strip()]
        if self.sender() is self.prior:
            item["prerequisites"] = [s.strip() for s in self.prior.text().split(",") if s.strip()]
        item["review"] = [s.strip() for s in self.review_notes.toPlainText().splitlines() if s.strip()]
        self.issues[i] = number_issues(item,self.supported[i])
        update_number_warnings(item,self.issues[i])
        self.show_numbers(i)
        self.lessons.item(i).setText(self.lesson_label(i))
        atomic(self.root/"outline.json",encode(self.outline))
        if self.data["stage"]>1:
            self.save(1)
            self.tabs[2].setEnabled(False)

    def move(self,delta):
        i = self.lessons.currentRow()
        j = i+delta
        lessons = self.outline["lessons"]
        if 0<=j<len(lessons):
            lessons.insert(j,lessons.pop(i))
            atomic(self.root/"outline.json",encode(self.outline))
            self.save(1)
            self.page(1)
            self.lessons.setCurrentRow(j)

    def approve(self):
        for i,issues in enumerate(self.issues):
            if issues:
                self.lessons.setCurrentRow(i)
                self.status.setText("Check the highlighted numbers before approval. Your draft is saved locally.")
                return
        target = self.root/f"approved-{uuid.uuid4().hex}.json"
        def ready(text):
            atomic(self.root/"approved.json",target.read_text(encoding="utf8"))
            target.unlink()
            self.save(2)
            self.page(2)
        self.command(["approve",self.data["source"],self.root/"outline.json",target],ready,
                     "Checking the outline against the chapter…")

    def design(self):
        logo_key = self.data.get("logo")
        data = b""
        if logo_key:
            if not re.fullmatch("[0-9a-f]{64}",logo_key):
                raise ValueError("Invalid project logo")
            data = (self.root/(logo_key+".png")).read_bytes()
            if sha256(data).hexdigest()!=logo_key:
                raise ValueError("Project logo changed. Restore the original logo.")
        return Design(self.data.get("theme","atlas"),self.data.get("mode","mixed"),
                      self.data.get("brand",""),data)

    def choose_design(self):
        current = self.design()
        slide = None
        if self.stage==3:
            row = self.items[0][2]["slides"][0]
            slide = dict(title=row["title"],body=row["body"])
        dialog = ThemeDialog(self,current,slide)
        if not dialog.exec() or current==dialog.design:
            return
        new = dialog.design
        key = new.metadata["logo_sha256"]
        if key:
            path = self.root/(key+".png")
            if not path.exists():
                with tempfile.TemporaryDirectory(dir=self.root) as work:
                    temp = Path(work)/"logo.png"
                    temp.write_bytes(new.logo)
                    temp.rename(path)
        self.data.update(theme=new.theme,mode=new.mode,brand=new.brand,logo=key)
        if self.stage==3:
            self.save(2)
            self.page(2)
            self.start_course()
        else:
            self.save(2)
            self.design_button.setText(self.design_text())
            self.tabs[3].setEnabled(False)
            self.tabs[4].setEnabled(False)

    def design_text(self):
        d = self.design()
        return "Slide design    ·    "+THEMES[d.theme].name+"    /    "+d.mode.title()

    def agents(self,index=0):
        from b2s_agent_gui import Studio
        from b2s_draft import approved
        try:
            plan=approved(Path(self.data["source"]),self.root/"approved.json")
            Studio(self,plan,index).exec()
        except (ValueError,OSError,KeyError,RuntimeError) as exc:
            self.problem(str(exc))

    def produce_course(self):
        from b2s_batch_gui import Production
        from b2s_draft import approved
        try:
            plan=approved(Path(self.data["source"]),self.root/"approved.json")
            Production(self,plan).exec()
        except (ValueError,OSError,KeyError,RuntimeError) as exc:
            self.problem(str(exc))

    def generate_page(self):
        plan = load(self.root/"approved.json")
        frozen = (self.root/"course/settings.json").exists()
        bar=self.title("Generate slides", "Outline approved")
        bar.addWidget(button("Agent Studio",lambda:self.agents(max(0,summary.currentRow()))))
        bar.addWidget(button("Course production  ·  3.0",self.produce_course,"main"))
        body = box(self.center,horizontal=True,stretch=1,gap=18)
        left = box(body,"card",pad=20,stretch=5)
        left.addWidget(label("GENERATION SETTINGS","eyebrow"))
        self.provider = QComboBox()
        if self.data["demo"] and (self.data.get("tex") or self.data.get("pdf") or not self.data["section"]) and not self.data.get("ai_outline"):
            self.provider.addItem("Offline sample",False)
        self.provider.addItem("OpenAI API",True)
        self.provider.addItem("Ollama   ·   Local AI","ollama")
        self.provider.addItem("Claude   ·   Anthropic API","claude")
        if self.data.get("model"):
            if self.data.get("local") or self.data.get("claude"):
                self.provider.setCurrentIndex(self.provider.findData("ollama" if self.data.get("local") else "claude"))
            else:
                self.provider.setCurrentIndex(self.provider.findText("OpenAI API"))
        elif preference() and not self.data["demo"]:
            self.provider.setCurrentIndex(self.provider.findData("ollama"))
        left.addWidget(self.provider)
        self.model = QLineEdit(self.data.get("model") or (preference() if self.provider.currentData()=="ollama" else ""))
        self.model.setPlaceholderText("Model name")
        local_row = box(left,horizontal=True,gap=8)
        local_row.addWidget(self.model,1)
        self.manage = button("Manage models",self.manage_models)
        local_row.addWidget(self.manage)
        self.hint = label("","muted",True)
        left.addWidget(self.hint)
        left.addWidget(label("Target minutes per lecture"))
        self.minutes = QDoubleSpinBox()
        self.minutes.setRange(0,180)
        self.minutes.setSpecialValueText("Estimate from source")
        self.minutes.setValue(self.data.get("minutes",0.65 if self.data["demo"] else 0))
        left.addWidget(self.minutes)
        settings = box(left,horizontal=True,gap=10)
        self.level,self.style_choice = QComboBox(),QComboBox()
        for title,control,choices,field in [("Academic level",self.level,quality.LEVELS,"level"),
                                            ("Teaching style",self.style_choice,quality.STYLES,"style")]:
            column = box(settings,stretch=1,gap=5)
            column.addWidget(label(title))
            for key,description in choices.items():
                control.addItem("Use audience" if key=="audience" else key.title(),key)
                control.setItemData(control.count()-1,description,Qt.ToolTipRole)
            control.setCurrentIndex(max(0,control.findData(self.data.get(field))))
            column.addWidget(control)
        self.example = QCheckBox("Explain a worked example when supported")
        self.questions = QCheckBox("Ask opening and comprehension questions")
        self.example.setChecked(self.data.get("worked_example",False))
        self.questions.setChecked(self.data.get("questions",False))
        left.addWidget(self.example)
        left.addWidget(self.questions)
        self.teaching_frozen = frozen
        self.design_button = button(self.design_text(),self.choose_design)
        left.addWidget(self.design_button)
        left.addStretch()
        self.provider.currentIndexChanged.connect(lambda:self.provider_hint(True))
        self.provider_hint()
        for widget in (self.provider,self.model,self.minutes,self.manage):
            widget.setDisabled(frozen)
        right = box(body,"card",pad=20,stretch=6)
        right.addWidget(label("APPROVED LECTURES","eyebrow"))
        right.addWidget(label(self.data["audience"],"section",True))
        summary = QListWidget()
        for i,lesson in enumerate(plan["lessons"],1):
            summary.addItem(f"{i:02}    {lesson['title']}\n        {len(lesson['source_ids'])} source blocks")
        summary.setCurrentRow(0)
        right.addWidget(summary,1)
        if frozen:
            right.addWidget(button("Repair or move lecture to Colab",
                                   lambda: self.lecture_recovery(summary.currentRow()+1)))
        right.addWidget(label("Each lecture gets editable slides, native speaker notes and a source-linked review.","muted",True))
        self.proceed("Resume generation  →" if frozen else "Generate slides  →",self.generate,
                     "Existing drafts will be reused." if frozen else "Review every lecture before PowerPoint export.")

    def lecture_recovery(self, number):
        from b2s_colab import COLAB_URL, lecture_notebook
        from b2s_course import accept_lecture, transfer_context
        from b2s_draft import selection

        source = Path(self.data["source"])
        outline = self.root / "approved.json"
        course = self.root / "course"
        try:
            plan, board, data, identity = transfer_context(source, outline, course, number)
            if (course / "drafts" / f"lecture-{number:03}.json").exists():
                raise ValueError("This lecture is already saved. Select an unfinished lecture.")
        except (OSError, ValueError, KeyError) as exc:
            self.problem(str(exc))
            return

        dialog = QDialog(self)
        dialog.setWindowTitle(f"Recover lecture {number}")
        dialog.resize(730, 500)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label(data[0]["title"], "section", True))
        layout.addWidget(label("The Colab notebook contains this lecture’s source passages. "
                               "Upload it only if you want Google Colab to process that text.", "muted", True))
        row = box(layout, horizontal=True)
        feedback = label("", "muted", True)

        def export():
            name, _ = QFileDialog.getSaveFileName(dialog, "Save lecture notebook",
                str(self.root / f"lecture-{number:03}-colab.ipynb"), "Notebook (*.ipynb)")
            if name:
                try:
                    notebook = lecture_notebook(selection(board, plan, *data), identity, number)
                    Path(name).write_text(encode(notebook), encoding="utf8")
                    feedback.setText("Notebook saved. Upload it to Colab and run the three cells in order.")
                except (OSError, ValueError, KeyError) as exc:
                    feedback.setText(str(exc))

        def accept(result, kind):
            try:
                accept_lecture(source, outline, course, number, result, kind)
            except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
                feedback.setText(str(exc))
                return
            dialog.accept()
            self.status.setText(f"Lecture {number} saved. Resume generation to continue with remaining drafts.")

        def import_result():
            name, _ = QFileDialog.getOpenFileName(dialog, "Import a lecture draft",
                str(self.root), "Lecture JSON (*.json)")
            if name:
                try:
                    result = load(Path(name))
                    kind = "pilot" if isinstance(result, dict) and "plan_revision" in result else "colab"
                    accept(result, kind)
                except (OSError, ValueError) as exc:
                    feedback.setText(str(exc))

        row.addWidget(button("Export Colab notebook", export))
        row.addWidget(button("Open Colab", lambda: QDesktopServices.openUrl(QUrl(COLAB_URL))))
        row.addWidget(button("Import lecture draft", import_result))
        rejected = course / "rejected" / f"lecture-{number:03}.json"
        if rejected.is_file():
            try:
                saved = load(rejected)
                if saved["revision"] != plan["revision"] or saved["lecture"] != number:
                    raise ValueError("Saved response is for another outline or lecture.")
                layout.addWidget(label("Edit the rejected response and validate it locally.", "muted", True))
                editor = QPlainTextEdit(encode(saved["response"]))
                layout.addWidget(editor, 1)

                def repair():
                    try:
                        accept(json.loads(editor.toPlainText()), "repair")
                    except ValueError as exc:
                        feedback.setText(str(exc))

                layout.addWidget(button("Validate and save repair", repair, "main"))
            except (OSError, ValueError, KeyError) as exc:
                feedback.setText(str(exc))
        layout.addWidget(feedback)
        dialog.exec()

    def provider_hint(self,changed=False):
        provider = self.provider.currentData()
        local = provider=="ollama"
        for control in (self.level,self.style_choice,self.example,self.questions):
            control.setEnabled(bool(provider) and not self.teaching_frozen)
        if changed:
            same = bool(self.data.get("local"))==local and bool(self.data.get("claude"))==(provider=="claude")
            self.model.setText((self.data.get("model") if same else "") or (preference() if local else claude.DEFAULT if provider=="claude" else ""))
        self.model.setVisible(bool(provider))
        self.manage.setVisible(local)
        self.model.setPlaceholderText("Local model tag" if local else "Claude model ID" if provider=="claude" else "OpenAI model name")
        if local:
            self.hint.setText("Local inference on this computer. Ollama API cost $0.00.")
        elif provider=="claude":
            state = "API key available." if self.keys[claude.KEY] else "Use Claude API above to enter a key."
            self.hint.setText(state+" Review the text before sending it to Anthropic.")
        elif provider:
            state = "API key available." if self.keys[OPENAI] else "Use OpenAI API above to enter a key."
            self.hint.setText(state+" Review the exact request before any text leaves your computer.")
        else:
            self.hint.setText("Uses prepared scripts for the bundled example. No network or API key required.")

    def generate(self):
        model = self.model.text().strip() if self.provider.currentData() else None
        if model == "":
            raise ValueError("Enter a model name.")
        if self.provider.currentData()=="claude":
            claude.model_id(model)
        self.data.update(level=self.level.currentData() if model else "audience",
                         style=self.style_choice.currentData() if model else "standard",
                         worked_example=bool(model) and self.example.isChecked(),
                         questions=bool(model) and self.questions.isChecked())
        self.data.update(model=model,local=self.provider.currentData()=="ollama",claude=self.provider.currentData()=="claude",minutes=self.minutes.value())
        self.save(2)
        self.start_course()

    def start_course(self, publish=False):
        args = ["course",self.data["source"],self.root/"approved.json",self.root/"course"]
        args += [provider_flag(self.data),self.data["model"]] if self.data["model"] else ["--fixture"]
        if self.data["model"]:
            args += ["--level",self.data.get("level","audience"),"--style",self.data.get("style","standard")]
            if self.data.get("worked_example"):
                args.append("--worked-example")
            if self.data.get("questions"):
                args.append("--questions")
        if self.data["minutes"]:
            args += ["--minutes",str(self.data["minutes"])]
        design = self.design()
        args.extend(["--theme",design.theme,"--mode",design.mode,"--brand="+design.brand])
        if design.logo:
            args.extend(["--logo",self.root/(self.data["logo"]+".png")])
        if publish:
            args += ["--approve",self.course["revision"]]
        def ready(text):
            self.course = load(self.root/"course/course.json")
            self.save(4 if self.course["status"]=="Published" else 3)
            self.page(4 if publish else 3)
        self.command(args,ready,"Exporting PowerPoint decks…" if publish else "Preparing lecture previews…")

    def review_page(self):
        lectures = self.course["lectures"]
        total = sum(item["slides"] for item in lectures)
        bar = self.title("Review slides",f"{len(lectures)} lecture{'s' if len(lectures)!=1 else ''}   ·   {total} slides")
        if self.data.get("pdf") or self.data.get("original_pdf"):
            bar.addWidget(button("View source PDF",self.compare_pdf,"main"))
        bar.addWidget(button("Lecture quality",self.quality_review,"main"))
        bar.addWidget(button("Slide design",self.choose_design))
        bar.addWidget(button("Course overview",lambda:reveal(self.root/"course/index.html")))
        body = box(self.center,horizontal=True,stretch=1,gap=15)
        side = box(body,"card",pad=12,stretch=3)
        side.addWidget(label("LECTURES","eyebrow"))
        side.addWidget(button("Open visual studio",self.studio,"main"))
        side.addWidget(button("Agent Studio",lambda:self.agents()))
        self.slide_list = QListWidget()
        self.slide_list.setIconSize(QSize(80,45))
        side.addWidget(self.slide_list)
        self.items = []
        self.figure_keys = {}
        for item in lectures:
            folder = self.root/"course"/item["folder"]
            draft = self.root/"course"/item["draft"]
            board = load(draft)
            self.figure_keys[item["number"]] = set(catalog(load(folder/"sources.json")))
            header = QListWidgetItem(f"{item['number']:02}    {item['title']}")
            header.setFlags(Qt.NoItemFlags)
            font = header.font()
            font.setBold(True)
            header.setFont(font)
            self.slide_list.addItem(header)
            for i,row in enumerate(board["slides"]):
                path = folder/"preview"/f"{i+1:03}.png"
                thumbnail = QListWidgetItem(QIcon(str(path)) if path.exists() else QIcon(),row["title"])
                thumbnail.setToolTip(row["title"])
                thumbnail.setData(Qt.UserRole,len(self.items))
                self.slide_list.addItem(thumbnail)
                self.items.append((item,draft,board,i,path,thumbnail))
        self.slide_list.setWordWrap(True)
        self.slide_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        center = box(body,stretch=7,gap=10)
        self.preview = Preview()
        center.addWidget(self.preview,5)
        notes = box(center,"card",pad=14,gap=6,stretch=2)
        tools = box(notes,horizontal=True)
        tools.addWidget(label("Speaker notes","section"))
        self.duration = label("","muted")
        tools.addWidget(self.duration,1)
        self.regen = button("Regenerate",self.regenerate)
        tools.addWidget(self.regen)
        self.figure_button = button("Figures",self.figures)
        tools.addWidget(self.figure_button)
        tools.addWidget(button("Sources",self.sources))
        tools.addWidget(button("Edit slide",self.edit))
        self.notes = QPlainTextEdit()
        self.notes.setReadOnly(True)
        self.notes.setMinimumHeight(66)
        notes.addWidget(self.notes,1)
        self.proceed("View exports  →" if self.data["stage"]==4 else "Approve & export  →",
                     (lambda:self.page(4)) if self.data["stage"]==4 else lambda:self.start_course(True),"")
        self.slide_list.currentItemChanged.connect(self.show_slide)
        self.selected = min(self.selected,len(self.items)-1)
        self.slide_list.setCurrentItem(self.items[self.selected][-1])

    def show_slide(self,current):
        if not current or current.data(Qt.UserRole) is None:
            return
        self.selected = current.data(Qt.UserRole)
        item,_,board,i,path,_ = self.items[self.selected]
        row = board["slides"][i]
        self.preview.display(path,row["title"]+"\n\n"+row["body"]+"\n\nInstall LibreOffice and Poppler for rendered previews.")
        self.notes.setPlainText(row["notes"])
        keys = self.figure_keys[item["number"]]
        self.figure_button.setEnabled(bool(keys) and "science" not in row and "equation_edit" not in row and (not row["visual"] or row["visual"] in keys))
        self.figure_button.setToolTip("Choose, crop and resize a textbook figure" if keys and
            self.figure_button.isEnabled() else "Equation slide" if row["visual"] else "No figures in this lecture")
        self.regen.setDisabled(row["locked"])
        self.regen.setToolTip("Unlock in Edit slide first" if row["locked"] else
                             "Replace this slide only. Offline mode restores the original sample.")
        count = len(row["notes"].split())
        self.duration.setText(f"{count} words  ·  ~{ceil(count*60/self.course['wpm'])} sec")
        self.status.setText(f"Lecture {item['number']}    /    Slide {i+1} of {item['slides']}    ·    "
                            + ("Locked" if row["locked"] else "Editable")
                            + (f"    ·    {len(row['review'])} review flag{'s' if len(row['review'])!=1 else ''}" if row["review"] else ""))

    def studio(self):
        from b2s_studio import Editor
        _,path,board,i,_,_ = self.items[self.selected]
        dialog = Editor(self,board,i)
        accepted = dialog.exec()
        dialog.deleteLater()
        if not accepted or board["slides"]==dialog.session.rows:
            return
        if load(path)!=board:
            raise ValueError("Draft changed on disk. Reopen the project.")
        atomic(path,encode(dict(board,slides=dialog.session.rows)))
        self.selected += dialog.session.index-i
        self.save(2)
        self.page(2)
        self.start_course()

    def figures(self):
        item,path,board,i,_,_ = self.items[self.selected]
        row = board["slides"][i]
        _,blocks,visuals = lesson_data(load(self.root/"approved.json"),item["number"])
        images = catalog(blocks)
        if not images or (row["visual"] and row["visual"] not in images):
            return
        source = Path(self.data["source"]).resolve()
        dialog = FigureDialog(self,source if source.is_dir() else source.parent,
                              images,row,i+1,len(board["slides"]),self.design())
        if not dialog.exec() or dialog.edited == row:
            return
        rows = board["slides"].copy()
        rows[i] = dialog.edited
        rows[i]["review"] = [flag for flag in row["review"] if flag != AUTO_FLAG]
        check(rows,blocks,visuals)
        if load(path) != board:
            raise ValueError("Draft changed on disk. Reopen the project.")
        atomic(path,encode(dict(board,slides=rows)))
        self.save(2)
        self.page(2)
        self.start_course()

    def sources(self):
        item,_,board,i,_,_ = self.items[self.selected]
        row = board["slides"][i]
        folder = self.root/"course"/item["folder"]
        blocks = load(folder/"sources.json")
        dialog = QDialog(self)
        dialog.setWindowTitle("Sources and review flags")
        dialog.resize(690,530)
        form = QVBoxLayout(dialog)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        lines = list(row["review"])
        for key in row["source_ids"]:
            block = blocks[key]
            lines.extend([f"{block['file']}   ·   page {block['start']}" if self.data.get("pdf") else f"{block['file']}   ·   lines {block['start']}–{block['end']}",block["text"],*block["warnings"]])
        text.setPlainText("\n\n".join(lines))
        form.addWidget(text)
        form.addWidget(button("Close",dialog.accept))
        dialog.exec()

    def quality_review(self):
        item,_,board,slide,_,_ = self.items[self.selected]
        blocks = load(self.root/"course"/item["folder"]/"sources.json")
        report = quality.audit(board,blocks,self.course["wpm"])
        dialog = QDialog(self)
        dialog.setObjectName("base")
        dialog.setWindowTitle("Lecture quality")
        dialog.resize(1080,700)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(22,18,22,18)
        layout.setSpacing(12)
        top = box(layout,horizontal=True)
        top.addWidget(label("Lecture quality","heading"),1)
        top.addWidget(label(item["title"],"muted"))
        stats = box(layout,horizontal=True)
        for title,value in [("CHECKS TO REVIEW",str(report["findings"])),
                            ("SPEAKING TIME",f'{report["seconds"]} s   /   {report["target_seconds"]} s target'),
                            ("NARRATION",f'{report["words"]} words   ·   {report["wpm"]} wpm')]:
            card = box(stats,"card",pad=14,gap=5,stretch=1)
            card.addWidget(label(title,"eyebrow"))
            card.addWidget(label(value,"section"))
        if report["alerts"]:
            layout.addWidget(label("  ".join(report["alerts"]),"muted",True))
        main = box(layout,horizontal=True,stretch=1)
        left = box(main,"card",pad=14,stretch=4)
        left.addWidget(label("SLIDES","eyebrow"))
        slides = QListWidget()
        slides.setWordWrap(True)
        slides.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        left.addWidget(slides,1)
        for i,(row,check) in enumerate(zip(board["slides"],report["slides"])):
            n = len(check["flags"])
            status = f"{n} to review" if n else "No automatic flags"
            slides.addItem(f'{i+1:02}    {row["title"]}\n        {check["seconds"]} sec    ·    {status}')
        right = box(main,"card",pad=16,stretch=7,gap=8)
        right.addWidget(label("REVIEW FINDINGS","eyebrow"))
        flags = QPlainTextEdit()
        notes = QPlainTextEdit()
        passages = QPlainTextEdit()
        for title,widget in [("",flags),("Speaker notes",notes),("Cited passages",passages)]:
            if title:
                right.addWidget(label(title,"section"))
            widget.setReadOnly(True)
            widget.setMinimumHeight(55)
            right.addWidget(widget,1)
        layout.addWidget(label(quality.NOTICE,"muted",True))
        bar = box(layout,horizontal=True)
        bar.addWidget(button("Close",dialog.reject))
        bar.addStretch()
        def choose(action):
            offset = self.selected-slide
            self.slide_list.setCurrentItem(self.items[offset+slides.currentRow()][-1])
            dialog.done(action)
        bar.addWidget(button("Go to slide",lambda:choose(1)))
        bar.addWidget(button("Edit slide",lambda:choose(2)))
        revise = button("Improve with AI",lambda:choose(3),"main")
        bar.addWidget(revise)
        def display(i):
            row = board["slides"][i]
            findings = report["slides"][i]["flags"]
            messages = [f["kind"]+"  ·  "+f["message"]+("\n“"+f["excerpt"]+"”" if f["excerpt"] else "") for f in findings]
            flags.setPlainText("\n\n".join(messages) or "No automatic flags. Check accuracy and teaching flow.")
            notes.setPlainText(row["notes"])
            sources = []
            for key in row["source_ids"]:
                block = blocks[key]
                loc = f'page {block["start"]}' if self.data.get("pdf") else f'lines {block["start"]}–{block["end"]}'
                sources.append(f'{block["file"]}   ·   {loc}\n{block["text"]}')
            passages.setPlainText("\n\n".join(sources))
            revise.setEnabled(bool(self.data.get("model")) and not row["locked"])
            revise.setToolTip("Propose a revision for this slide" if revise.isEnabled() else
                "Unlock this slide first" if row["locked"] else "Choose AI generation for guided revision")
        slides.currentRowChanged.connect(display)
        slides.setCurrentRow(slide)
        action = dialog.exec()
        if action==2:
            self.edit()
        elif action==3:
            self.regenerate(True)

    def compare_revision(self,board,revised,i,item):
        dialog = QDialog(self)
        dialog.setObjectName("base")
        dialog.setWindowTitle("Review AI revision")
        dialog.resize(1020,580)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(22,18,22,18)
        layout.addWidget(label(f"Review AI revision   ·   Slide {i+1}","heading"))
        layout.addWidget(label("Check the proposed wording and narration before replacing the current slide.","muted",True))
        blocks = load(self.root/"course"/item["folder"]/"sources.json")
        main = box(layout,horizontal=True,stretch=1)
        for title,version in [("CURRENT SLIDE",board),("PROPOSED REVISION",revised)]:
            side = box(main,"card",pad=16,stretch=1)
            row = version["slides"][i]
            flags = quality.audit(version,blocks,self.course["wpm"])["slides"][i]["flags"]
            side.addWidget(label(title,"eyebrow"))
            side.addWidget(label(row["title"],"section",True))
            side.addWidget(label(row["body"],"",True))
            side.addWidget(label("Speaker notes","section"))
            text = QPlainTextEdit(row["notes"])
            text.setReadOnly(True)
            side.addWidget(text,2)
            checks = QPlainTextEdit("\n".join(f["message"] for f in flags) or "No automatic flags. Check accuracy.")
            checks.setReadOnly(True)
            side.addWidget(checks,1)
        actions = box(layout,horizontal=True)
        actions.addWidget(label("Only this slide will change. A new review is required.","muted"),1)
        actions.addWidget(button("Keep original",dialog.reject))
        actions.addWidget(button("Apply revision",dialog.accept,"main"))
        return dialog.exec()

    def regenerate(self,improve=False):
        item,path,board,i,_,_ = self.items[self.selected]
        row = board["slides"][i]
        if row["locked"] or load(path) != board:
            raise ValueError("Slide locked or draft changed on disk.")
        output = self.root/("replacement-"+uuid.uuid4().hex+".json")
        args = ["regenerate",self.data["source"],self.root/"approved.json",
                path,output,"--slide",row["id"]]
        if improve:
            args.append("--improve")
        if self.data.get("model"):
            args += [provider_flag(self.data),self.data["model"]]
        else:
            if QMessageBox.question(self,"Restore sample","Replace this slide with the original example?",
                                    QMessageBox.Yes | QMessageBox.No,QMessageBox.No) != QMessageBox.Yes:
                return
            args.append("--fixture")
        def ready(text):
            if load(path) != board:
                raise ValueError("Draft changed on disk. The replacement was saved separately.")
            revised = load(output)
            if improve and not self.compare_revision(board,revised,i,item):
                output.unlink()
                return
            if load(path) != board:
                raise ValueError("Draft changed during review. The proposed revision was saved separately.")
            atomic(path,encode(revised))
            output.unlink()
            self.save(2)
            self.page(2)
            self.start_course()
        self.command(args, ready, "Preparing the selected slide…")

    def edit(self):
        item,path,board,i,_,_ = self.items[self.selected]
        row = board["slides"][i]
        dialog = QDialog(self)
        dialog.setWindowTitle("Edit slide")
        dialog.resize(620,555)
        form = QVBoxLayout(dialog)
        title = QLineEdit(row["title"])
        body = QPlainTextEdit(row["body"])
        notes = QPlainTextEdit(row["notes"])
        lock = QCheckBox("Lock this slide against regeneration")
        lock.setChecked(row["locked"])
        for name,widget,weight in [("Title",title,0),("Slide text",body,1),("Speaker notes",notes,2)]:
            form.addWidget(label(name,"section"))
            form.addWidget(widget,weight)
        form.addWidget(lock)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        buttons.addButton("Save and refresh",QDialogButtonBox.AcceptRole)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addWidget(buttons)
        while dialog.exec():
            edited = dict(row,title=title.text().strip(),body=body.toPlainText().strip(),
                          notes=notes.toPlainText().strip(),locked=lock.isChecked())
            rows = board["slides"].copy()
            rows[i] = edited
            try:
                data = lesson_data(load(self.root/"approved.json"),item["number"])
                check(rows,*data[1:])
                # Test fit before replacing the last good draft.
                entry = {k: edited[k] for k in ("title","body","layout") if k in edited}
                if "science" in edited:
                    entry["science"] = edited["science"]
                elif "equation_edit" in edited:
                    entry["equation"] = edited["equation_edit"]
                elif edited["visual"]:
                    visual = data[2][edited["visual"]]
                    if "equation" in visual:
                        entry["equation"] = visual["equation"]
                    else:
                        image = catalog(data[1])[edited["visual"]]
                        entry.update(figure_entry(edited,image))
                        if "pdf" in image:
                            entry["_pdf_bytes"] = checked_path(Path(self.data["source"]).parent,image)[1]
                deck = Presentation()
                compose(deck.slides.add_slide(deck.slide_layouts[6]),entry,i+1,len(rows),
                        Path(self.data["source"]).resolve() if Path(self.data["source"]).is_dir() else Path(self.data["source"]).resolve().parent, self.design())
            except ValueError as exc:
                self.problem(exc)
                continue
            if load(path) != board:
                raise ValueError("This draft changed on disk. Reopen the project.")
            atomic(path,encode(dict(board,slides=rows)))
            self.save(2)
            self.page(2)
            self.start_course()
            break

    def export_page(self):
        root = self.root/"course"
        entries = self.course["lectures"]
        self.title("Lecture exports",f"{len(entries)} deck{'s' if len(entries)!=1 else ''} ready")
        body = box(self.center,horizontal=True,stretch=1,gap=18)
        card = box(body,"card",pad=18,stretch=5)
        detail = box(body,"card",pad=18,stretch=6)
        detail.addWidget(label("LECTURE PREVIEW","eyebrow"))
        current = label("","section",True)
        detail.addWidget(current)
        cover = Preview()
        detail.addWidget(cover,4)
        thumbnails = box(detail,horizontal=True)
        info = label("","muted",True)
        detail.addWidget(info)
        card.addWidget(label("SLIDESTUDIO IMPORT ORDER","eyebrow"))
        self.decks = QListWidget()
        for item in entries:
            self.decks.addItem(f"{item['number']:02}     {item['title']}\n         {item['slides']} slides   ·   {item['words']} words   ·   {item['seconds']} sec estimated")
        self.decks.setCurrentRow(0)
        card.addWidget(self.decks,1)
        def selected():
            return entries[self.decks.currentRow()]
        def display():
            item = selected()
            folder = root/item["folder"]/"preview"
            current.setText(item["title"])
            cover.display(folder/"001.png",item["title"])
            while thumbnails.count():
                old = thumbnails.takeAt(0).widget()
                if old is not None:
                    old.hide()
                    old.deleteLater()
            for n in range(1,min(5,item["slides"]+1)):
                thumb = QLabel()
                pic = QPixmap(str(folder/f"{n:03}.png"))
                if not pic.isNull():
                    thumb.setPixmap(pic.scaled(94,54,Qt.KeepAspectRatio,Qt.SmoothTransformation))
                    thumbnails.addWidget(thumb)
            thumbnails.addStretch()
            info.setText(Path(item["deck"]).name+"    ·    "+str(item["slides"])+" slides with speaker notes")
        self.decks.currentRowChanged.connect(lambda *_:display())
        display()
        def open_deck():
            reveal(root/selected()["deck"])
        self.decks.itemDoubleClicked.connect(lambda *_:open_deck())
        actions = box(card,horizontal=True)
        actions.addWidget(button("Open PowerPoint",open_deck))
        actions.addWidget(button("Speaker notes",lambda:reveal(root/selected()["folder"]/"speaker-notes.md")))
        detail.addWidget(button("Open quality report",lambda:reveal(root/selected()["folder"]/"qa.md")))
        actions.addStretch()
        card.addWidget(button("Export selected lecture as Beamer",
                              lambda: self.beamer_export(root / selected()["folder"], selected()["number"])))
        def video():
            from b2s_video import open_queue,course_items
            open_queue(self,course_items(root,self.course),self.root/"videos",self.decks.currentRow())
        card.addWidget(button("Video production  →  SlideStudio",video,"main"))
        card.addWidget(button("Generate selected video in Book2Slides",
                              lambda: self.native_video(root / selected()["deck"],
                                                        root / selected()["folder"] / "preview")))
        self.proceed("Open export folder  →",lambda:reveal((root/entries[0]["deck"]).parent),
                     "Exported locally with native speaker notes.")


    def beamer_export(self, lecture, number):
        dialog = QDialog(self)
        dialog.setWindowTitle("Export Beamer")
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("Export editable TeX, figures, and slide-by-slide narration.", "muted", True))
        compile_pdf = QCheckBox("Compile PDF locally with TeX Live")
        compile_pdf.setChecked(True)
        layout.addWidget(compile_pdf)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if not dialog.exec():
            return
        target = self.root / "beamer" / f"lecture-{number:03}-{uuid.uuid4().hex[:8]}"
        args = ["beamer", lecture, target]
        if not compile_pdf.isChecked():
            args.append("--source-only")

        def ready(_):
            self.status.setText("Beamer export saved.")
            try:
                reveal(target)
            except OSError as exc:
                self.problem(str(exc))

        self.command(args, ready, "Exporting Beamer locally…")

    def native_video(self, deck, previews):
        dialog = QDialog(self)
        dialog.setWindowTitle("Book2Slides video")
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("Narrate the published speaker notes in English.", "muted", True))
        voice = QComboBox()
        voice.addItem("Kokoro Heart", "af_heart")
        voice.addItem("Kokoro Adam", "am_adam")
        size = QComboBox()
        size.addItems(["720p", "1080p"])
        speed = QDoubleSpinBox()
        speed.setRange(0.75, 1.25)
        speed.setSingleStep(0.05)
        speed.setValue(1)
        for title, control in (("Voice", voice), ("Resolution", size), ("Speech speed", speed)):
            row = box(layout, horizontal=True)
            row.addWidget(label(title), 1)
            row.addWidget(control)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if not dialog.exec():
            return
        target = self.root / "book2slides-videos" / (deck.stem + "-" + uuid.uuid4().hex[:8])

        def ready(_):
            self.status.setText("Video, captions and transcript exported.")
            try:
                reveal(target)
            except OSError as exc:
                self.problem(str(exc))

        self.command(["video", deck, target, "--previews", previews, "--voice", voice.currentData(),
                      "--height", size.currentText()[:-1], "--speed", speed.value()],
                     ready, "Rendering and narrating slides locally…")


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Book2Slides")
    app.setStyle("Fusion")
    if "Inter" in QFontDatabase.families():
        font = app.font()
        font.setFamily("Inter")
        app.setFont(font)
    window = Studio()
    sys.excepthook = lambda kind,value,tb: window.problem(value)
    window.show()
    window.restore_keys()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

