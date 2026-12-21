"""Research workspace and read-only Colab diagnostics (CLI unchanged)."""
import argparse
import codecs
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import shlex
import shutil
import sys
from zipfile import BadZipFile

from PySide6.QtCore import Qt, QProcess
from PySide6.QtGui import QIcon, QTextCursor
from PySide6.QtWidgets import (QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QMenu,
                               QPlainTextEdit, QPushButton, QSplitter, QVBoxLayout, QWidget)

import b2s_colab as colab
from b2s_pdf import document
from b2s_research_gui import ResearchWindow


def environment():
    lines = [f"Python {sys.version.split()[0]}", f"Executable  {sys.executable}",
             f"Environment  {sys.prefix}"]
    for name in ("book2slides", "PySide6-Essentials", "PyMuPDF", "matplotlib", "kokoro-onnx"):
        try:
            installed = version(name)
        except PackageNotFoundError:
            installed = "not installed"
        lines.append(f"{name}  {installed}")
    for command in ("ffmpeg", "ffprobe"):
        lines.append(f"{command}  {shutil.which(command) or 'not found'}")
    return "\n".join(lines)


def check_archive(archive, pdf):
    print(f"ZIP  {archive.name}\nPDF  {pdf.name}")
    print("Checking ZIP structure and matching the PDF fingerprint…")
    manifest = colab.inspect_archive(archive, pdf, allow_missing=True)
    with document(pdf) as source:
        if manifest["last_page"] > len(source):
            raise ValueError("The ZIP page range extends beyond the PDF.")
    print(f"PDF matched. Converter  {manifest['backend']} · "
          f"PDF pages {manifest['first_page']}–{manifest['last_page']}")
    print("Checking page coverage, extracted text, and equation syntax…")
    report = colab.quality(manifest)
    print(f"Pages in ZIP  {report['pages']}/{report['expected']}")
    for key, title in (("missing", "Missing pages"), ("blank", "Pages with empty extracted text"),
                       ("boundary_warnings", "Page boundary warnings")):
        print(f"{title}  {', '.join(map(str, report[key])) or 'none'}")
    print(f"Equations  {report['equations']} · {len(report['invalid'])} invalid · "
          f"{report['review']} flagged for review")
    for problem in report["invalid"]:
        print(f"  PDF page {problem['page']} · {problem['id']} · {problem['error']}")
    print("Quality gate  READY" if report["ready"] else
          "Quality gate  BLOCKED · open the ZIP in Import Colab results to resolve the findings.")
    return 0 if report["ready"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("pdf", type=Path)
    args = parser.parse_args()
    try:
        return check_archive(args.archive, args.pdf)
    except (OSError, ValueError, BadZipFile, KeyError, TypeError, AttributeError, RuntimeError) as exc:
        print(f"Cannot check results · {exc}", file=sys.stderr)
        return 2



class ColabDiagnostics(QDialog):
    def __init__(self, studio):
        super().__init__(studio)
        self.studio = studio
        self.setWindowTitle("Book2Slides · Developer Workspace")
        self.setObjectName("base")
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.resize(1080, 680)
        self.archive = getattr(studio, "last_colab_archive", None)
        source = getattr(studio, "data", {}).get("source") or getattr(studio, "source", None)
        self.pdf = getattr(studio, "last_colab_pdf", None)
        if self.pdf is None and source and Path(source).suffix.lower() == ".pdf":
            self.pdf = Path(source)
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.read_output)
        self.process.finished.connect(self.check_finished)
        self.process.errorOccurred.connect(self.process_error)
        self.stopped = False

        layout = QVBoxLayout(self)
        title = QLabel("Developer Workspace")
        title.setObjectName("heading")
        layout.addWidget(title)
        files = QFormLayout()
        self.archive_picker = QPushButton()
        self.archive_picker.clicked.connect(self.choose_archive)
        files.addRow("Colab results ZIP", self.archive_picker)
        self.pdf_picker = QPushButton()
        self.pdf_picker.clicked.connect(self.choose_pdf)
        files.addRow("Original PDF", self.pdf_picker)
        layout.addLayout(files)

        splitter = QSplitter()
        self.console = self.add_pane(splitter, "Live output",
                                     "Choose a ZIP and its original PDF, then run the check.")
        self.console.document().setMaximumBlockCount(10000)
        self.add_pane(splitter, "Python environment", environment())
        splitter.setSizes([720, 340])
        layout.addWidget(splitter, 1)

        actions = QHBoxLayout()
        self.status = QLabel()
        actions.addWidget(self.status, 1)
        self.stop_button = QPushButton("Stop")
        self.stop_button.clicked.connect(self.stop)
        actions.addWidget(self.stop_button)
        self.run_button = QPushButton("Check Colab ZIP")
        self.run_button.setObjectName("main")
        self.run_button.clicked.connect(self.run)
        actions.addWidget(self.run_button)
        layout.addLayout(actions)
        self.refresh_controls()

    @staticmethod
    def add_pane(splitter, title, contents):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.addWidget(QLabel(title))
        view = QPlainTextEdit(contents)
        view.setReadOnly(True)
        view.setStyleSheet("font-family: monospace;")
        layout.addWidget(view)
        splitter.addWidget(panel)
        return view

    def refresh_controls(self, running=False):
        for picker, path, placeholder in (
                (self.archive_picker, self.archive, "Choose ZIP…"),
                (self.pdf_picker, self.pdf, "Choose PDF…")):
            picker.setText(path.name if path else placeholder)
            picker.setToolTip(str(path) if path else "")
            picker.setEnabled(not running)
        self.run_button.setEnabled(not running and bool(self.archive and self.pdf))
        self.stop_button.setEnabled(running)

    def choose_archive(self):
        selected, _ = QFileDialog.getOpenFileName(
            self, "Open downloaded Colab results", str(self.studio.last_directory("colab_results")),
            "Colab results (*.zip)")
        if selected:
            self.archive = self.studio.last_colab_archive = Path(selected)
            self.studio.remember_directory("colab_results", self.archive.parent)
            self.refresh_controls()

    def choose_pdf(self):
        selected, _ = QFileDialog.getOpenFileName(
            self, "Choose the original PDF", str(self.studio.last_directory("source")),
            "PDF (*.pdf)")
        if selected:
            self.pdf = self.studio.last_colab_pdf = Path(selected)
            self.studio.remember_directory("source", self.pdf.parent)
            self.refresh_controls()

    def run(self):
        from b2s_gui import cloud_environment

        if not self.archive or not self.pdf or self.process.state() != QProcess.NotRunning:
            return
        args = ["-u", "-m", "b2s_developer", str(self.archive.resolve()), str(self.pdf.resolve())]
        self.console.setPlainText(shlex.join([sys.executable, *args]) + "\n\n")
        self.decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self.stopped = False
        self.status.setText("Checking…")
        self.refresh_controls(running=True)
        cloud_environment(self.process, self.studio, None)
        self.process.start(sys.executable, args)

    def append_output(self, text):
        self.console.moveCursor(QTextCursor.End)
        self.console.insertPlainText(text)
        self.console.ensureCursorVisible()

    def read_output(self):
        self.append_output(self.decoder.decode(bytes(self.process.readAllStandardOutput())))

    def check_finished(self, exit_code, exit_status):
        self.read_output()
        self.append_output(self.decoder.decode(b"", final=True))
        if self.stopped:
            summary = "Check stopped"
        elif exit_status != QProcess.NormalExit:
            summary = "Check process ended unexpectedly"
        else:
            summary = {0: "Check passed", 1: "Review needed", 2: "Check failed"}.get(exit_code, "Check failed")
            summary += f" · exit {exit_code}"
        self.status.setText(summary)
        self.append_output(f"\n{summary}\n")
        self.refresh_controls()

    def process_error(self, error):
        if error == QProcess.FailedToStart:
            self.status.setText("Unable to start Python")
            self.append_output(self.process.errorString())
            self.refresh_controls()

    def stop(self):
        self.stopped = True
        self.process.kill()

    def closeEvent(self, event):
        if self.process.state() != QProcess.NotRunning:
            self.stop()
            self.process.waitForFinished(2000)
        super().closeEvent(event)


