"""Sample Library: local book cache, explicit downloads, and source selection."""
import json
from pathlib import Path
import sys

from PySide6.QtCore import QProcess, QProcessEnvironment, QStandardPaths, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QPushButton)
from b2s_sample_library import BOOKS, path_for, check_pdf


class SampleLibrary(QWidget):
    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.folder = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation)) / "sample-library"
        self.process = None
        self.buffer = b""
        self.result = None
        layout = QVBoxLayout(self)
        title = QLabel("Sample Library")
        title.setObjectName("heading")
        layout.addWidget(title)
        description = QLabel("Try the included mini textbook offline, or download a free textbook from its publisher. Select only the pages you want to teach after importing.")
        description.setWordWrap(True)
        layout.addWidget(description)
        self.list = QListWidget()
        layout.addWidget(self.list, 1)
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        layout.addWidget(self.detail)
        row = QHBoxLayout()
        self.download = QPushButton("Download")
        self.use = QPushButton("Use textbook")
        self.use.setObjectName("primary")
        self.publisher = QPushButton("Publisher / license")
        self.cancel = QPushButton("Cancel download")
        for control in (self.download, self.use, self.publisher, self.cancel):
            row.addWidget(control)
        layout.addLayout(row)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.list.currentRowChanged.connect(self.refresh)
        self.download.clicked.connect(self.start)
        self.use.clicked.connect(self.import_selected)
        self.publisher.clicked.connect(self.open_publisher)
        self.cancel.clicked.connect(self.stop)
        self.refresh()
        self.list.setCurrentRow(0)

    def selected(self):
        return BOOKS[max(0, self.list.currentRow())]

    def refresh(self, *_):
        index = max(0, self.list.currentRow())
        self.list.blockSignals(True)
        self.list.clear()
        for book in BOOKS:
            state = "Cached" if path_for(book, self.folder).is_file() else "Included · offline" if not book.pdf else "Free PDF · download"
            self.list.addItem(QListWidgetItem(f"{book.title}\n{book.subject}  ·  {state}"))
        self.list.setCurrentRow(index)
        self.list.blockSignals(False)
        book = self.selected()
        cached = path_for(book, self.folder).is_file()
        idle = self.process is None
        self.detail.setText(f"{book.publisher}\n" + ("Original scientific example with plots, text and equations." if not book.pdf else "Free access from the official publisher. Check the book’s license and attribution requirements before adapting or sharing exported material."))
        self.download.setText("Download PDF" if book.pdf else "Prepare offline sample")
        self.download.setEnabled(idle and not cached)
        self.use.setEnabled(idle and (cached or not book.pdf))
        self.publisher.setEnabled(bool(book.page))
        self.list.setEnabled(idle)
        self.cancel.setVisible(not idle)

    def open_publisher(self):
        if self.selected().page:
            QDesktopServices.openUrl(QUrl(self.selected().page))

    def import_selected(self):
        book = self.selected()
        path = path_for(book, self.folder)
        if not path.exists() and not book.pdf:
            self.start(import_after=True)
            return
        try:
            check_pdf(path)
            if self.panel.use_sample_source(path):
                self.status.setText("Textbook selected for import.")
        except (ValueError, OSError, RuntimeError) as error:
            self.status.setText(str(error))

    def start(self, checked=False, import_after=False):
        if self.process:
            return
        book = self.selected()
        self.import_after = import_after
        self.cancelled = False
        self.buffer, self.result = b"", None
        p = self.process = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GOOGLE_API_KEY", "GEMINI_API_KEY"):
            env.remove(key)
        p.setProcessEnvironment(env)
        p.readyReadStandardOutput.connect(self.read)
        p.finished.connect(self.finished)
        p.errorOccurred.connect(lambda error: self.finished(-1, None) if error == QProcess.FailedToStart else None)
        self.status.setText("Starting textbook download…" if book.pdf else "Preparing included textbook…")
        p.start(sys.executable, ["-u", "-m", "b2s_sample_library", book.key, str(self.folder)])
        self.refresh()

    def read(self):
        if not self.process:
            return
        self.buffer += bytes(self.process.readAllStandardOutput())
        while b"\n" in self.buffer:
            raw, self.buffer = self.buffer.split(b"\n", 1)
            try:
                info = json.loads(raw)
            except ValueError:
                continue
            if "path" in info:
                self.result = Path(info["path"])
            elif "status" in info or "error" in info:
                self.status.setText(info.get("error", info.get("status")))

    def finished(self, code, _):
        if not self.process:
            return
        self.read()
        p, self.process = self.process, None
        p.deleteLater()
        if code == 0 and self.result and self.result.is_file():
            self.status.setText("Textbook ready. Use textbook to choose the source.")
            if self.import_after:
                self.panel.use_sample_source(self.result)
        elif code != 0 and not self.cancelled:
            self.status.setText(self.status.text() + " · Download failed. Publisher page is available for manual download.")
        self.refresh()

    def stop(self):
        if self.process:
            self.cancelled = True
            self.process.kill()
            self.status.setText("Download cancelled; existing textbooks are unchanged.")
