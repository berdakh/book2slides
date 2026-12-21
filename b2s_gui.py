"""Shared desktop components and the single Book2Slides desktop entry point."""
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
from b2s_connection import ConnectionDialog, DesktopCredentials, OPENAI, PROVIDERS, keyring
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


def create_desktop_window(*, legacy=False):
    """Always open the Developer Workspace, including calls from old launchers."""
    # Accept the obsolete keyword so existing shortcuts/integrations cannot reopen the retired GUI.
    from b2s_developer import DeveloperWorkspace
    return DeveloperWorkspace()


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Book2Slides desktop")
    parser.add_argument("--legacy-wizard", action="store_true",
                        help=argparse.SUPPRESS)
    parser.add_argument("project", nargs="?", type=Path, help="Open a textbook.json or project.b2s file")
    args = parser.parse_args()
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Book2Slides")
    app.setStyle("Fusion")
    if "Inter" in QFontDatabase.families():
        font = app.font()
        font.setFamily("Inter")
        app.setFont(font)
    window = create_desktop_window(legacy=args.legacy_wizard)
    sys.excepthook = lambda kind,value,tb: window.problem(value)
    window.show()
    window.restore_keys()
    if args.project:
        path=args.project
        if path.is_dir():
            path=path/("textbook.json" if (path/"textbook.json").is_file() else "project.b2s")
        window.course_panel.open_project_path(path)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

