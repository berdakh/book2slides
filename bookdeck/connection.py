"""Settings > AI connection: which account writes the lectures, and its key."""
import os
import sys

from PySide6.QtCore import QProcess, QProcessEnvironment
from PySide6.QtWidgets import (QButtonGroup, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QRadioButton, QVBoxLayout)

from bookdeck import keys

NAMES = {"claude-code": "Claude Code", "api": "Claude API", "openai": "OpenAI API"}
NEEDS = {"api": keys.CLAUDE, "openai": keys.OPENAI}
ABOUT = {"claude-code": "Uses the Claude Code login on this computer. No API key is needed.",
         "api": "Billed to your Claude Console account for each lecture. Starts with sk-ant-.",
         "openai": "Billed to your OpenAI account for each lecture. Starts with sk-."}


class Connection(QDialog):
    def __init__(self, parent, current, session):
        """`session` holds keys typed for this session only. They reach the worker through its environment."""
        super().__init__(parent)
        self.setWindowTitle("AI connection")
        self.setMinimumWidth(560)
        self.session, self.found = session, {}
        self.process = QProcess(self)
        self.process.finished.connect(self.tested)
        self.process.errorOccurred.connect(lambda _: self.say("The test could not be started."))
        layout, self.group = QVBoxLayout(self), QButtonGroup(self)
        layout.addWidget(QLabel("The book pages you choose are sent to this service."))
        self.choices = {}
        for kind, name in NAMES.items():
            button = QRadioButton(name)
            self.choices[kind] = button
            self.group.addButton(button)
            layout.addWidget(button)
        self.about = QLabel(wordWrap=True)
        layout.addWidget(self.about)
        self.key = QLineEdit(echoMode=QLineEdit.EchoMode.Password)
        self.key.textChanged.connect(self.changed)
        form = QFormLayout()
        form.addRow("API key", self.key)
        layout.addLayout(form)
        row = QHBoxLayout()
        self.save = QPushButton("Save key", toolTip="Keep it in your desktop keyring")
        self.once = QPushButton("Use until I close the app")
        self.remove = QPushButton("Remove saved key")
        self.test = QPushButton("Test and list models", toolTip="Free. Sends no book pages.")
        for button, action in ((self.save, self.store), (self.once, self.hold), (self.remove, self.forget), (self.test, self.start)):
            button.setAutoDefault(False)
            button.clicked.connect(lambda _=False, action=action: action())
            row.addWidget(button)
        layout.addLayout(row)
        self.status = QLabel(wordWrap=True)
        self.status.setMinimumHeight(44)
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.group.buttonToggled.connect(lambda _, on: on and self.switch())
        self.choices[current].setChecked(True)

    @property
    def kind(self):
        return next(kind for kind, button in self.choices.items() if button.isChecked())

    def say(self, text):
        self.status.setText(text)

    def switch(self):
        self.about.setText(ABOUT[self.kind])
        self.key.clear()
        self.say("")
        name = NEEDS.get(self.kind)
        if name:
            try:
                have = ("a key for this session" if name in self.session else f"{name} from your environment" if os.environ.get(name)
                        else "a saved key" if keys.saved(name) else "")
                self.say(f"Ready: using {have}." if have else "No key yet.")
            except ValueError as exc:
                self.say(str(exc))
        self.changed()

    def changed(self):
        needs, typed = self.kind in NEEDS, bool(self.key.text().strip())
        for widget in (self.key, self.remove):
            widget.setEnabled(needs)
        self.save.setEnabled(needs and typed)
        self.once.setEnabled(needs and typed)

    def typed(self):
        """The key in the box, or '' after saying what is wrong with it."""
        value, name = self.key.text().strip(), NEEDS[self.kind]
        wrong = keys.problem(name, value)
        if wrong:
            self.say(wrong)
        return "" if wrong else value

    def store(self):
        value, name = self.typed(), NEEDS[self.kind]
        if value:
            try:
                keys.store(name, value)
            except Exception as exc:    # Keyring libraries raise their own errors. The key is never in them.
                self.say(f"Not saved. {exc}")
                return
            self.session.pop(name, None)
            self.key.clear()
            self.say("Saved in your desktop keyring.")

    def hold(self):
        value = self.typed()
        if value:
            self.session[NEEDS[self.kind]] = value
            self.key.clear()
            self.say("This key is used until you close the app. It is not saved.")

    def forget(self):
        name = NEEDS[self.kind]
        self.session.pop(name, None)
        try:
            keys.forget(name)
            self.say("Removed.")
        except Exception as exc:
            self.say(f"Not removed. {exc}")

    def start(self):
        env = QProcessEnvironment.systemEnvironment()
        for name, value in self.session.items():
            env.insert(name, value)
        if self.kind in NEEDS and self.key.text().strip():
            value = self.typed()
            if not value:
                return
            env.insert(NEEDS[self.kind], value)
        self.testing = self.kind
        self.process.setProcessEnvironment(env)
        self.test.setEnabled(False)
        self.say("Testing…")
        self.process.start(sys.executable, ["-m", "bookdeck", "models", self.kind])

    def tested(self, code, *_):
        self.test.setEnabled(True)
        out, err = (bytes(read()).decode("utf8", "replace").strip() for read in
                    (self.process.readAllStandardOutput, self.process.readAllStandardError))
        if code:
            self.say(err.removeprefix("bookdeck: ")[-400:] or "The test failed.")
            return
        self.found[self.testing] = out.splitlines()
        self.say(f"Connected. {len(self.found[self.testing])} models available. Billing is not checked.")

    def done(self, result):
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)
        super().done(result)
