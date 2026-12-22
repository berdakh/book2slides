"""One small window over the command line: pick a chapter, make it, look at it, ask for changes."""
from pathlib import Path
import json
import sys

from PySide6.QtCore import QProcess, QProcessEnvironment, QSettings, QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (QApplication, QCheckBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QSplitter,
                               QStackedWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from bookdeck import source
from bookdeck.cli import slug
from bookdeck.job import save


class Window(QMainWindow):
    def __init__(self, settings=None):
        super().__init__()
        self.setWindowTitle("Book2Slides")
        self.resize(1240, 800)
        self.settings = settings or QSettings("Book2Slides", "bookdeck")
        self.pdf = self.folder = None
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONUNBUFFERED", "1")
        self.process.setProcessEnvironment(env)
        self.process.readyReadStandardOutput.connect(self.output)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(lambda _: self.finished(1))

        self.open_button = QPushButton("Open textbook PDF…")
        self.open_button.clicked.connect(self.choose)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Chapter or section", "Pages"])
        self.tree.setColumnWidth(0, 290)
        self.tree.currentItemChanged.connect(self.selected)
        self.pages = QLineEdit(placeholderText="or PDF pages, e.g. 87-96")
        self.pages.textChanged.connect(self.selected)
        self.minutes = QSpinBox(minimum=5, maximum=180, value=int(self.settings.value("minutes", 50)), suffix=" min")
        self.audience = QLineEdit(str(self.settings.value("audience", "university students meeting this topic for the first time")))
        self.ask = QLineEdit(placeholderText="optional, e.g. include a short in-class exercise")
        self.approve = QCheckBox("Let me approve the outline first", checked=self.settings.value("approve", "true") != "false")
        self.approve.toggled.connect(self.refresh)
        self.make = QPushButton("Make lecture")
        self.make.clicked.connect(self.start)
        left, form = QVBoxLayout(), QFormLayout()
        left.addWidget(self.open_button)
        left.addWidget(self.tree, 1)
        for label, widget in (("Pages", self.pages), ("Length", self.minutes), ("Audience", self.audience), ("Requests", self.ask)):
            form.addRow(label, widget)
        left.addLayout(form)
        left.addWidget(self.approve)
        left.addWidget(self.make)

        self.slides = QListWidget(viewMode=QListWidget.ViewMode.IconMode, resizeMode=QListWidget.ResizeMode.Adjust,
                                  movement=QListWidget.Movement.Static, spacing=8)
        self.slides.setIconSize(QSize(352, 198))
        self.slides.itemDoubleClicked.connect(lambda item: self.show_file(Path(item.data(Qt.ItemDataRole.UserRole))))
        self.outline = QPlainTextEdit()
        self.outline.textChanged.connect(self.save_outline)
        self.views = QStackedWidget()
        self.views.addWidget(self.slides)
        self.views.addWidget(self.outline)
        self.log = QPlainTextEdit(readOnly=True, maximumBlockCount=2000)
        self.log.setMaximumHeight(150)
        self.request = QLineEdit()
        self.request.returnPressed.connect(self.revise)
        self.revise_button = QPushButton("Change")
        self.revise_button.clicked.connect(self.revise)
        self.stop = QPushButton("Stop")
        self.stop.clicked.connect(self.halt)
        self.powerpoint = QPushButton("Open PowerPoint")
        self.powerpoint.clicked.connect(lambda: self.show_file(self.folder/"lecture.pptx"))
        self.files = QPushButton("Open folder")
        self.files.clicked.connect(lambda: self.show_file(self.folder))
        right, bar = QVBoxLayout(), QHBoxLayout()
        self.status = QLabel("Open a textbook to begin.")
        right.addWidget(self.status)
        right.addWidget(self.views, 1)
        bar.addWidget(self.request, 1)
        for button in (self.revise_button, self.stop, self.powerpoint, self.files):
            bar.addWidget(button)
        right.addLayout(bar)
        right.addWidget(self.log)
        split = QSplitter()
        for layout in (left, right):
            holder = QWidget()
            holder.setLayout(layout)
            split.addWidget(holder)
        split.setSizes([430, 810])
        self.setCentralWidget(split)
        last = self.settings.value("pdf")
        if last and Path(str(last)).is_file():
            self.load(Path(str(last)))
        self.refresh()

    def choose(self):
        name, _ = QFileDialog.getOpenFileName(self, "Open textbook", str(self.pdf.parent if self.pdf else Path.home()), "PDF (*.pdf)")
        if name:
            self.load(Path(name))

    def load(self, path):
        try:
            with source.open_pdf(path) as doc:
                known, count = source.sections(doc), len(doc)
        except ValueError as exc:
            QMessageBox.warning(self, "Cannot open the PDF", str(exc))
            return
        self.pdf = path
        self.settings.setValue("pdf", str(path))
        self.open_button.setText(path.name)
        self.tree.clear()
        parents = {}
        for section in known:
            above = max((l for l in parents if l < section.level), default=None)
            item = QTreeWidgetItem(parents[above] if above is not None else self.tree, [section.name, f"{section.first}–{section.last}"])
            item.setData(0, Qt.ItemDataRole.UserRole, (section.first, section.last, section.name))
            parents = {l: i for l, i in parents.items() if l < section.level} | {section.level: item}
        self.status.setText(f"{count} pages. Choose a chapter or section." if known else f"{count} pages, no bookmarks. Enter PDF pages.")
        self.selected()

    def choice(self):
        """Always use pages: section names can repeat in a book, page ranges cannot."""
        if self.pages.text().strip():
            text = self.pages.text().replace("–", "-").replace(" ", "")
            return text, f"pages-{text}"
        item = self.tree.currentItem()
        if item:
            first, last, name = item.data(0, Qt.ItemDataRole.UserRole)
            return f"{first}-{last}", name
        return None

    def selected(self, *_):
        choice = self.choice()
        if self.pdf and choice:
            self.folder = self.pdf.parent/"lectures"/slug(self.pdf.stem)/slug(choice[1])
        self.refresh()
        if self.info().get("stage") == "outlined":
            self.explain_outline()

    def explain_outline(self):
        self.status.setText(f"Outline for a {self.info()['minutes']}-minute lecture. Edit it here (it saves as you type), then approve it.")

    def save_outline(self):
        if self.info().get("stage") == "outlined":
            save(self.folder/"outline.md", self.outline.toPlainText())

    def info(self):
        try:
            return json.loads((self.folder/"job.json").read_text(encoding="utf8"))
        except (TypeError, OSError, ValueError):
            return {}

    def refresh(self):
        busy = self.process.state() != QProcess.ProcessState.NotRunning
        info = self.info()
        ready = info.get("stage") == "done" and (self.folder/"lecture.pptx").exists()
        stage = info.get("stage")
        outlined = stage == "outlined"
        for widget in (self.open_button, self.tree, self.pages):
            widget.setEnabled(not busy)
        for widget in (self.minutes, self.audience, self.ask, self.approve):
            widget.setEnabled(not busy and stage not in ("outlined", "written"))    # Settled once the outline exists.
        self.make.setEnabled(bool(not busy and self.pdf and self.choice()))
        first = "outline" if self.approve.isChecked() else "lecture"
        self.make.setText("Approve and write lecture" if outlined else "Continue lecture" if stage == "written" else
                          f"Make {first} again (keeps the old one)" if ready else f"Continue {first}" if info else f"Make {first}")
        for widget in (self.request, self.revise_button, self.files):
            widget.setEnabled(bool((ready or outlined) and not busy))
        self.powerpoint.setEnabled(bool(ready and not busy))
        self.request.setPlaceholderText("Ask Claude to change the outline, e.g. “add a second worked example and drop the history”" if outlined
                                        else "Ask for a change, e.g. “split slide 9 and add a numeric example”")
        self.views.setCurrentWidget(self.outline if outlined else self.slides)
        self.outline.setReadOnly(busy)
        file = self.folder/"outline.md" if outlined else None
        text = file.read_text(encoding="utf8") if file and file.exists() else ""
        if text != self.outline.toPlainText():
            self.outline.blockSignals(True)
            self.outline.setPlainText(text)
            self.outline.blockSignals(False)
        self.stop.setEnabled(busy)
        self.slides.clear()
        for path in sorted((self.folder/"preview").glob("*.png")) if self.folder and not busy else ():
            item = QListWidgetItem(QIcon(str(path)), f"Slide {int(path.stem)}")
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            self.slides.addItem(item)

    def command(self, *arguments):
        self.log.clear()
        self.status.setText("Working. A full chapter takes several minutes; you can keep using your computer.")
        self.process.start(sys.executable, ["-m", "bookdeck", *map(str, arguments)])
        self.refresh()

    def start(self):
        choice, info = self.choice(), self.info()
        if info.get("stage") in ("outlined", "written"):
            self.command("write", self.folder)
            return
        minutes, audience, ask = self.minutes.value(), self.audience.text().strip(), self.ask.text().strip()
        redo = []
        if info.get("stage") == "done":
            redo = ["--redo"]
        elif info:    # Continue with the settings the lecture was started with.
            minutes, audience, ask = info["minutes"], info["audience"], info["ask"]
        self.settings.setValue("minutes", minutes)
        self.settings.setValue("audience", audience)
        self.settings.setValue("approve", "true" if self.approve.isChecked() else "false")
        self.command("outline" if self.approve.isChecked() else "make", self.pdf, "--pages", choice[0], "--name", choice[1], "--out", self.folder, "--minutes", minutes,
                     "--audience", audience, "--ask", ask, *redo)

    def revise(self):
        if self.request.text().strip() and self.revise_button.isEnabled():
            self.command("revise", self.folder, self.request.text().strip())

    def halt(self):
        # A Windows console process ignores terminate().
        self.process.kill() if sys.platform == "win32" else self.process.terminate()

    def output(self):
        self.log.appendPlainText(bytes(self.process.readAllStandardOutput()).decode("utf8", "replace").rstrip())

    def finished(self, code, *_):
        self.output()
        self.status.setText("Ready. Double-click a slide to enlarge it." if not code else "Stopped. See the message below.")
        if not code:
            self.request.clear()
        self.refresh()
        if not code and self.info().get("stage") == "outlined":
            self.explain_outline()

    def show_file(self, path):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve())))

    def closeEvent(self, event):
        if self.process.state() != QProcess.ProcessState.NotRunning:
            answer = QMessageBox.question(self, "Stop this lecture?", "A lecture is being made. Stop it and close? You can continue later.")
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.halt()
            self.process.waitForFinished(3000)
        event.accept()


def main():
    app = QApplication(sys.argv)
    window = Window()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
