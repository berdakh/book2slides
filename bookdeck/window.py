"""One small window over the command line: pick a chapter, make it, look at it, ask for changes."""
from pathlib import Path
import json
import sys

from PySide6.QtCore import QProcess, QProcessEnvironment, QSettings, QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QSplitter,
                               QStackedWidget, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from bookdeck import author, source
from bookdeck.cli import slug
from bookdeck.job import Job, save
from bookdeck.viewer import Viewer

DENSITY = {"Claude decides": "", "Concise": "Slide density: concise, at most about 30 words on a slide.",
           "Standard": "Slide density: standard, about 60 words on a slide.",
           "Detailed": "Slide density: detailed, as much on each slide as fits without a layout fault."}
MODELS = {"Best (Opus)": author.MODEL, "Cheaper (Sonnet)": "claude-sonnet-5-6"}
CARE = {"Quick": "low", "Normal": "medium", "Thorough": "high"}
STAGES = {"preparing": "started", "prepared": "started", "outlined": "outline", "written": "unfinished", "done": "ready"}


class Window(QMainWindow):
    def __init__(self, settings=None):
        super().__init__()
        self.setWindowTitle("Book2Slides")
        self.resize(1560, 900)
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
        self.tree.setHeaderLabels(["Chapter or section", "Pages", "Lecture"])
        self.tree.setColumnWidth(0, 250)
        self.tree.setColumnWidth(1, 70)
        self.tree.currentItemChanged.connect(self.section_chosen)
        self.pages = QLineEdit(placeholderText="or PDF pages, e.g. 87-96")
        self.pages.textChanged.connect(self.selected)
        self.minutes = QSpinBox(minimum=5, maximum=180, value=int(self.settings.value("minutes", 50)), suffix=" min")
        self.audience = QLineEdit(str(self.settings.value("audience", "university students meeting this topic for the first time")))
        self.ask = QLineEdit(placeholderText="optional, e.g. include a short in-class exercise")
        self.density, self.model, self.care = (self.options(key, names) for key, names in
                                               (("density", DENSITY), ("model", MODELS), ("care", CARE)))
        self.care.setCurrentText(str(self.settings.value("care", "Normal")))
        self.rounds = QSpinBox(minimum=0, maximum=4, value=int(self.settings.value("rounds", 1)),
                               toolTip="How often Claude compares the finished slides with the book and corrects them")
        self.place = QPushButton(toolTip="Where lectures are saved")
        self.place.clicked.connect(self.choose_place)
        self.approve = QCheckBox("Let me approve the outline first", checked=self.settings.value("approve", "true") != "false")
        self.approve.toggled.connect(self.refresh)
        self.make = QPushButton("Make lecture")
        self.make.clicked.connect(self.start)
        left, form = QVBoxLayout(), QFormLayout()
        left.addWidget(self.open_button)
        left.addWidget(self.tree, 1)
        for label, widget in (("Pages", self.pages), ("Length", self.minutes), ("Audience", self.audience), ("Requests", self.ask),
                              ("Slide density", self.density), ("Model", self.model), ("Care", self.care), ("Review rounds", self.rounds),
                              ("Save in", self.place)):
            form.addRow(label, widget)
        left.addLayout(form)
        left.addWidget(self.approve)
        left.addWidget(self.make)

        self.slides = QListWidget(viewMode=QListWidget.ViewMode.IconMode, resizeMode=QListWidget.ResizeMode.Adjust,
                                  movement=QListWidget.Movement.Static, spacing=8)
        self.slides.setIconSize(QSize(300, 169))
        self.slides.currentItemChanged.connect(self.slide_chosen)
        self.slides.itemDoubleClicked.connect(lambda item: self.show_file(Path(item.data(Qt.ItemDataRole.UserRole))))
        self.outline = QPlainTextEdit()
        self.outline.textChanged.connect(self.save_outline)
        self.views = QStackedWidget()
        self.views.addWidget(self.slides)
        self.views.addWidget(self.outline)
        self.log = QPlainTextEdit(readOnly=True, maximumBlockCount=2000)
        self.notes = QPlainTextEdit(placeholderText="Click a slide to read or edit what the lecturer says.")
        self.notes.textChanged.connect(self.save_notes)
        self.lower = QTabWidget()
        self.lower.addTab(self.notes, "Speaker notes")
        self.lower.addTab(self.log, "Messages")
        self.lower.setMaximumHeight(210)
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
        self.update_button = QPushButton("Update PowerPoint", toolTip="Put your edited notes into lecture.pptx. No model call.")
        self.update_button.clicked.connect(lambda: self.command("build", self.folder))
        self.book = QPushButton("Book pages", checkable=True, checked=self.settings.value("book", "true") != "false")
        self.viewer = Viewer()
        self.viewer.start_here.connect(lambda page: self.mark(first=page))
        self.viewer.end_here.connect(lambda page: self.mark(last=page))
        self.viewer.open_file.connect(lambda: self.show_file(self.pdf))
        self.viewer.setVisible(self.book.isChecked())
        self.book.toggled.connect(self.viewer.setVisible)
        self.book.toggled.connect(lambda on: self.settings.setValue("book", "true" if on else "false"))
        QShortcut(QKeySequence.StandardKey.Find, self, self.search_book)
        right, change, bar = QVBoxLayout(), QHBoxLayout(), QHBoxLayout()
        self.status = QLabel("Open a textbook to begin.")
        right.addWidget(self.status)
        right.addWidget(self.views, 1)
        change.addWidget(self.request, 1)
        change.addWidget(self.revise_button)
        right.addLayout(change)
        for button in (self.stop, self.update_button, self.powerpoint, self.files, self.book):
            bar.addWidget(button)
        right.addLayout(bar)
        right.addWidget(self.lower)
        split = QSplitter()
        for layout in (left, right):
            holder = QWidget()
            holder.setLayout(layout)
            split.addWidget(holder)
        split.addWidget(self.viewer)
        split.setSizes([400, 700, 460])
        self.setCentralWidget(split)
        last = self.settings.value("pdf")
        if last and Path(str(last)).is_file():
            self.load(Path(str(last)))
        self.refresh()

    def options(self, key, names):
        box = QComboBox()
        box.addItems(list(names))
        box.setCurrentText(str(self.settings.value(key, "")))
        return box

    def root(self):
        """The folder that holds all lectures: the chosen one, or 'lectures' beside the book."""
        chosen = self.settings.value("place")
        return Path(str(chosen)) if chosen else self.pdf.parent/"lectures" if self.pdf else None

    def choose_place(self):
        name = QFileDialog.getExistingDirectory(self, "Save lectures in", str(self.root() or Path.home()))
        if name:
            self.settings.setValue("place", name)
            self.selected()

    def search_book(self):
        self.book.setChecked(True)
        self.viewer.search.setFocus()
        self.viewer.search.selectAll()

    def mark(self, first=None, last=None):
        """'Start here' and 'End here' in the viewer. The other end follows when the range would be empty."""
        try:
            old = source.page_range((self.choice() or ("",))[0], self.viewer.page.maximum())
        except ValueError:
            old = None
        if first:
            last = max(first, old[1]) if old else first
        else:
            first = min(last, old[0]) if old else last
        self.pages.setText(f"{first}-{last}")

    def section_chosen(self, item, *_):
        if item:
            self.pages.clear()
            self.viewer.show_page(item.data(0, Qt.ItemDataRole.UserRole)[0])
        self.selected()

    def slide_chosen(self, item, *_):
        """Show the slide's notes, and the book page it came from."""
        self.notes.blockSignals(True)
        self.notes.setPlainText("")
        self.notes.setReadOnly(True)
        if item:
            try:
                slide = Job(self.folder).deck().slides[self.slides.row(item)]
            except (ValueError, IndexError):
                slide = None
            if slide:
                self.notes.setPlainText(slide.notes)
                self.notes.setReadOnly(False)
                self.lower.setCurrentWidget(self.notes)
                if slide.pages and self.info().get("book") == self.pdf.name:
                    self.viewer.show_page(self.info()["first"]+slide.pages[0]-1)
        self.notes.blockSignals(False)

    def save_notes(self):
        job, row = Job(self.folder), self.slides.currentRow()
        deck = job.deck()
        deck.slides[row].notes = self.notes.toPlainText()
        save(job.deck_file, deck.model_dump_json(indent=2))
        self.update_button.setEnabled(True)

    def choose(self):
        name, _ = QFileDialog.getOpenFileName(self, "Open textbook", str(self.pdf.parent if self.pdf else Path.home()), "PDF (*.pdf)")
        if name:
            self.load(Path(name))

    def load(self, path):
        try:
            with source.open_pdf(path) as doc:
                known, count = source.sections(doc), len(doc)
            self.viewer.load(path)
        except ValueError as exc:
            QMessageBox.warning(self, "Cannot open the PDF", str(exc))
            return
        self.pdf = path
        self.settings.setValue("pdf", str(path))
        self.open_button.setText(path.name)
        self.pages.clear()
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

    def lecture_folder(self, name):
        return self.root()/slug(self.pdf.stem)/slug(name)

    def selected(self, *_):
        choice = self.choice()
        self.folder = self.lecture_folder(choice[1]) if self.pdf and choice else None
        self.refresh()
        if self.info().get("stage") == "outlined":
            self.explain_outline()
        elif choice:
            self.status.setText(f"{choice[1]}: PDF pages {choice[0]}.")

    def mark_lectures(self):
        """Show in the chapter list which sections already have a lecture."""
        items = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while items:
            item = items.pop()
            items += [item.child(i) for i in range(item.childCount())]
            info = self.info(self.lecture_folder(item.data(0, Qt.ItemDataRole.UserRole)[2]))
            item.setText(2, STAGES.get(info.get("stage"), ""))

    def explain_outline(self):
        self.status.setText(f"Outline for a {self.info()['minutes']}-minute lecture. Edit it here (it saves as you type), then approve it.")

    def save_outline(self):
        if self.info().get("stage") == "outlined":
            save(self.folder/"outline.md", self.outline.toPlainText())

    def info(self, folder=None):
        try:
            return json.loads(((folder or self.folder)/"job.json").read_text(encoding="utf8"))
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
        for widget in (self.model, self.care, self.rounds, self.place):
            widget.setEnabled(not busy)
        self.place.setText(str(self.root() or "…"))
        self.mark_lectures()
        for widget in (self.minutes, self.audience, self.ask, self.density, self.approve):
            widget.setEnabled(not busy and stage not in ("outlined", "written"))    # Settled once the outline exists.
        self.make.setEnabled(bool(not busy and self.pdf and self.choice()))
        first = "outline" if self.approve.isChecked() else "lecture"
        self.make.setText("Approve and write lecture" if outlined else "Continue lecture" if stage == "written" else
                          f"Make {first} again (keeps the old one)" if ready else f"Continue {first}" if info else f"Make {first}")
        for widget in (self.request, self.revise_button, self.files):
            widget.setEnabled(bool((ready or outlined) and not busy))
        self.powerpoint.setEnabled(bool(ready and not busy))
        deck = self.folder/"deck.json" if ready else None    # Newer than the PowerPoint when notes were edited.
        self.update_button.setEnabled(bool(ready and not busy and deck.exists() and
                                           deck.stat().st_mtime > (self.folder/"lecture.pptx").stat().st_mtime))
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
        self.slide_chosen(None)
        for path in sorted((self.folder/"preview").glob("*.png")) if self.folder and not busy else ():
            item = QListWidgetItem(QIcon(str(path)), f"Slide {int(path.stem)}")
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            self.slides.addItem(item)

    def command(self, *arguments):
        self.log.clear()
        self.lower.setCurrentWidget(self.log)
        self.status.setText("Working. A full chapter takes several minutes; you can keep using your computer.")
        self.process.start(sys.executable, ["-m", "bookdeck", *map(str, arguments)])
        self.refresh()

    def engine(self):
        for key, box in (("model", self.model), ("care", self.care)):
            self.settings.setValue(key, box.currentText())
        self.settings.setValue("rounds", self.rounds.value())
        return "--model", MODELS[self.model.currentText()], "--effort", CARE[self.care.currentText()]

    def start(self):
        choice, info = self.choice(), self.info()
        if info.get("stage") in ("outlined", "written"):
            self.command("write", self.folder, "--rounds", self.rounds.value(), *self.engine())
            return
        minutes, audience, ask = self.minutes.value(), self.audience.text().strip(), self.ask.text().strip()
        ask = " ".join(filter(None, (ask, DENSITY[self.density.currentText()])))
        redo = []
        if info.get("stage") == "done":
            redo = ["--redo"]
        elif info:    # Continue with the settings the lecture was started with.
            minutes, audience, ask = info["minutes"], info["audience"], info["ask"]
        self.settings.setValue("minutes", minutes)
        self.settings.setValue("audience", audience)
        self.settings.setValue("approve", "true" if self.approve.isChecked() else "false")
        self.settings.setValue("density", self.density.currentText())
        checks = [] if self.approve.isChecked() else ["--rounds", self.rounds.value()]
        self.command("outline" if self.approve.isChecked() else "make", self.pdf, "--pages", choice[0], "--name", choice[1], "--out", self.folder, "--minutes", minutes,
                     "--audience", audience, "--ask", ask, *checks, *redo, *self.engine())

    def revise(self):
        if self.request.text().strip() and self.revise_button.isEnabled():
            self.command("revise", self.folder, self.request.text().strip(), *self.engine())

    def halt(self):
        # A Windows console process ignores terminate().
        self.process.kill() if sys.platform == "win32" else self.process.terminate()

    def output(self):
        self.log.appendPlainText(bytes(self.process.readAllStandardOutput()).decode("utf8", "replace").rstrip())

    def finished(self, code, *_):
        self.output()
        self.status.setText("Ready. Click a slide for its notes and book page, or double-click to enlarge it." if not code else "Stopped. See the message below.")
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
