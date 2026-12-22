"""The workspace: the book, the outline, the slides and their record, side by side. All work runs through the command line."""
from pathlib import Path
import html
import json
import sys
import time

from pydantic import ValidationError
from PySide6.QtCore import QProcess, QProcessEnvironment, QSettings, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QActionGroup, QColor, QDesktopServices, QFontDatabase, QIcon, QKeySequence, QPalette
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QDialog, QDialogButtonBox, QDockWidget,
                               QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                               QScrollArea, QSizePolicy, QSpinBox, QTabWidget, QTextBrowser, QToolButton, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from bookdeck import author, menu, source
from bookdeck.cli import slug
from bookdeck import course as courses
from bookdeck.connection import NAMES, Connection
from bookdeck.deck import Slide
from bookdeck.job import Job, save
from bookdeck.reviser import Reviser
from bookdeck.slides import read
from bookdeck.viewer import Viewer
from bookdeck.wizard import STEPS, Wizard

DENSITY = {"Claude decides": "", "Concise": "Slide density: concise, at most about 30 words on a slide.",
           "Standard": "Slide density: standard, about 60 words on a slide.",
           "Detailed": "Slide density: detailed, as much on each slide as fits without a layout fault."}
EFFORT = ["low", "medium", "high", "xhigh", "max"]
STAGES = {"preparing": "started", "prepared": "started", "outlined": "outline", "written": "unfinished", "done": "ready",
          "opened": "opened", "suggested": "ready"}
HELP = """<h3>From book to lecture</h3><ol>
<li><b>Choose the pages.</b> Click a chapter or section, type PDF pages, or use <i>Start here</i> and <i>End here</i> beside the book.</li>
<li><b>Propose an outline.</b> Set the length, audience and requests first. Claude plans every slide and stops.</li>
<li><b>Edit the outline.</b> It is plain text: reword, reorder, add or delete slides, or ask for a change below it.</li>
<li><b>Approve and write.</b> The slides are written from the real book pages, rendered, and compared with the book.</li>
<li><b>Inspect.</b> Click a slide to see its book page, notes and source. Edit them, or ask for a change in plain words.</li>
<li><b>Record</b> lists every model call, its model, effort and cost, and every earlier version, which you can restore.</li></ol>
<p><b>Old slides:</b> File &gt; Revise old slides improves PowerPoint or PDF slides from past classes and writes speaker notes. Tick several to do them in one go.</p>
<p>Everything is saved as you go. A stopped lecture continues where it left off.</p>"""


# Window, text field, text, button, faint text, highlight.
THEMES = {"Light": ("#f3f5f7", "#ffffff", "#1b2530", "#e9edf1", "#8a95a1", "#0f766e"),
          "Dark": ("#1e2329", "#161a1f", "#e3e8ee", "#2b323a", "#7d8894", "#17877d")}


def palette(window, base, text, button, faint, highlight):
    colors, role = QPalette(QColor(button), QColor(window)), QPalette.ColorRole
    for names, color in (((role.Window, role.AlternateBase, role.ToolTipBase), window), ((role.Base,), base), ((role.Button,), button),
                         ((role.WindowText, role.Text, role.ButtonText, role.ToolTipText), text), ((role.PlaceholderText,), faint),
                         ((role.Highlight, role.Link), highlight), ((role.HighlightedText,), "#ffffff")):
        for name in names:
            colors.setColor(name, QColor(color))
    for name in (role.WindowText, role.Text, role.ButtonText):
        colors.setColor(QPalette.ColorGroup.Disabled, name, QColor(faint))
    return colors


def small(widget):
    """Let a pane become narrower than the widget's own text."""
    widget.setMinimumWidth(40)
    widget.setSizePolicy(QSizePolicy.Policy.Ignored, widget.sizePolicy().verticalPolicy())
    return widget