class DeveloperWorkspace(ResearchWindow):
    """Default standalone desktop, with an optional parent for legacy callers."""

    def __init__(self, studio=None, *, source=None, workspace=None):
        if studio is not None:
            diagnostics = ColabDiagnostics(studio)
            source = source or diagnostics.pdf
            workspace = workspace or studio.last_directory(
                "research_output", Path.home() / "Book2Slides" / "Research")
        else:
            diagnostics = ColabDiagnostics
            from PySide6.QtCore import QSettings
            settings = QSettings("Book2Slides", "Book2Slides")
            previous = settings.value("directories/research_output", "", type=str)
            workspace = workspace or (Path(previous) if previous and Path(previous).is_dir()
                                      else Path.home() / "Book2Slides" / "Research")
        super().__init__(studio, source=source, workspace=workspace, diagnostics=diagnostics)
        if studio is not None:
            self.diagnostics = diagnostics
        self.studio = studio if studio is not None else self
        # Preserve the previous diagnostic API for integrations and regression tests.
        self.run_button = self.diagnostics.run_button
        self.process = self.diagnostics.process
        self.console = self.diagnostics.console
        from b2s_gui import logo
        self.setWindowIcon(QIcon(logo()))
        if studio is None:
            self.confirm_on_close=True
            self.add_desktop_actions()

    def add_desktop_actions(self):
        from b2s_connection import OPENAI
        from b2s_claude import KEY
        opening = self.file_menu.actions()[0]
        self.file_menu.insertAction(opening,
            self.action(self.file_menu, "Choose textbook…", self.choose_course_source, toolbar=False))
        self.file_menu.insertAction(opening,
            self.action(self.file_menu, "Open project…", self.open_course, toolbar=False))
        self.recent_menu = QMenu("Recent projects", self.file_menu)
        self.file_menu.insertMenu(opening, self.recent_menu)
        self.recent_menu.aboutToShow.connect(self.refresh_recent_courses)
        self.file_menu.insertSeparator(opening)
        settings = next(action.menu() for action in self.menuBar().actions()
                        if action.text() == "&Settings")
        settings.addSeparator()
        settings.addAction("Claude API…", lambda: self.configure_api(KEY))
        settings.addAction("OpenAI API…", lambda: self.configure_api(OPENAI))

    def choose_course_source(self):
        if self.course_panel.is_busy():
            return
        self.professional.set_mode("planning")
        if self.professional.mode == "planning":
            self.course_panel.choose_source()

    def open_course(self):
        if self.course_panel.is_busy():
            return
        self.professional.set_mode("planning")
        if self.professional.mode == "planning":
            self.course_panel.open_project()

    def recent_courses(self):
        paths = self.session_settings.value("textbook_projects/recent", [], type=list)
        return [Path(path) for path in paths if isinstance(path, str) and path]

    def remember_course(self, root):
        root = Path(root).resolve()
        recent = [root] + [path for path in self.recent_courses() if path != root]
        self.session_settings.setValue("textbook_projects/recent", [str(path) for path in recent[:10]])

    def recent_legacy_projects(self):
        paths=self.session_settings.value("projects/recent",[],type=list)
        return list(dict.fromkeys(Path(p) for p in paths if isinstance(p,str) and Path(p).name=="project.b2s"))

    def remember_legacy_project(self,path):
        path=Path(path).resolve()
        items=[path]+[p for p in self.recent_legacy_projects() if p!=path]
        self.session_settings.setValue("projects/recent",[str(p) for p in items[:10]])

    def refresh_recent_courses(self):
        self.recent_menu.clear()
        for root in self.recent_courses():
            action = self.recent_menu.addAction(str(root).replace("&", "&&"))
            action.setEnabled((root / "textbook.json").is_file())
            action.triggered.connect(lambda checked=False, path=root: self.reopen_course(path))
        legacy=self.recent_legacy_projects()
        if legacy and not self.recent_menu.isEmpty():
            self.recent_menu.addSeparator()
        for path in legacy:
            action=self.recent_menu.addAction(str(path.parent).replace("&","&&")+" (older project)")
            action.setEnabled(path.is_file())
            action.triggered.connect(lambda checked=False, project=path:self.course_panel.open_project_path(project))
        if self.recent_menu.isEmpty():
            self.recent_menu.addAction("No recent projects").setEnabled(False)

    def reopen_course(self, root):
        panel = self.course_panel
        if panel.is_busy() or not panel.saved_or_discard():
            return
        try:
            self.professional.set_mode("planning")
            if self.professional.mode == "planning":
                panel.load(root)
        except (OSError, ValueError, KeyError, TypeError) as error:
            panel.problem(error)

    def closeEvent(self, event):
        super().closeEvent(event)
        if event.isAccepted():
            self.diagnostics.close()
            self.studio.remember_directory("research_output", self.workspace)


if __name__ == "__main__":
    sys.exit(main())
