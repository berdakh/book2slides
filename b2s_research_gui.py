"""Dockable Book2Slides research window and persistent local Python console."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from PySide6.QtCore import QEvent, QTimer, QProcess, QProcessEnvironment, Qt, QRegularExpression, QSize, QRect, QPoint, QSettings
from PySide6.QtGui import QAction, QColor, QFont, QKeySequence, QPixmap, QSyntaxHighlighter, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QDockWidget, QFileDialog, QHBoxLayout, QHeaderView, QMenu,
    QLabel, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit,
    QPushButton, QRubberBand, QSizePolicy, QSplitter, QTabWidget, QTableWidget, QTableWidgetItem,
    QToolBar, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from b2s_connection import DesktopCredentials
from b2s_research_pipeline import ResearchRun, STAGES, read_json

STAGE_LABELS = {
    "extract": "Extract PDF blocks", "visuals": "Render source visuals",
    "plan": "Draft slide plan", "export": "Export PPTX", "preview": "Render slide preview",
}
STYLE = """
QWidget { background: #20262d; color: #dce3ec; font-size: 12px; }
QMainWindow::separator, QSplitter::handle { background: #10161c; width: 5px; height: 5px; }
QDockWidget { color: #d8e5ee; font-weight: 600; }
QDockWidget::title { background: #29343e; padding: 7px; text-align: left; }
QToolBar, QMenuBar, QStatusBar { background: #192127; border: 0; spacing: 6px; }
QToolBar { padding: 5px; }
QMenuBar::item:selected, QMenu::item:selected { background: #324955; }
QPlainTextEdit, QLineEdit, QListWidget, QTableWidget, QTreeWidget {
  background: #161d24; color: #dbe6ee; border: 1px solid #34424d;
  selection-background-color: #305c67; selection-color: white;
  alternate-background-color: #222c35;
}
QPlainTextEdit, QLineEdit { padding: 5px; }
QPushButton, QToolButton { background: #2a3742; border: 1px solid #41515d;
  padding: 6px 10px; border-radius: 4px; }
QPushButton:hover, QToolButton:hover { background: #36525c; }
QPushButton:disabled, QToolButton:disabled { color: #84919a; background: #283139; }
QPushButton#primary { background: #087f86; color: white; border: 1px solid #4aa9a8; font-weight: 600; }
QTableWidget { gridline-color: #283540; }
QScrollBar:vertical { background: #182129; width: 12px; margin: 0; }
QScrollBar::handle:vertical { background: #4a606b; min-height: 18px; border-radius: 4px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QHeaderView::section { background: #29343e; color: #d0dce3; border: 0;
  border-right: 1px solid #3b4953; padding: 6px; }
QTabBar::tab { background: #27333b; padding: 7px 12px; color: #b4c5d0; }
QTabBar::tab:selected { background: #172027; color: #f3f7fa; border-top: 2px solid #51c2bc; }
QLabel#muted { color: #a9b9c3; }
QLabel#heading { color: #8bdbd5; font-size: 15px; font-weight: 600; }
"""


class PythonHighlight(QSyntaxHighlighter):
    def __init__(self, document):
        super().__init__(document)
        self.rules = []
        import keyword
        for pattern, color in [
            (r"\b(?:" + "|".join(keyword.kwlist) + r")\b", "#d4a6f7"),
            (r"\b[0-9]+(?:\.[0-9]+)?\b", "#e6bd75"),
            (r"\b(?:print|len|range|open|Path|ResearchRun|read_json)\b", "#75d7d1"),
            (r"""'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*" """.strip(), "#a5d496"),
            (r"#.*$", "#859cae"),
        ]:
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(color))
            self.rules.append((QRegularExpression(pattern), fmt))

    def set_theme(self,mode):
        colors=("#6f249c","#925019","#006e76","#267729","#526575") if mode=="light" else ("#d4a6f7","#e6bd75","#75d7d1","#a5d496","#859cae")
        for (_,fmt),color in zip(self.rules,colors):fmt.setForeground(QColor(color))
        self.rehighlight()

    def highlightBlock(self, text):
        for regex, fmt in self.rules:
            matches = regex.globalMatch(text)
            while matches.hasNext():
                match = matches.next()
                self.setFormat(match.capturedStart(), match.capturedLength(), fmt)


class CommandLine(QLineEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.history = []
        self.index = 0

    def remember(self, value):
        self.history.append(value)
        self.index = len(self.history)

    def keyPressEvent(self, event):
        if self.history and event.key() in (Qt.Key_Up, Qt.Key_Down):
            delta = -1 if event.key() == Qt.Key_Up else 1
            self.index = min(len(self.history), max(0, self.index+delta))
            self.setText(self.history[self.index] if self.index < len(self.history) else "")
        else:
            super().keyPressEvent(event)


def editor_widget(contents="", readonly=False):
    edit = QPlainTextEdit(contents)
    edit.setReadOnly(readonly)
    font = QFont("DejaVu Sans Mono", 11)
    font.setStyleHint(QFont.Monospace)
    edit.setFont(font)
    edit.setTabStopDistance(4 * edit.fontMetrics().horizontalAdvance(" "))
    return edit


def label(text, name="muted"):
    widget = QLabel(text)
    widget.setObjectName(name)
    widget.setWordWrap(True)
    return widget


def button(text, slot, primary=False):
    widget = QPushButton(text)
    widget.clicked.connect(slot)
    if primary:
        widget.setObjectName("primary")
    return widget


class EquationSelector(QLabel):
    """Draw a rectangle on a scaled original-page image."""
    def __init__(self, image):
        super().__init__()
        self.setPixmap(image)
        self.setFixedSize(image.size())
        self.setCursor(Qt.CrossCursor)
        self.rubber = QRubberBand(QRubberBand.Rectangle, self)
        self.start = None
        self.selection = QRect()

    def point(self, event):
        pos = event.position().toPoint()
        return QPoint(min(max(pos.x(), 0), self.width()-1),
                      min(max(pos.y(), 0), self.height()-1))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.start = self.point(event)
            self.rubber.setGeometry(QRect(self.start, self.start))
            self.rubber.show()

    def mouseMoveEvent(self, event):
        if self.start is not None:
            self.rubber.setGeometry(QRect(self.start, self.point(event)).normalized())

    def mouseReleaseEvent(self, event):
        if self.start is not None:
            self.selection = QRect(self.start, self.point(event)).normalized()
            self.rubber.setGeometry(self.selection)
            self.start = None


class ResearchWindow(QMainWindow, DesktopCredentials):
    def __init__(self, parent=None, source=None, workspace=None, diagnostics=None):
        super().__init__(parent, Qt.Window)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.session_settings = QSettings("Book2Slides", "Book2Slides")
        if parent is None:
            self.init_credentials()
        self.setWindowTitle("Book2Slides 4.0 · Textbook-to-Course Studio")
        self.resize(1450, 900)
        self.setMinimumSize(960, 690)
        self.setStyleSheet(STYLE)
        self.setDockNestingEnabled(True)
        self.setDockOptions(QMainWindow.AllowNestedDocks | QMainWindow.AllowTabbedDocks |
                            QMainWindow.AnimatedDocks)
        self.workspace = Path(workspace or Path.home() / "Book2Slides" / "Research")
        self.source = Path(source) if source else None
        self.run_dir = None
        self.busy = False
        self.ready = False
        self.closing = False
        self.confirm_on_close = False  # Enabled by the standalone desktop entry below.
        self._close_after_pause = False
        self._close_timer = QTimer(self)
        self._close_timer.setInterval(150)
        self._close_timer.timeout.connect(self.finish_close_after_pause)
        self.buffer = b""
        self.kernel_process = QProcess(self)
        self.kernel_process.readyReadStandardOutput.connect(self.read_kernel)
        self.kernel_process.readyReadStandardError.connect(self.kernel_errors)
        self.kernel_process.finished.connect(self.kernel_finished)
        self.kernel_process.errorOccurred.connect(self.kernel_error)
        self._running_actions = []
        self._file_paths = {}
        self._image = None

        self.file_menu = self.menuBar().addMenu("&File")
        self.run_menu = self.menuBar().addMenu("&Run")
        self.view_menu = self.menuBar().addMenu("&View")
        self.toolbar = QToolBar("Research tools", self)
        self.toolbar.setMovable(True)
        self.toolbar.setObjectName("ResearchToolbar")
        self.addToolBar(self.toolbar)
        self.action(self.file_menu, "New script", self.new_script, "Ctrl+N")
        self.action(self.file_menu, "Open script…", self.open_script, "Ctrl+O")
        self.action(self.file_menu, "Save script", self.save_script, "Ctrl+S")
        self.toolbar.addSeparator()
        self.action(self.run_menu, "Run file", self.run_file, "F5", needs_kernel=True)
        self.action(self.run_menu, "Run cell / selection", self.run_cell, "Ctrl+Return", needs_kernel=True)
        self.stop_action = self.action(self.run_menu, "Stop kernel", self.stop_kernel, "Shift+F5")
        self.action(self.run_menu, "Restart kernel", self.restart_kernel)
        self.toolbar.addSeparator()
        self.action(self.view_menu, "Reset panel layout", self.reset_layout, toolbar=False)
        self.action(self.view_menu, "Preview local file…", self.choose_preview, toolbar=False)

        self.editors = QTabWidget()
        self.editors.setTabsClosable(True)
        self.editors.tabCloseRequested.connect(self.close_tab)
        self.workspace_tabs=QTabWidget()
        self.setCentralWidget(self.workspace_tabs)
        from b2s_textbook_gui import CoursePanel
        current=source or (getattr(parent,"data",{}).get("source") if parent else None)
        self.course_panel=CoursePanel(self,current)
        self.workspace_tabs.addTab(self.course_panel,"Textbook course")
        self.workspace_tabs.addTab(self.editors,"Python editor")
        self.add_editor("research.py", self.template(), None)
        self.pipeline_dock = self.dock("PDF research pipeline", self.make_pipeline(), Qt.LeftDockWidgetArea)
        self.course_dock = self.dock("Course navigator",self.course_panel.navigator,Qt.LeftDockWidgetArea)
        self.tabifyDockWidget(self.pipeline_dock,self.course_dock)
        self.course_dock.raise_()
        self.variables_dock = self.dock("Variable inspector", self.make_variables(), Qt.RightDockWidgetArea)
        self.results_dock = self.dock("Intermediate results", self.make_results(), Qt.RightDockWidgetArea)
        self.console_dock = self.dock("Python console", self.make_console(), Qt.BottomDockWidgetArea)
        self.splitDockWidget(self.variables_dock, self.results_dock, Qt.Vertical)
        self.setCorner(Qt.BottomLeftCorner, Qt.LeftDockWidgetArea)
        self.setCorner(Qt.BottomRightCorner, Qt.RightDockWidgetArea)
        self.diagnostics_dock = None
        if callable(diagnostics):
            diagnostics = diagnostics(self)
            self.diagnostics = diagnostics
        if diagnostics:
            diagnostics.setAttribute(Qt.WA_DeleteOnClose, False)
            diagnostics.setParent(self, Qt.Widget)
            self.diagnostics_dock = self.dock("Colab ZIP diagnostics", diagnostics, Qt.BottomDockWidgetArea)
            self.tabifyDockWidget(self.console_dock, self.diagnostics_dock)
            self.console_dock.raise_()
        self.resizeDocks([self.course_dock,self.variables_dock], [300,430], Qt.Horizontal)
        self.resizeDocks([self.console_dock], [215], Qt.Vertical)
        self.resizeDocks([self.variables_dock, self.results_dock], [240, 460], Qt.Vertical)
        self.default_layout = self.saveState()
        self.workspace_tabs.currentChanged.connect(self.workspace_changed)
        self.workspace_changed(0)
        self.status = QLabel("Starting local Python…")
        self.statusBar().addWidget(self.status, 1)
        self.statusBar().addPermanentWidget(QLabel("Local research · AI requests require approval"))
        self.refresh_source()
        self.refresh_controls()
        self.start_kernel()
        from b2s_professional import ProfessionalWorkspace
        self.professional=ProfessionalWorkspace(self)

    def last_directory(self, key, default=None):
        location = self.session_settings.value(f"directories/{key}", "", type=str)
        return Path(location) if location and Path(location).is_dir() else (default or Path.home())

    def remember_directory(self, key, path):
        self.session_settings.setValue(f"directories/{key}", str(Path(path).resolve()))

    def action(self, menu, title, slot, shortcut=None, needs_kernel=False, toolbar=True):
        item = QAction(title, self)
        if shortcut:
            item.setShortcut(QKeySequence(shortcut))
        item.triggered.connect(slot)
        menu.addAction(item)
        if toolbar:
            self.toolbar.addAction(item)
        if needs_kernel:
            self._running_actions.append(item)
        return item

    def dock(self, name, widget, area):
        dock = QDockWidget(name, self)
        dock.setObjectName(name.replace(" ", "_"))
        dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable |
                         QDockWidget.DockWidgetClosable)
        dock.setAllowedAreas(Qt.AllDockWidgetAreas)
        dock.setWidget(widget)
        self.addDockWidget(area, dock)
        self.view_menu.addAction(dock.toggleViewAction())
        return dock

    def reset_layout(self):
        if hasattr(self,"professional"):
            self.restoreState(self.professional.default)
            self.professional.set_mode(self.professional.mode,force=True)
            return
        self.restoreState(self.default_layout)
        for dock in (self.pipeline_dock,self.course_dock,self.variables_dock,self.results_dock,self.console_dock):
            dock.setFloating(False)
            dock.show()
        self.console_dock.raise_()
        self.course_dock.raise_()

    def workspace_changed(self, index):
        if hasattr(self,"professional"):
            self.professional.tab_changed(index)
            return
        if self.workspace_tabs.currentWidget() is self.editors:
            for dock in (self.pipeline_dock,self.variables_dock,self.results_dock,self.console_dock):
                dock.show()
            self.pipeline_dock.raise_()
        else:
            self.course_dock.show()
            self.course_dock.raise_()
            for dock in (self.variables_dock,self.results_dock,self.console_dock):
                dock.hide()

    @staticmethod
    def template():
        return """# %% Connect to the active research run
# Create or reopen a run in the Pipeline panel first.
# The console exposes 'run' (ResearchRun) and 'read_json'.

# %% 1. Extract text, headings and source regions
blocks_path = run.extract()
blocks = read_json(blocks_path)["blocks"]
print(f"Extracted {len(blocks)} blocks")

# %% 2. Render original pages, figures, equations
visuals_path = run.visuals()
assets = read_json(visuals_path)["assets"]
print([(a["kind"], a["page"]) for a in assets])

# %% 3. Draft source-linked slides
plan_path = run.plan()
slides = read_json(plan_path)["slides"]
print([(s["page"], s["title"]) for s in slides])

# %% 4. Export editable PPTX text + source crops
deck = run.export()
print(deck)

# %% Optional: render the actual PPTX using LibreOffice
preview_path = run.preview()
print(preview_path)
"""

    def add_editor(self, title, contents, path):
        edit = editor_widget(contents)
        edit.setLineWrapMode(QPlainTextEdit.NoWrap)
        edit.highlighter = PythonHighlight(edit.document())
        if getattr(self,"professional",None):
            edit.highlighter.set_theme(str(self.professional.settings.value("theme","dark")))
        edit.document().setModified(False)
        self._file_paths[edit] = path
        self.editors.addTab(edit, title)
        self.editors.setCurrentWidget(edit)
        edit.document().modificationChanged.connect(lambda modified, e=edit: self.mark_dirty(e, modified))
        return edit

    def mark_dirty(self, edit, modified):
        index = self.editors.indexOf(edit)
        if index >= 0:
            title = self.editors.tabText(index).rstrip("*")
            self.editors.setTabText(index, title + ("*" if modified else ""))

    def new_script(self):
        self.add_editor("untitled.py", "# %%\n", None)

    def open_script(self):
        filename, _ = QFileDialog.getOpenFileName(self, "Open Python script", "", "Python (*.py);;All files (*)")
        if filename:
            try:
                path = Path(filename)
                self.add_editor(path.name, path.read_text(encoding="utf-8"), path)
            except OSError as error:
                self.problem(error)

    def save_script(self, edit=None):
        if not isinstance(edit, QPlainTextEdit):
            edit = self.editors.currentWidget()
        if edit is None:
            return False
        path = self._file_paths[edit]
        if path is None:
            filename, _ = QFileDialog.getSaveFileName(self, "Save Python script", "research.py", "Python (*.py)")
            if not filename:
                return False
            path = Path(filename)
        try:
            path.write_text(edit.toPlainText(), encoding="utf-8")
        except OSError as error:
            self.problem(error)
            return False
        self._file_paths[edit] = path
        self.editors.setTabText(self.editors.indexOf(edit), path.name)
        edit.document().setModified(False)
        return True

    def confirm_script(self, edit):
        if not edit.document().isModified():
            return True
        answer = QMessageBox.question(self, "Unsaved script", "Save changes to this script?",
                                      QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        return answer == QMessageBox.Discard or (answer == QMessageBox.Save and self.save_script(edit))

    def close_tab(self, index):
        edit = self.editors.widget(index)
        if self.confirm_script(edit):
            self.editors.removeTab(index)
            self._file_paths.pop(edit, None)
            edit.deleteLater()
            if not self.editors.count():
                self.new_script()

    def run_file(self):
        edit = self.editors.currentWidget()
        self.execute(edit.toPlainText(), self.editors.tabText(self.editors.currentIndex()).rstrip("*"))

    def run_cell(self):
        edit = self.editors.currentWidget()
        cursor = edit.textCursor()
        if cursor.hasSelection():
            code = cursor.selectedText().replace("\u2029", "\n")
            import textwrap
            code = textwrap.dedent(code)
        else:
            lines = edit.toPlainText().splitlines()
            position = cursor.blockNumber()
            markers = [i for i, line in enumerate(lines) if line.lstrip().startswith("# %%")]
            start = max((i for i in markers if i <= position), default=0)
            end = min((i for i in markers if i > position), default=len(lines))
            code = "\n".join(lines[start:end])
        self.execute(code, self.editors.tabText(self.editors.currentIndex()).rstrip("*"))

    def make_pipeline(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(10, 9, 10, 10)
        layout.addWidget(label("SOURCE FOR NEW RUN", "heading"))
        self.source_label = label("")
        layout.addWidget(self.source_label)
        self.source_button = button("Choose PDF…", self.choose_source)
        layout.addWidget(self.source_button)
        row = QHBoxLayout()
        row.addWidget(QLabel("Pages"))
        self.pages = QLineEdit("1-2")
        self.pages.setPlaceholderText("1-8,12")
        row.addWidget(self.pages)
        layout.addLayout(row)
        self.workspace_label = label("")
        layout.addWidget(self.workspace_label)
        self.workspace_button = button("Output folder…", self.choose_workspace)
        layout.addWidget(self.workspace_button)
        self.new_run_button = button("Create research run", self.create_run, True)
        layout.addWidget(self.new_run_button)
        self.reopen_button = button("Open existing run…", self.reopen_run)
        layout.addWidget(self.reopen_button)
        layout.addWidget(label("STAGES", "heading"))
        self.run_label = label("No active run")
        layout.addWidget(self.run_label)
        self.stage_buttons = {}
        self.stage_states = {}
        for i, stage in enumerate(STAGES, 1):
            self.stage_buttons[stage] = button(f"{i}. {STAGE_LABELS[stage]}",
                                               lambda _=False, s=stage: self.run_stage(s))
            layout.addWidget(self.stage_buttons[stage])
            self.stage_states[stage] = label("Pending")
            layout.addWidget(self.stage_states[stage])
        self.all_button = button("Run conversion", self.run_all, True)
        layout.addWidget(self.all_button)
        layout.addStretch(1)
        layout.addWidget(label("Each stage writes a reviewable revision. Reruns invalidate later stages, not files."))
        return widget

    def make_variables(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(6, 5, 6, 6)
        self.variable_table = QTableWidget(0, 4)
        self.variable_table.setHorizontalHeaderLabels(["Name", "Type", "Size", "Value"])
        self.variable_table.verticalHeader().hide()
        self.variable_table.setAlternatingRowColors(True)
        self.variable_table.verticalHeader().setDefaultSectionSize(25)
        self.variable_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.variable_table.setEditTriggers(QTableWidget.NoEditTriggers)
        header = self.variable_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.Stretch)
        self.variable_table.cellDoubleClicked.connect(self.inspect_variable)
        layout.addWidget(self.variable_table)
        layout.addWidget(label("Double-click a row to inspect its bounded value. Edit via console."))
        return widget

    def make_results(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(6, 5, 6, 6)
        self.result_tree = QTreeWidget()
        self.result_tree.setHeaderLabels(["Artifact", "Page"])
        self.result_tree.setRootIsDecorated(True)
        self.result_tree.header().setStretchLastSection(False)
        self.result_tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.result_tree.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.result_tree.currentItemChanged.connect(self.select_result)
        self.result_tree.setMinimumHeight(90)
        self.preview_tabs = QTabWidget()
        self.preview_image = QLabel("Select a source page, figure or equation")
        self.preview_image.setAlignment(Qt.AlignCenter)
        self.preview_image.setWordWrap(True)
        self.preview_image.setMinimumSize(150, 130)
        self.preview_image.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.preview_image.setStyleSheet("background: #111820;")
        self.preview_image.installEventFilter(self)
        self.preview_tabs.addTab(self.preview_image, "Visual preview")
        self.preview_text = editor_widget("Select a JSON artifact to inspect its contents.", True)
        self.preview_tabs.addTab(self.preview_text, "Data / metadata")
        split = QSplitter(Qt.Vertical)
        split.addWidget(self.result_tree)
        split.addWidget(self.preview_tabs)
        split.setSizes([175, 280])
        layout.addWidget(split, 1)
        self.preview_caption = label("Source-linked artifacts appear after each stage.")
        layout.addWidget(self.preview_caption)
        self.math_button = QPushButton("Math OCR / equation review ▾")
        self.math_menu = QMenu(self.math_button)
        self.math_menu.addAction("Recognize selected · PDF text", lambda: self.math_recognize("pdf"))
        self.math_menu.addAction("Recognize selected · pix2tex CPU", lambda: self.math_recognize("pix2tex"))
        self.math_menu.addAction("Recognize all pending · PDF text", lambda: self.math_recognize("pdf", True))
        self.math_menu.addSeparator()
        self.math_menu.addAction("Review / approve LaTeX…", self.math_review)
        self.math_menu.addAction("Reject LaTeX (keep crop)", self.math_reject)
        self.math_menu.addAction("Add equation crop from selected page…", self.math_crop)
        self.math_menu.addAction("Export reviewed equations to Markdown", self.math_export)
        self.math_menu.aboutToShow.connect(self.math_menu_state)
        self.math_button.setMenu(self.math_menu)
        self.math_button.setEnabled(False)
        layout.addWidget(self.math_button)
        return widget

    def math_asset(self, kind="Equation"):
        selected = self.result_tree.currentItem()
        asset = selected.data(0, Qt.UserRole+1) if selected else None
        return asset if asset and asset.get("kind") == kind else None

    def math_menu_state(self):
        equation, page = self.math_asset(), self.math_asset("Page")
        for action in self.math_menu.actions():
            name = action.text()
            if "selected" in name or name.startswith(("Review /", "Reject")):
                action.setEnabled(bool(page if name.startswith("Add equation") else equation))

    def math_recognize(self, backend, all_pending=False):
        asset = self.math_asset()
        if not all_pending and not asset:
            return
        path = None if all_pending else asset["path"]
        self.execute(f"run = ResearchRun({str(self.run_dir)!r})\n"
                     f"run.recognize_math({path!r}, backend={backend!r}, retry={not all_pending!r})",
                     "<math OCR>")

    def math_review(self):
        asset = self.math_asset()
        if not asset or self.busy:
            return
        try:
            from b2s_math_ocr import safe_latex
            run = ResearchRun(self.run_dir)
            item = run.math_reviews().get(asset["path"], {})
            from b2s_textbook_gui import enable_dialog_maximize
            dialog = enable_dialog_maximize(QDialog(self))
            dialog.setWindowTitle(f"Review equation · PDF p. {asset['page']}")
            dialog.resize(690, 450)
            layout = QVBoxLayout(dialog)
            image = QLabel()
            image.setAlignment(Qt.AlignCenter)
            image.setPixmap(QPixmap(str(self.run_dir / asset["path"])).scaled(
                640, 240, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            layout.addWidget(image)
            explanation = label("Compare every symbol with the source crop. Enter math-only LaTeX (no $ delimiters). "
                                "Approval affects new plans and Markdown; existing plans remain unchanged.")
            layout.addWidget(explanation)
            layout.addWidget(label(f"Status: {item.get('status', 'not recognized')} · "
                                   + item.get("error", "")))
            edit = editor_widget(item.get("latex", ""))
            layout.addWidget(edit)
            buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
            approve = buttons.addButton("Approve LaTeX", QDialogButtonBox.AcceptRole)
            layout.addWidget(buttons)
            buttons.rejected.connect(dialog.reject)
            def accept():
                try:
                    safe_latex(edit.toPlainText())
                except ValueError as error:
                    QMessageBox.warning(dialog, "Review LaTeX", str(error))
                    return
                dialog.accept()
            approve.clicked.connect(accept)
            if dialog.exec() == QDialog.Accepted:
                self.execute(f"run = ResearchRun({str(self.run_dir)!r})\n"
                             f"run.review_equation({asset['path']!r}, {edit.toPlainText()!r})",
                             "<approve equation>")
        except (OSError, ValueError, KeyError) as error:
            self.problem(error)

    def math_reject(self):
        asset = self.math_asset()
        if asset and QMessageBox.question(self, "Reject candidate",
                "Reject the LaTeX for this equation? The original crop will remain available.") == QMessageBox.Yes:
            self.execute(f"run = ResearchRun({str(self.run_dir)!r})\n"
                         f"run.review_equation({asset['path']!r}, approve=False)", "<reject equation>")

    def math_crop(self):
        asset = self.math_asset("Page")
        if not asset:
            return
        try:
            from b2s_pdf import document, engine
            image = QPixmap(str(self.run_dir / asset["path"]))
            screen = self.screen().availableGeometry()
            image = image.scaled(min(850, screen.width()-100), min(720, screen.height()-180),
                                 Qt.KeepAspectRatio, Qt.SmoothTransformation)
            if image.isNull():
                raise ValueError("Cannot display original page.")
            dialog = QDialog(self)
            dialog.setWindowTitle(f"Select equation · PDF p. {asset['page']}")
            layout = QVBoxLayout(dialog)
            layout.addWidget(label("Drag a rectangle around the entire equation. "
                                   "Adding a crop creates a new visuals revision; earlier files are kept."))
            selector = EquationSelector(image)
            layout.addWidget(selector, alignment=Qt.AlignCenter)
            buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
            add = buttons.addButton("Add crop", QDialogButtonBox.AcceptRole)
            layout.addWidget(buttons)
            buttons.rejected.connect(dialog.reject)
            def accept():
                if selector.selection.width() < 8 or selector.selection.height() < 8:
                    QMessageBox.warning(dialog, "Select region", "Drag a rectangle around the equation first.")
                else:
                    dialog.accept()
            add.clicked.connect(accept)
            if dialog.exec() != QDialog.Accepted:
                return
            rect = selector.selection
            run = ResearchRun(self.run_dir)
            with document(run.source_path) as doc:
                page = doc[asset["page"]-1]
                # Preview is rotated like the original PDF. Convert back to unrotated points.
                b = page.rect
                scaled = engine().Rect(b.x0+rect.left()*b.width/image.width(),
                    b.y0+rect.top()*b.height/image.height(),
                    b.x0+(rect.right()+1)*b.width/image.width(),
                    b.y0+(rect.bottom()+1)*b.height/image.height())
                box = list(scaled * page.derotation_matrix)
        except (OSError, ValueError, KeyError) as error:
            self.problem(error)
            return
        self.execute(f"run = ResearchRun({str(self.run_dir)!r})\n"
                     f"run.add_equation_crop({asset['page']!r}, {box!r})", "<manual equation crop>")

    def math_export(self):
        self.execute(f"run = ResearchRun({str(self.run_dir)!r})\nrun.math_markdown()", "<math Markdown>")

    def make_console(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(6, 5, 6, 6)
        self.console_output = editor_widget("", True)
        self.console_output.document().setMaximumBlockCount(5000)
        layout.addWidget(self.console_output, 1)
        line = QHBoxLayout()
        line.addWidget(QLabel(">>>"))
        self.command = CommandLine()
        self.command.setFont(QFont("DejaVu Sans Mono", 11))
        self.command.setPlaceholderText("Python expression or statement; Up / Down for history")
        self.command.returnPressed.connect(self.run_command)
        line.addWidget(self.command, 1)
        self.command_button = button("Execute", self.run_command)
        line.addWidget(self.command_button)
        line.addWidget(button("Clear", self.console_output.clear))
        layout.addLayout(line)
        return widget

    def problem(self, error):
        self.status.setText(str(error))
        self.append_console(f"\n{error}\n")

    def refresh_source(self):
        self.source_label.setText(self.source.name if self.source else "No PDF selected")
        self.source_label.setToolTip(str(self.source or ""))
        self.workspace_label.setText(self.workspace.name + " /")
        self.workspace_label.setToolTip(str(self.workspace))

    def choose_source(self):
        if not self.course_panel.saved_or_discard():
            return
        file, _ = QFileDialog.getOpenFileName(self, "Choose PDF textbook", str(self.source.parent if self.source else Path.home()), "PDF (*.pdf)")
        if file:
            self.source = Path(file)
            if hasattr(self,"course_panel"):
                self.course_panel.source=self.source
                self.course_panel.refresh()
            self.refresh_source()
            self.refresh_controls()
            if self.run_dir:
                self.status.setText("New source selected · active run is unchanged until Create research run")

    def choose_workspace(self):
        path = QFileDialog.getExistingDirectory(self, "Choose research output folder", str(self.workspace.parent))
        if path:
            self.workspace = Path(path)
            self.refresh_source()

    def create_run(self):
        if self.source is None:
            return
        # Hashing and PDF inspection happen inside the cancellable child process.
        self.execute(f"run = ResearchRun.create({str(self.source)!r}, {str(self.workspace)!r}, {self.pages.text()!r})\n"
                     "print(run.directory)", "<create run>", bind_run=True)

    def reopen_run(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open research run", str(self.workspace), "Research manifest (run.json)")
        if path:
            self.load_run(Path(path).parent)

    def load_run(self, folder):
        try:
            run = ResearchRun(folder)
            self.run_dir = run.directory
            self.source = run.source_path
            self.workspace = self.run_dir.parent
            self.pages.setText(",".join(map(str, run.manifest["pages"])))
            self.refresh_source()
            self.refresh_results()
            if self.ready and not self.busy:
                self.execute(f"run = ResearchRun({str(self.run_dir)!r})", "<open run>")
        except (OSError, ValueError, KeyError) as error:
            self.problem(error)

    def run_stage(self, stage):
        if self.run_dir:
            # Reopen from committed manifest, so each button is independently executable.
            names = {"extract": ("blocks_path", "blocks", "blocks"),
                     "visuals": ("visuals_path", "assets", "assets"),
                     "plan": ("plan_path", "slides", "slides")}
            call = f"run = ResearchRun({str(self.run_dir)!r})\n"
            if stage in names:
                artifact, variable, key = names[stage]
                call += f"{artifact} = run.{stage}()\n{variable} = read_json({artifact})[{key!r}]"
            elif stage == "export":
                call += "deck = run.export()\nprint(deck)"
            else:
                call += "preview_path = run.preview()"
            self.execute(call, f"<stage: {stage}>")

    def run_all(self):
        if self.run_dir:
            self.execute(f"run = ResearchRun({str(self.run_dir)!r})\n" + self.template().split("# %% Optional:")[0], "<run conversion>")

    def refresh_controls(self):
        active = self.ready and not self.busy
        for item in self._running_actions:
            item.setEnabled(active)
        self.stop_action.setEnabled(self.kernel_process.state() != QProcess.NotRunning)
        for widget in (self.command, self.command_button, self.source_button,
                       self.workspace_button, self.pages, self.reopen_button):
            widget.setEnabled(active)
        self.new_run_button.setEnabled(active and self.source is not None)
        self.all_button.setEnabled(active and self.run_dir is not None)
        stages = {}
        if self.run_dir:
            try:
                stages = read_json(self.run_dir / "run.json")["stages"]
            except (OSError, ValueError, KeyError):
                pass
        self.math_button.setEnabled(active and "visuals" in stages)
        for i, stage in enumerate(STAGES):
            allowed = self.run_dir is not None and (i == 0 or STAGES[i-1] in stages)
            self.stage_buttons[stage].setEnabled(active and allowed)
            self.stage_states[stage].setText(f"Complete · {stages[stage]['count']} item(s)" if stage in stages
                                             else "Ready" if allowed else "Pending")
            self.stage_states[stage].setStyleSheet("color: #79d4bf;" if stage in stages else "color: #a9b9c3;")
        if hasattr(self,"course_panel"):
            self.course_panel.controls()

    def start_kernel(self):
        self.ready = False
        self.busy = False
        self.buffer = b""
        self._bind_run = False
        env = QProcessEnvironment.systemEnvironment()
        for key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
            env.remove(key)
        env.insert("MPLBACKEND", "Agg")
        env.insert("PYTHONUNBUFFERED", "1")
        self.kernel_process.setProcessEnvironment(env)
        self.kernel_process.start(sys.executable, ["-u", "-m", "b2s_research_kernel"])
        self.refresh_controls()

    def append_console(self, text):
        self.console_output.moveCursor(QTextCursor.End)
        self.console_output.insertPlainText(text)
        self.console_output.ensureCursorVisible()

    def execute(self, code, filename="<console>", bind_run=False):
        if not self.ready or self.busy or not code.strip():
            return False
        self.busy = True
        self._bind_run = bind_run
        self.status.setText(f"Running {filename}…")
        self.append_console(f">>> {filename}\n" if filename != "<console>" else f">>> {code}\n")
        payload = {"code": code, "filename": filename, "bind_run": bind_run}
        self.kernel_process.write((json.dumps(payload) + "\n").encode("utf-8"))
        self.refresh_controls()
        return True

    def run_command(self):
        value = self.command.text()
        if self.execute(value):
            self.command.remember(value)
            self.command.clear()

    def inspect_variable(self, row, column):
        name = self.variable_table.item(row, 0).text()
        self.execute(f"import reprlib; print(reprlib.Repr().repr({name}))", "<inspect variable>")

    def set_variables(self, rows):
        self.variable_table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for j, key in enumerate(("name", "type", "size", "value")):
                item = QTableWidgetItem(row[key])
                item.setToolTip(row[key])
                self.variable_table.setItem(i, j, item)

    def read_kernel(self):
        self.buffer += bytes(self.kernel_process.readAllStandardOutput())
        while b"\n" in self.buffer:
            line, self.buffer = self.buffer.split(b"\n", 1)
            try:
                message = json.loads(line)
                event = message["event"]
            except (ValueError, KeyError, TypeError):
                self.append_console(line.decode("utf-8", errors="replace") + "\n")
                continue
            if event == "ready":
                self.ready = True
                self.status.setText("Python ready")
                self.append_console(f"Python {message['python']} · local research kernel\n"
                                    "Execute trusted Python; commands share state with the editor.\n")
                self.set_variables(message["variables"])
                self.refresh_controls()
                if self.run_dir:
                    self.execute(f"run = ResearchRun({str(self.run_dir)!r})", "<restore run>")
            elif event == "output":
                self.append_console(message["text"])
            elif event == "done":
                self.busy = False
                if self._bind_run and message["ok"] and message.get("run_dir"):
                    self.run_dir = Path(message["run_dir"])
                self._bind_run = False
                self.set_variables(message["variables"])
                self.status.setText("Python ready" if message["ok"] else "Python error · see console")
                self.refresh_results()
                self.refresh_controls()

    def kernel_errors(self):
        value = bytes(self.kernel_process.readAllStandardError()).decode("utf-8", "replace")
        self.append_console(value)

    def kernel_finished(self, *_):
        self.ready = False
        self.busy = False
        self.set_variables([])
        if not self.closing:
            self.status.setText("Kernel stopped · restart to continue; committed artifacts preserved")
            self.append_console("\nKernel stopped. In-memory variables cleared.\n")
            self.refresh_results()
            self.refresh_controls()

    def kernel_error(self, error):
        if error == QProcess.FailedToStart:
            self.ready = False
            self.busy = False
            self.problem(self.kernel_process.errorString())
            self.refresh_controls()

    def stop_kernel(self):
        if self.kernel_process.state() != QProcess.NotRunning:
            self.kernel_process.kill()

    def restart_kernel(self):
        if self.kernel_process.state() != QProcess.NotRunning:
            self.stop_kernel()
            if not self.kernel_process.waitForFinished(2000):
                self.problem("Could not stop the existing kernel.")
                return
        self.start_kernel()

    def refresh_results(self):
        if not self.run_dir:
            return
        self.run_label.setText(self.run_dir.name)
        self.run_label.setToolTip(str(self.run_dir))
        # Rebuild from committed stages and keep selection when still valid.
        selected = self.result_tree.currentItem()
        previous = selected.data(0, Qt.UserRole) if selected else None
        try:
            manifest = read_json(self.run_dir / "run.json")
            pages = ", ".join(map(str, manifest["pages"][:8]))
            if len(manifest["pages"]) > 8:
                pages += ", …"
            self.run_label.setText(f"{self.run_dir.name}\n{Path(manifest['source']).name} · p. {pages}")
            self.result_tree.clear()
            for stage in STAGES:
                entry = manifest["stages"].get(stage)
                if not entry:
                    continue
                artifact = self.run_dir / entry["artifact"]
                top = QTreeWidgetItem(self.result_tree, [STAGE_LABELS[stage], ""])
                top.setData(0, Qt.UserRole, str(artifact))
                top.setExpanded(True)
                if stage in ("visuals", "preview"):
                    math_state = {}
                    if stage == "visuals" and (artifact.parent / "math.json").exists():
                        math_state = read_json(artifact.parent / "math.json").get("equations", {})
                    for asset in read_json(artifact)["assets"]:
                        item = QTreeWidgetItem(top, [asset["caption"] if asset["kind"] == "Slide" else f"{asset['kind']} · {asset['caption']}", str(asset["page"])])
                        item.setData(0, Qt.UserRole, str(self.run_dir / asset["path"]))
                        if asset["kind"] == "Equation":
                            record = math_state.get(asset["path"], {})
                            item.setText(0, item.text(0) + " [" + record.get("status", "not recognized") + "]")
                            asset = {**asset, "math_review": record}
                        item.setData(0, Qt.UserRole+1, asset)
                    if stage == "visuals" and (artifact.parent / "equations.md").exists():
                        child = QTreeWidgetItem(top, ["Reviewed equations · Markdown", ""])
                        child.setData(0, Qt.UserRole, str(artifact.parent / "equations.md"))
                if stage == "export":
                    child = QTreeWidgetItem(top, ["lecture.pptx", ""])
                    child.setData(0, Qt.UserRole, str(artifact))
                    report = QTreeWidgetItem(top, ["Export report", ""])
                    report.setData(0, Qt.UserRole, str(artifact.parent / "report.json"))
                if stage == "preview":
                    pdf = QTreeWidgetItem(top, ["Rendered PDF", ""])
                    pdf.setData(0, Qt.UserRole, str(self.run_dir / read_json(artifact)["pdf"]))
                if previous and str(artifact) == previous:
                    self.result_tree.setCurrentItem(top)
                for idx in range(top.childCount()):
                    child = top.child(idx)
                    if child.data(0, Qt.UserRole) == previous:
                        self.result_tree.setCurrentItem(child)
            if self.result_tree.currentItem() is None and self.result_tree.topLevelItemCount():
                self.result_tree.setCurrentItem(self.result_tree.topLevelItem(self.result_tree.topLevelItemCount()-1))
        except (OSError, ValueError, KeyError) as error:
            self.problem(error)
        self.refresh_controls()

    def select_result(self, item, previous=None):
        if item is None:
            self._image = None
            self.preview_image.clear()
            self.preview_image.setText("Select a current visual artifact")
            self.preview_text.clear()
            self.preview_caption.setText("No selection")
            return
        path = item.data(0, Qt.UserRole)
        if path:
            self.preview(Path(path), item.data(0, Qt.UserRole+1))

    def choose_preview(self):
        file, _ = QFileDialog.getOpenFileName(self, "Preview local file", str(self.run_dir or self.workspace),
                                              "Preview files (*.png *.jpg *.jpeg *.json *.txt *.py *.pptx *.pdf);;All files (*)")
        if file:
            self.preview(Path(file))

    def preview(self, path, metadata=None):
        self._image = None
        self.preview_image.clear()
        self.preview_image.setText("Choose a PNG or JPEG to inspect a visual")
        self.preview_caption.setText(path.name)
        self.preview_caption.setToolTip(str(path))
        try:
            if path.suffix.lower() in (".png", ".jpeg", ".jpg"):
                self._image = QPixmap(str(path))
                if self._image.isNull():
                    raise ValueError("Cannot read image")
                self.preview_tabs.setCurrentIndex(0)
                self.scale_image()
                self.preview_text.setPlainText(json.dumps(metadata or {"file": str(path)}, indent=2, ensure_ascii=False))
                if metadata:
                    self.preview_caption.setText(metadata["caption"] if metadata["kind"] == "Slide" else
                                                 f"{metadata['kind']} · PDF p. {metadata['page']} · {metadata['caption']}")
            elif path.suffix.lower() in (".json", ".txt", ".py", ".md"):
                with path.open("r", encoding="utf-8") as fp:
                    contents = fp.read(250_001)
                self.preview_text.setPlainText(contents[:250_000] + ("\n… preview truncated" if len(contents)>250_000 else ""))
                self.preview_tabs.setCurrentIndex(1)
            else:
                self.preview_text.setPlainText(f"Saved file:\n{path}\n\nOpen with your preferred external application.")
                self.preview_tabs.setCurrentIndex(1)
        except (OSError, ValueError) as error:
            self.problem(error)

    def scale_image(self):
        if self._image is not None and not self._image.isNull():
            size = self.preview_image.size() - QSize(12, 12)
            self.preview_image.setPixmap(self._image.scaled(size, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def eventFilter(self, watched, event):
        if watched is getattr(self, "preview_image", None) and event.type() == QEvent.Resize:
            QTimer.singleShot(0, self.scale_image)
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.scale_image()

    def finish_close_after_pause(self):
        if not self.course_panel.is_busy():
            self._close_timer.stop()
            self.close()

    def closeEvent(self, event):
        queue=getattr(self.course_panel,"video_queue",None)
        if queue and queue.proc:
            self.problem("Stop or finish the video queue before closing Book2Slides.")
            event.ignore()
            return
        if self.course_panel.is_busy():
            production=self.course_panel.production
            if self.confirm_on_close and production and production.proc and production.task:
                if not self._close_after_pause:
                    answer=QMessageBox.question(self,"Close Book2Slides?",
                        "Are you sure you want to close the app?\n\n"
                        "Finish the current AI request, save its result, pause generation and close? "
                        "No further requests will start. Reopen this project to review and resume.",
                        QMessageBox.Yes|QMessageBox.No,QMessageBox.No)
                    if answer==QMessageBox.Yes:
                        self._close_after_pause=True
                        production.pause()
                        self._close_timer.start()
                event.ignore()
                return
            self.problem("Wait for local planning/export to finish or stop it before closing. Completed checkpoints are preserved.")
            event.ignore()
            return
        confirmed=self._close_after_pause
        self._close_after_pause=False
        self._close_timer.stop()
        if self.confirm_on_close and not confirmed:
            if QMessageBox.question(self,"Close Book2Slides?",
                    "Are you sure you want to close the app?\n\n"
                    "Saved lecture checkpoints and exports remain available. Reopen the project to resume.",
                    QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
                event.ignore()
                return
        if not self.course_panel.saved_or_discard():
            event.ignore()
            return
        if getattr(self,"professional",None):
            markdown=self.professional.markdown
            if markdown.running():
                self.problem("Wait for the Markdown build before closing this window.")
                event.ignore()
                return
            if not markdown.confirm():
                event.ignore()
                return
        for index in range(self.editors.count()):
            if not self.confirm_script(self.editors.widget(index)):
                event.ignore()
                return
        self.closing = True
        if self.kernel_process.state() != QProcess.NotRunning:
            self.stop_kernel()
            self.kernel_process.waitForFinished(2000)
        super().closeEvent(event)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf", type=Path)
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--run", type=Path)
    parser.add_argument("--course",type=Path,help="Open a textbook studio project directory")
    args = parser.parse_args()
    app = QApplication(sys.argv[:1])
    from b2s_developer import DeveloperWorkspace
    window = DeveloperWorkspace(source=args.pdf, workspace=args.workspace)
    if args.run:
        window.load_run(args.run)
        window.workspace_tabs.setCurrentWidget(window.editors)
        window.pipeline_dock.raise_()
    if args.course:
        path=args.course
        if path.is_dir():
            path=path/("textbook.json" if (path/"textbook.json").is_file() else "project.b2s")
        window.course_panel.open_project_path(path)
    window.show()
    window.restore_keys()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
