"""Book-mode course planner and embedded production inside the Research Workspace."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time

from PySide6.QtCore import QProcess, QProcessEnvironment, QTimer, QUrl, Qt
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QHeaderView, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox, QPlainTextEdit, QPushButton,
    QSpinBox, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from b2s_textbook import LegacyProject, TextbookProject, compress_pages
from b2s_theme import Design, THEMES
from b2s_lesson import DENSITIES, DEFAULT_DENSITY


def label(text="", heading=False):
    w=QLabel()
    w.setTextFormat(Qt.PlainText)
    w.setText(text)
    w.setWordWrap(True)
    if heading:
        w.setObjectName("heading")
    return w


def button(text, callback, primary=False):
    value=QPushButton(text)
    value.clicked.connect(callback)
    if primary:
        value.setObjectName("primary")
    return value


def toggle_dialog_maximize(dialog):
    if dialog.isMaximized():dialog.showNormal()
    else:dialog.showMaximized()


def enable_dialog_maximize(dialog):
    """Native title-bar maximize/restore, plus an F11 fallback for window managers."""
    dialog.setWindowFlags(dialog.windowFlags() | Qt.WindowSystemMenuHint |
                          Qt.WindowMaximizeButtonHint | Qt.WindowCloseButtonHint)
    dialog.setSizeGripEnabled(True)
    shortcut=QShortcut(QKeySequence("F11"),dialog)
    shortcut.setContext(Qt.WindowShortcut)
    shortcut.activated.connect(lambda:toggle_dialog_maximize(dialog))
    return dialog


def memory_mib(pids):
    """Linux current RSS for this process and listed direct workers; not whole-system usage."""
    total=0
    for pid in set(int(p) for p in pids if p):
        try:
            for line in Path(f"/proc/{pid}/status").read_text().splitlines():
                if line.startswith("VmRSS:"):
                    total+=int(line.split()[1])
                    break
        except (OSError, ValueError):
            continue
    return total/1024 if total else None



class LegacyProjectDialog(QDialog):
    """Inspect saved old-format project data inside the Developer Workspace."""
    def __init__(self, parent, project):
        super().__init__(parent)
        enable_dialog_maximize(self)
        self.project=project
        self.setWindowTitle("Saved Book2Slides project")
        self.resize(900,620)
        layout=QVBoxLayout(self)
        layout.addWidget(label(str(project.data.get("name") or project.root.name), True))
        stages={1:"Outline saved",2:"Approved outline",3:"Generated / review",4:"Exported"}
        layout.addWidget(label(stages[project.data["stage"]]+" · Original project is read-only"))
        layout.addWidget(label("Original source: "+str(project.source)+
                               ("" if project.source.exists() else " (unavailable; saved files still accessible)")))
        layout.addWidget(label("Open with the Developer Workspace. Saved slides, notes, approvals and exports remain in the original folder. Create an editable copy only for a compatible outline; the original is never changed."))
        row=QHBoxLayout()
        self.files=QListWidget()
        self.preview=QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.paths=list(project.artifacts())
        for path in self.paths:self.files.addItem(str(path.relative_to(project.root)))
        self.files.currentRowChanged.connect(self.select)
        row.addWidget(self.files,2);row.addWidget(self.preview,3)
        layout.addLayout(row,1)
        controls=QHBoxLayout()
        controls.addWidget(button("Open original folder",lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(project.root)))))
        self.open_file=button("Open saved PDF / PPTX",self.open_selected)
        controls.addWidget(self.open_file)
        controls.addStretch()
        self.copy=button("Create editable copy…",self.accept,True)
        self.copy.setEnabled(project.can_copy())
        self.copy.setToolTip("Copy compatible outline and six-agent checkpoints into a new project; older direct-draft slides remain in the original. Close other Book2Slides instances first.")
        controls.addWidget(self.copy)
        controls.addWidget(button("Close",self.reject))
        layout.addLayout(controls)
        self.files.setCurrentRow(0)
        self.select(self.files.currentRow())

    def select(self,index):
        path=self.paths[index] if 0<=index<len(self.paths) else None
        self.open_file.setEnabled(bool(path and path.suffix.lower() in (".pdf",".pptx")))
        if not path:return
        # Never render saved HTML or follow external paths/scripts automatically.
        if path.suffix.lower() in (".json",".b2s",".md",".markdown",".txt",".tex",".csv",".srt",".vtt"):
            try:
                if path.is_symlink() or not path.resolve().is_relative_to(self.project.root):
                    raise ValueError("File path changed.")
                with path.open("rb") as stream:data=stream.read(131073)
                self.preview.setPlainText(data[:131072].decode("utf-8",errors="replace")+
                                          ("\n\n[Preview limited to 128 KB]" if len(data)>131072 else ""))
            except (OSError,ValueError) as exc:self.preview.setPlainText(str(exc))
        else:self.preview.setPlainText(str(path.relative_to(self.project.root))+"\n\nSaved file. Open the original folder or select a PDF / PPTX.")

    def open_selected(self):
        i=self.files.currentRow()
        if 0<=i<len(self.paths):
            path=self.paths[i]
            if (path.suffix.lower() in (".pdf",".pptx") and not path.is_symlink()
                    and path.is_file() and path.resolve().is_relative_to(self.project.root)):
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


class CoursePanel(QWidget):
    """Owns a new course directory instead of mutating the legacy Studio project."""

    def __init__(self, window, source=None):
        super().__init__(window)
        self.window=window
        self.source=Path(source) if source else None
        self._selected_pdf=None
        self.project=None
        self.production=None
        self.worker=None
        self.output=b""
        self.worker_reply=None
        self.selected=1
        self.stage=1  # Host API compatibility for existing Agent Studio.
        self.provider=None
        self.studio=window.parentWidget() or window
        from b2s_connection import PROVIDERS
        self.keys=getattr(self.studio,"keys",None)
        if self.keys is None:
            self.keys={key:os.environ.get(key,"").strip() for key in PROVIDERS}
        self.tabs=QTabWidget()
        main=QVBoxLayout(self)
        main.setContentsMargins(0,0,0,0)
        main.addWidget(self.tabs)
        self.editor=QWidget()
        self.tabs.addTab(self.editor,"Course outline")
        from b2s_sample_library_gui import SampleLibrary
        self.sample_library=SampleLibrary(self)
        self.tabs.addTab(self.sample_library,"Sample Library")
        self.navigator=self.make_navigator()
        self.make_editor()
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.monitor)
        self.timer.start(1000)
        self.refresh()

    @property
    def root(self):
        return self.project.root

    @property
    def data(self):
        return {"source":str(self.project.source)}

    def design(self):
        if self.project:
            try:
                from b2s_research_pipeline import read_json
                values=read_json(self.root/"slide-design.json")
                return Design(values["theme"],values["mode"],values.get("brand",""))
            except (ValueError,OSError,KeyError):
                pass
        return Design()

    def set_design(self,design):
        from b2s_research_pipeline import write_json
        write_json(self.root/"slide-design.json",dict(theme=design.theme,mode=design.mode,brand=design.brand))


    def design_text(self):
        d=self.design()
        return THEMES[d.theme].name+" / "+d.mode.title()

    def ensure_key(self, provider):
        if self.studio and hasattr(self.studio,"ensure_key"):
            return self.studio.ensure_key(provider)
        if not self.keys.get(provider):
            from b2s_connection import ConnectionDialog
            dialog=ConnectionDialog(self,provider,"",False,False)
            result=dialog.exec()
            if result and result!=2:
                self.keys[provider]=dialog.key.text().strip() or dialog.current
            dialog.current=""
            dialog.key.clear()
        return bool(self.keys.get(provider))

    def check_current(self):
        # Fail closed if another process edited the outline or the source PDF changed.
        fresh=TextbookProject(self.root)
        approved=fresh.approved()
        if self.production and approved!=self.production.course.plan:
            raise ValueError("The approved outline changed. Reopen production.")
        if fresh.manifest["pdf_sha256"]:
            from b2s_pdf import fingerprint
            if fingerprint(fresh.source)!=fresh.manifest["pdf_sha256"]:
                raise ValueError("The original PDF changed. Reimport before generating.")
        else:
            fresh.approved(True)

    def make_navigator(self):
        panel=QWidget()
        layout=QVBoxLayout(panel)
        layout.setContentsMargins(7,7,7,7)
        layout.addWidget(label("TEXTBOOK PROJECT",True))
        self.source_label=label()
        layout.addWidget(self.source_label)
        row=QHBoxLayout()
        self.source_btn=button("Choose textbook…",self.choose_source)
        self.open_btn=button("Open project…",self.open_project)
        row.addWidget(self.source_btn)
        row.addWidget(self.open_btn)
        layout.addLayout(row)
        self.folder_btn=button("Output folder…",self.choose_folder)
        layout.addWidget(self.folder_btn)
        self.pages=QLineEdit("all")
        self.pages.setPlaceholderText("all or 1-20,25")
        self.audience=QLineEdit("University students")
        form=QFormLayout()
        form.addRow("PDF pages",self.pages)
        form.addRow("Audience",self.audience)
        layout.addLayout(form)
        self.select_pdf_btn=button("Select PDF pages…",self.select_pdf_pages)
        self.select_pdf_btn.setToolTip("Browse the PDF in a separate window and choose pages for a new outline.")
        layout.addWidget(self.select_pdf_btn)
        self.create_btn=button("Build course outline",self.build,True)
        self.stop_btn=button("Cancel local task",self.cancel)
        layout.addWidget(self.create_btn)
        layout.addWidget(self.stop_btn)
        self.summary=label("No course open")
        layout.addWidget(self.summary)
        self.search=QLineEdit()
        self.search.setPlaceholderText("Search chapters, lectures, slides…")
        self.search.textChanged.connect(self.filter_tree)
        layout.addWidget(self.search)
        self.tree=QTreeWidget()
        self.tree.setHeaderLabels(["Chapter / lecture","Source"])
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0,QHeaderView.Stretch)
        self.tree.header().setSectionResizeMode(1,QHeaderView.ResizeToContents)
        self.tree.setUniformRowHeights(True)
        self.tree.currentItemChanged.connect(self.choose_item)
        layout.addWidget(self.tree,1)
        self.memory=label("Memory monitoring")
        layout.addWidget(self.memory)
        return panel

    def filter_tree(self,text):
        text=text.casefold().strip()
        def visit(item,matched=False):
            own=matched or not text or text in item.text(0).casefold() or text in item.text(1).casefold()
            children=[visit(item.child(i),own) for i in range(item.childCount())]
            visible=own or any(children)
            item.setHidden(not visible)
            if text and any(children):item.setExpanded(True)
            return visible
        for i in range(self.tree.topLevelItemCount()):visit(self.tree.topLevelItem(i))

    def make_editor(self):
        layout=QVBoxLayout(self.editor)
        layout.setContentsMargins(12,9,12,9)
        self.heading=label("Create a textbook course",True)
        layout.addWidget(self.heading)
        self.range_label=label("Local planning creates chapter and lecture units without sending any source to AI.")
        layout.addWidget(self.range_label)
        self.title=QLineEdit()
        self.objectives=QPlainTextEdit()
        self.objectives.setPlaceholderText("One learning objective per line")
        self.objectives.setMaximumHeight(82)
        self.prerequisites=QPlainTextEdit()
        self.prerequisites.setPlaceholderText("One prerequisite per line")
        self.prerequisites.setMaximumHeight(62)
        self.slides=QComboBox()
        self.slides.addItem("Automatic",0)
        for n in range(2,11):
            self.slides.addItem(str(n),n)
        self.density=QComboBox()
        for mode in DENSITIES:
            self.density.addItem(mode.title(),mode)
        self.density.setToolTip("Automatic slide target per bounded lecture: Concise 2–4, Balanced 3–6, Detailed 5–10. Explicit slide count takes precedence.")
        self.apply_density=button("Apply density to all lectures",self.set_course_density)
        self.minutes=QSpinBox()
        self.minutes.setRange(0,20)
        self.minutes.setSpecialValueText("Automatic")
        form=QFormLayout()
        form.addRow("Lecture title",self.title)
        form.addRow("Objectives",self.objectives)
        form.addRow("Prerequisites",self.prerequisites)
        form.addRow("Slide density",self.density)
        form.addRow("",self.apply_density)
        form.addRow("Slide target",self.slides)
        form.addRow("Minutes",self.minutes)
        layout.addLayout(form)
        row=QHBoxLayout()
        self.save_btn=button("Save lecture",self.save_edit,True)
        self.split_btn=button("Split lecture…",lambda:self.repartition(False))
        self.boundary_btn=button("Move boundary…",lambda:self.repartition(True))
        self.merge_btn=button("Merge next",self.merge)
        for w in (self.save_btn,self.split_btn,self.boundary_btn,self.merge_btn):
            row.addWidget(w)
        layout.addLayout(row)
        self.details=QPlainTextEdit()
        self.details.setReadOnly(True)
        layout.addWidget(self.details,1)
        row=QHBoxLayout()
        self.inspect_btn=button("Inspect PDF pages",self.inspect_research)
        self.approve_btn=button("Review and approve outline",self.approve,True)
        self.production_btn=button("Open production",self.open_production,True)
        for w in (self.inspect_btn,self.approve_btn,self.production_btn):
            row.addWidget(w)
        layout.addLayout(row)
        self.status=label("Select a textbook, then build its outline locally.")
        layout.addWidget(self.status)

    def is_busy(self):
        return self.worker is not None or bool(self.production and self.production.proc)

    def controls(self):
        idle=not self.is_busy()
        for w in (self.source_btn,self.open_btn,self.folder_btn,self.pages,self.audience):
            w.setEnabled(idle)
        self.select_pdf_btn.setEnabled(idle and self.source is not None and self.source.suffix.lower()==".pdf")
        self.create_btn.setEnabled(idle and self.source is not None)
        self.stop_btn.setVisible(self.worker is not None)
        self.tree.setEnabled(idle)
        active=idle and self.project is not None
        for w in (self.title,self.objectives,self.prerequisites,self.slides,self.minutes,self.density,self.apply_density,
                  self.save_btn,self.split_btn,self.boundary_btn,self.merge_btn,self.approve_btn):
            w.setEnabled(active)
        self.inspect_btn.setEnabled(active and self.project.source.suffix.lower()==".pdf" and self.window.ready and not self.window.busy)
        self.production_btn.setEnabled(active and self.approved_now)
        if active:
            join=self.project.can_join(self.selected)
            self.boundary_btn.setEnabled(join)
            self.merge_btn.setEnabled(join)
            self.split_btn.setEnabled(bool(self.project.boundary_choices(self.selected)))
        professional=getattr(self.window,"professional",None)
        if professional:professional.refresh_steps()

    def workflow_notice(self, number):
        professional=getattr(self.window,"professional",None)
        if professional:professional.workflow_notice(number)

    def problem(self,error):
        self.status.setText(str(error))
        self.window.status.setText(str(error))

    def use_sample_source(self,path):
        if self.is_busy() or not self.saved_or_discard():
            return False
        self.source=Path(path)
        self.pages.setText("all")
        self.window.remember_directory("source",self.source.parent)
        self.tabs.setCurrentWidget(self.editor)
        self.refresh()
        self.status.setText("Sample textbook selected. Choose pages, then build the course outline.")
        self.workflow_notice(2)
        return True

    def choose_source(self):
        if not self.saved_or_discard():
            return
        path,_=QFileDialog.getOpenFileName(self,"Choose textbook",str(self.source.parent if self.source else self.window.last_directory("source")),
                                            "Textbooks (*.pdf *.tex *.md *.markdown *.txt)")
        if path:
            if self.source!=Path(path):
                self.pages.setText("all")
                self._selected_pdf=None
            self.source=Path(path)
            self.window.remember_directory("source", self.source.parent)
            self.refresh()
            self.status.setText("Textbook selected. Set pages and audience, then build the course outline. "
                                "An existing open course is unchanged.")
            self.workflow_notice(2)

    def select_pdf_pages(self,viewer=None):
        """Apply a visual page selection to the pending form, never the saved project."""
        if self.is_busy() or not self.source or self.source.suffix.lower()!=".pdf":
            return
        from b2s_professional import open_pdf_preview, PDFViewer
        source=self.source
        try:
            stat=source.stat()
            signature=(stat.st_size,stat.st_mtime_ns)
            professional=getattr(self.window,"professional",None)
            if not isinstance(viewer,PDFViewer):
                viewer=professional.pdf if professional else None
            if viewer is not None and viewer.path==source and viewer._source_unchanged():
                result=open_pdf_preview(self,source,viewer.page.value(),viewer.regions,viewer.scope.text(),
                                        viewer.search.text(),viewer.zoom.currentIndex(),selection=self.pages.text())
            else:
                result=open_pdf_preview(self,source,selection=self.pages.text())
            if result is None:return
            stat=source.stat()
            if self.source!=source or self.is_busy() or (stat.st_size,stat.st_mtime_ns)!=signature:
                raise ValueError("The source changed. Open the PDF viewer again before selecting pages.")
            self._selected_pdf=(source,signature)
            self.pages.setText(result)
            self.status.setText("Selected PDF pages "+result+". Build course outline to use them. Existing project files are unchanged.")
            if professional:
                professional.step_focus=2
                professional.refresh_steps()
        except (OSError,ValueError,RuntimeError) as exc:
            self.problem(exc)

    def choose_folder(self):
        if not self.saved_or_discard():
            return
        path=QFileDialog.getExistingDirectory(self,"Textbook project output",str(self.window.workspace))
        if path:
            self.window.workspace=Path(path)
            self.window.remember_directory("research_output",self.window.workspace)
            self.window.refresh_source()
            self.refresh()

    def open_project(self):
        if self.is_busy():
            return
        path,_=QFileDialog.getOpenFileName(self,"Open Book2Slides project",str(self.window.workspace),
                                            "Book2Slides projects (textbook.json project.b2s)")
        if path:
            self.open_project_path(Path(path))

    def open_project_path(self,path):
        """Route both file formats into the one workspace, never a second wizard."""
        if self.is_busy() or not self.saved_or_discard():
            return
        path=Path(path)
        try:
            if path.name=="textbook.json":
                self.load(path.parent)
            elif path.name=="project.b2s":
                legacy=LegacyProject(path)
                if hasattr(self.window,"remember_legacy_project"):
                    self.window.remember_legacy_project(legacy.path)
                dialog=LegacyProjectDialog(self,legacy)
                if dialog.exec():
                    output=QFileDialog.getExistingDirectory(self,"Choose a separate editable-copy folder",str(self.window.workspace))
                    if output and QMessageBox.question(self,"Create editable copy",
                            "Close any other Book2Slides instances first. Create a separate course using the saved compatible outline and any matching six-agent checkpoints? Older direct-draft slides and exports stay in the original folder and will not count as completed agents.")==QMessageBox.Yes:
                        self.start_worker(["import-legacy",str(legacy.path),output],
                                          "Opened editable copy; original project preserved.",self.load)
            else:
                raise ValueError("Choose textbook.json or project.b2s.")
        except (ValueError,OSError,KeyError,TypeError,RuntimeError) as error:
            self.problem(error)

    def build(self):
        if not self.source or self.is_busy() or not self.saved_or_discard():
            return
        if self.project and QMessageBox.question(self,"Create a separate course",
            "Start a new project folder? The open project and its results will be kept.")!=QMessageBox.Yes:
            return
        if self._selected_pdf:
            source,signature=self._selected_pdf
            try:
                stat=source.stat()
                if source!=self.source or (stat.st_size,stat.st_mtime_ns)!=signature:
                    raise ValueError("The selected PDF changed. Choose its pages again before building.")
            except (OSError,ValueError) as error:
                self.problem(error);return
        args=["create",str(self.source),str(self.window.workspace),"--pages",self.pages.text(),
              "--audience",self.audience.text()]
        if self.window.run_dir:
            args+=["--research",str(self.window.run_dir)]
        self.start_worker(args,"Created textbook outline",self.after_build)

    def after_build(self,root):
        self.load(root)
        self.workflow_notice(3)

    def start_worker(self,args,summary,callback):
        if self.is_busy():
            return
        professional=getattr(self.window,"professional",None)
        if professional:professional.dismiss_guide()
        self.worker_reply=None
        self.output=b""
        p=QProcess(self)
        self.worker=p
        env=QProcessEnvironment.systemEnvironment()
        for key in ("OPENAI_API_KEY","ANTHROPIC_API_KEY","GEMINI_API_KEY","GOOGLE_API_KEY"):
            env.remove(key)
        p.setProcessEnvironment(env)
        self.started=time.monotonic()
        self.worker_summary=summary
        self.worker_callback=callback
        p.readyReadStandardOutput.connect(lambda:self.read_worker(p))
        p.readyReadStandardError.connect(lambda:p.readAllStandardError())
        p.finished.connect(lambda code,status:self.finished(p,code))
        p.errorOccurred.connect(lambda error:self.finished(p,-1) if error==QProcess.FailedToStart else None)
        self.status.setText("Starting local textbook task…")
        p.start(sys.executable,["-u","-m","b2s_textbook",*args])
        self.controls()

    def read_worker(self,p):
        self.output+=bytes(p.readAllStandardOutput())
        while b"\n" in self.output:
            line,self.output=self.output.split(b"\n",1)
            try:
                value=json.loads(line)
            except (ValueError,TypeError):
                continue
            if "status" in value:
                self.status.setText(value["status"])
            elif "ok" in value:
                self.worker_reply=value

    def finished(self,p,code):
        if self.worker!=p:
            return
        self.read_worker(p)
        reply=self.worker_reply
        self.worker=None
        p.deleteLater()
        try:
            if code==0 and reply and reply.get("ok"):
                self.worker_callback(Path(reply["root"]))
                self.status.setText(self.worker_summary)
            else:
                self.problem(reply.get("error","Local task cancelled or failed.") if reply else "Local task cancelled or failed.")
        except (ValueError,OSError,KeyError,TypeError,RuntimeError) as error:
            self.problem(error)
        self.controls()

    def cancel(self):
        if self.worker:
            self.worker.kill()
            self.status.setText("Cancelling local task…; committed files are preserved.")

    def remove_production(self):
        if self.production:
            if self.production.proc:
                raise ValueError("Pause or stop production before changing the outline.")
            widget=self.production
            self.production=None
            self.tabs.removeTab(self.tabs.indexOf(widget))
            widget.deleteLater()

    def load(self,root):
        project=TextbookProject(root)
        self.remove_production()
        self.project=project
        self.source=project.source
        self._selected_pdf=None
        self.window.workspace=project.root.parent
        self.window.refresh_source()
        self.pages.setText(compress_pages(project.manifest["pages"]) or "all")
        self.audience.setText(project.outline["audience"])
        self.selected=1
        self.refresh()
        self.tabs.setCurrentWidget(self.editor)
        self.status.setText("Saved project opened. Review its outline or reopen production.")
        self.window.remember_directory("research_output",project.root.parent)
        self.window.remember_directory("source",project.source.parent)
        if hasattr(self.window,"remember_course"):
            self.window.remember_course(project.root)
        self.monitor()

    def refresh(self):
        self.source_label.setText((self.source.name if self.source else "No source selected")+"\nOutput: "+self.window.workspace.name)
        self.source_label.setToolTip(str(self.source or "")+"\n"+str(self.window.workspace))
        self.approved_now=bool(self.project and self.project.is_approved())
        if not self.project:
            self.controls()
            professional=getattr(self.window,"professional",None)
            if professional:professional.project_changed()
            return
        project=self.project
        stats=project.stats()
        self.summary.setText(f"{stats['chapters']} chapters · {stats['lectures']} lectures\n"
                             f"{stats['pages']} PDF pages · {stats['words']:,} words\n"
                             f"~{stats['slides']} target slides · {'Approved' if self.approved_now else 'Draft'}")
        self.summary.setToolTip(str(project.root))
        self.tree.blockSignals(True)
        self.tree.clear()
        self.items={}
        for group in project.chapter_info():
            nums=group["lectures"]
            chapter=QTreeWidgetItem(self.tree,[group["title"],f"{len(nums)} units"])
            chapter.setExpanded(self.selected in nums)
            for n in nums:
                item=project.outline["lessons"][n-1]
                blocks=project.range_info(n)
                scope=compress_pages(b.start for b in blocks) if project.manifest["pages"] else f"{len(blocks)} blocks"
                child=QTreeWidgetItem(chapter,[f"{n:03}  {item['title']}",scope])
                child.setData(0,Qt.UserRole,n)
                child.setToolTip(0,item["title"])
                self.items[n]=child
        self.selected=min(self.selected,len(project.targets))
        self.tree.setCurrentItem(self.items[self.selected])
        self.tree.blockSignals(False)
        self.show_lecture()
        self.update_tree_progress()
        self.controls()

    def unsaved(self):
        if not self.project:
            return False
        lesson=self.project.outline["lessons"][self.selected-1]
        lines=lambda w:[v.strip() for v in w.toPlainText().splitlines() if v.strip()]
        return (self.title.text().strip()!=lesson["title"] or lines(self.objectives)!=lesson["objectives"]
                or lines(self.prerequisites)!=lesson["prerequisites"] or self.slides.currentData()!=self.project.targets[self.selected-1]["slides"]
                or self.minutes.value()!=self.project.targets[self.selected-1]["minutes"]
                or self.density.currentData()!=self.project.targets[self.selected-1].get("density",DEFAULT_DENSITY))

    def saved_or_discard(self):
        professional=getattr(self.window,"professional",None)
        if professional and not professional.can_leave():return False
        if not self.unsaved():
            return True
        ok=QMessageBox.question(self,"Unsaved lecture edits",
            "Discard unsaved lecture edits? Choose No to return and click Save lecture.",
            QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes
        if ok:
            self.show_lecture()
        return ok

    def choose_item(self,item,previous=None):
        if item is None:
            return
        number=item.data(0,Qt.UserRole)
        if not number and item.childCount():
            self.tree.setCurrentItem(item.child(0))
            return
        if number:
            slide=item.data(0,Qt.UserRole+1)
            if (number!=self.selected or (slide is not None and self.unsaved())) and not self.saved_or_discard():
                self.tree.blockSignals(True)
                self.tree.setCurrentItem(self.items[self.selected])
                self.tree.blockSignals(False)
                return
            changed=self.selected!=int(number)
            self.selected=int(number)
            if changed:self.show_lecture()
            if self.production:
                self.production.choose_lecture(self.selected)
            self.controls()
            professional=getattr(self.window,"professional",None)
            if professional:professional.lecture_selected(slide)

    def select_from_production(self,number):
        if number==self.selected or number not in self.items:return
        if self.unsaved():return
        self.selected=number
        self.tree.blockSignals(True)
        self.tree.setCurrentItem(self.items[number])
        self.tree.blockSignals(False)
        self.show_lecture()
        self.controls()

    def show_lecture(self):
        if not self.project:
            return
        p=self.project
        n=self.selected
        lesson=p.outline["lessons"][n-1]
        blocks=p.range_info(n)
        self.heading.setText(f"Lecture {n:03} · {lesson['title']}")
        words=sum(len(b.text.split()) for b in blocks)
        self.range_label.setText(f"{len(blocks)} source blocks · {words:,} words · "+
            (f"PDF pages {p.lecture_pages(n)}" if p.manifest["pages"] else f"{blocks[0].file}"))
        self.title.setText(lesson["title"])
        self.objectives.setPlainText("\n".join(lesson["objectives"]))
        self.prerequisites.setPlainText("\n".join(lesson["prerequisites"]))
        target=p.targets[n-1]
        self.slides.setCurrentIndex(self.slides.findData(target["slides"]))
        self.minutes.setValue(target["minutes"])
        self.density.setCurrentIndex(self.density.findData(target.get("density",DEFAULT_DENSITY)))
        parts=["SOURCE & KNOWLEDGE",f"Chapter: {p.chapter_by_id[blocks[0].id][1]}"]
        if n>1:
            parts+=["Previous lecture: "+p.outline["lessons"][n-2]["title"]]
        if n<len(p.targets):
            parts+=["Next lecture: "+p.outline["lessons"][n]["title"]]
        if words>1050 or len(blocks)>20 or sum(len(b.text.encode()) for b in blocks)>18000:
            parts+=["Review: this lecture exceeds one or more Book mode context targets; split if needed."]
        parts+=list(lesson["review"])+list(lesson["warnings"])
        parts+=["","SOURCE PASSAGES"]
        for b in blocks:
            parts.extend([f"{b.file} · {b.start}–{b.end} · {b.id}",b.text,""])
        self.details.setPlainText("\n".join(parts))

    def confirm_edit(self):
        if self.approved_now:
            return QMessageBox.question(self,"Revise approved outline",
                "This edit invalidates the current approval. Existing course results and exports remain in their old revision. Approve the new outline before generating again.")==QMessageBox.Yes
        return True

    def edited(self,changed):
        if changed:
            self.remove_production()
            self.refresh()
            self.status.setText("Draft saved locally. Review and approve its current boundaries.")

    def save_edit(self):
        if self.is_busy() or not self.project or not self.confirm_edit():
            return
        professional=getattr(self.window,"professional",None)
        if professional and not professional.can_leave():return
        lines=lambda w:[s.strip() for s in w.toPlainText().splitlines() if s.strip()]
        try:
            self.edited(self.project.edit(self.selected,self.title.text(),lines(self.objectives),
                                          lines(self.prerequisites),self.slides.currentData(),self.minutes.value(),self.density.currentData()))
        except (ValueError,KeyError,TypeError,OSError) as error:
            self.problem(error)

    def set_course_density(self):
        if self.is_busy() or not self.project or not self.confirm_edit():
            return
        professional=getattr(self.window,"professional",None)
        if professional and not professional.can_leave():
            return
        if QMessageBox.question(self,"Apply density to course?",
                "Apply this density to all lectures? Explicit slide targets and existing revision files are preserved. Other unsaved outline edits will be discarded.") != QMessageBox.Yes:
            return
        try:
            self.edited(self.project.set_density(self.density.currentData()))
        except (ValueError,OSError) as error:
            self.problem(error)

    def repartition(self,with_next):
        if self.is_busy() or not self.project or not self.saved_or_discard():
            return
        try:
            choices=self.project.boundary_choices(self.selected,with_next)
            if not choices:
                self.problem("No available boundary.")
                return
            dialog=enable_dialog_maximize(QDialog(self))
            dialog.setWindowTitle("Adjust next lecture boundary" if with_next else "Split lecture")
            layout=QVBoxLayout(dialog)
            layout.addWidget(label("Choose the first source block of the second lecture. All source blocks are retained in order."))
            combo=QComboBox()
            for index,block in choices:
                combo.addItem(f"{block.file} · {block.start} · {(block.title or block.text)[:68]}",index)
            layout.addWidget(combo)
            controls=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
            controls.accepted.connect(dialog.accept)
            controls.rejected.connect(dialog.reject)
            layout.addWidget(controls)
            if dialog.exec() and self.confirm_edit():
                self.edited(self.project.repartition(self.selected,combo.currentData(),with_next))
        except (ValueError,KeyError,OSError) as error:
            self.problem(error)

    def merge(self):
        if self.is_busy() or not self.project or not self.saved_or_discard() or not self.confirm_edit():
            return
        try:
            self.edited(self.project.merge_next(self.selected))
        except (ValueError,OSError,KeyError) as error:
            self.problem(error)

    def approve(self):
        if not self.project or self.is_busy() or not self.saved_or_discard():
            return
        dialog = enable_dialog_maximize(QDialog(self))
        dialog.setWindowTitle("Review course outline")
        dialog.resize(820, 570)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("Check lectures to exclude from production. Suggestions are shown beside their source ranges."))
        if self.approved_now:
            layout.addWidget(label("Excluding lectures creates a new production revision. Earlier slides and exports stay with the previous revision."))
        review = {n: (skip, reasons) for n, skip, reasons in self.project.outline_review()}
        tree = QTreeWidget()
        tree.setHeaderLabels(["Exclude lecture", "Source", "Review"])
        tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        tree.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        tree.header().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        for n, lesson in enumerate(self.project.outline["lessons"], 1):
            suggested, reasons = review.get(n, (False, []))
            blocks = self.project.range_info(n)
            source = self.project.lecture_pages(n) if self.project.manifest["pages"] else str(blocks[0].start)
            item = QTreeWidgetItem(tree, [f"{n:03}  {lesson['title']}", source, " · ".join(reasons)])
            item.setData(0, Qt.UserRole, n)
            item.setCheckState(0, Qt.Unchecked)
            item.setToolTip(0, lesson["title"])
            item.setData(0, Qt.UserRole + 1, suggested)
        tree.setCurrentItem(tree.topLevelItem(self.selected - 1))
        layout.addWidget(tree)

        def mark_front_matter():
            for i in range(tree.topLevelItemCount()):
                item = tree.topLevelItem(i)
                if item.data(0, Qt.UserRole + 1):
                    item.setCheckState(0, Qt.Checked)

        def open_pdf():
            from b2s_professional import open_pdf_preview
            n = tree.currentItem().data(0, Qt.UserRole)
            blocks = self.project.range_info(n)
            regions = [dict(f["pdf"], caption=f.get("caption", ""), sha256=f.get("sha256"))
                       for b in blocks for f in b.figures if "pdf" in f]
            open_pdf_preview(dialog, self.project.source, blocks[0].start, regions,
                             f"Lecture {n:03}")

        def edit_selected():
            n = tree.currentItem().data(0, Qt.UserRole)
            dialog.reject()
            self.tree.setCurrentItem(self.items[n])

        row = QHBoxLayout()
        row.addWidget(button("Mark suggested front matter", mark_front_matter))
        source_btn = button("View source PDF", open_pdf)
        source_btn.setEnabled(bool(self.project.manifest["pages"]))
        row.addWidget(source_btn)
        row.addWidget(button("Edit selected lecture", edit_selected))
        layout.addLayout(row)
        controls = QDialogButtonBox(QDialogButtonBox.Cancel)
        approve = controls.addButton("Approve outline", QDialogButtonBox.AcceptRole)
        layout.addWidget(controls)
        controls.rejected.connect(dialog.reject)

        def apply():
            excluded = [i + 1 for i in range(tree.topLevelItemCount())
                        if tree.topLevelItem(i).checkState(0) == Qt.Checked]
            try:
                if excluded:
                    self.edited(self.project.exclude_lectures(excluded))
            except (ValueError, OSError, KeyError) as error:
                QMessageBox.warning(dialog, "Outline review", str(error))
                return
            dialog.accept()

        approve.clicked.connect(apply)
        if not dialog.exec():
            return
        self.start_worker(["approve",str(self.root)],"Outline approved; open production to estimate and review requests.",self.after_approval)

    def after_approval(self,root):
        self.project=TextbookProject(root)
        self.refresh()
        self.workflow_notice(4)

    def open_production(self):
        if not self.project or self.is_busy() or not self.saved_or_discard():
            return
        if self.production:
            self.tabs.setCurrentWidget(self.production)
            return
        self.start_worker(["verify",str(self.root)],"Verified course source; review generation scope and budget.",self.show_production)

    def show_production(self,root):
        self.project=TextbookProject(root)
        from b2s_batch_gui import Production
        production=Production(self,self.project.approved(),embedded=True,selected=self.selected,on_update=self.update_tree_progress)
        production.setWindowFlags(Qt.Widget)
        self.production=production
        self.select_from_production(production.selected)
        self.tabs.addTab(production,"Course production")
        self.tabs.setCurrentWidget(production)
        # The canvas needs width; all research docks remain accessible from View.
        for dock in (self.window.variables_dock, self.window.results_dock,
                     self.window.console_dock, self.window.diagnostics_dock):
            if dock is not None:
                dock.hide()
        self.update_tree_progress()

    def update_tree_progress(self):
        if self.production and self.project:
            for t in self.production.course.teams:
                item=self.items.get(t.number)
                if item:
                    item.setText(0,f"{t.number:03}  {t.lesson['title']}  ·  {len(t.results)}/6")
        self.controls()
        professional=getattr(self.window,"professional",None)
        if professional:professional.project_changed()

    def inspect_research(self):
        if not self.project or self.is_busy() or not self.window.ready or self.window.busy:
            return
        try:
            pages=self.project.lecture_pages(self.selected)
            w=self.window
            w.source=self.project.source
            w.pages.setText(pages)
            w.refresh_source()
            w.pipeline_dock.show()
            w.pipeline_dock.raise_()
            w.variables_dock.show()
            w.console_dock.show()
            w.results_dock.show()
            w.results_dock.raise_()
            w.workspace_tabs.setCurrentWidget(w.editors)
            # New run, scoped only to the selected lecture. Avoid rendering the entire textbook.
            w.execute(f"run = ResearchRun.create({str(w.source)!r}, {str(w.workspace)!r}, {pages!r})\n"
                      "blocks_path = run.extract()\nblocks = read_json(blocks_path)['blocks']\n"
                      "visuals_path = run.visuals()\nassets = read_json(visuals_path)['assets']",
                      "<inspect lecture>",bind_run=True)
        except (ValueError,OSError,KeyError) as error:
            self.problem(error)

    def monitor(self):
        pids=[os.getpid(),self.window.kernel_process.processId()]
        if self.worker:
            pids.append(self.worker.processId())
        if self.production and self.production.proc:
            pids.append(self.production.proc.processId())
        mib=memory_mib(pids)
        task=" · local task running" if self.worker else " · production running" if self.production and self.production.proc else ""
        self.memory.setText((f"Studio + direct workers RSS: {mib:.0f} MiB" if mib is not None
                             else "Process memory unavailable")+task)
        self.controls()
