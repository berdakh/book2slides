"""The 'Revise old slides' tab: a list of decks, and one deck at a time with old and new slides side by side."""
from pathlib import Path
import html
import shutil
import sys
import time

from PySide6.QtCore import QProcess, QSize, Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy, QSpinBox, QSplitter,
                               QStackedWidget, QTableWidget, QTableWidgetItem, QTabWidget, QTextBrowser, QVBoxLayout, QWidget)

from bookdeck import author
from bookdeck.slides import KINDS, TASKS, Revision, place, read

STEPS = ("Open", "Suggest", "Approve", "Export")
DESIGNS = {"Keep the old design (cheapest)": "old", "New design (costs 2 to 3 times as much)": "new"}
CHEAP = "claude-sonnet-5-6"
FORMATS = {"PowerPoint": ("pptx",), "PowerPoint and PDF": ("pptx", "pdf"), "PDF": ("pdf",)}
STATES = {"opened": "To do", "edited": "Needs update", "ready": "Ready to check", "saved": "Saved"}
FILES = "Slides ("+" ".join("*"+k for k in KINDS)+")"


class Picture(QLabel):
    """A slide that always fills the space it has."""

    def __init__(self, words, enlarge):
        super().__init__(words, alignment=Qt.AlignmentFlag.AlignCenter)
        self.words, self.path, self.enlarge, self.image = words, None, enlarge, QPixmap()
        self.setMinimumSize(160, 100)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)

    def show_file(self, path):
        self.path, self.image = path, QPixmap(str(path)) if path else QPixmap()
        self.fit()

    def fit(self):
        if self.image.isNull():
            self.setText(self.words)
        else:
            self.setPixmap(self.image.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        self.fit()

    def mouseDoubleClickEvent(self, event):
        if self.path:
            self.enlarge(self.path)


class Reviser(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window_, self.settings = window, window.settings
        self.revision, self.queue, self.then, self.pairs = None, [], None, []
        self.task, self.began, self.now, self.opening = "", 0, None, None
        self.many, self.fails, self.missed = False, 0, []    # Several decks are being worked on; how many failed in a row.
        self.ticked, self.trouble, self.shown = set(), {}, []    # Decks in the list, by folder.
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.output)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(lambda error: self.finished(1) if error == QProcess.ProcessError.FailedToStart else None)
        self.clock = QTimer(self, interval=1000)
        self.clock.timeout.connect(self.tick)

        self.steps = QLabel()
        self.hint = QLabel(wordWrap=True)
        self.design, self.job, self.model = QComboBox(), QComboBox(), QComboBox(editable=True, toolTip="Sonnet costs about half as much as Opus")
        self.design.addItems(list(DESIGNS))
        self.design.setToolTip("The old design keeps your layout, pictures and animations and changes only text and notes.\n"
                               "The new design writes every slide again. Animations are lost.")
        self.job.addItems(list(TASKS.values()))
        self.minutes = QSpinBox(minimum=5, maximum=180, value=int(self.settings.value("minutes", 50)), suffix=" min")
        self.audience = QLineEdit(placeholderText="Optional, e.g. third-year engineering students")
        self.ask = QLineEdit(placeholderText="Optional, e.g. add a question for the class on slide 4; the course now uses Python 3")
        self.design.currentTextChanged.connect(lambda _: self.refresh_buttons())
        for box in (self.design, self.job, self.model):
            box.setMinimumWidth(60)
            box.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

        def button(words, action, tip=""):
            made = QPushButton(words, toolTip=tip)
            made.clicked.connect(lambda: action())
            return made
        self.open_button = button("Open old slides…", self.choose, "PowerPoint, LibreOffice or PDF. The original is copied and never changed.")
        self.all_button = button("‹ All slides", self.leave, "Back to the list. Everything here is saved already.")
        self.format = QComboBox(toolTip="A PDF is made from the finished PowerPoint, at no AI cost. It has no speaker notes.")
        self.format.addItems(list(FORMATS))
        self.format.setCurrentText(str(self.settings.value("reviser-format", "PowerPoint")))
        self.format.currentTextChanged.connect(lambda text: self.settings.setValue("reviser-format", text))
        self.improve = button("Suggest improvements", self.start)
        self.update = button("Update PowerPoint", lambda: self.command("Updating", "build", self.revision.folder), "Apply your choices and notes. No AI cost.")
        self.show_button = button("Open PowerPoint", lambda: self.with_current(lambda: self.window_.show_file(self.revision.pptx)))
        self.copy_button = button("Save a copy…", lambda: self.with_current(self.save_copy))
        self.close_button = button("Save and close", self.save_and_close, "Save it in a folder as chosen under Save as, and go back to the list")
        self.stop = button("Stop", self.halt)
        self.busy = QProgressBar(maximum=0, maximumWidth=120, textVisible=False)
        top, form, actions = QHBoxLayout(), QGridLayout(), QHBoxLayout()
        top.addWidget(self.steps, 1)
        for widget in (self.busy, self.stop, self.all_button, self.open_button):
            top.addWidget(widget)
        for column, (label, widget) in enumerate((("Design", self.design), ("Do", self.job), ("Length", self.minutes), ("Model", self.model))):
            form.addWidget(QLabel(label), 0, 2*column)
            form.addWidget(widget, 0, 2*column+1)
            form.setColumnStretch(2*column+1, 0 if widget is self.minutes else 1)
        form.addWidget(QLabel("Audience"), 1, 0)
        form.addWidget(self.audience, 1, 1)
        form.addWidget(QLabel("Requests"), 1, 2)
        form.addWidget(self.ask, 1, 3, 1, 3)
        form.addWidget(QLabel("Save as"), 1, 6)
        form.addWidget(self.format, 1, 7)
        for widget in (self.improve, self.update, self.show_button, self.copy_button, self.close_button):
            actions.addWidget(widget)
        actions.addStretch(1)

        self.list = QListWidget(wordWrap=True)
        self.list.currentRowChanged.connect(self.show_row)
        self.old = Picture("Your old slide appears here", window.show_file)
        self.new = Picture("The revised slide appears here", window.show_file)
        images = QSplitter(Qt.Orientation.Horizontal)
        for name, picture in (("Before", self.old), ("After", self.new)):
            holder, column = QWidget(), QVBoxLayout()
            column.setContentsMargins(0, 0, 0, 0)
            title = QLabel(f"<b>{name}</b>")
            title.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
            column.addWidget(title)
            column.addWidget(picture, 1)
            holder.setLayout(column)
            images.addWidget(holder)
        self.fixes = QTableWidget(0, 4, wordWrap=True)
        self.fixes.setHorizontalHeaderLabels(["Use", "Now", "Suggested (double-click to edit)", "Why"])
        self.fixes.verticalHeader().hide()
        self.fixes.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        header = self.fixes.horizontalHeader()
        for column in range(4):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch if column else QHeaderView.ResizeMode.ResizeToContents)
        header.sectionResized.connect(lambda *_: self.fixes.resizeRowsToContents())
        self.fixes.itemChanged.connect(self.fix_edited)
        self.advice = QLabel(wordWrap=True)
        page, column = QWidget(), QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.advice)
        column.addWidget(self.fixes, 1)
        page.setLayout(column)
        self.notes = QPlainTextEdit(placeholderText="What you say on this slide. Edit it here.")
        self.notes.textChanged.connect(self.notes_edited)
        self.summary = QTextBrowser()
        self.log = QPlainTextEdit(readOnly=True, maximumBlockCount=2000)
        self.lower = QTabWidget(documentMode=True)
        for widget, name in ((page, "Suggestions"), (self.notes, "Speaker notes"), (self.summary, "Summary"), (self.log, "Messages")):
            self.lower.addTab(widget, name)
        right = QSplitter(Qt.Orientation.Vertical)
        right.addWidget(images)
        right.addWidget(self.lower)
        right.setSizes([330, 240])
        body = QSplitter(Qt.Orientation.Horizontal)
        body.addWidget(self.list)
        body.addWidget(right)
        body.setSizes([210, 800])
        body.setStretchFactor(1, 1)

        self.request = QLineEdit(placeholderText="Ask for a change, e.g. “shorten the notes on slide 3” or “use Kazakh for all notes”")
        self.request.returnPressed.connect(self.change)
        self.request_button = button("Ask for change", self.change)
        bottom = QHBoxLayout()
        bottom.addWidget(self.request, 1)
        bottom.addWidget(self.request_button)
        deck, column = QWidget(), QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.addLayout(actions)
        column.addWidget(body, 1)
        column.addLayout(bottom)
        deck.setLayout(column)

        self.decks = QTableWidget(0, 5)
        self.decks.setHorizontalHeaderLabels(["Slides from past classes", "Slides", "Status", "AI cost", "Saved in"])
        self.decks.verticalHeader().hide()
        self.decks.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.decks.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.decks.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        header = self.decks.horizontalHeader()
        for column in range(5):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch if column in (0, 2, 4) else QHeaderView.ResizeMode.ResizeToContents)
        self.decks.itemChanged.connect(self.tick_deck)
        self.decks.itemSelectionChanged.connect(self.refresh_buttons)
        self.decks.cellDoubleClicked.connect(lambda *_: self.open_deck())
        self.tick_button = button("Tick all", self.tick_all)
        self.many_button = button("Suggest improvements", self.start_many, "One after the other, with the settings above. You can keep using your computer.")
        self.save_button = button("Save ticked…", self.save_many, "Save the finished ones in one folder, as chosen under Save as. No AI cost.")
        self.deck_button = button("Open", self.open_deck, "Check and edit this one. A double-click does the same.")
        self.drop_button = button("Remove from list", self.drop_deck, "The files stay in their folder")
        actions = QHBoxLayout()
        for widget in (self.tick_button, self.many_button, self.save_button, self.deck_button, self.drop_button):
            actions.addWidget(widget)
        actions.addStretch(1)
        listing, column = QWidget(), QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.addLayout(actions)
        column.addWidget(self.decks, 1)
        listing.setLayout(column)
        self.stack = QStackedWidget()
        self.stack.addWidget(listing)
        self.stack.addWidget(deck)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.hint)
        layout.addLayout(form)
        layout.addWidget(self.stack, 1)
        self.refresh()

    # Choosing slides

    def running(self):
        return self.process.state() != QProcess.ProcessState.NotRunning

    def recents(self):
        return [p for p in str(self.settings.value("revisions", "")).split("\n") if p]

    def choose(self):
        names, _ = QFileDialog.getOpenFileNames(self, "Open old slides", str(self.settings.value("slides-place", str(Path.home()))), FILES)
        if names:
            self.settings.setValue("slides-place", str(Path(names[0]).parent))
            self.add(names)

    def add(self, names):
        """Copy each file in, one after the other. In a course every file becomes a lecture."""
        self.many |= len(names) > 1
        self.window_.tabs.setCurrentWidget(self)
        for name in map(Path, names):
            project = self.window_.project
            if project:
                folder = project.path(project.add(name.stem, "", project.course.minutes))
            else:
                folder = place(name)
            self.queue.append((f"Opening {name.name}", folder, ("open", name, "--out", folder)))
        self.window_.fill_course()
        self.next()

    def next(self):
        """Work on the next deck in the queue."""
        if self.queue and not self.running():
            task, folder, arguments = self.queue.pop(0)
            self.now, self.opening = Path(folder), Path(folder) if arguments[0] == "open" else None
            self.trouble.pop(str(folder), None)
            self.command(task+(f" ({len(self.queue)} more waiting)" if self.queue else ""), *arguments)

    def show_folder(self, folder):
        """Show a revision made earlier."""
        if self.running():
            return
        same = self.revision and self.revision.folder == Path(folder)
        self.revision = Revision(folder)
        info = self.revision.info
        if info.get("slides"):
            self.remember(folder)
        if not self.window_.project:
            self.settings.setValue("revision", str(folder))
        self.design.setCurrentIndex(list(DESIGNS.values()).index(info.get("design", "old")))
        self.job.setCurrentText(TASKS[info.get("task", "both")])
        lecture = self.window_.project.find(folder) if self.window_.project else None
        self.minutes.setValue(info.get("minutes") or (lecture.minutes if lecture else self.minutes.value()))
        self.audience.setText(info.get("audience") or (self.window_.project.course.audience if lecture else ""))
        self.audience.setCursorPosition(0)
        self.ask.setText(info.get("ask", ""))
        if not same:
            self.list.setCurrentRow(-1)
            self.lower.setCurrentIndex(0)
        self.stack.setCurrentIndex(1)
        self.refresh()

    def remember(self, folder):
        if str(folder) not in self.recents():
            self.settings.setValue("revisions", "\n".join([str(folder), *self.recents()][:200]))

    def close_folder(self):
        """Back to the list, as when a course is opened or closed."""
        self.revision = None
        self.stack.setCurrentIndex(0)
        self.ask.clear()
        if self.window_.project:
            self.minutes.setValue(self.window_.project.course.minutes)
            self.audience.setText(self.window_.project.course.audience)
        self.refresh()

    def leave(self):
        if self.running():
            return
        folder = self.revision.folder if self.revision else None
        self.window_.backup()
        if not self.window_.project:
            self.settings.setValue("revision", "")
        self.close_folder()
        if folder in self.shown:
            self.decks.selectRow(self.shown.index(folder))

    # The list

    def folders(self):
        """The decks of the course, or every deck opened outside a course."""
        project = self.window_.project
        found = [project.path(l) for l in project.course.lectures if not l.pages] if project else [Path(p) for p in self.recents()]
        return [p for p in found if read(p).get("slides")]

    def fill_decks(self):
        chosen, waiting = self.selected_deck(), {str(folder) for _, folder, _ in self.queue}
        self.decks.blockSignals(True)
        self.shown = self.folders()
        self.decks.setRowCount(len(self.shown))
        for row, folder in enumerate(self.shown):
            deck = Revision(folder)
            busy = self.running() and folder == self.now
            state = "Working…" if busy else "Waiting" if str(folder) in waiting else self.trouble.get(str(folder)) or STATES[deck.status()]
            cells = [deck.info["name"], str(len(deck.info["slides"])), state, deck.spent().replace("about ", "").replace(" at API list prices", ""),
                     deck.info.get("saved", {}).get("folder", "")]
            for column, text in enumerate(cells):
                cell = QTableWidgetItem(text)
                cell.setToolTip(str(folder) if not column else text)
                if not column:
                    cell.setFlags(cell.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    cell.setCheckState(Qt.CheckState.Checked if str(folder) in self.ticked else Qt.CheckState.Unchecked)
                self.decks.setItem(row, column, cell)
        if chosen in self.shown:
            self.decks.selectRow(self.shown.index(chosen))
        self.decks.blockSignals(False)

    def selected_deck(self):
        rows = self.decks.selectionModel().selectedRows()
        return self.shown[rows[0].row()] if rows and rows[0].row() < len(self.shown) else None

    def chosen_decks(self):
        return [p for p in self.shown if str(p) in self.ticked]

    def tick_deck(self, item):
        if not item.column():
            change = self.ticked.add if item.checkState() == Qt.CheckState.Checked else self.ticked.discard
            change(str(self.shown[item.row()]))
            self.refresh_buttons()

    def tick_all(self):
        everything = {str(p) for p in self.shown}
        self.ticked = set() if everything <= self.ticked else everything
        self.fill_decks()
        self.refresh_buttons()

    def open_deck(self):
        folder = self.selected_deck()
        if folder and not self.running():
            self.show_folder(folder)
            if self.window_.project:
                self.window_.show_slides_entry(folder)

    def drop_deck(self):
        folder = self.selected_deck()
        if folder:
            self.settings.setValue("revisions", "\n".join(p for p in self.recents() if p != str(folder)))
            self.ticked.discard(str(folder))
            self.refresh()

    def start_many(self):
        """Suggestions for every ticked deck, one after the other."""
        decks = [Revision(p) for p in self.chosen_decks()]
        design, model = DESIGNS[self.design.currentText()], self.model.currentText().strip()
        again = sum(d.info["stage"] == "suggested" for d in decks)
        slides = sum(len(d.info["slides"]) for d in decks)
        past = [(c["cost"], len(d.info["slides"])) for d in map(Revision, self.shown) for c in d.info.get("calls", [])
                if c["cost"] and c["model"] == model and c["step"] in TASKS.values()]
        words = f"{len(decks)} decks with {slides} slides, one after the other, with {model}. The settings above are used for all of them."
        if past and design == "old":
            words += f"\n\nGoing by your earlier decks, roughly ${slides*sum(c for c, _ in past)/sum(n for _, n in past):.2f} in total. Short decks cost more per slide."
        if again:
            words += f"\n\n{again} of them already have suggestions. Those and their notes are replaced; the history folder keeps them."
        if QMessageBox.question(self, "Suggest improvements for all ticked?", words) != QMessageBox.StandardButton.Yes:
            return
        self.many, self.fails = True, 0
        self.queue += [(f"Studying {d.info['name']}", d.folder, self.request_for(d.folder)) for d in decks]
        self.next()

    def save_many(self):
        decks = [p for p in self.chosen_decks() if Revision(p).status() != "opened"]
        folder = QFileDialog.getExistingDirectory(self, f"Save {len(decks)} finished decks in", self.save_place())
        if folder:
            self.settings.setValue("slides-save", folder)
            self.many = True
            self.command(f"Saving {len(decks)} decks", *self.saving(folder, decks))

    def save_place(self):
        return str(self.settings.value("slides-save", "") or self.settings.value("slides-place", str(Path.home())))

    def saving(self, folder, decks):
        return "save", "--to", folder, "--format", *FORMATS[self.format.currentText()], "--", *decks

    def save_and_close(self):
        """The first time it asks where; after that it uses the same folder."""
        folder = self.revision.info.get("saved", {}).get("folder", "")
        if not Path(folder or "missing").is_dir():
            folder = QFileDialog.getExistingDirectory(self, "Save the revised slides in", self.save_place())
        if folder:
            self.settings.setValue("slides-save", folder)
            self.then = self.leave
            self.command("Saving", *self.saving(folder, [self.revision.folder]))

    # Showing them

    def step(self):
        info = self.revision.info if self.revision else {}
        return 1 if not info.get("slides") else 2 if info["stage"] == "opened" else 3 if self.edited() or not self.revision.pptx.exists() else 4

    def edited(self):
        return bool(self.revision and self.revision.info.get("slides") and self.revision.stale())

    def refresh(self):
        revision, row = self.revision, max(0, self.list.currentRow())
        ready = bool(revision and revision.info.get("slides"))
        self.fill_decks()
        self.pairs = revision.pairs() if ready and not self.running() else []
        self.list.blockSignals(True)
        self.list.clear()
        for number, (title, *_) in enumerate(self.pairs, 1):
            self.list.addItem(QListWidgetItem(self.label(number-1, title)))
        self.list.blockSignals(False)
        if self.pairs:
            self.list.setCurrentRow(min(row, len(self.pairs)-1))
        self.show_row(self.list.currentRow())
        self.show_summary()
        self.refresh_buttons()

    def label(self, row, title):
        entry = {} if self.revision.fresh else self.revision.info["slides"][row]
        used, advice = sum(f["on"] for f in entry.get("fixes", [])), entry.get("advice")
        marks = [f"{used} change{'s' if used != 1 else ''}"] if entry.get("fixes") else []
        marks += ["advice"] if advice else []
        marks += ["hidden"] if entry.get("hidden") else []
        return f"{row+1}. {title or 'no text'}"+(f"\n     {', '.join(marks)}" if marks else "")

    def refresh_buttons(self):
        busy, revision = self.running(), self.revision
        info = revision.info if revision else {}
        ready, made = bool(info.get("slides")), bool(revision and info.get("slides") and revision.pptx.exists())
        listing, chosen = self.stack.currentIndex() == 0, self.chosen_decks()
        self.all_button.setVisible(not listing)
        for widget in (self.open_button, self.all_button):
            widget.setEnabled(not busy)
        for widget in (self.design, self.model, self.minutes, self.audience, self.ask, self.format):
            widget.setEnabled((ready or listing) and not busy)
        self.improve.setEnabled(ready and not busy)
        old = DESIGNS[self.design.currentText()] == "old"
        self.job.setEnabled((ready or listing) and not busy and old)
        self.tick_button.setText("Untick all" if self.shown and len(chosen) == len(self.shown) else "Tick all")
        self.tick_button.setEnabled(bool(self.shown) and not busy)
        self.many_button.setText(f"{'Suggest improvements' if old else 'Make new design'} for {len(chosen)} ticked")
        self.many_button.setEnabled(bool(chosen) and not busy)
        self.save_button.setEnabled(not busy and any((p/"revision.json").exists() and Revision(p).status() != "opened" for p in chosen))
        self.deck_button.setEnabled(bool(self.selected_deck()) and not busy)
        self.drop_button.setEnabled(bool(self.selected_deck()) and not busy)
        self.drop_button.setVisible(not self.window_.project)
        self.improve.setText(("Suggest again" if info.get("stage") == "suggested" else "Suggest improvements") if old else "Make new design")
        self.update.setEnabled(ready and not busy and self.edited())
        for widget in (self.show_button, self.copy_button, self.close_button):
            widget.setEnabled(made and not busy)
        for widget in (self.request, self.request_button):
            widget.setEnabled(ready and not busy)
        self.stop.setVisible(busy)
        self.busy.setVisible(busy)
        now = self.step()
        self.steps.setText("<b>All slides</b>" if listing and self.shown else "  ›  ".join(f"<b style='color:#0f766e'>Step {n} · {name}</b>" if n == now else f"{'✓ ' if n < now else ''}Step {n} · {name}"
                                        for n, name in enumerate(STEPS, 1)))
        name = f"<b>{html.escape(info.get('name', ''))}</b>. " if ready else ""
        self.hint.setText(f"{self.task}… You can keep using your computer." if busy else name+(
            "Double-click a deck to check it, or tick several and work on them together." if listing and self.shown else
            "Open slides from past classes: PowerPoint or PDF, one or several at once. The original files are never changed." if not ready else
            "Choose a design and length, then ask for suggestions. Nothing is sent to the AI before that." if now == 2 else
            "You changed something. Untick what you do not want, edit the notes, then update the PowerPoint. This costs nothing." if now == 3 else
            "Compare the slides. Untick or edit any suggestion, edit the notes, then choose Save and close."))

    def show_row(self, row):
        good = 0 <= row < len(self.pairs)
        _, old, new = self.pairs[row] if good else ("", None, None)
        self.old.show_file(old)
        self.new.show_file(new)
        entry = self.revision.info["slides"][row] if good and not self.revision.fresh else {}
        self.fixes.blockSignals(True)
        self.fixes.setRowCount(0)
        for index, fix in enumerate(entry.get("fixes", [])):
            self.fixes.insertRow(index)
            use = QTableWidgetItem()
            use.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            use.setCheckState(Qt.CheckState.Checked if fix["on"] else Qt.CheckState.Unchecked)
            cells = [use, QTableWidgetItem(fix["old"]), QTableWidgetItem(fix["text"] or "(remove this text)"), QTableWidgetItem(fix["why"])]
            for column, cell in enumerate(cells):
                if column in (1, 3):
                    cell.setFlags(Qt.ItemFlag.ItemIsEnabled)
                cell.setTextAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
                self.fixes.setItem(index, column, cell)
        self.fixes.resizeRowsToContents()
        self.fixes.blockSignals(False)
        advice, fresh = entry.get("advice", ""), good and self.revision.fresh
        done = good and self.revision.info["stage"] == "suggested"
        self.advice.setText(f"<b>Advice:</b> {html.escape(advice)}" if advice else
                            "This is the new design. Edit its notes, or ask for a change below." if fresh else
                            "No text changes suggested for this slide." if done and not entry.get("fixes") else "")
        self.advice.setVisible(bool(self.advice.text()))
        self.notes.blockSignals(True)
        self.notes.setPlainText(self.revision.notes(row) if good else "")
        self.notes.blockSignals(False)
        self.notes.setReadOnly(not good or self.running())
        self.fixes.setEnabled(not self.running())

    def show_summary(self):
        info = self.revision.info if self.revision else {}
        if not info:
            self.summary.setHtml("<p>What the AI changed, what you should double-check, and what it cost will be listed here.</p>")
            return
        safe = lambda value: html.escape(str(value)).replace("\n", "<br>")
        text = f"<p>{safe(info.get('summary', ''))}</p>" if info.get("summary") and not self.revision.fresh else ""
        advice = [] if self.revision.fresh else [(e["slide"], e["advice"]) for e in info.get("slides", []) if e["advice"]]
        text += "<h4>Advice for you</h4>"+"".join(f"<p>Slide {n}: {safe(a)}</p>" for n, a in advice) if advice else ""
        calls = info.get("calls", [])+self.revision.job.info.get("calls", [])
        text += "<h4>Model calls</h4>"+"".join(
            f"<p>{safe(c['when'])}, {safe(c['step'])}, {safe(c['model'])}: {'$%.2f' % c['cost'] if c['cost'] is not None else safe(c['used'])}"
            + (f"<br>{safe(c['note'])}" if self.revision.fresh and c["note"] else "")+"</p>" for c in calls) if calls else ""
        self.summary.setHtml(text+f"<h4>Folder</h4><p>{safe(self.revision.folder)}</p>")

    # Editing

    def touched(self):
        row = self.list.currentRow()
        self.list.item(row).setText(self.label(row, self.pairs[row][0]))
        self.refresh_buttons()

    def fix_edited(self, item):
        fix = self.revision.info["slides"][self.list.currentRow()]["fixes"][item.row()]
        if item.column() == 0:
            fix["on"] = item.checkState() == Qt.CheckState.Checked
        elif item.column() == 2:
            fix["text"] = "" if item.text() == "(remove this text)" else item.text().strip()
        self.revision.edited()
        self.touched()

    def notes_edited(self):
        if 0 <= self.list.currentRow() < len(self.pairs) and not self.running():
            self.revision.write_notes(self.list.currentRow(), self.notes.toPlainText())
            self.touched()

    # Running

    def use_models(self, kind, known):
        """The cheaper model is the default here; revising text does not need the largest one."""
        chosen = str(self.settings.value("reviser-model/"+kind, "")) or (CHEAP if CHEAP in known else known[0])
        self.model.blockSignals(True)
        self.model.clear()
        self.model.addItems(known)
        self.model.setCurrentText(chosen)
        self.model.blockSignals(False)

    def engine(self):
        kind, model = self.window_.kind, self.model.currentText().strip()
        self.settings.setValue("reviser-model/"+kind, model)
        return "--with", kind, "--model", model or author.MODELS[kind][0], "--effort", self.window_.effort.currentText()

    def command(self, task, *arguments):
        self.log.clear()
        self.task, self.began = task, time.monotonic()
        self.process.setProcessEnvironment(self.window_.environment())
        self.process.start(sys.executable, ["-m", "bookdeck", "slides", *map(str, arguments)])
        self.clock.start()
        self.tick()
        self.lower.setCurrentWidget(self.log)
        self.refresh()

    def start(self):
        design = DESIGNS[self.design.currentText()]
        if design == "old" and self.revision.info["stage"] == "suggested" and QMessageBox.question(
                self, "Suggest again?", "New suggestions replace the present ones and the speaker notes. The present ones are kept in the history folder.") \
                != QMessageBox.StandardButton.Yes:
            return
        self.command("Making the new design" if design == "new" else "Studying the slides", *self.request_for(self.revision.folder))

    def request_for(self, folder):
        """The command that improves one deck with the settings shown."""
        task = next(key for key, words in TASKS.items() if words == self.job.currentText())
        project = self.window_.project
        return ("improve", folder, "--design", DESIGNS[self.design.currentText()], "--task", task,
                "--minutes", self.minutes.value(), f"--audience={self.audience.text().strip()}", f"--ask={self.ask.text().strip()}",
                *(["--course", project.folder] if project and project.find(folder) else []), *self.engine())

    def change(self):
        if self.request.text().strip() and self.request_button.isEnabled():
            self.command("Making the change", "change", *self.engine(), "--", self.revision.folder, self.request.text().strip())

    def with_current(self, action):
        """Bring the PowerPoint up to date first, so that what is opened or saved is what is shown."""
        if self.edited():
            self.then = action
            self.command("Updating", "build", self.revision.folder)
        else:
            action()

    def save_copy(self):
        base = Path(str(self.settings.value("slides-place", str(Path.home()))))
        name, _ = QFileDialog.getSaveFileName(self, "Save a copy", str(base/f"{self.revision.info['name']}-revised.pptx"), "PowerPoint (*.pptx)")
        if name:
            try:
                shutil.copy2(self.revision.pptx, name if name.lower().endswith(".pptx") else name+".pptx")
            except OSError as exc:
                QMessageBox.warning(self, "Not saved", str(exc))
                return
            self.window_.state.setText(f"Saved {name}")

    def halt(self):
        self.queue.clear()
        self.process.kill() if sys.platform == "win32" else self.process.terminate()

    def tick(self):
        seconds = int(time.monotonic()-self.began)
        self.window_.state.setText(f"{self.task}: {seconds//60}:{seconds%60:02}")

    def output(self):
        self.log.appendPlainText(bytes(self.process.readAllStandardOutput()).decode("utf8", "replace").rstrip())

    def finished(self, code, *_):
        self.output()
        self.clock.stop()
        self.window_.state.setText(f"{self.task}: {'done' if not code else 'stopped, see Messages'}")
        opening, self.opening = self.opening, None
        then, self.then = self.then, None
        now, self.now = self.now, None
        if self.many:
            self.finished_one(now, opening, code)
            return
        if opening and not read(opening).get("slides"):
            self.discard(opening)
            opening = None
        folder = opening or (self.revision.folder if self.revision else None)
        if folder:
            self.show_folder(folder)
        else:
            self.refresh()
        if opening and self.window_.project:
            self.window_.show_slides_entry(opening)
        self.window_.fill_course()
        if not code:
            self.request.clear()
            self.lower.setCurrentIndex(0 if self.revision and not self.revision.fresh else 1)
            if then:
                then()

    def finished_one(self, folder, opened, code):
        """One of several is done: note how it went and take the next."""
        lines = [l for l in self.log.toPlainText().splitlines() if l.strip()]
        if opened and read(opened).get("slides"):
            self.ticked.add(str(opened))
            if not self.window_.project:
                self.remember(opened)
        elif opened:
            self.discard(opened)
        self.fails = self.fails+1 if code and not opened else 0
        if code and folder and not opened:
            self.trouble[str(folder)] = "Stopped. "+(lines[-1].removeprefix("bookdeck: ") if lines else "")
        if code and (opened or not folder):
            self.missed.append(lines[-1].removeprefix("bookdeck: ") if lines else f"{self.task}: stopped")
        if self.fails > 1 and self.queue:    # Most likely the connection or the account, so do not pay for more failures.
            self.missed.append("Two decks failed one after the other, so the others were not started.")
            self.queue.clear()
        if self.queue:
            self.window_.fill_course()
            self.next()
            return
        self.many, self.fails = False, 0
        missed, self.missed = self.missed, []
        self.close_folder()
        self.window_.fill_course()
        if self.window_.project:
            self.window_.side.setCurrentIndex(1)
        if missed:
            QMessageBox.warning(self, "Not everything worked", "\n\n".join(missed))

    def discard(self, folder):
        """An unreadable file leaves no empty lecture behind."""
        project = self.window_.project
        lecture = project.find(folder) if project else None
        if lecture:
            project.course.lectures.remove(lecture)
            project.save()

    def sizeHint(self):
        return QSize(900, 640)
