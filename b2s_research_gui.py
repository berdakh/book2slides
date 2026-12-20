"""Dockable PDF research workspace for the Book2Slides desktop app."""
from pathlib import Path
import sys

import pymupdf

from PySide6.QtCore import QByteArray, QProcess, QProcessEnvironment, QSize, Qt
from PySide6.QtGui import QFontDatabase, QIcon, QImage, QPixmap, QTextCursor
from PySide6.QtWidgets import (
    QComboBox, QDockWidget, QFileDialog, QLabel, QMainWindow, QMessageBox, QPlainTextEdit,
    QListWidget, QListWidgetItem, QScrollArea, QSpinBox, QTabWidget, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from b2s_pdf import document


EXTRACT_PAGE = """from pathlib import Path
import sys
from b2s_pdf import document

pdf_path = Path(sys.argv[1])
page_number = int(sys.argv[2])
with document(pdf_path) as pdf:
    page = pdf[page_number - 1]
    print(page.get_text(sort=True))
    print(f"Embedded images: {len(page.get_image_info())}")
"""


class ResearchWorkspace(QMainWindow):
    def __init__(self, studio):
        super().__init__(studio, Qt.Window)
        self.studio = studio
        self.settings = studio.session_settings
        self.pdf_path = None
        self.page_count = 0
        self.setWindowTitle("Book2Slides Research Workspace")
        self.resize(1280, 820)
        self.setDockNestingEnabled(True)
        self.setStyleSheet("""
            QMainWindow, QMenuBar, QMenu, QToolBar, QDockWidget, QStatusBar,
            QTabWidget, QTabBar::tab, QLabel, QSpinBox, QToolButton {
                background: #252c35; color: #eef2f6;
            }
            QPlainTextEdit, QTreeWidget, QScrollArea {
                background: #191f26; color: #eef2f6;
                selection-background-color: #256964;
            }
            QTabBar::tab { padding: 6px 10px; }
            QTabBar::tab:selected, QToolButton:hover { background: #365451; }
            QDockWidget::title { padding: 5px; background: #343e49; }
            QMainWindow::separator { background: #45515d; width: 5px; height: 5px; }
        """)

        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        scroll = QScrollArea()
        scroll.setWidget(self.preview)
        scroll.setWidgetResizable(True)
        self.tabs.addTab(scroll, "Book Preview")
        self.editor = QPlainTextEdit(self.settings.value("research/script", EXTRACT_PAGE, type=str))
        self.editor.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.tabs.addTab(self.editor, "extract_page.py")

        from b2s_gui import Preview

        review = QWidget()
        review_layout = QVBoxLayout(review)
        self.slides = QComboBox()
        self.slides.setAccessibleName("Generated slide")
        self.slide_preview = Preview()
        self.slide_notes = QPlainTextEdit()
        self.slide_notes.setReadOnly(True)
        self.slide_notes.setPlaceholderText("Speaker notes")
        review_layout.addWidget(self.slides)
        review_layout.addWidget(self.slide_preview, 4)
        review_layout.addWidget(self.slide_notes, 1)
        self.review_tab = self.tabs.addTab(review, "Slide Review")
        for index, hint in enumerate((
            "See the original PDF page selected by Preview page.",
            "Edit the local Python snippet. Run Python sends its output to Console.",
            "Preview generated slides and speaker notes while the course workflow is on Review.",
        )):
            self.tabs.setTabToolTip(index, hint)
        self.tabs.currentChanged.connect(self.refresh_review)
        self.slides.currentIndexChanged.connect(self.show_slide)

        self.explorer = QTreeWidget()
        self.explorer.setHeaderHidden(True)
        self.explorer.currentItemChanged.connect(self.select_section)
        self.inspector = QPlainTextEdit()
        self.inspector.setReadOnly(True)
        self.figures = QListWidget()
        self.figures.setIconSize(QSize(160, 100))
        details = QTabWidget()
        details.addTab(self.inspector, "Source")
        details.addTab(self.figures, "Figures")
        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.document().setMaximumBlockCount(3000)
        self.view_menu = self.menuBar().addMenu("View")
        self.docks = [
            self.add_panel("Book Explorer", "researchExplorer", self.explorer, Qt.LeftDockWidgetArea),
            self.add_panel("Inspector", "researchInspector", details, Qt.RightDockWidgetArea),
            self.add_panel("Console", "researchConsole", self.console, Qt.BottomDockWidgetArea),
        ]
        self.resizeDocks(self.docks[:2], [240, 320], Qt.Horizontal)
        self.resizeDocks(self.docks[2:], [175], Qt.Vertical)
        help_menu = self.menuBar().addMenu("Help")
        help_menu.addAction("Quick guide", self.show_quick_guide)
        self.view_menu.addSeparator()
        self.view_menu.addAction("Reset panel layout", lambda: self.restoreState(self.default_layout, 1))

        bar = self.addToolBar("Research")
        bar.setObjectName("researchToolbar")
        bar.setMovable(False)
        self.default_layout = self.saveState(1)
        def add_action(label, callback, hint):
            action = bar.addAction(label, callback)
            action.setToolTip(hint)
            return action

        add_action("Import book", self.choose_book, "Open a PDF and load its bookmarks in Book Explorer.")
        self.run_action = add_action("Run Python", self.run_python,
                                     "Run the editor script locally on the preview page. Output appears in Console.")
        self.stop_action = add_action("Stop", self.stop_python, "Stop the running Python script.")
        self.stop_action.setEnabled(False)
        self.plan_action = add_action("Use selected pages", self.plan_selection,
                                      "Send the inclusive From–To range to the main course workflow.")
        add_action("Open course workflow", self.show_studio, "Return to the main Book2Slides window.")
        self.page = self.add_number(bar, "Preview page", "Choose the PDF page to inspect or pass to Python.")
        self.first = self.add_number(bar, "From", "Set the first PDF page to send to the course workflow.")
        self.last = self.add_number(bar, "To", "Set the last PDF page to send to the course workflow.")
        self.page.valueChanged.connect(self.show_page)
        self.first.valueChanged.connect(lambda value: self.last.setMinimum(value))

        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.read_output)
        self.output_decoder = None
        self.process.finished.connect(self.run_finished)
        self.process.errorOccurred.connect(self.run_error)
        self.run_action.setEnabled(False)
        self.plan_action.setEnabled(False)
        self.preview.setText("Import a PDF to browse its pages.")
        geometry = self.settings.value("research/geometry", QByteArray(), type=QByteArray)
        state = self.settings.value("research/layout", QByteArray(), type=QByteArray)
        if geometry:
            self.restoreGeometry(geometry)
        if state:
            self.restoreState(state, 1)
        source = studio.data.get("original_pdf") or studio.data.get("source")
        if source and Path(source).suffix.lower() == ".pdf":
            self.open_book(Path(source))

    def add_panel(self, title, name, widget, area):
        dock = QDockWidget(title, self)
        dock.setObjectName(name)
        dock.setAllowedAreas(Qt.AllDockWidgetAreas)
        dock.setFeatures(QDockWidget.DockWidgetClosable | QDockWidget.DockWidgetMovable
                         | QDockWidget.DockWidgetFloatable)
        dock.setWidget(widget)
        self.addDockWidget(area, dock)
        self.view_menu.addAction(dock.toggleViewAction())
        return dock

    @staticmethod
    def add_number(bar, title, hint):
        bar.addSeparator()
        label = QLabel(title)
        label.setToolTip(hint)
        bar.addWidget(label)
        spin = QSpinBox()
        spin.setAccessibleName(title)
        spin.setToolTip(hint)
        bar.addWidget(spin)
        return spin

    def show_quick_guide(self):
        QMessageBox.information(self, "Research Workspace quick guide",
            "1. Import book and select a bookmark in Book Explorer, or enter From and To manually.\n\n"
            "2. Change Preview page to inspect the PDF, extracted text and embedded images.\n\n"
            "3. Open extract_page.py and click Run Python to inspect the selected page in Console.\n\n"
            "4. Use selected pages to send the range to the course workflow. Generate slides there, "
            "then return here to Slide Review while the course is on Review.\n\n"
            "Hover over toolbar actions, page controls or tabs for hints. Use View to restore hidden panes.")

    def choose_book(self):
        name, _ = QFileDialog.getOpenFileName(
            self, "Import a book", str(self.studio.last_directory("source")), "PDF books (*.pdf)"
        )
        if name:
            self.open_book(Path(name))

    def open_book(self, path):
        try:
            with document(path) as pdf:
                count = len(pdf)
                outline = pdf.get_toc()
            if not count:
                raise ValueError("The PDF contains no pages.")
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, "Cannot open PDF", str(exc))
            return

        self.pdf_path = path.resolve()
        self.page_count = count
        self.explorer.clear()
        root = QTreeWidgetItem(self.explorer, [path.name])
        root.setData(0, Qt.UserRole, (1, count))
        items = [(level, title, page) for level, title, page in outline if 1 <= page <= count]
        parents = [(0, root)]
        for index, (level, title, page) in enumerate(items):
            while parents[-1][0] >= level and len(parents) > 1:
                parents.pop()
            end = next((following - 1 for depth, _, following in items[index + 1:]
                        if depth <= level and following > page), count)
            branch = QTreeWidgetItem(parents[-1][1], [title])
            branch.setData(0, Qt.UserRole, (page, end))
            branch.setToolTip(0, f"Pages {page}–{end}")
            parents.append((level, branch))
        for spin in (self.page, self.first, self.last):
            spin.blockSignals(True)
            spin.setRange(1, count)
            spin.setValue(1)
            spin.blockSignals(False)
        root.setExpanded(True)
        self.explorer.setCurrentItem(root)
        self.run_action.setEnabled(self.process.state() == QProcess.NotRunning)
        self.plan_action.setEnabled(True)
        self.tabs.setCurrentIndex(0)
        self.statusBar().showMessage(f"{path.name} · {count} pages")

    def select_section(self, item, previous):
        if item is None:
            return
        first, last = item.data(0, Qt.UserRole)
        self.first.setValue(first)
        self.last.setValue(last)
        self.page.blockSignals(True)
        self.page.setValue(first)
        self.page.blockSignals(False)
        self.show_page(first)

    def show_page(self, number):
        if self.pdf_path is None:
            return
        self.figures.clear()
        try:
            with document(self.pdf_path) as pdf:
                page = pdf[number - 1]
                scale = min(100 / 72, 1600 / max(page.rect.width, page.rect.height))
                pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
                image = QImage.fromData(pixmap.tobytes("png"), "PNG")
                extracted = page.get_text(sort=True)
                figures = page.get_image_info()
                for index, figure in enumerate(figures, 1):
                    bounds = page.rect & pymupdf.Rect(figure["bbox"])
                    if bounds.is_empty:
                        continue
                    scale = min(160 / bounds.width, 100 / bounds.height)
                    thumb = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=bounds)
                    icon = QPixmap()
                    if icon.loadFromData(thumb.tobytes("png")):
                        self.figures.addItem(QListWidgetItem(QIcon(icon), f"Image {index}"))
            self.preview.setPixmap(QPixmap.fromImage(image))
            self.inspector.setPlainText(
                f"Page {number} of {self.page_count}\nEmbedded images: {len(figures)}"
                f"\n\nExtracted text\n\n{extracted}"
            )
        except (OSError, ValueError, RuntimeError) as exc:
            self.preview.setText(f"Cannot display page {number}.")
            self.inspector.setPlainText(str(exc))

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_review(self.tabs.currentIndex())

    def refresh_review(self, tab):
        if tab != self.review_tab:
            return
        self.slides.clear()
        if self.studio.stage == 3:
            for item, _, board, index, path, _ in self.studio.items:
                row = board["slides"][index]
                self.slides.addItem(f"{item['title']} · {row['title']}", (row, path))
            self.slides.setCurrentIndex(self.studio.selected)
        self.show_slide(self.slides.currentIndex())

    def show_slide(self, index):
        if index < 0:
            self.slide_preview.display(None, "Generate slides, then open Review in the course workflow.")
            self.slide_notes.clear()
            return
        row, path = self.slides.itemData(index)
        self.slide_preview.display(path, row["title"] + "\n\n" + row["body"])
        self.slide_notes.setPlainText(row["notes"])

    def show_studio(self):
        self.studio.showNormal()
        self.studio.raise_()
        self.studio.activateWindow()

    def plan_selection(self):
        if self.studio.proc:
            self.statusBar().showMessage("Wait for the current Book2Slides task to finish.")
            return
        self.show_studio()
        self.studio.use_research_selection(self.pdf_path, self.first.value(), self.last.value())

    def run_python(self):
        import codecs

        self.output_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self.docks[-1].show()
        self.console.setPlainText(f"Running Python on page {self.page.value()}…\n")
        env = QProcessEnvironment.systemEnvironment()
        for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
            env.remove(name)
        self.process.setProcessEnvironment(env)
        self.run_action.setEnabled(False)
        self.stop_action.setEnabled(True)
        self.process.start(sys.executable, ["-u", "-c", self.editor.toPlainText(),
                                            str(self.pdf_path), str(self.page.value())])

    def read_output(self):
        text = self.output_decoder.decode(bytes(self.process.readAllStandardOutput()))
        self.console.moveCursor(QTextCursor.End)
        self.console.insertPlainText(text)
        self.console.ensureCursorVisible()

    def stop_python(self):
        self.process.kill()

    def run_finished(self, code, status):
        self.read_output()
        self.console.insertPlainText(self.output_decoder.decode(b"", final=True))
        self.console.appendPlainText(f"\nPython exited with code {code}."
                                     if status == QProcess.NormalExit else "\nPython stopped.")
        self.run_action.setEnabled(self.pdf_path is not None)
        self.stop_action.setEnabled(False)

    def run_error(self, error):
        if error == QProcess.FailedToStart:
            self.console.appendPlainText(self.process.errorString())
            self.run_action.setEnabled(self.pdf_path is not None)
            self.stop_action.setEnabled(False)

    def closeEvent(self, event):
        if self.process.state() != QProcess.NotRunning:
            self.statusBar().showMessage("Stop the Python run before closing the workspace.")
            event.ignore()
            return
        self.settings.setValue("research/geometry", self.saveGeometry())
        self.settings.setValue("research/layout", self.saveState(1))
        self.settings.setValue("research/script", self.editor.toPlainText())
        super().closeEvent(event)
