"""The 'Revise old slides' tab: old and new slides side by side, with every suggestion open to refusal."""
from pathlib import Path
import html
import shutil
import sys
import time

from PySide6.QtCore import QProcess, QSize, Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy, QSpinBox, QSplitter,
                               QTableWidget, QTableWidgetItem, QTabWidget, QTextBrowser, QVBoxLayout, QWidget)

from bookdeck import author
from bookdeck.slides import KINDS, TASKS, Revision, place, read

STEPS = ("Open", "Suggest", "Approve", "Export")
DESIGNS = {"Keep the old design (cheapest)": "old", "New design (costs 2 to 3 times as much)": "new"}
CHEAP = "claude-sonnet-5-6"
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
        self.task, self.began, self.failed = "", 0, False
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
        self.recent_button = QPushButton("Recent")
        self.recent = QMenu(self)
        self.recent.aboutToShow.connect(self.fill_recent)
        self.recent_button.setMenu(self.recent)
        self.improve = button("Suggest improvements", self.start)
        self.update = button("Update PowerPoint", lambda: self.command("Updating", "build", self.revision.folder), "Apply your choices and notes. No AI cost.")
        self.show_button = button("Open PowerPoint", lambda: self.with_current(lambda: self.window_.show_file(self.revision.pptx)))
        self.copy_button = button("Save a copy…", lambda: self.with_current(self.save_copy))
        self.stop = button("Stop", self.halt)
        self.busy = QProgressBar(maximum=0, maximumWidth=120, textVisible=False)
        top, form, actions = QHBoxLayout(), QGridLayout(), QHBoxLayout()
        top.addWidget(self.steps, 1)
        for widget in (self.open_button, self.recent_button):
            top.addWidget(widget)
        for column, (label, widget) in enumerate((("Design", self.design), ("Do", self.job), ("Length", self.minutes), ("Model", self.model))):
            form.addWidget(QLabel(label), 0, 2*column)
            form.addWidget(widget, 0, 2*column+1)
            form.setColumnStretch(2*column+1, 0 if widget is self.minutes else 1)
        form.addWidget(QLabel("Audience"), 1, 0)
        form.addWidget(self.audience, 1, 1)
        form.addWidget(QLabel("Requests"), 1, 2)
        form.addWidget(self.ask, 1, 3, 1, 5)
        for widget in (self.improve, self.update, self.show_button, self.copy_button, self.stop, self.busy):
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
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.hint)
        layout.addLayout(form)
        layout.addLayout(actions)
        layout.addWidget(body, 1)
        layout.addLayout(bottom)
        self.refresh()

    # Choosing slides

    def running(self):
        return self.process.state() != QProcess.ProcessState.NotRunning

    def recents(self):
        return [p for p in str(self.settings.value("revisions", "")).split("\n") if p]

    def fill_recent(self):
        self.recent.clear()
        for name in self.recents():
            action = self.recent.addAction(read(name).get("name", Path(name).name), lambda name=name: self.show_folder(Path(name)))
            action.setToolTip(name)
            action.setEnabled((Path(name)/"revision.json").is_file())
        if self.recent.isEmpty():
            self.recent.addAction("Nothing yet").setEnabled(False)

    def choose(self):
        names, _ = QFileDialog.getOpenFileNames(self, "Open old slides", str(self.settings.value("slides-place", str(Path.home()))), FILES)
        if names:
            self.settings.setValue("slides-place", str(Path(names[0]).parent))
            self.add(names)

    def add(self, names):
        """Copy each file in, one after the other. In a course every file becomes a lecture."""
        for name in map(Path, names):
            project = self.window_.project
            if project:
                folder = project.path(project.add(name.stem, "", project.course.minutes))
            else:
                folder = place(name)
            self.queue.append((name, folder))
        self.window_.fill_course()
        self.next_file()

    def next_file(self):
        if self.queue and not self.running():
            name, folder = self.queue.pop(0)
            self.opening = folder
            self.command(f"Opening {name.name}", "open", name, "--out", folder)

    def show_folder(self, folder):
        """Show a revision made earlier."""
        if self.running():
            return
        same = self.revision and self.revision.folder == Path(folder)
        self.revision = Revision(folder)
        info = self.revision.info
        if info.get("slides"):
            self.settings.setValue("revisions", "\n".join([str(folder), *(p for p in self.recents() if p != str(folder))][:15]))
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
        self.refresh()

    def close_folder(self):
        self.revision = None
        self.refresh()

    # Showing them

    def step(self):
        info = self.revision.info if self.revision else {}
        return 1 if not info.get("slides") else 2 if info["stage"] == "opened" else 3 if self.edited() or not self.revision.pptx.exists() else 4

    def edited(self):
        return bool(self.revision and self.revision.info.get("slides") and self.revision.stale())

    def refresh(self):
        revision, row = self.revision, max(0, self.list.currentRow())
        ready = bool(revision and revision.info.get("slides"))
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
        for widget in (self.open_button, self.recent_button):
            widget.setEnabled(not busy)
        for widget in (self.design, self.model, self.minutes, self.audience, self.ask, self.improve):
            widget.setEnabled(ready and not busy)
        old = DESIGNS[self.design.currentText()] == "old"
        self.job.setEnabled(ready and not busy and old)
        self.improve.setText(("Suggest again" if info.get("stage") == "suggested" else "Suggest improvements") if old else "Make new design")
        self.update.setEnabled(ready and not busy and self.edited())
        for widget in (self.show_button, self.copy_button):
            widget.setEnabled(made and not busy)
        for widget in (self.request, self.request_button):
            widget.setEnabled(ready and not busy)
        self.stop.setVisible(busy)
        self.busy.setVisible(busy)
        now = self.step()
        self.steps.setText("  ›  ".join(f"<b style='color:#0f766e'>Step {n} · {name}</b>" if n == now else f"{'✓ ' if n < now else ''}Step {n} · {name}"
                                        for n, name in enumerate(STEPS, 1)))
        name = f"<b>{html.escape(info.get('name', ''))}</b>. " if ready else ""
        self.hint.setText(f"{self.task}… You can keep using your computer." if busy else name+(
            "Open slides from a past class: PowerPoint or PDF. The original file is never changed." if not ready else
            "Choose a design and length, then ask for suggestions. Nothing is sent to the AI before that." if now == 2 else
            "You changed something. Untick what you do not want, edit the notes, then update the PowerPoint. This costs nothing." if now == 3 else
            "Compare the slides. Untick or edit any suggestion, edit the notes, or save a copy of the PowerPoint."))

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
        self.task, self.began, self.failed = task, time.monotonic(), False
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
        task = next(key for key, words in TASKS.items() if words == self.job.currentText())
        project = self.window_.project
        lecture = project.find(self.revision.folder) if project else None
        self.command("Making the new design" if design == "new" else "Studying the slides", "improve", self.revision.folder, "--design", design, "--task", task,
                     "--minutes", self.minutes.value(), f"--audience={self.audience.text().strip()}", f"--ask={self.ask.text().strip()}",
                     *(["--course", project.folder] if lecture else []), *self.engine())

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
        opening, self.opening = getattr(self, "opening", None), None
        then, self.then = self.then, None
        if opening and not read(opening).get("slides"):    # An unreadable file leaves no empty lecture behind.
            project = self.window_.project
            lecture = project.find(opening) if project else None
            if lecture:
                project.course.lectures.remove(lecture)
                project.save()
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
        if self.queue:
            messages = self.log.toPlainText()
            self.next_file()
            if code:
                self.log.setPlainText(messages+"\n")

    def sizeHint(self):
        return QSize(900, 640)
