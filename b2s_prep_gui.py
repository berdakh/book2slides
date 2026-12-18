"""Math-aware PDF preparation, Colab export and equation review window."""
from pathlib import Path
import json
from zipfile import BadZipFile, ZipFile

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel,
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
        self.job_file = None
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
        self.resume = QPushButton("Resume saved job")
        for button in (self.generate, self.open_colab, self.import_result, self.resume):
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
        self.status = QLabel("Upload the generated notebook to Colab and run the numbered cells one at a time. Then import the results ZIP.")
        self.status.setWordWrap(True); self.status.setObjectName("muted")
        layout.addWidget(self.status)
        self.stages = QLabel("1  Notebook  ○     2  Colab  ○     3  Results  ○     4  Equations  ○")
        self.stages.setObjectName("badge")
        layout.addWidget(self.stages)
        self.gate = QLabel("Quality gate · waiting for preparation results")
        self.gate.setWordWrap(True); self.gate.setObjectName("muted")
        layout.addWidget(self.gate)

        split = QSplitter()
        left = QWidget(); left_layout = QVBoxLayout(left); left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addWidget(QLabel("EQUATIONS TO REVIEW"))
        self.invalid_only = QCheckBox("Invalid only")
        left_layout.addWidget(self.invalid_only)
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
        self.dismiss_equation = QCheckBox("Not an equation · keep original text")
        self.dismiss_equation.setEnabled(False)
        right_layout.addWidget(self.dismiss_equation)
        self.latex = QPlainTextEdit(); self.latex.setPlaceholderText("Correct the LaTeX here.")
        right_layout.addWidget(self.latex, 1)
        self.rendered = QLabel("Rendered equation preview")
        self.rendered.setAlignment(Qt.AlignCenter); self.rendered.setMinimumHeight(90)
        self.rendered.setObjectName("canvas")
        right_layout.addWidget(self.rendered)
        self.page_text = QPlainTextEdit(); self.page_text.setReadOnly(True)
        right_layout.addWidget(QLabel("EXTRACTED PAGE CONTENT")); right_layout.addWidget(self.page_text, 2)
        split.addWidget(right)
        split.setSizes([230, 560, 420])
        layout.addWidget(split, 1)

        self.generate.clicked.connect(self.export_notebook)
        self.open_colab.clicked.connect(self.launch_colab)
        self.import_result.clicked.connect(lambda: self.load_archive())
        self.resume.clicked.connect(self.resume_job)
        self.list.currentRowChanged.connect(self.show_equation)
        self.latex.textChanged.connect(self.remember_equation)
        self.dismiss_equation.toggled.connect(self.set_equation_dismissed)
        self.invalid_only.toggled.connect(self.refresh_gate)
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
            self.job_file = job
            self.update_stages()
            self.status.setText(f"Saved {notebook.name} and {job.name}. Upload the notebook to Colab and follow its five numbered steps.")
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Book2Slides", str(exc))

    def load_archive(self, path=None, *, use_archive_range=False):
        if path is None:
            path = QFileDialog.getOpenFileName(self, "Import Colab results", str(self.pdf.parent), "ZIP archive (*.zip)")[0]
        if not path:
            return False
        try:
            job = self.saved_job()
            manifest = colab.inspect_archive(
                Path(path), self.pdf, None if use_archive_range else self.selected_range(), job)
            if manifest["last_page"] > self.page_count:
                raise ValueError("The results ZIP includes pages outside the PDF.")
            if use_archive_range:
                self.first.setValue(manifest["first_page"])
                self.last.setValue(manifest["last_page"])
                self.batch.setValue(manifest["batch_pages"])
                self.backend.setCurrentIndex(self.backend.findData(manifest["backend"]))
            self.manifest = manifest
            self.archive = Path(path)
            if self.job_file and self.job_file.exists():
                colab.update_job(self.job_file,"results_imported",results=path)
            self.equation_rows = []
            self.list.clear()
            for page in self.manifest["pages"]:
                for equation in page.get("equations", []):
                    row = dict(page=page["page"], value=equation.get("latex", ""),
                               id=equation.get("id", ""), original=equation.get("latex", ""),
                               review=equation.get("review", False),crop=equation.get("crop", ""))
                    self.equation_rows.append(row)
                    self.list.addItem(f"Page {row['page']} · {row['value'][:42] or 'Unrecognized equation'}")
            self.progress.setMaximum(len(self.manifest["pages"]))
            self.progress.setValue(len(self.manifest["pages"]))
            self.refresh_gate()
            self.update_stages()
            if self.equation_rows:
                self.list.setCurrentRow(0)
            else:
                self.show_page(self.manifest["pages"][0]["page"])
            return True
        except (OSError, ValueError, KeyError, BadZipFile) as exc:
            QMessageBox.warning(self, "Book2Slides", str(exc))
            return False

    def selected_range(self):
        return self.first.value(), self.last.value()

    def saved_job(self):
        if self.job_file is None:
            return None
        job = json.loads(self.job_file.read_text(encoding="utf8"))
        colab.validate_config(job)
        if (job["source_sha256"] != colab.digest(self.pdf)
                or (job["first_page"], job["last_page"]) != self.selected_range()
                or job["backend"] != self.backend.currentData()
                or job["batch_pages"] != self.batch.value()):
            raise ValueError("The selected PDF or settings differ from the saved job. Resume it or export a new notebook.")
        return job

    def resume_job(self):
        path = QFileDialog.getOpenFileName(self, "Resume preparation job",
            str(self.pdf.parent), "Book2Slides job (*.book2slides.json)")[0]
        if not path:
            return
        try:
            job_file = Path(path)
            job = json.loads(job_file.read_text(encoding="utf8"))
            colab.validate_config(job)
            if (job["source_sha256"] != colab.digest(self.pdf)
                    or not 1 <= job["first_page"] <= job["last_page"] <= self.page_count):
                raise ValueError("This saved job does not match the PDF.")
            self.first.setValue(job["first_page"])
            self.last.setValue(job["last_page"])
            self.batch.setValue(job["batch_pages"])
            self.backend.setCurrentIndex(self.backend.findData(job["backend"]))
            self.job_file = job_file
            self.manifest = None
            self.archive = None
            self.equation_rows.clear()
            self.list.clear()
            self.save.setEnabled(False)
            self.update_stages()
            result = job.get("results")
            self.status.setText(f"Restored job. Import the saved results ZIP again: {result}" if result else
                                "Restored job. Continue in Colab, then import the results ZIP.")
        except (OSError, ValueError, KeyError, TypeError) as exc:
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
            self.dismiss_equation.setEnabled(False)
            self.latex.setReadOnly(True)
            return
        row = self.equation_rows[index]
        self.dismiss_equation.blockSignals(True)
        self.dismiss_equation.setChecked(row.get("dismissed", False))
        self.dismiss_equation.blockSignals(False)
        self.dismiss_equation.setEnabled(True)
        self.latex.setReadOnly(self.dismiss_equation.isChecked())
        self.latex.blockSignals(True); self.latex.setPlainText(row["value"]); self.latex.blockSignals(False)
        crop = row.get("crop")
        if crop and self.archive:
            try:
                with ZipFile(self.archive) as archive:
                    pix = QPixmap(); pix.loadFromData(archive.read(crop))
                self.preview.setPixmap(pix.scaled(self.preview.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation))
                page = next(p for p in self.manifest["pages"] if p["page"]==row["page"])
                self.page_text.setPlainText(page["markdown"])
            except (KeyError,OSError,StopIteration):
                self.show_page(row["page"])
        else:
            self.show_page(row["page"])
        if self.dismiss_equation.isChecked():
            self.rendered.setText("Original text will be preserved.")
        else:
            self.render_equation(row["value"])

    def set_equation_dismissed(self, dismissed):
        index = self.list.currentRow()
        if 0 <= index < len(self.equation_rows):
            self.equation_rows[index]["dismissed"] = dismissed
            self.show_equation(index)
            self.refresh_gate()

    def remember_equation(self):
        index = self.list.currentRow()
        if 0 <= index < len(self.equation_rows):
            self.equation_rows[index]["value"] = self.latex.toPlainText().strip()
            self.list.item(index).setText(f"Page {self.equation_rows[index]['page']} · {self.equation_rows[index]['value'][:42] or 'Empty equation'}")
            self.render_equation(self.equation_rows[index]["value"])
            self.refresh_gate()

    def render_equation(self,value):
        try:
            pix=QPixmap(); pix.loadFromData(colab.render_latex(value))
            self.rendered.setPixmap(pix.scaled(self.rendered.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation))
            self.rendered.setToolTip("Local syntax rendering succeeded. Verify mathematical meaning against the PDF crop.")
        except ValueError as exc:
            self.rendered.setPixmap(QPixmap())
            self.rendered.setText("Cannot render · "+str(exc))

    def equation_values(self):
        return {r["id"]: None if r.get("dismissed") else r["value"] for r in self.equation_rows}

    def refresh_gate(self):
        if not self.manifest:
            return
        report=colab.quality(self.manifest,self.equation_values())
        invalid = {entry["id"] for entry in report["invalid"]}
        for index, row in enumerate(self.equation_rows):
            item = self.list.item(index)
            marker = "Invalid · " if row["id"] in invalid else "Text · " if row.get("dismissed") else ""
            item.setText(f"{marker}Page {row['page']} · {row['value'][:42] or 'Empty equation'}")
            item.setHidden(self.invalid_only.isChecked() and row["id"] not in invalid)
        self.save.setEnabled(report["ready"])
        state="READY" if report["ready"] else "BLOCKED"
        self.gate.setText(f'Quality gate · {state} · score {report["score"]}/100 · '
                          f'{report["pages"]}/{report["expected"]} pages · '
                          f'{report["equations"]} equations · {len(report["invalid"])} invalid · '
                          f'{report["review"]} requiring review · {len(report["boundary_warnings"])} boundary warnings')
        blockers = []
        if report["missing"]:
            blockers.append("Missing pages: " + ", ".join(map(str, report["missing"])))
        if report["blank"]:
            blockers.append("Blank pages: " + ", ".join(map(str, report["blank"])))
        if invalid:
            blockers.append("Fix invalid LaTeX or mark false detections as Not an equation.")
        self.status.setText(" ".join(blockers) or "Review the flagged equations, then use the prepared source.")

    def launch_colab(self):
        QDesktopServices.openUrl(QUrl(colab.COLAB_URL))
        if self.job_file and self.job_file.exists():
            try:
                colab.update_job(self.job_file,"colab_opened")
            except (OSError,ValueError,json.JSONDecodeError):
                pass
        self.update_stages()

    def update_stages(self):
        values=dict(notebook_generated=bool(self.job_file),colab_opened=False,
                    results_imported=bool(self.manifest),equations_approved=bool(self.prepared_source))
        if self.job_file and self.job_file.exists():
            try:
                values.update(json.loads(self.job_file.read_text())["stages"])
            except (OSError,KeyError,ValueError,json.JSONDecodeError):
                pass
        mark=lambda value:"✓" if value else "○"
        self.stages.setText(f'1  Notebook  {mark(values["notebook_generated"])}     '
                            f'2  Colab  {mark(values["colab_opened"])}     '
                            f'3  Results  {mark(values["results_imported"])}     '
                            f'4  Equations  {mark(values["equations_approved"])}')

    def finish(self):
        if not self.manifest:
            return
        report=colab.quality(self.manifest,self.equation_values())
        if not report["ready"]:
            QMessageBox.warning(self,"Book2Slides","Preparation is blocked. Resolve missing pages, blank pages and malformed LaTeX first.")
            return
        path = QFileDialog.getSaveFileName(self, "Save reviewed source",
            str(self.pdf.with_name(self.pdf.stem + "-prepared.md")), "Markdown (*.md)")[0]
        if not path:
            return
        try:
            values = self.equation_values()
            target = Path(path)
            colab.export_reviewed(self.archive, self.pdf, target, values,
                                  self.selected_range(), self.saved_job())
            self.prepared_source = target
            if self.job_file and self.job_file.exists():
                colab.update_job(self.job_file,"equations_approved",reviewed_source=target)
            self.update_stages()
            self.accept()
        except (OSError,ValueError,BadZipFile) as exc:
            QMessageBox.warning(self, "Book2Slides", str(exc))
