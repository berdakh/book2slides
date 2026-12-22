"""The step-by-step pop-up. It drives the main window's own controls, so both always agree."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
                               QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

STEPS = ("Import", "Outline", "Approve", "Generate", "Review", "Export")
TITLES = ("Import your textbook", "Plan the lecture", "Edit and approve the outline", "Generate the slides", "Review the lecture",
          "Export the lecture")


class Wizard(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.w = window
        self.setWindowTitle("Book2Slides: step by step")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        self.where, self.title = QLabel(), QLabel()
        layout.addWidget(self.where)
        layout.addWidget(self.title)
        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)
        for build in (self.import_page, self.outline_page, self.approve_page, self.generate_page, self.review_page, self.export_page):
            page = QWidget()
            page.setLayout(build())
            self.pages.addWidget(page)
        self.auto = QCheckBox("Open this guide automatically", checked=window.guided())
        self.auto.toggled.connect(lambda on: window.settings.setValue("wizard", "true" if on else "false"))
        layout.addWidget(self.auto)
        self.back, self.next, self.main = QPushButton("‹ Back"), QPushButton("Next ›"), QPushButton(default=True)
        self.back.clicked.connect(lambda: window.go(window.step-1))
        self.next.clicked.connect(lambda: window.go(window.step+1))
        self.main.clicked.connect(self.act)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        row = QHBoxLayout()
        for button in (self.back, self.next, close):
            button.setAutoDefault(False)
            row.addWidget(button)
        row.addStretch(1)
        row.addWidget(self.main)
        layout.addLayout(row)

    @staticmethod
    def column(*rows):
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 6, 0, 6)
        for row in rows:
            layout.addLayout(row) if isinstance(row, (QHBoxLayout, QFormLayout)) else layout.addWidget(row)
        layout.addStretch(1)
        return layout

    @staticmethod
    def text(words=""):
        return QLabel(words, wordWrap=True, textFormat=Qt.TextFormat.PlainText)

    @staticmethod
    def button(words, action):
        made = QPushButton(words, autoDefault=False)
        made.clicked.connect(lambda: action())
        return made

    # One page for each step

    def import_page(self):
        self.book, self.engine = self.text(), self.text()
        self.open = self.button("Choose another PDF…", lambda: self.w.open_action.trigger())
        self.account = self.button("Change AI connection or keys…", lambda: self.w.connect_action.trigger())
        row = QHBoxLayout()
        row.addWidget(self.open)
        row.addWidget(self.account)
        row.addStretch(1)
        return self.column(self.text("Choose the PDF of your textbook. Nothing is sent anywhere until you propose an outline."),
                           self.book, self.engine, row)

    def outline_page(self):
        w, form = self.w, QFormLayout()
        self.section = QComboBox()
        self.section.setMinimumContentsLength(30)
        self.section.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.section.activated.connect(lambda _: w.pick(self.section.currentData()))
        self.range = QLineEdit(placeholderText="or PDF pages, e.g. 87-96")
        self.range.textEdited.connect(w.pages.setText)
        self.minutes = QSpinBox(minimum=5, maximum=180, suffix=" min")
        self.minutes.valueChanged.connect(w.minutes.setValue)
        self.audience = QLineEdit()
        self.audience.textEdited.connect(w.audience.setText)
        self.ask = QPlainTextEdit(placeholderText=w.ask.placeholderText(), tabChangesFocus=True)
        self.ask.setFixedHeight(70)
        self.ask.textChanged.connect(lambda: w.ask.setPlainText(self.ask.toPlainText()))
        self.density = QComboBox()
        self.density.addItems([w.density.itemText(i) for i in range(w.density.count())])
        self.density.activated.connect(w.density.setCurrentIndex)
        self.plan = (self.section, self.range, self.minutes, self.audience, self.ask, self.density)
        for label, widget in zip(("Chapter or section", "Pages", "Length", "Audience", "Requests", "Slide density"), self.plan):
            form.addRow(label, widget)
        self.planning = self.text()
        return self.column(self.text("Choose what to teach and how. The AI then proposes every slide and stops for your approval."), form, self.planning)

    def approve_page(self):
        self.change = QLineEdit(placeholderText="Ask for a change, e.g. “add a second worked example”")
        self.changed = self.button("Ask for change", self.send)
        self.change.returnPressed.connect(self.send)
        row = QHBoxLayout()
        row.addWidget(self.change, 1)
        row.addWidget(self.changed)
        self.proposal = self.text()
        return self.column(self.text("The outline is open in the main window. Edit it there like any text: reword, reorder, add or delete slides. "
                                     "Your edits are saved as you type."), self.proposal, row)

    def generate_page(self):
        self.progress = self.text()
        self.halt = self.button("Stop", lambda: self.w.stop.trigger())
        row = QHBoxLayout()
        row.addWidget(self.halt)
        row.addStretch(1)
        return self.column(self.text("The slides are written from the book pages, rendered, and compared with the book. A long chapter takes "
                                     "several minutes. If you stop, finished work is kept."), self.progress, row)

    def review_page(self):
        self.verdict = QPlainTextEdit(readOnly=True, placeholderText="The review's summary appears here.")
        self.again = self.button("Review again with AI", lambda: self.w.check.trigger())
        row = QHBoxLayout()
        row.addWidget(self.again)
        row.addStretch(1)
        return self.column(self.text("Click each slide in the main window to compare it with its book page. Edit its notes or source below the "
                                     "slides, or type a change such as “split slide 9”."), self.verdict, row)

    def export_page(self):
        self.export = self.text()
        self.update_button = self.button("Update PowerPoint", lambda: self.w.update_action.trigger())
        self.folder = self.button("Open folder", lambda: self.w.files.trigger())
        self.another = self.button("Plan another lecture", self.fresh)
        row = QHBoxLayout()
        for button in (self.update_button, self.folder, self.another):
            row.addWidget(button)
        row.addStretch(1)
        return self.column(self.text("lecture.pptx holds editable slides with speaker notes. It opens in PowerPoint, LibreOffice and SlideStudio."),
                           self.export, row)

    # Behaviour

    def send(self):
        if self.change.text().strip() and self.w.revise_button.isEnabled():
            self.w.request.setText(self.change.text())
            self.change.clear()
            self.w.revise()

    def fresh(self):
        self.w.go(2)
        self.section.setFocus()

    def act(self):
        w = self.w
        if w.step == 1 and w.pdf:
            w.go(2)
        elif w.step == 5:
            w.go(6)
        else:
            {1: w.open_action, 2: w.propose, 3: w.write, 4: w.write, 6: w.powerpoint}[w.step].trigger()

    def fill_sections(self):
        """List the book's chapters again, but only when the book changed."""
        items = sorted(self.w.items(), key=lambda i: i.data(0, Qt.ItemDataRole.UserRole)[0])
        if self.section.property("book") != str(self.w.pdf):
            self.section.clear()
            for item in items:
                depth, above = 0, item.parent()
                while above:
                    depth, above = depth+1, above.parent()
                self.section.addItem("    "*depth+f"{item.text(0)}  ({item.text(1)})", item)
            self.section.setProperty("book", str(self.w.pdf))
        now = self.w.tree.currentItem() if not self.w.pages.text().strip() else None
        self.section.setCurrentIndex(next((i for i in range(self.section.count()) if self.section.itemData(i) is now), -1))

    def sync(self):
        w, info, busy = self.w, self.w.info(), self.w.running()
        step, stage = w.step, info.get("stage")
        self.where.setText(f"<span style='color:#17877d'><b>Step {step} of {len(STEPS)}</b></span>")
        self.title.setText(f"<h2>{TITLES[step-1]}</h2>")
        self.pages.setCurrentIndex(step-1)
        self.book.setText(f"Book: {w.pdf.name}" if w.pdf else "No book is open yet.")
        self.engine.setText(w.engine_button.text())
        self.open.setVisible(bool(w.pdf))
        self.open.setEnabled(not busy)
        self.account.setEnabled(not busy)

        for widget in self.plan:
            widget.blockSignals(True)
            widget.setEnabled(not busy)
        for widget in self.plan[2:]:
            widget.setEnabled(w.minutes.isEnabled())
        self.fill_sections()
        if self.range.text() != w.pages.text():
            self.range.setText(w.pages.text())
        self.minutes.setValue(w.minutes.value())
        if self.audience.text() != w.audience.text():
            self.audience.setText(w.audience.text())
            self.audience.setCursorPosition(0)
        if self.ask.toPlainText() != w.ask.toPlainText():
            self.ask.setPlainText(w.ask.toPlainText())
        self.density.setCurrentIndex(w.density.currentIndex())
        for widget in self.plan:
            widget.blockSignals(False)
        self.planning.setText(f"{w.state.text()}" if busy else
                              "This section already has an outline. Click Next to edit it." if stage == "outlined" else
                              "This section already has a lecture. A new outline keeps the old lecture in its own folder." if stage == "done" else
                              "The slides for this section are already written. Click Next to continue." if stage == "written" else
                              f"From your course, week {w.entry.week}: {w.entry.title}, PDF pages {w.entry.pages}." if w.entry else "")

        slides = sum(line[:1].isdigit() for line in w.outline.toPlainText().splitlines())
        self.proposal.setText(w.state.text() if busy else f"{slides} slides planned for {info.get('minutes')} minutes." if stage == "outlined" else "")
        self.change.setEnabled(stage == "outlined" and not busy)
        self.changed.setEnabled(self.change.isEnabled())
        self.show_progress()
        self.halt.setEnabled(busy)
        verdict = info.get("summary") or ""
        if self.verdict.toPlainText() != verdict:    # Replacing it every second would lose the scroll position.
            self.verdict.setPlainText(verdict)
        self.again.setEnabled(w.check.isEnabled())
        self.update_button.setEnabled(w.update_action.isEnabled())
        self.folder.setEnabled(w.files.isEnabled())
        self.another.setEnabled(not busy)
        self.export.setText(w.state.text() if busy else "You edited notes or slides. Update the PowerPoint first." if w.update_action.isEnabled()
                            else f"Saved in {w.folder}" if stage == "done" else "")

        words, action = {1: ("Choose textbook PDF…", w.open_action), 2: (w.propose.text(), w.propose), 3: ("Approve and write", w.write),
                         4: ("Continue writing", w.write), 5: ("Go to export", w.powerpoint), 6: ("Open PowerPoint", w.powerpoint)}[step]
        if step == 1 and w.pdf:
            words = "Use this book"
        self.main.setText(words)
        self.main.setEnabled(action.isEnabled())
        self.back.setEnabled(step > 1)
        self.next.setEnabled(step < len(STEPS) and w.reachable(step+1))

    def show_progress(self):
        lines = [line for line in self.w.log.toPlainText().splitlines() if line.strip()]
        self.progress.setText("\n".join([self.w.state.text(), *lines[-3:]]).strip()[:700])
