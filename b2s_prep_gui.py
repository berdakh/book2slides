"""Math-aware PDF preparation, Colab export and equation review window."""
from pathlib import Path
import json
from zipfile import BadZipFile, ZipFile

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QMessageBox, QPlainTextEdit,
                               QProgressBar, QProgressDialog, QPushButton, QSpinBox, QSplitter,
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
            self.bookmarks = doc.get_toc()
        self.first_page = max(1, first)
        self.last_page = min(last or self.page_count, self.page_count)
        self.manifest = None
        self.archive = None
        self.equation_rows = []
        self.page_reviews = {}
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
        scope = QHBoxLayout()
        scope.addWidget(QLabel("Review scope"))
        self.review_scope = QComboBox()
        self.review_scope.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.review_scope.setMinimumContentsLength(30)
        self.review_scope.setEnabled(False)
        scope.addWidget(self.review_scope, 1)
        self.review_first, self.review_last = QSpinBox(), QSpinBox()
        for name, control in (("From", self.review_first), ("To", self.review_last)):
            control.setAccessibleName(f"{name} PDF page in review scope")
            control.setEnabled(False)
            scope.addWidget(control)
            control.valueChanged.connect(self.refresh_gate)
        self.review_scope.currentIndexChanged.connect(self.change_review_scope)
        layout.addLayout(scope)
        review_actions = QHBoxLayout()
        self.auto_repair = QPushButton("Auto-repair results")
        self.auto_repair.setEnabled(False)
        self.auto_repair.clicked.connect(self.repair_results)
        review_actions.addWidget(self.auto_repair)
        self.approve_all = QPushButton("Approve all valid equations")
        self.approve_all.setEnabled(False)
        self.approve_all.clicked.connect(self.approve_valid_equations)
        review_actions.addWidget(self.approve_all)
        self.review_pages = QPushButton("Review blank or missing pages")
        self.review_pages.setEnabled(False)
        self.review_pages.clicked.connect(self.review_page_text)
        review_actions.addWidget(self.review_pages)
        review_actions.addStretch()
        layout.addLayout(review_actions)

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
                Path(path), self.pdf, None if use_archive_range else self.selected_range(), job, allow_missing=True)
            if manifest["last_page"] > self.page_count:
                raise ValueError("The results ZIP includes pages outside the PDF.")
            if use_archive_range:
                self.first.setValue(manifest["first_page"])
                self.last.setValue(manifest["last_page"])
                self.batch.setValue(manifest["batch_pages"])
                self.backend.setCurrentIndex(self.backend.findData(manifest["backend"]))
            self.manifest = manifest
            self.page_reviews.clear()
            self.archive = Path(path)
            self.configure_review_scope(manifest)
            if self.job_file and self.job_file.exists():
                colab.update_job(self.job_file,"results_imported",results=path)
            self.equation_rows = []
            self.list.clear()
            for page in self.manifest["pages"]:
                for equation in page.get("equations", []):
                    row = dict(page=page["page"], value=colab.initial_equation_value(equation),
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
                self.show_page(manifest["first_page"])
            return True
        except (OSError, ValueError, KeyError, BadZipFile) as exc:
            QMessageBox.warning(self, "Book2Slides", str(exc))
            return False

    def configure_review_scope(self, manifest):
        first, last = manifest["first_page"], manifest["last_page"]
        self.review_scope.blockSignals(True)
        self.review_scope.clear()
        self.review_scope.addItem("All imported pages", ("all", first, last))
        for title, start, end in colab.chapter_ranges(self.bookmarks, first, last, self.page_count):
            self.review_scope.addItem(f"{title} · pages {start}–{end}", (title, start, end))
        self.review_scope.addItem("Custom page range", ("custom", first, last))
        self.review_scope.blockSignals(False)
        self.review_scope.setEnabled(True)
        for control in (self.review_first, self.review_last):
            control.blockSignals(True)
            control.setRange(first, last)
            control.blockSignals(False)
            control.setEnabled(False)
        # Signals are enabled for user changes, after equation rows are rebuilt.
        self.set_review_bounds(first, last)

    def set_review_bounds(self, first, last):
        for control, value in ((self.review_first, first), (self.review_last, last)):
            control.blockSignals(True)
            control.setValue(value)
            control.blockSignals(False)

    def change_review_scope(self):
        selection = self.review_scope.currentData()
        if not selection or not self.manifest:
            return
        _, first, last = selection
        self.set_review_bounds(first, last)
        custom = self.review_scope.currentIndex() == self.review_scope.count() - 1
        self.review_first.setEnabled(custom)
        self.review_last.setEnabled(custom)
        self.refresh_gate()
        row = self.list.currentItem()
        if row is None or row.isHidden():
            index = next((i for i in range(self.list.count())
                          if not self.list.item(i).isHidden()), -1)
            self.list.setCurrentRow(index)
            if index == -1:
                self.show_page(first)

    def review_range(self):
        first, last = self.review_first.value(), self.review_last.value()
        return (first, last) if first <= last else None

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
            self.page_reviews.clear()
            self.review_pages.setEnabled(False)
            self.auto_repair.setEnabled(False)
            self.approve_all.setEnabled(False)
            self.review_scope.setEnabled(False)
            self.review_first.setEnabled(False)
            self.review_last.setEnabled(False)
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
        except (OSError, RuntimeError, ValueError):
            self.preview.setText("Page preview unavailable.")
        page = next((p for p in self.manifest["pages"] if p["page"] == number), {})
        self.page_text.setPlainText(self.page_reviews.get(number, page.get("markdown")) or "")

    def repair_results(self):
        if not self.manifest:
            return
        report = self.review_report()
        unresolved = sorted(report["missing"] + report["blank"])
        dialog = QProgressDialog("Checking the original PDF locally…", "Cancel", 0, len(unresolved), self)
        dialog.setWindowModality(Qt.WindowModal)
        dialog.setMinimumDuration(250)

        def advance(index):
            dialog.setValue(index)
            return not dialog.wasCanceled()

        try:
            repairs = colab.suggest_page_repairs(self.pdf, unresolved, advance)
        except (OSError, RuntimeError, ValueError) as exc:
            QMessageBox.warning(self, "Book2Slides", f"Automatic repair failed. {exc}")
            return
        finally:
            dialog.close()
        if repairs is None:
            return
        self.page_reviews.update(repairs)
        code = 0
        first, last = self.review_range()
        for row in self.equation_rows:
            if (first <= row["page"] <= last and not row.get("edited") and not row.get("dismissed") and not row.get("approved")
                    and colab.obvious_code(row["value"])):
                row["dismissed"] = True
                code += 1
        recovered = sum(value is not None for value in repairs.values())
        self.show_equation(self.list.currentRow())
        self.refresh_gate()
        summary = (f"Auto-repair · {recovered} pages recovered · {len(repairs) - recovered} "
                   f"empty pages accepted · {code} code entries kept as text.")
        self.status.setText(summary + " " + self.status.text())

    def approvable_ids(self, report):
        invalid = {entry["id"] for entry in report["invalid"]}
        return set(report["review_ids"]) - invalid

    def approve_valid_equations(self):
        if not self.manifest:
            return
        available = self.approvable_ids(self.review_report())
        if not available or QMessageBox.question(self, "Approve valid equations",
                f"Approve {len(available)} flagged equations that pass syntax checks? "
                "Review the original PDF if you need to verify their mathematical meaning.") != QMessageBox.Yes:
            return
        for row in self.equation_rows:
            if row["id"] in available:
                row["approved"] = True
        self.refresh_gate()

    def review_page_text(self):
        report = colab.quality(colab.restrict_pages(self.manifest, self.review_range()), self.equation_values())
        pages = sorted(report["blank"] + report["missing"])
        if not pages:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Review blank or missing PDF pages")
        dialog.resize(1000, 740)
        layout = QVBoxLayout(dialog)
        selector = QComboBox()
        for number in pages:
            selector.addItem(f"PDF page {number}", number)
        layout.addWidget(selector)
        split = QSplitter()
        preview = QLabel()
        preview.setAlignment(Qt.AlignCenter)
        split.addWidget(preview)
        editor = QPlainTextEdit()
        editor.setPlaceholderText("Extract from the PDF or paste recovered text, including text from OCR.")
        split.addWidget(editor)
        split.setSizes([500, 450])
        layout.addWidget(split, 1)
        message = QLabel()
        message.setWordWrap(True)
        layout.addWidget(message)
        buttons = QHBoxLayout()
        extract = QPushButton("Extract text from PDF")
        save = QPushButton("Save recovered text")
        blank = QPushButton("Accept as blank")
        reset = QPushButton("Clear decision")
        close = QPushButton("Done")
        for button in (extract, save, blank, reset, close):
            buttons.addWidget(button)
        layout.addLayout(buttons)

        def show_selected():
            number = selector.currentData()
            editor.setPlainText(self.page_reviews.get(number) or "")
            message.setText("Accepted as blank." if number in self.page_reviews and
                            self.page_reviews[number] is None else "")
            try:
                pix = QPixmap()
                pix.loadFromData(render_page(self.pdf, number, width=900))
                preview.setPixmap(pix.scaled(465, 565, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            except (OSError, RuntimeError, ValueError):
                preview.setText("Page preview unavailable.")

        def extract_text():
            try:
                with document(self.pdf) as doc:
                    value = doc[selector.currentData() - 1].get_text(sort=True).strip()
                if value:
                    editor.setPlainText(value)
                    message.setText("Check the extracted text against the preview, then save it.")
                else:
                    message.setText("No embedded text found. Paste OCR text or accept the page if it is blank.")
            except (OSError, RuntimeError, ValueError) as exc:
                message.setText(f"Text extraction failed. {exc}")

        def save_text():
            value = editor.toPlainText().strip()
            if not value:
                message.setText("Enter recovered text before saving.")
                return
            self.page_reviews[selector.currentData()] = value
            message.setText("Recovered text saved.")
            self.refresh_gate()

        def accept_blank():
            if QMessageBox.question(dialog, "Accept as blank",
                    "Keep this page in the source without extracted text?") != QMessageBox.Yes:
                return
            self.page_reviews[selector.currentData()] = None
            show_selected()
            self.refresh_gate()

        def clear_review():
            self.page_reviews.pop(selector.currentData(), None)
            show_selected()
            self.refresh_gate()

        selector.currentIndexChanged.connect(show_selected)
        extract.clicked.connect(extract_text)
        save.clicked.connect(save_text)
        blank.clicked.connect(accept_blank)
        reset.clicked.connect(clear_review)
        close.clicked.connect(dialog.accept)
        show_selected()
        dialog.exec()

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
            self.equation_rows[index]["edited"] = True
            self.equation_rows[index]["approved"] = False
            self.show_equation(index)
            self.refresh_gate()

    def remember_equation(self):
        index = self.list.currentRow()
        if 0 <= index < len(self.equation_rows):
            self.equation_rows[index]["value"] = self.latex.toPlainText().strip()
            self.equation_rows[index]["edited"] = True
            self.equation_rows[index]["approved"] = False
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

    def review_report(self):
        manifest, accepted = colab.apply_page_reviews(self.manifest, self.page_reviews)
        approved = {row["id"] for row in self.equation_rows if row.get("approved")}
        manifest = colab.restrict_pages(manifest, self.review_range())
        return colab.quality(manifest, self.equation_values(), accepted_blank=accepted,
                             approved_equations=approved)

    def refresh_gate(self):
        if not self.manifest:
            return
        bounds = self.review_range()
        if bounds is None:
            self.save.setEnabled(False)
            self.auto_repair.setEnabled(False)
            self.approve_all.setEnabled(False)
            self.review_pages.setEnabled(False)
            self.gate.setText("Choose an end page on or after the start page.")
            return
        first, last = bounds
        report = self.review_report()
        invalid = {entry["id"] for entry in report["invalid"]}
        for index, row in enumerate(self.equation_rows):
            item = self.list.item(index)
            marker = "Invalid · " if row["id"] in invalid else "Text · " if row.get("dismissed") else ""
            if row.get("approved") and not marker:
                marker = "Approved · "
            item.setText(f"{marker}Page {row['page']} · {row['value'][:42] or 'Empty equation'}")
            item.setHidden(not first <= row["page"] <= last or
                           (self.invalid_only.isChecked() and row["id"] not in invalid))
        self.save.setEnabled(report["ready"])
        all_pages = (first, last) == (self.manifest["first_page"], self.manifest["last_page"])
        self.save.setText("Use reviewed source" if all_pages else "Use selected pages")
        self.auto_repair.setEnabled(True)
        self.approve_all.setEnabled(bool(self.approvable_ids(report)))
        self.review_pages.setEnabled(bool(report["blank"] or report["missing"] or
                                          any(first <= page <= last for page in self.page_reviews)))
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
        if not self.manifest or self.review_range() is None:
            return
        report = self.review_report()
        if not report["ready"]:
            QMessageBox.warning(self,"Book2Slides","Preparation is blocked. Resolve missing pages, blank pages and malformed LaTeX first.")
            return
        page_range = self.review_range()
        subset = page_range != (self.manifest["first_page"], self.manifest["last_page"])
        suffix = f"-pages-{page_range[0]}-{page_range[1]}-prepared.md" if subset else "-prepared.md"
        selection = self.review_scope.currentData()
        title = selection[0] if self.review_scope.currentIndex() not in (0, self.review_scope.count()-1) else None
        path = QFileDialog.getSaveFileName(self, "Save reviewed source",
            str(self.pdf.with_name(self.pdf.stem + suffix)), "Markdown (*.md)")[0]
        if not path:
            return
        try:
            values = self.equation_values()
            target = Path(path)
            colab.export_reviewed(self.archive, self.pdf, target, values,
                                  (self.manifest["first_page"], self.manifest["last_page"]), self.saved_job(),
                                  page_reviews=self.page_reviews, page_range=page_range, title=title)
            self.prepared_source = target
            if not subset and self.job_file and self.job_file.exists():
                colab.update_job(self.job_file,"equations_approved",reviewed_source=target)
            self.update_stages()
            self.accept()
        except (OSError,ValueError,BadZipFile) as exc:
            QMessageBox.warning(self, "Book2Slides", str(exc))