class Window(QMainWindow):
    def __init__(self, settings=None):
        super().__init__()
        self.setWindowTitle("Book2Slides")
        self.settings = settings or QSettings("Book2Slides", "bookdeck")
        self.pdf = self.folder = None
        self.session, self.began, self.task, self.job = {}, 0, "", ""
        self.step, self.wizard = 1, None
        self.project = self.entry = self.focused = None
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.output)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(lambda error: self.finished(1) if error == QProcess.ProcessError.FailedToStart else None)
        self.clock = QTimer(self, interval=1000)
        self.clock.timeout.connect(self.tick)
        self.setDockOptions(QMainWindow.DockOption.AnimatedDocks | QMainWindow.DockOption.AllowNestedDocks | QMainWindow.DockOption.AllowTabbedDocks)
        self.setCorner(Qt.Corner.BottomRightCorner, Qt.DockWidgetArea.RightDockWidgetArea)
        self.setCorner(Qt.Corner.BottomLeftCorner, Qt.DockWidgetArea.LeftDockWidgetArea)
        self.make_center()
        self.make_docks()
        self.make_actions()
        self.reset_layout()
        self.standard = self.saveState()
        if self.settings.value("geometry"):
            self.restoreGeometry(self.settings.value("geometry"))
            self.restoreState(self.settings.value("layout"))
        last, course = str(self.settings.value("pdf", "")), str(self.settings.value("course", ""))
        if course and (Path(course)/"course.json").is_file():
            self.open_course(Path(course))
        elif last and Path(last).is_file():
            self.load(Path(last))
        self.saver = QTimer(self, interval=10*60*1000)
        self.saver.timeout.connect(self.backup)
        self.saver.start()
        self.refresh()

    # Building the window

    def make_center(self):
        self.next = QLabel(wordWrap=True, objectName="next")
        self.outline = QPlainTextEdit(placeholderText="The outline appears here for you to edit and approve.")
        self.outline.textChanged.connect(self.save_outline)
        self.slides, self.figures = (QListWidget(viewMode=QListWidget.ViewMode.IconMode, resizeMode=QListWidget.ResizeMode.Adjust,
                                                 movement=QListWidget.Movement.Static, spacing=8) for _ in range(2))
        self.slides.setIconSize(self.slide_size())
        self.slides.currentItemChanged.connect(self.slide_chosen)
        self.slides.itemDoubleClicked.connect(self.enlarge)
        self.slides.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.slides.customContextMenuRequested.connect(self.slide_menu)
        self.figures.setIconSize(QSize(220, 160))
        self.figures.currentItemChanged.connect(self.figure_chosen)
        self.figures.itemDoubleClicked.connect(lambda item: self.ask_about(f"Use figure {item.data(Qt.ItemDataRole.UserRole)[1]} "))
        self.record = QTextBrowser(openLinks=False)
        self.record.anchorClicked.connect(lambda url: self.restore(url.path()))
        self.tabs = QTabWidget(documentMode=True)
        for widget, name in ((self.outline, "Outline"), (self.slides, "Slides"), (self.figures, "Book figures"), (self.record, "Record")):
            self.tabs.addTab(widget, name)
        self.reviser = Reviser(self)
        self.tabs.addTab(self.reviser, "Revise old slides")
        self.tabs.currentChanged.connect(self.focus_slides)
        self.request = small(QLineEdit())
        self.request.returnPressed.connect(self.revise)
        self.revise_button = QPushButton("Ask for change")
        self.revise_button.clicked.connect(self.revise)
        row = QHBoxLayout()
        row.addWidget(self.request, 1)
        row.addWidget(self.revise_button)
        layout = QVBoxLayout()
        layout.addWidget(self.next)
        layout.addWidget(self.tabs, 1)
        layout.addLayout(row)
        center = QWidget()
        center.setLayout(layout)
        self.setCentralWidget(center)

    def dock(self, title, name, widget, area):
        dock = QDockWidget(title, self, objectName=name)
        dock.setWidget(widget)
        self.addDockWidget(area, dock)
        return dock

    def make_docks(self):
        self.search = small(QLineEdit(placeholderText="Filter chapters", clearButtonEnabled=True))
        self.search.textChanged.connect(self.filter_tree)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Chapter or section", "Pages", "Lecture"])
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, self.tree.header().ResizeMode.Stretch)
        for column in (1, 2):
            self.tree.header().setSectionResizeMode(column, self.tree.header().ResizeMode.ResizeToContents)
        self.tree.currentItemChanged.connect(self.section_chosen)
        self.tree.itemClicked.connect(self.pick)
        layout = QVBoxLayout()
        layout.addWidget(self.search)
        layout.addWidget(self.tree)
        chapters = QWidget()
        chapters.setLayout(layout)
        contents = self.side = QTabWidget(documentMode=True)
        contents.addTab(chapters, "Chapters")
        contents.addTab(self.course_panel(), "Course")

        self.pages = QLineEdit(placeholderText="or PDF pages, e.g. 87-96")
        self.pages.textChanged.connect(self.pages_typed)
        self.minutes = QSpinBox(minimum=5, maximum=180, value=int(self.settings.value("minutes", 50)), suffix=" min")
        self.audience = QLineEdit(str(self.settings.value("audience", "university students meeting this topic for the first time")))
        self.audience.setCursorPosition(0)
        self.minutes.valueChanged.connect(self.save_course)
        self.audience.editingFinished.connect(self.save_course)
        self.ask = QPlainTextEdit(placeholderText="What should this lecture do?\ne.g. assume linear algebra; include a short in-class exercise",
                                  tabChangesFocus=True)
        self.ask.setFixedHeight(76)
        self.density = QComboBox()
        self.density.addItems(list(DENSITY))
        self.density.setCurrentText(str(self.settings.value("density", "")))
        self.density.currentIndexChanged.connect(self.save_course)
        self.model = QComboBox(editable=True, toolTip="Type any model name, or load the list under Settings > AI connection")
        self.effort = QComboBox(toolTip="How hard the model thinks. Higher is slower and costs more.")
        self.effort.addItems(EFFORT)
        self.effort.setCurrentText(str(self.settings.value("effort", "medium")))
        self.rounds = QSpinBox(minimum=0, maximum=4, value=int(self.settings.value("rounds", 1)),
                               toolTip="How often the finished slides are compared with the book and corrected")
        self.place = QLineEdit(readOnly=True)
        change = self.change_place = QToolButton(text="…", toolTip="Choose where lectures are saved")
        change.clicked.connect(self.choose_place)
        place = QHBoxLayout()
        place.addWidget(small(self.place), 1)
        place.addWidget(change)
        form = QFormLayout()
        for label, widget in (("Pages", self.pages), ("Length", self.minutes), ("Audience", self.audience), ("Requests", self.ask),
                              ("Density", self.density), ("Model", self.model), ("Effort", self.effort), ("Reviews", self.rounds)):
            form.addRow(label, small(widget))
        form.addRow("Save in", place)
        holder = QWidget()
        holder.setLayout(form)
        plan = QScrollArea(widgetResizable=True, frameShape=QFrame.Shape.NoFrame)
        plan.setWidget(holder)
        plan.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self.viewer = Viewer()
        self.viewer.start_here.connect(lambda page: self.mark(first=page))
        self.viewer.end_here.connect(lambda page: self.mark(last=page))
        self.viewer.open_file.connect(lambda: self.show_file(self.pdf))

        self.notes = QPlainTextEdit(placeholderText="Click a slide to read or edit what the lecturer says.", readOnly=True)
        self.notes.textChanged.connect(self.save_notes)
        self.source = QPlainTextEdit(placeholderText="Click a slide to edit its text, LaTeX, tables and figures.", readOnly=True,
                                     lineWrapMode=QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.source.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.source.textChanged.connect(self.save_source)
        self.fault = small(QLabel())
        layout = QVBoxLayout()
        layout.addWidget(self.source)
        layout.addWidget(self.fault)
        page = QWidget()
        page.setLayout(layout)
        self.log = QPlainTextEdit(readOnly=True, maximumBlockCount=2000)
        self.lower = QTabWidget(documentMode=True)
        for widget, name in ((self.notes, "Speaker notes"), (page, "Slide source"), (self.log, "Messages")):
            self.lower.addTab(widget, name)

        left, right, bottom = (getattr(Qt.DockWidgetArea, side+"DockWidgetArea") for side in ("Left", "Right", "Bottom"))
        self.docks = [self.dock("Book contents", "contents", contents, left), self.dock("Lecture plan", "plan", plan, left),
                      self.dock("Source PDF", "source", self.viewer, right), self.dock("Slide inspector", "inspector", self.lower, bottom)]

    def reset_layout(self):
        contents, plan, book, inspector = self.docks
        if hasattr(self, "standard"):
            self.restoreState(self.standard)
        for dock in self.docks:
            dock.setFloating(False)
            dock.show()
        self.resize(1560, 920)
        self.resizeDocks([contents, book], [330, 460], Qt.Orientation.Horizontal)
        self.resizeDocks([contents, plan], [430, 400], Qt.Orientation.Vertical)
        self.resizeDocks([inspector], [220], Qt.Orientation.Vertical)

    def action(self, menu, text, slot, key=None, tip=""):
        made = QAction(text, self)
        made.triggered.connect(lambda _=False: slot())
        if key:
            made.setShortcut(QKeySequence(key))
        made.setToolTip(tip or text.replace("&", ""))
        menu.addAction(made)
        return made

    def make_actions(self):
        bar = self.menuBar()
        file, lecture, view, options, info = (bar.addMenu(n) for n in ("&File", "&Lecture", "&View", "&Settings", "&Help"))
        self.open_action = self.action(file, "&Open textbook PDF…", self.choose, "Ctrl+O")
        self.recent = file.addMenu("&Recent books")
        self.recent.aboutToShow.connect(self.fill_recent)
        file.addSeparator()
        self.slides_action = self.action(file, "Revise old slides…", self.revise_slides, "Ctrl+R", "Improve a PowerPoint or PDF from a past class")
        file.addSeparator()
        self.course_actions = [self.action(file, "&New course…", self.new_course, "Ctrl+N"),
                               self.action(file, "Open &course…", self.choose_course, "Ctrl+Shift+N")]
        self.recent_courses = file.addMenu("Recent c&ourses")
        self.recent_courses.aboutToShow.connect(self.fill_recent_courses)
        self.bring_action = self.action(file, "Copy an existing lecture into the course…", self.bring_lecture)
        self.close_action = self.action(file, "Close course", self.close_course)
        file.addSeparator()
        self.action(file, "&Back up now", lambda: self.backup(True), "Ctrl+S", "Backups are also made every ten minutes and when you close the app")
        self.restore_action = self.action(file, "Restore from backup…", self.restore_backup)
        file.addSeparator()
        self.action(file, "Open book in PDF app", lambda: self.pdf and self.show_file(self.pdf))
        file.addSeparator()
        self.place_action = self.action(file, "&Save lectures in…", self.choose_place)
        self.files = self.action(file, "Open lecture &folder", lambda: self.show_file(self.folder), "Ctrl+Shift+O")
        file.addSeparator()
        self.action(file, "&Quit", self.close, "Ctrl+Q")

        self.propose = self.action(lecture, "Propose outline", lambda: self.start("outline"), "Ctrl+1", "Plan the slides, then stop for your approval")
        self.write = self.action(lecture, "Approve and write", self.approve, "Ctrl+2", "Write, render and check the slides from this outline")
        self.direct = self.action(lecture, "Write without an outline", lambda: self.start("make"))
        lecture.addSeparator()
        self.check = self.action(lecture, "Review again", lambda: self.command("Reviewing", "review", self.folder, *self.engine()), "Ctrl+3",
                                 "Compare the finished slides with the book once more")
        self.update_action = self.action(lecture, "Update PowerPoint", lambda: self.command("Rebuilding", "build", self.folder), "F5",
                                         "Put your edited notes and slides into lecture.pptx. No model call.")
        self.powerpoint = self.action(lecture, "Open PowerPoint", lambda: self.show_file(self.folder/"lecture.pptx"), "Ctrl+P")
        lecture.addSeparator()
        self.stop = self.action(lecture, "Stop", self.halt, "Ctrl+.")

        for dock in self.docks:
            view.addAction(dock.toggleViewAction())
        self.action(view, "Reset layout", self.reset_layout)
        view.addSeparator()
        self.action(view, "Search the book", self.search_book, "Ctrl+F")
        self.action(view, "Larger slides", lambda: self.resize_slides(1.25), "Ctrl+=")
        self.action(view, "Smaller slides", lambda: self.resize_slides(.8), "Ctrl+-")

        self.connect_action = self.action(options, "&AI connection and API keys…", self.connection, "Ctrl+,")
        for title, key, choices, use in (("&Theme", "theme", ("System", "Light", "Dark"), self.use_theme),
                                         ("Te&xt size", "text", ("Small", "Normal", "Large"), self.use_text)):
            menu, group = options.addMenu(title), QActionGroup(self)
            now = str(self.settings.value(key, choices[0] if key == "theme" else "Normal"))
            for name in choices:
                item = self.action(menu, name, lambda name=name, key=key, use=use: (self.settings.setValue(key, name), use(name)))
                item.setCheckable(True)
                item.setChecked(name == now)
                group.addAction(item)
            use(now)
        self.action(info, "&How it works", lambda: QMessageBox.information(self, "How it works", HELP), "F1")
        if sys.platform.startswith("linux"):
            self.action(info, "Add to the applications menu", self.add_to_menu, tip="Also refreshes the icon in the dock")
        self.action(info, "Project page", lambda: QDesktopServices.openUrl(QUrl("https://github.com/berdakh/book2slides")))

        guide = self.addToolBar("Step by step")
        guide.setObjectName("guide")
        guide.setMovable(False)
        self.steps = []
        for number, name in enumerate(STEPS, 1):
            button = QToolButton(checkable=True)
            button.clicked.connect(lambda _=False, number=number: self.go(number, True))
            button.setStyleSheet("QToolButton {padding: 5px 11px; margin: 2px; border: 1px solid palette(mid); border-radius: 3px}"
                                 "QToolButton:checked {background: #0f766e; color: white; border-color: #0f766e; font-weight: bold}")
            guide.addWidget(button)
            self.steps.append(button)
        guide.addSeparator()
        ask = QToolButton(text="What’s next?", toolTip="Open the step-by-step guide")
        ask.clicked.connect(self.guide)
        guide.addWidget(ask)
        self.action(info, "&What’s next?", self.guide, "F2")
        auto = self.action(info, "Open the guide automatically", lambda: None)
        auto.setCheckable(True)
        auto.setChecked(self.guided())
        auto.toggled.connect(lambda on: self.settings.setValue("wizard", "true" if on else "false"))
        info.aboutToShow.connect(lambda: auto.setChecked(self.guided()))
        self.addToolBarBreak()
        tools = self.addToolBar("Actions")
        tools.setObjectName("steps")
        tools.setMovable(False)
        self.bars = guide, tools
        for item in (self.open_action, None, self.propose, self.write, self.check, self.update_action, self.powerpoint, None, self.stop):
            tools.addAction(item) if item else tools.addSeparator()
        gap = QWidget()
        gap.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        tools.addWidget(gap)
        self.engine_button = QToolButton(toolTip="Change the AI connection or API keys")
        self.engine_button.clicked.connect(self.connection)
        tools.addWidget(self.engine_button)
        self.busy = QProgressBar(maximum=0, maximumWidth=140, textVisible=False)
        self.state = QLabel()
        self.statusBar().addWidget(self.state, 1)
        self.statusBar().addPermanentWidget(self.busy)
        self.use_connection(self.kind)
        self.model.currentTextChanged.connect(lambda text: self.settings.setValue("model/"+self.kind, text))
        self.effort.currentTextChanged.connect(lambda text: self.settings.setValue("effort", text))

    # The six steps

    def guided(self):
        return self.settings.value("wizard", "true") != "false"

    def due(self):
        """The step this lecture is at."""
        stage = self.info().get("stage")
        if self.running():
            return {"outline": 2, "plan": 2, "make": 4, "write": 4}.get(self.job, 3 if stage == "outlined" else 5)
        return 1 if not self.pdf else {"outlined": 3, "written": 4, "done": 5}.get(stage, 2)

    def reachable(self, step):
        return step <= max(self.due(), 2 if self.pdf else 1) or step == 6 and self.due() == 5

    def go(self, step, guide=False):
        """Show a step: bring its panel forward, and the guide if wanted."""
        if self.reachable(step):
            self.step = step
            if step == 2:
                self.docks[1].show()
            elif step == 3:
                self.tabs.setCurrentWidget(self.outline)
            elif step == 4 and self.running():
                self.lower.setCurrentWidget(self.log)
            elif step > 4:
                self.tabs.setCurrentWidget(self.slides)
        self.show_steps()
        if guide and self.guided():
            self.guide()

    def guide(self):
        if not self.wizard:
            self.wizard = Wizard(self)
        self.wizard.auto.setChecked(self.guided())
        self.wizard.sync()
        if not self.wizard.isVisible():
            self.wizard.adjustSize()
            self.wizard.show()
            # Over the lecture plan, which the guide repeats, so the outline and the slides stay visible.
            corner = self.mapToGlobal(self.rect().bottomLeft())
            self.wizard.move(corner.x()+8, corner.y()-self.wizard.frameGeometry().height()-8)
        self.wizard.raise_()

    def show_steps(self):
        due = self.due()
        for number, (button, name) in enumerate(zip(self.steps, STEPS), 1):
            button.setText(f"{'✓ ' if number < due else ''}Step {number} · {name}")
            button.setEnabled(self.reachable(number))
            button.setChecked(number == self.step)
        if self.wizard:
            self.wizard.sync()

    # Settings

    @property
    def kind(self):
        kind = str(self.settings.value("connection", "claude-code"))
        return kind if kind in NAMES else "claude-code"

    def revise_slides(self):
        self.tabs.setCurrentWidget(self.reviser)
        if not self.reviser.running():
            self.reviser.choose()

    def focus_slides(self, *_):
        """Old slides need the room: put the panels that belong to a book lecture away, and bring them back afterwards."""
        on = self.tabs.currentWidget() is self.reviser
        if on == bool(self.focused):
            return
        if on:
            panes = [d for d in self.docks if not (self.project and d is self.docks[0])]
            self.focused = [w for w in (*panes, *self.bars, self.next, self.request, self.revise_button) if not w.isHidden()]
            for widget in self.focused:
                widget.hide()
            if self.wizard:
                self.wizard.hide()
            last = str(self.settings.value("revision", ""))
            if not self.reviser.revision and not self.project and read(last or ".").get("slides"):
                self.reviser.show_folder(Path(last))
            else:
                self.reviser.refresh()
        else:
            for widget in self.focused:
                widget.show()
            self.focused = None

    def use_connection(self, kind, models=None):
        self.settings.setValue("connection", kind)
        if models:
            self.settings.setValue("models/"+kind, "\n".join(models))
        known = str(self.settings.value("models/"+kind, "")).split() or author.MODELS[kind]
        chosen = str(self.settings.value("model/"+kind, "")) or next((m for m in author.MODELS[kind] if m in known), known[0])
        self.model.blockSignals(True)
        self.model.clear()
        self.model.addItems(known)
        self.model.setCurrentText(chosen)
        self.model.blockSignals(False)
        self.reviser.use_models(kind, known)
        self.engine_button.setText(f"AI: {NAMES[kind]}")
        self.show_steps()

    def connection(self):
        dialog = Connection(self, self.kind, self.session)
        if dialog.exec() == dialog.DialogCode.Accepted:
            self.use_connection(dialog.kind, dialog.found.get(dialog.kind))
        dialog.deleteLater()

    def use_theme(self, name):
        """Set the colours themselves: not every Linux desktop lets an application choose its scheme."""
        QApplication.setPalette(palette(*THEMES[name]) if name in THEMES else QApplication.style().standardPalette())
        self.next.setStyleSheet("QLabel {padding: 6px 8px; border: 0px solid #0f8f86; border-left-width: 4px}")

    def use_text(self, name):
        font = QApplication.font()
        self.text_size = getattr(self, "text_size", font.pointSizeF())
        font.setPointSizeF(self.text_size*{"Small": .9, "Large": 1.2}.get(name, 1))
        QApplication.setFont(font)

    def slide_size(self, factor=1):
        width = max(140, min(900, round(int(self.settings.value("slide", 300))*factor)))
        self.settings.setValue("slide", width)
        return QSize(width, width*9//16)

    def resize_slides(self, factor):
        self.slides.setIconSize(self.slide_size(factor))
        self.fill_slides()

    def root(self):
        """The folder that holds all lectures: the course's, the chosen one, or 'lectures' beside the book."""
        if self.project:
            return self.project.folder/"lectures"
        chosen = self.settings.value("place")
        return Path(str(chosen)) if chosen else self.pdf.parent/"lectures" if self.pdf else None

    def choose_place(self):
        name = QFileDialog.getExistingDirectory(self, "Save lectures in", str(self.root() or Path.home()))
        if name:
            self.settings.setValue("place", name)
            self.selected()

    # The book

    def recents(self):
        return [p for p in str(self.settings.value("recent", "")).split("\n") if p]

    def fill_recent(self):
        self.recent.clear()
        for name in self.recents():
            action = self.recent.addAction(Path(name).name, lambda name=name: self.load(Path(name)))
            action.setEnabled(Path(name).is_file() and not self.running())
        self.recent.setToolTipsVisible(True)

    def choose(self):
        name, _ = QFileDialog.getOpenFileName(self, "Open textbook", str(self.pdf.parent if self.pdf else Path.home()), "PDF (*.pdf)")
        if name and self.project and not self.project.book:    # A course that began with slides gets its book.
            self.project.course.book = name
            self.project.save()
            self.open_course(self.project.folder)
        elif name:
            self.load(Path(name))

    def load(self, path, project=None):
        """Open a book, alone or with its course. A course of old slides has no book, so path is None."""
        known = []
        try:
            if path:
                with source.open_pdf(path) as doc:
                    known = source.sections(doc)
                self.viewer.load(path)
        except ValueError as exc:
            QMessageBox.warning(self, "Cannot open the PDF", str(exc))
            return False
        self.remember()
        self.project, self.entry, self.pdf = project, None, path
        self.settings.setValue("course", str(project.folder) if project else "")
        self.setWindowTitle(f"{project.course.title+' - ' if project else path.stem+' - ' if path else ''}Book2Slides")
        self.docks[2].setEnabled(bool(path))
        if path:
            self.settings.setValue("pdf", str(path))
            self.settings.setValue("recent", "\n".join([str(path), *(p for p in self.recents() if p != str(path))][:10]))
        self.pages.clear()
        self.search.clear()
        self.tree.clear()
        parents = {}
        for section in known:
            above = max((l for l in parents if l < section.level), default=None)
            item = QTreeWidgetItem(parents[above] if above is not None else self.tree, [section.name, f"{section.first}–{section.last}"])
            item.setToolTip(0, section.name)
            item.setData(0, Qt.ItemDataRole.UserRole, (section.first, section.last, section.name))
            parents = {l: i for l, i in parents.items() if l < section.level} | {section.level: item}
        self.selected()
        if path:
            self.return_to(str(self.settings.value("last/"+path.stem, "")))
        return True

    def remember(self):
        """Note the section in use, so that the book opens there next time."""
        if self.pdf and self.choice() and not self.entry:
            self.settings.setValue("last/"+self.pdf.stem, "\n".join(self.choice()))

    def return_to(self, last):
        pages, _, name = last.partition("\n")
        item = next((i for i in self.items() if i.text(0) == name and i.text(1).replace("–", "-") == pages), None)
        if item:
            self.tree.setCurrentItem(item)
        elif name.startswith("pages-"):
            self.pages.setText(pages)

    def items(self):
        waiting = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while waiting:
            item = waiting.pop()
            waiting += [item.child(i) for i in range(item.childCount())]
            yield item

    def filter_tree(self, text):
        text = text.strip().casefold()
        for item in self.items():
            item.setHidden(bool(text))
        for item in self.items():
            if text and text in item.text(0).casefold():
                while item:    # Keep the chapters above a match visible.
                    item.setHidden(False)
                    item = item.parent()
                    if item:
                        item.setExpanded(True)

    def choice(self):
        """Always use pages: section names can repeat in a book, page ranges cannot."""
        if self.entry:
            return self.entry.pages, self.entry.title
        if self.pages.text().strip():
            text = self.pages.text().replace("–", "-").replace(" ", "")
            return text, f"pages-{text}"
        item = self.tree.currentItem()
        if item:
            first, last, name = item.data(0, Qt.ItemDataRole.UserRole)
            return f"{first}-{last}", name
        return None

    def search_book(self):
        self.docks[2].show()
        self.docks[2].raise_()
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

    def pick(self, item, *_):
        """Choosing the section that is already current must still replace typed pages."""
        if item is not self.tree.currentItem():
            self.tree.setCurrentItem(item)
        elif self.pages.text() or self.entry:
            self.section_chosen(item)

    def pages_typed(self, text):
        if text.strip():
            self.entry = None
        self.selected()

    def section_chosen(self, item, *_):
        if item:
            self.entry = None
            self.pages.clear()
            self.viewer.show_page(item.data(0, Qt.ItemDataRole.UserRole)[0])
        self.selected()

    # The course

    def course_panel(self):
        self.course_title = QLabel(wordWrap=True)
        self.plan_table = QTreeWidget(rootIsDecorated=False, editTriggers=QAbstractItemView.EditTrigger.NoEditTriggers)
        self.plan_table.setHeaderLabels(["Week", "Lecture", "Pages", "Min", "Status"])
        header = self.plan_table.header()
        header.setStretchLastSection(False)
        for column in range(5):
            header.setSectionResizeMode(column, header.ResizeMode.Stretch if column == 1 else header.ResizeMode.ResizeToContents)
        self.plan_table.itemClicked.connect(self.entry_chosen)
        self.plan_table.itemDoubleClicked.connect(self.edit_entry)
        self.plan_table.itemChanged.connect(self.entry_edited)
        self.plan_table.setToolTip("Click a lecture to work on it. Double-click a cell to change it.")
        def button(words, action, tip=""):
            made = small(QPushButton(words, toolTip=tip or words))
            made.clicked.connect(lambda: action())
            return made
        self.begin = [button("New course…", self.new_course), button("Open course…", self.choose_course)]
        self.course_buttons = [button("Add pages", self.add_selection, "Add the chosen section or pages as a lecture"), button("Remove", self.remove_entry),
                               button("▲", lambda: self.move_entry(-1), "Move earlier"), button("▼", lambda: self.move_entry(1), "Move later"),
                               button("Add old slides…", self.reviser.choose, "Copy PowerPoint or PDF slides into the course, one lecture for each file"),
                               button("Propose plan…", self.propose_plan, "Let the AI fill the semester from the table of contents")]
        rows = QHBoxLayout(), QHBoxLayout(), QHBoxLayout()
        for row, widgets in zip(rows, (self.begin, self.course_buttons[:4], self.course_buttons[4:])):
            for widget in widgets:
                row.addWidget(widget)
        layout = QVBoxLayout()
        layout.addWidget(self.course_title)
        layout.addLayout(rows[0])
        layout.addWidget(self.plan_table, 1)
        layout.addLayout(rows[1])
        layout.addLayout(rows[2])
        page = QWidget()
        page.setLayout(layout)
        return page

    def fill_course(self):
        """Show the plan with each lecture's progress."""
        busy = self.running()
        for widget in self.begin:
            widget.setVisible(not self.project)
        for widget in (self.plan_table, *self.course_buttons):
            widget.setVisible(bool(self.project))
            widget.setEnabled(not busy)
        self.course_buttons[-1].setEnabled(bool(not busy and self.project and self.project.book))
        self.plan_table.blockSignals(True)
        self.plan_table.clear()
        ready, lectures = 0, self.project.course.lectures if self.project else []
        for lecture in lectures:
            path = self.project.path(lecture)
            stage = self.info(path).get("stage") if lecture.pages else read(path).get("stage")
            ready += stage in ("done", "suggested")
            item = QTreeWidgetItem(self.plan_table, [str(lecture.week), lecture.title, lecture.pages or "slides", str(lecture.minutes), STAGES.get(stage, "planned")])
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
            item.setToolTip(1, lecture.title)
            if lecture is self.entry:
                self.plan_table.setCurrentItem(item)
        self.plan_table.blockSignals(False)
        self.course_title.setText(f"<b>{html.escape(self.project.course.title)}</b><br>{ready} of {len(lectures)} lectures ready" if self.project else
                                  "A course keeps a whole semester together: one book, a plan of lectures by week, and what was already taught.")

    def lecture_at(self, item):
        return self.project.course.lectures[self.plan_table.indexOfTopLevelItem(item)]

    def entry_chosen(self, item, *_):
        lecture = self.lecture_at(item)
        if lecture is not self.entry or not lecture.pages and not self.reviser.revision:
            self.show_entry(lecture)

    def show_entry(self, lecture):
        self.tree.blockSignals(True)
        self.tree.setCurrentItem(None)
        self.tree.blockSignals(False)
        self.pages.blockSignals(True)
        self.pages.clear()
        self.pages.blockSignals(False)
        self.entry = lecture
        self.minutes.setValue(lecture.minutes)
        if lecture.pages:
            self.viewer.show_page(int(lecture.pages.split("-")[0]))
        else:
            self.reviser.show_folder(self.project.path(lecture))
        self.save_course()
        self.selected()

    def show_slides_entry(self, folder):
        """Old slides were just added to the course: make them the current lecture."""
        self.entry = self.project.find(folder)
        self.side.setCurrentIndex(1)
        self.save_course()
        self.selected()

    def edit_entry(self, item, column):
        """Pages and minutes are settled once the lecture has an outline."""
        slides = not self.lecture_at(item).pages
        if slides and column == 2:
            self.state.setText("This lecture comes from your own slides, so it has no book pages.")
        elif column < 2 or column < 4 and not self.info(self.project.path(self.lecture_at(item))):
            self.plan_table.editItem(item, column)
        elif column < 4:
            self.state.setText("This lecture is already started, so its pages and length are settled.")

    def entry_edited(self, item, column):
        lecture, text = self.lecture_at(item), item.text(column).strip()
        try:
            if column == 0 and 1 <= int(text) <= 52:
                lecture.week = int(text)
            elif column == 1 and text:
                lecture.title = text
            elif column == 2:
                lecture.pages = "{}-{}".format(*source.page_range(text.replace("–", "-").replace(" ", ""), self.viewer.page.maximum()))
            elif column == 3 and 5 <= int(text) <= 180:
                lecture.minutes = int(text)
                if lecture is self.entry:
                    self.minutes.setValue(lecture.minutes)
        except ValueError as exc:
            self.state.setText(f"Not changed. {exc}")
        self.project.order()
        QTimer.singleShot(0, self.refresh)    # The table cannot be refilled while it is reporting an edit.

    def add_selection(self):
        choice = self.choice()
        if self.entry or not choice:
            self.side.setCurrentIndex(0)
            self.state.setText("Choose a section under Chapters or enter PDF pages, then add it to the course.")
            return
        try:
            first, last = source.page_range(choice[0], self.viewer.page.maximum())
        except ValueError as exc:
            self.state.setText(str(exc))
            return
        self.show_entry(self.project.add(choice[1], f"{first}-{last}", self.minutes.value()))
        self.side.setCurrentIndex(1)

    def remove_entry(self):
        lecture = self.entry
        if not lecture:
            return
        path = self.project.path(lecture)
        if (self.info(path) or read(path)) and QMessageBox.question(self, "Remove from the course?", f"“{lecture.title}” leaves the plan. Its files stay in\n{path}") != \
                QMessageBox.StandardButton.Yes:
            return
        self.project.course.lectures.remove(lecture)
        self.entry = None
        if not lecture.pages:
            self.reviser.close_folder()
        self.save_course()
        self.selected()

    def move_entry(self, step):
        if self.entry:
            self.project.move(self.entry, step)
            self.save_course()
            self.refresh()

    def save_course(self, *_):
        """Course settings follow the lecture plan as it is edited."""
        if not self.project or self.running():
            return
        course = self.project.course
        course.audience, course.density = self.audience.text().strip(), self.density.currentText()
        if self.entry and not self.info(self.project.path(self.entry)):
            self.entry.minutes = self.minutes.value()
        course.current = course.lectures.index(self.entry) if self.entry else -1
        self.project.save()

    def course_form(self, title, words, *rows):
        """Ask a few questions. Returns True when confirmed."""
        dialog, form = QDialog(self), QFormLayout()
        dialog.setWindowTitle(title)
        dialog.setMinimumWidth(520)
        for label, widget in rows:
            form.addRow(label, widget)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(words, wordWrap=True))
        layout.addLayout(form)
        layout.addWidget(buttons)
        return dialog.exec() == QDialog.DialogCode.Accepted

    def schedule_rows(self, course):
        """The usual timetables, or any other. Returns the form rows and a function that stores the answers."""
        kind, weeks = QComboBox(), QSpinBox(minimum=1, maximum=52, value=course.weeks)
        each, minutes = QSpinBox(minimum=1, maximum=7, value=course.per_week), QSpinBox(minimum=5, maximum=180, value=course.minutes, suffix=" min")
        kind.addItems([*courses.SCHEDULES, "Other"])

        def chosen(name):
            if name in courses.SCHEDULES:
                each.setValue(courses.SCHEDULES[name][0])
                minutes.setValue(courses.SCHEDULES[name][1])
            for widget in (each, minutes):
                widget.setEnabled(name == "Other")

        def store(course):
            course.weeks, course.per_week, course.minutes = weeks.value(), each.value(), minutes.value()
            course.one_sitting = courses.SCHEDULES.get(kind.currentText(), (0, 0, False))[2]
        kind.currentTextChanged.connect(chosen)
        now = (course.per_week, course.minutes, course.one_sitting)
        kind.setCurrentText(next((name for name, value in courses.SCHEDULES.items() if value == now), "Other"))
        chosen(kind.currentText())
        return [("Schedule", kind), ("Weeks", weeks), ("Lectures a week", each), ("Lecture length", minutes)], store

    def new_course(self):
        name = QLineEdit(self.pdf.stem if self.pdf else "", placeholderText="e.g. Introduction to Machine Learning")
        book = QComboBox()
        book.addItems([*([f"{self.pdf.name}"] if self.pdf else []), "Choose a PDF…", "None, I will use my own slides"])
        if not self.pdf:
            book.setCurrentIndex(1)
        style = QPlainTextEdit(placeholderText="Optional, for every lecture. e.g. write vectors in bold; end with three review questions")
        style.setFixedHeight(70)
        # Offer lectures made from this book outside any course.
        old = [] if self.project or not self.pdf else sorted(p.parent for p in (self.root()/slug(self.pdf.stem)).glob("*/job.json") if self.info(p.parent).get("stage") in
                                             ("outlined", "written", "done") and "-old-" not in p.parent.name)
        copy = QComboBox()
        copy.addItems([f"Yes, copy {len(old)} into the course", "No"])
        schedule, store = self.schedule_rows(courses.Course(title="", book=""))
        rows = [("Course title", name), ("Textbook", book), *schedule, ("Style", style)]+([("Existing lectures", copy)] if old else [])
        if not self.course_form("New course", "Everything in a course is kept in one folder, which you choose next. You can add old slides, with or "
                                "without a textbook.", *rows):
            return
        path = self.pdf if self.pdf and book.currentIndex() == 0 else None
        if book.currentText() == "Choose a PDF…":
            chosen, _ = QFileDialog.getOpenFileName(self, "Choose the textbook", str(Path.home()), "PDF (*.pdf)")
            if not chosen:
                return
            path = Path(chosen)
        if path != self.pdf:
            old = []
        place = QFileDialog.getExistingDirectory(self, "Keep the course in", str(path.parent if path else Path.home()))
        if place:
            course = courses.Course(title=name.text().strip() or (path.stem if path else "My course"), book=str(path.resolve()) if path else "", style=style.toPlainText().strip(),
                                    audience=self.audience.text().strip(), density=self.density.currentText())
            store(course)
            self.create_course(Path(place), course, old if copy.currentIndex() == 0 else [])

    def create_course(self, place, course, old=()):
        folder = place/slug(course.title)
        if folder.exists() and any(folder.iterdir()):
            QMessageBox.warning(self, "Choose another title", f"{folder} already exists and is not empty.")
            return
        project = courses.Project(folder, course)
        for path in old:
            project.bring(path)
        self.open_course(folder)
        self.side.setCurrentIndex(1)

    def choose_course(self):
        name, _ = QFileDialog.getOpenFileName(self, "Open course", str(self.pdf.parent if self.pdf else Path.home()), "Course (course.json)")
        if name:
            self.open_course(Path(name).parent)

    def open_course(self, folder):
        try:
            project = courses.Project(folder)
        except ValueError as exc:
            QMessageBox.warning(self, "Cannot open the course", str(exc))
            return
        if project.book and not project.book.is_file():
            QMessageBox.information(self, "Where is the book?", f"{project.book.name} has moved. Choose the same PDF again.")
            name, _ = QFileDialog.getOpenFileName(self, f"Find {project.book.name}", str(folder), "PDF (*.pdf)")
            if not name:
                return
            project.course.book = name
            project.save()
        course = project.course
        self.reviser.close_folder()
        if not self.load(project.book, project):
            return
        self.settings.setValue("courses", "\n".join([str(folder), *(c for c in self.course_list() if c != str(folder))][:10]))
        current = course.current    # Filling the form saves the course, so read this first.
        for widget in (self.audience, self.density, self.minutes):
            widget.blockSignals(True)
        self.audience.setText(course.audience)
        self.audience.setCursorPosition(0)
        self.density.setCurrentText(course.density)
        self.minutes.setValue(course.minutes)
        for widget in (self.audience, self.density, self.minutes):
            widget.blockSignals(False)
        self.side.setCurrentIndex(1)
        if 0 <= current < len(course.lectures):
            self.show_entry(course.lectures[current])

    def reopen_course(self):
        """Read a plan that was changed by the worker."""
        folder = self.project.path(self.entry) if self.entry else None
        self.project = courses.Project(self.project.folder)
        self.entry = self.project.find(folder) if folder else None
        self.selected()

    def close_course(self):
        self.backup()
        self.reviser.close_folder()
        self.load(self.pdf)
        self.side.setCurrentIndex(0)

    def course_list(self):
        return [p for p in str(self.settings.value("courses", "")).split("\n") if p]

    def fill_recent_courses(self):
        self.recent_courses.clear()
        for name in self.course_list():
            action = self.recent_courses.addAction(Path(name).name, lambda name=name: self.open_course(Path(name)))
            action.setEnabled((Path(name)/"course.json").is_file() and not self.running())

    def bring_lecture(self):
        name = QFileDialog.getExistingDirectory(self, "Choose a lecture folder", str(self.project.folder.parent))
        if name:
            try:
                self.show_entry(self.project.bring(name))
            except ValueError as exc:
                QMessageBox.warning(self, "Cannot add the lecture", str(exc))

    def propose_plan(self):
        schedule, store = self.schedule_rows(self.project.course)
        wishes = QPlainTextEdit(placeholderText="Optional. e.g. midterm in week 8; skip chapter 1; two weeks on agents")
        wishes.setFixedHeight(70)
        if self.course_form("Propose a semester plan", "The AI plans the lectures from the book's table of contents. Lectures you have started are kept; "
                            "the others are replaced. You can edit everything afterwards.",
                            *schedule, ("Requests", wishes)):
            store(self.project.course)
            self.save_course()
            self.command("Planning the course", "plan", self.project.folder, f"--ask={wishes.toPlainText().strip()}", *self.engine())

    # Backups

    def backup_folder(self):
        if self.tabs.currentWidget() is self.reviser and self.reviser.revision and not self.project:
            return self.reviser.revision.folder
        return self.project.folder if self.project else self.root()/slug(self.pdf.stem) if self.pdf else None

    def backup(self, asked=False):
        folder, old = self.backup_folder(), self.reviser.revision
        if self.running() or self.reviser.running():
            return
        try:
            made = courses.backup(folder) if folder else None
            if old and not self.project and old.folder != folder:
                courses.backup(old.folder)
        except OSError as exc:
            self.state.setText(f"The backup failed: {exc}")
            return
        if made or asked:
            self.state.setText(f"Backed up {time.strftime('%H:%M')}: {made.name}" if made else "Nothing changed since the last backup.")

    def restore_backup(self):
        base = self.backup_folder()
        if not base or not (base/"backups").is_dir():
            QMessageBox.information(self, "No backups yet", "Backups are made every ten minutes and when you close the app.")
            return
        name, _ = QFileDialog.getOpenFileName(self, "Restore from backup", str(base/"backups"), "Backups (backup-*.zip)")
        if not name or QMessageBox.question(self, "Restore this backup?", f"Outlines, slides and notes go back to {Path(name).stem}. "
                                            "The present state is backed up first.") != QMessageBox.StandardButton.Yes:
            return
        try:
            count = courses.restore(base, name)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Not restored", str(exc))
            return
        shown = self.reviser.revision
        if self.tabs.currentWidget() is self.reviser and shown:
            self.reviser.show_folder(shown.folder)
        if self.project:
            self.reopen_course()
        elif base != (shown and shown.folder):
            self.selected()
        self.state.setText(f"Restored {count} files. Press F5 on a lecture to update its PowerPoint.")

    # The lecture

    def lecture_folder(self, name):
        return self.root()/slug(name) if self.project else self.root()/slug(self.pdf.stem)/slug(name)

    def info(self, folder=None):
        try:
            return json.loads(((folder or self.folder)/"job.json").read_text(encoding="utf8"))
        except (TypeError, OSError, ValueError):
            return {}

    def running(self):
        return self.process.state() != QProcess.ProcessState.NotRunning

    def selected(self, *_):
        choice = self.choice()
        self.folder = self.lecture_folder(choice[1]) if (self.pdf or self.project) and choice else None
        if self.project and self.folder:
            self.entry = self.entry or self.project.find(self.folder)
            if self.entry:
                self.folder = self.project.path(self.entry)
        self.step = self.due()
        self.refresh()
        if self.entry and not self.entry.pages:
            self.tabs.setCurrentWidget(self.reviser)
            return
        self.tabs.setCurrentWidget(self.slides if self.info().get("stage") == "done" else self.outline)

    def refresh(self):
        busy, info, choice = self.running(), self.info(), self.choice()
        stage, ready = info.get("stage"), info.get("stage") == "done" and (self.folder/"lecture.pptx").exists()
        for widget in (self.tree, self.pages, self.search, self.model, self.effort, self.rounds):
            widget.setEnabled(not busy)
        for action in (self.open_action, self.restore_action, *self.course_actions):
            action.setEnabled(not busy)
        for action in (self.bring_action, self.close_action):
            action.setEnabled(bool(self.project and not busy))
        self.place_action.setEnabled(not busy and not self.project)
        self.change_place.setEnabled(not busy and not self.project)
        self.fill_course()
        for widget in (self.minutes, self.audience, self.ask, self.density):
            widget.setEnabled(not busy and stage not in ("outlined", "written"))    # Settled once the outline exists.
        self.connect_action.setEnabled(not busy)
        self.engine_button.setEnabled(not busy)
        fresh = bool(not busy and self.pdf and choice and choice[0] and stage in (None, "preparing", "prepared", "done"))
        self.propose.setEnabled(fresh)
        self.propose.setText("New outline (keeps this lecture)" if stage == "done" else "Propose outline")
        self.direct.setEnabled(fresh)
        self.write.setEnabled(not busy and stage in ("outlined", "written"))
        self.write.setText("Continue writing" if stage == "written" else "Approve and write")
        for action in (self.check, self.powerpoint):
            action.setEnabled(bool(ready and not busy))
        self.files.setEnabled(bool(info))
        deck = self.folder/"deck.json" if ready else None    # Newer than the PowerPoint when something was edited.
        self.update_action.setEnabled(bool(ready and not busy and deck.exists() and
                                           deck.stat().st_mtime > (self.folder/"lecture.pptx").stat().st_mtime))
        for widget in (self.request, self.revise_button):
            widget.setEnabled(bool((ready or stage == "outlined") and not busy))
        self.request.setPlaceholderText("Change the outline, e.g. “add a second worked example and drop the history”" if stage == "outlined"
                                        else "Change the slides, e.g. “split slide 9 and add a numeric example”")
        self.stop.setEnabled(busy)
        self.busy.setVisible(busy)
        self.place.setText(str(self.root() or ""))
        self.place.setToolTip(self.place.text())
        self.place.setCursorPosition(0)
        where = f"<b>{html.escape(choice[1])}</b>, PDF pages {html.escape(choice[0])}. " if choice and choice[0] else ""
        self.next.setText(f"{self.task}… You can keep using your computer." if busy else where+(
            "This lecture comes from your own slides. Work on it under Revise old slides." if choice and not choice[0] else
            "Open a textbook PDF to begin, or improve slides from a past class under Revise old slides." if not self.pdf else
            "Choose a chapter or section, or enter PDF pages." if not choice else
            f"Outline for {info.get('minutes')} minutes. Edit it below; it saves as you type. Then approve it." if stage == "outlined" else
            "The slides are written but not checked yet. Continue writing." if stage == "written" else
            "Ready. Click a slide to see its book page, notes and source." if ready else
            "Set the lecture plan, then propose an outline."))
        for item in self.items():
            item.setText(2, STAGES.get(self.info(self.lecture_folder(item.data(0, Qt.ItemDataRole.UserRole)[2])).get("stage"), ""))
        self.outline.setReadOnly(busy or stage != "outlined")
        file = self.folder/"outline.md" if info else None
        self.fill(self.outline, file.read_text(encoding="utf8") if file and file.exists() else "")
        self.fill_slides()
        self.fill_figures(info)
        self.fill_record(info)
        self.show_steps()

    @staticmethod
    def fill(editor, text):
        """Show text without it counting as an edit."""
        if text != editor.toPlainText():
            editor.blockSignals(True)
            editor.setPlainText(text)
            editor.blockSignals(False)

    def fill_slides(self):
        row = self.slides.currentRow()
        self.slides.clear()
        self.slide_chosen(None)
        if self.folder and not self.running():
            for path in sorted((self.folder/"preview").glob("*.png")):
                item = QListWidgetItem(QIcon(str(path)), f"Slide {int(path.stem)}")
                item.setData(Qt.ItemDataRole.UserRole, (str(path), str(self.folder)))
                self.slides.addItem(item)
            same = self.slides.count() > row >= 0 and getattr(self, "shown", None) == self.folder
            if same:
                self.slides.setCurrentRow(row)
        self.shown = self.folder

    def fill_figures(self, info):
        self.figures.clear()
        captions = info.get("captions", {})
        for path in sorted((self.folder/"figures").glob("p*f*.png"), key=lambda p: [int(n) for n in p.stem[1:].split("f")]) if info else ():
            item = QListWidgetItem(QIcon(str(path)), f"{path.stem}  {captions.get(path.stem, '')[:34]}")
            item.setToolTip(f"{captions.get(path.stem, '')}\nClick to see its page. Double-click to ask for it on a slide.")
            item.setData(Qt.ItemDataRole.UserRole, (info["first"]+int(path.stem[1:].split("f")[0])-1, path.stem))
            self.figures.addItem(item)

    def fill_record(self, info):
        """What made this lecture: settings, every model call, and earlier versions."""
        if not info:
            self.record.setHtml("<p>Every model call, its cost and every earlier version will be listed here.</p>")
            return
        safe = lambda value: html.escape(str(value))
        rows = [("Book", info["book"]), ("Lecture", info["name"]), ("PDF pages", f"{info['first']} to {info['last']}"), ("Length", f"{info['minutes']} minutes"),
                ("Audience", info["audience"]), ("Requests", info["ask"] or "none"), ("Cost", Job(self.folder).spent() or "nothing yet"), ("Folder", self.folder)]
        text = "<h3>Settings</h3><table cellpadding=3>"+"".join(f"<tr><td><b>{k}</b></td><td>{safe(v)}</td></tr>" for k, v in rows)+"</table>"
        text += "<h3>Model calls</h3><table cellpadding=4 border=1 cellspacing=0><tr><th>When</th><th>Step</th><th>Model</th><th>Effort</th><th>Cost</th><th>Result</th></tr>"
        for call in info.get("calls", []):
            cost = f"${call['cost']:.2f}" if call["cost"] is not None else call["used"]
            cells = (call["when"], call["step"], f"{call['connection']}: {call['model']}", call["effort"], cost, call["note"])
            text += "<tr>"+"".join(f"<td>{safe(c)}</td>" for c in cells)+"</tr>"
        text += "</table><h3>Earlier versions of the slides</h3>"
        old = sorted((self.folder/"history").glob("deck-*.json"), reverse=True)
        text += "".join(f"<p>{p.name}, saved {time.strftime('%Y-%m-%d %H:%M', time.localtime(p.stat().st_mtime))} "
                        f"<a href='{p.name}'>Restore</a></p>" for p in old) or "<p>None yet.</p>"
        self.record.setHtml(text)

    def save_outline(self):
        if self.info().get("stage") == "outlined":
            save(self.folder/"outline.md", self.outline.toPlainText())

    def current(self):
        return Job(self.folder).deck().slides[self.slides.currentRow()]

    def slide_chosen(self, item, *_):
        """Show the slide's notes and source, and the book page it came from."""
        slide = None
        if item:
            try:
                slide = Job(self.folder).deck().slides[self.slides.row(item)]
            except (ValueError, IndexError):
                pass
        self.show_slide(slide)
        if slide:
            if self.lower.currentWidget() is self.log:
                self.lower.setCurrentWidget(self.notes)
            if slide.pages and self.info().get("book") == self.pdf.name:
                self.viewer.show_page(self.info()["first"]+slide.pages[0]-1)

    def show_slide(self, slide):
        self.fill(self.notes, slide.notes if slide else "")
        self.fill(self.source, json.dumps(slide.model_dump(exclude={"notes"}), indent=2, ensure_ascii=False) if slide else "")
        for editor in (self.notes, self.source):
            editor.setReadOnly(not slide)
        self.fault.setText("")

    def save_slide(self, slide):
        job = Job(self.folder)
        deck = job.deck()
        deck.slides[self.slides.currentRow()] = slide
        save(job.deck_file, deck.model_dump_json(indent=2))
        self.update_action.setEnabled(True)
        self.show_steps()

    def save_notes(self):
        self.save_slide(self.current().model_copy(update={"notes": self.notes.toPlainText()}))

    def save_source(self):
        """Only a complete, valid slide is saved."""
        try:
            slide = Slide.model_validate(json.loads(self.source.toPlainText()) | {"notes": self.notes.toPlainText()})
        except ValidationError as exc:
            first = exc.errors()[0]
            self.fault.setText(f"Not saved yet: {'.'.join(map(str, first['loc']))}: {first['msg']}")
            return
        except (ValueError, TypeError) as exc:
            self.fault.setText(f"Not saved yet: {exc}")
            return
        self.save_slide(slide)
        self.fault.setText("Saved. Press F5 to update the PowerPoint.")

    def enlarge(self, item):
        self.show_file(Path(item.data(Qt.ItemDataRole.UserRole)[0]))

    def slide_menu(self, point):
        item = self.slides.itemAt(point)
        if item:
            menu, number = QMenu(self), self.slides.row(item)+1
            menu.addAction("Ask for a change…", lambda: self.ask_about(f"On slide {number}, "))
            menu.addAction("Edit slide source", lambda: self.lower.setCurrentIndex(1))
            menu.addAction("Enlarge", lambda: self.enlarge(item))
            menu.exec(self.slides.viewport().mapToGlobal(point))

    def ask_about(self, text):
        if self.request.isEnabled():
            self.request.setText(text)
            self.request.setFocus()

    def figure_chosen(self, item, *_):
        if item:
            self.viewer.show_page(item.data(Qt.ItemDataRole.UserRole)[0])

    # Running

    def engine(self):
        return "--with", self.kind, "--model", self.model.currentText().strip() or author.MODELS[self.kind][0], "--effort", self.effort.currentText()

    def environment(self):
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONUNBUFFERED", "1")
        for name, value in self.session.items():
            env.insert(name, value)
        return env

    def command(self, task, *arguments):
        self.log.clear()
        self.lower.setCurrentWidget(self.log)
        self.task, self.job, self.began = task, arguments[0], time.monotonic()
        self.process.setProcessEnvironment(self.environment())
        self.process.start(sys.executable, ["-m", "bookdeck", *map(str, arguments)])
        self.clock.start()
        self.tick()
        self.step = self.due()
        self.refresh()

    def tick(self):
        seconds = int(time.monotonic()-self.began)
        self.state.setText(f"{self.task}: {seconds//60}:{seconds%60:02}")
        if self.wizard and self.wizard.isVisible():
            self.wizard.sync()

    def start(self, command):
        """'outline' stops for approval; 'make' writes the lecture straight away."""
        choice, info = self.choice(), self.info()
        minutes, audience = self.minutes.value(), self.audience.text().strip()
        ask = " ".join(filter(None, (self.ask.toPlainText().strip(), DENSITY[self.density.currentText()])))
        if self.project:
            if not self.entry:    # A lecture made while a course is open belongs to the course.
                self.entry = self.project.add(choice[1], choice[0], minutes)
                self.folder = self.project.path(self.entry)
            ask = " ".join(filter(None, (self.project.course.style, ask)))
        redo = []
        if info.get("stage") == "done":
            redo = ["--redo"]
        elif info:    # Continue with the settings the lecture was started with.
            minutes, audience, ask = info["minutes"], info["audience"], info["ask"]
            choice = f"{info['first']}-{info['last']}", info["name"]
        for key, value in (("minutes", minutes), ("audience", audience), ("density", self.density.currentText()), ("rounds", self.rounds.value())):
            self.settings.setValue(key, value)
        checks = ["--rounds", self.rounds.value()] if command == "make" else []
        self.command("Planning the outline" if command == "outline" else "Writing the lecture", command, self.pdf, "--pages", choice[0],
                     "--name", choice[1], "--out", self.folder, "--minutes", minutes, "--audience", audience, f"--ask={ask}",
                     *(["--course", self.project.folder] if self.project else []), *checks, *redo, *self.engine())

    def approve(self):
        self.command("Writing the lecture", "write", self.folder, "--rounds", self.rounds.value(), *self.engine())

    def revise(self):
        if self.request.text().strip() and self.revise_button.isEnabled():
            self.command("Making the change", "revise", *self.engine(), "--", self.folder, self.request.text().strip())

    def restore(self, name):
        if not self.running():
            self.command("Restoring", "restore", self.folder, name)

    def halt(self):
        # A Windows console process ignores terminate().
        self.process.kill() if sys.platform == "win32" else self.process.terminate()

    def output(self):
        self.log.appendPlainText(bytes(self.process.readAllStandardOutput()).decode("utf8", "replace").rstrip())

    def finished(self, code, *_):
        self.output()
        self.clock.stop()
        self.state.setText(f"{self.task}: {'done' if not code else 'stopped, see Messages'}")
        if not code:
            self.request.clear()
        if self.job == "plan" and not code:
            self.reopen_course()
            self.side.setCurrentIndex(1)
        if self.job != "build" or code:    # Rebuilding belongs to the export step, so stay there.
            self.step = self.due()
        else:
            self.step = 6
        self.refresh()
        if self.tabs.currentWidget() is self.reviser:
            return
        if not code:
            self.tabs.setCurrentWidget(self.outline if self.info().get("stage") == "outlined" else self.slides)
        if self.guided():
            self.guide()

    def add_to_menu(self):
        try:
            menu.install()
        except OSError as exc:
            QMessageBox.warning(self, "Not added", str(exc))
            return
        QMessageBox.information(self, "Added", "Book2Slides is in your applications menu. Close the app and start it from there; you can then pin it to the dock.")

    def show_file(self, path):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve())))

    def closeEvent(self, event):
        words = ("The AI is still working. Stop it and close? Finished steps are kept, and you can continue later." if self.running() or self.reviser.running() else
                 "Your work is saved, and a backup is made when you close.")
        if self.fault.text().startswith("Not saved"):
            words += "\n\nThe slide source you are editing has a mistake, so that last edit is NOT saved."
        yes, no = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
        if QMessageBox.question(self, "Are you sure you want to close?", words, yes | no, no) != yes:
            event.ignore()
            return
        if self.running():
            self.halt()
            self.process.waitForFinished(3000)
        if self.reviser.running():
            self.reviser.halt()
            self.reviser.process.waitForFinished(3000)
        self.remember()
        self.backup()
        self.saver.stop()
        self.tabs.setCurrentWidget(self.outline)    # Brings the panels back, so the usual layout is remembered.
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("layout", self.saveState())
        event.accept()


def main():
    if "--install" in sys.argv[1:]:
        print(f"Added {menu.install()}")
        return 0
    app = QApplication([menu.NAME, *sys.argv[1:]])    # The dock finds the menu entry, and so the icon, by this name.
    app.setApplicationName(menu.NAME)
    app.setDesktopFileName(menu.NAME)
    app.setWindowIcon(QIcon(str(menu.ICON)))
    app.setStyle("Fusion")
    window = Window()
    window.show()
    if window.guided():
        window.guide()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
