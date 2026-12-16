"""Math-aware PDF preparation, Colab export and equation review window."""
from pathlib import Path
import json

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QMessageBox, QPlainTextEdit,
                               QProgressBar, QPushButton, QSpinBox, QSplitter,
                               QVBoxLayout, QWidget)

import b2s_colab as colab
from b2s_pdf import document, render_page


class Preparation(QDialog):
    """Reviewable boundary between a PDF and paid course generation."""
    def __init__(self, parent, pdf, first=1, last=None):
        super().__init__(parent)
        self.pdf = Path(pdf)
        with document(self.pdf) as doc:
            self.page_count = len(doc)
        self.first_page = max(1, first)
        self.last_page = min(last or self.page_count, self.page_count)
        self.manifest = None
        self.archive = None
        self.equation_rows = []
        self.prepared_source = None
        self.setObjectName("base")
        self.setWindowTitle("Prepare mathematical PDF")
        self.resize(1320, 820)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        title = QLabel("Prepare mathematical PDF")
        title.setObjectName("heading")
        layout.addWidget(title)
        note = QLabel("Convert in resumable batches, review equations beside the original page, then use the prepared source for outlines and slides.")
        note.setWordWrap(True)
        note.setObjectName("muted")
        layout.addWidget(note)

        controls = QHBoxLayout()
        self.first = QSpinBox(); self.last = QSpinBox(); self.batch = QSpinBox()
        for widget in (self.first, self.last):
            widget.setRange(1, self.page_count)
        self.first.setValue(self.first_page); self.last.setValue(self.last_page)
        self.batch.setRange(5, 100); self.batch.setValue(20)
        self.backend = QComboBox()
        self.backend.addItem("Marker · equations and layout (GPU recommended)", "marker")
        self.backend.addItem("PyMuPDF · fast text and previews", "pymupdf")
        for name, widget in (("From", self.first), ("To", self.last), ("Batch", self.batch), ("Converter", self.backend)):
            controls.addWidget(QLabel(name)); controls.addWidget(widget)
        controls.addStretch()
        layout.addLayout(controls)

        actions = QHBoxLayout()
        self.generate = QPushButton("Generate Colab notebook")
        self.generate.setObjectName("main")
        self.open_colab = QPushButton("Open Google Colab")
        self.import_result = QPushButton("Import Colab results")
        for button in (self.generate, self.open_colab, self.import_result):
            actions.addWidget(button)
        actions.addStretch()
        self.save = QPushButton("Use reviewed source")
        self.save.setObjectName("dark")
        self.save.setEnabled(False)
        actions.addWidget(self.save)
        layout.addLayout(actions)

        self.progress = QProgressBar()
        self.progress.setRange(0, self.last_page - self.first_page + 1)
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        self.status = QLabel("Generate the notebook, upload it in Colab, run all cells, then import the downloaded ZIP.")
        self.status.setWordWrap(True); self.status.setObjectName("muted")
        layout.addWidget(self.status)

        split = QSplitter()
        left = QWidget(); left_layout = QVBoxLayout(left); left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addWidget(QLabel("EQUATIONS TO REVIEW"))
        self.list = QListWidget(); left_layout.addWidget(self.list)
        split.addWidget(left)
        center = QWidget(); center_layout = QVBoxLayout(center); center_layout.setContentsMargins(0, 0, 0, 0)
        center_layout.addWidget(QLabel("ORIGINAL PDF PAGE"))
        self.preview = QLabel("Import Colab results to begin review.")
        self.preview.setAlignment(Qt.AlignCenter); self.preview.setMinimumSize(520, 360)
        self.preview.setScaledContents(False); self.preview.setObjectName("canvas")
        center_layout.addWidget(self.preview, 1)
        split.addWidget(center)
        right = QWidget(); right_layout = QVBoxLayout(right); right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.addWidget(QLabel("RECOGNIZED LATEX"))
        self.latex = QPlainTextEdit(); self.latex.setPlaceholderText("Correct the LaTeX here.")
        right_layout.addWidget(self.latex, 1)
        self.page_text = QPlainTextEdit(); self.page_text.setReadOnly(True)
        right_layout.addWidget(QLabel("EXTRACTED PAGE CONTENT")); right_layout.addWidget(self.page_text, 2)
        split.addWidget(right)
        split.setSizes([230, 560, 420])
        layout.addWidget(split, 1)

        self.generate.clicked.connect(self.export_notebook)
        self.open_colab.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(colab.COLAB_URL)))
        self.import_result.clicked.connect(self.load_archive)
        self.list.currentRowChanged.connect(self.show_equation)
        self.latex.textChanged.connect(self.remember_equation)
        self.save.clicked.connect(self.finish)

    def config(self):
        if self.first.value() > self.last.value():
            raise ValueError("The first page must not be after the last page.")
        return colab.configuration(self.pdf, self.first.value(), self.last.value(),
                                   self.batch.value(), self.backend.currentData())

    def export_notebook(self):
        try:
            config = self.config()
            path = QFileDialog.getSaveFileName(self, "Save Colab notebook",
                str(self.pdf.with_name(self.pdf.stem + "-Book2Slides-Colab.ipynb")), "Jupyter notebook (*.ipynb)")[0]
            if not path:
                return
            notebook, job = colab.export_job(self.pdf, Path(path), config["first_page"],
                                              config["last_page"], config["batch_pages"], config["backend"])
            self.status.setText(f"Saved {notebook.name} and {job.name}. Open Colab, upload the notebook, and run all cells.")
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Book2Slides", str(exc))

    def load_archive(self):
        path = QFileDialog.getOpenFileName(self, "Import Colab results", str(self.pdf.parent), "ZIP archive (*.zip)")[0]
        if not path:
            return
        try:
            self.manifest = colab.inspect_archive(Path(path), self.pdf)
            self.archive = Path(path)
            self.equation_rows = []
            self.list.clear()
            for page in self.manifest["pages"]:
                for equation in page.get("equations", []):
                    row = dict(page=page["page"], value=equation.get("latex", ""),
                               id=equation.get("id", ""), original=equation.get("latex", ""),
                               review=equation.get("review", False))
                    self.equation_rows.append(row)
                    self.list.addItem(f"Page {row['page']} · {row['value'][:42] or 'Unrecognized equation'}")
            self.progress.setMaximum(len(self.manifest["pages"]))
            self.progress.setValue(len(self.manifest["pages"]))
            self.save.setEnabled(True)
            self.status.setText(f"Imported {len(self.manifest['pages'])} pages and {len(self.equation_rows)} equation candidates. Review flagged equations before continuing.")
            if self.equation_rows:
                self.list.setCurrentRow(0)
            else:
                self.show_page(self.manifest["pages"][0]["page"])
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
            QMessageBox.warning(self, "Book2Slides", str(exc))

    def show_page(self, number):
        try:
            pix = QPixmap()
            pix.loadFromData(render_page(self.pdf, number, width=1000))
            self.preview.setPixmap(pix.scaled(self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
            page = next(p for p in self.manifest["pages"] if p["page"] == number)
            self.page_text.setPlainText(page["markdown"])
        except (OSError, ValueError, StopIteration):
            self.preview.setText("Page preview unavailable.")

    def show_equation(self, index):
        if not 0 <= index < len(self.equation_rows):
            return
        row = self.equation_rows[index]
        self.latex.blockSignals(True); self.latex.setPlainText(row["value"]); self.latex.blockSignals(False)
        self.show_page(row["page"])

    def remember_equation(self):
        index = self.list.currentRow()
        if 0 <= index < len(self.equation_rows):
            self.equation_rows[index]["value"] = self.latex.toPlainText().strip()
            self.list.item(index).setText(f"Page {self.equation_rows[index]['page']} · {self.equation_rows[index]['value'][:42] or 'Empty equation'}")

    def finish(self):
        if not self.manifest:
            return
        if any(not r["value"] for r in self.equation_rows):
            QMessageBox.warning(self, "Book2Slides", "Every detected equation needs reviewed LaTeX or must be removed from the source manually.")
            return
        path = QFileDialog.getSaveFileName(self, "Save reviewed source",
            str(self.pdf.with_name(self.pdf.stem + "-prepared.md")), "Markdown (*.md)")[0]
        if not path:
            return
        try:
            values = {r["id"]: r["value"] for r in self.equation_rows}
            target = Path(path)
            assets = target.parent / "prepared-assets"
            colab.import_archive(self.archive, self.pdf, assets)
            target.write_text(colab.prepared_markdown(self.manifest, values), encoding="utf8")
            self.prepared_source = target
            self.accept()
        except OSError as exc:
            QMessageBox.warning(self, "Book2Slides", str(exc))
