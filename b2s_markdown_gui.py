"""Dock-compatible Markdown authoring panel. All rendering runs out of process."""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import sys

from PySide6.QtCore import Qt, QProcess, QRegularExpression, QTimer
from PySide6.QtGui import QColor, QFont, QPixmap, QSyntaxHighlighter, QTextCharFormat, QDesktopServices
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QPlainTextEdit, QComboBox, QSplitter, QListWidget, QFileDialog, QMessageBox, QTabWidget,
    QSizePolicy, QProgressBar, QFrame)

import b2s_markdown as md

TEMPLATE = """---
title: "Untitled lecture"
---

## First slide

Write the key idea. Add an equation using LaTeX:

$$
y = f(x)
$$

::: notes
Explain the idea using an intuitive example.
:::
"""


class MarkdownHighlight(QSyntaxHighlighter):
    def __init__(self, document):
        super().__init__(document)
        self.set_theme("dark")

    def set_theme(self, theme):
        colors = ("#086f77","#7647a6","#98610c","#367d3a","#526c82") if theme=="light" else (
                  "#78d9d5","#c6a1e9","#f2c27c","#a4d89a","#90a7ba")
        self.rules=[]
        for pattern,color in zip((r"^#{1,6} .+$",r"\*\*[^*]+\*\*",r"\$.*?\$|^\$\$$",
                                  r"!\[[^\]]*\]\([^)]*\)",r"^:::.*$|^---$|^\x60\x60\x60.*$"),colors):
            fmt=QTextCharFormat();fmt.setForeground(QColor(color))
            self.rules.append((QRegularExpression(pattern),fmt))
        self.rehighlight()

    def highlightBlock(self,text):
        for regex,fmt in self.rules:
            matches=regex.globalMatch(text)
            while matches.hasNext():
                hit=matches.next();self.setFormat(hit.capturedStart(),hit.capturedLength(),fmt)


def button(text, callback, primary=False):
    b=QPushButton(text);b.clicked.connect(callback)
    if primary:b.setObjectName("primary")
    return b


class MarkdownPanel(QWidget):
    def __init__(self, window):
        super().__init__(window)
        self.window=window
        self.path=None;self.disk_hash=None;self.saved="";self.revision=None;self.manifest=None
        self.reference=None;self.pix=QPixmap();self.process=QProcess(self);self.output_buffer=""
        self.process.setProcessChannelMode(QProcess.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.read_output)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.process_error)
        layout=QVBoxLayout(self);layout.setContentsMargins(8,8,8,8);layout.setSpacing(7)
        header=QHBoxLayout()
        heading=QLabel("Markdown lecture studio");heading.setObjectName("heading");header.addWidget(heading,1)
        self.tools=QLabel();header.addWidget(self.tools);layout.addLayout(header)
        self.path_label=QLabel("Untitled lecture · Save to a course folder");self.path_label.setObjectName("muted")
        layout.addWidget(self.path_label)
        row=QHBoxLayout()
        for text,slot in (("New",self.new),("Open…",self.open),("Save",self.save),("Save as…",self.save_as),
                          ("From lecture",self.seed),("From research",self.import_run),("Insert figure…",self.insert_figure)):
            row.addWidget(button(text,slot))
        row.addStretch();layout.addLayout(row)
        split=QSplitter(Qt.Horizontal);self.split=split
        edit_side=QWidget();e=QVBoxLayout(edit_side);e.setContentsMargins(0,0,0,0)
        el=QLabel("MARKDOWN SOURCE");el.setObjectName("muted");e.addWidget(el)
        self.editor=QPlainTextEdit();font=QFont("DejaVu Sans Mono",10);font.setStyleHint(QFont.Monospace)
        self.editor.setFont(font);self.editor.setTabStopDistance(4*self.editor.fontMetrics().horizontalAdvance(" "))
        self.highlighter=MarkdownHighlight(self.editor.document())
        self.editor.textChanged.connect(self.changed)
        e.addWidget(self.editor,1)
        self.source_stats=QLabel();self.source_stats.setObjectName("muted");e.addWidget(self.source_stats)
        split.addWidget(edit_side)
        preview_side=QWidget();p=QVBoxLayout(preview_side);p.setContentsMargins(0,0,0,0)
        row=QHBoxLayout();h=QLabel("RENDERED SLIDES");h.setObjectName("muted");row.addWidget(h,1)
        self.preview_state=QLabel("No build yet");row.addWidget(self.preview_state);p.addLayout(row)
        self.preview=QLabel("Build the lecture to preview the actual exported slides.")
        self.preview.setAlignment(Qt.AlignCenter);self.preview.setWordWrap(True)
        self.preview.setMinimumSize(280,155)
        self.preview.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Expanding)
        self.preview.setStyleSheet("QLabel {background:#111b24;border:1px solid #40505b;color:#b7c6d1}")
        p.addWidget(self.preview,1)
        nav=QHBoxLayout()
        self.previous=button("‹",lambda:self.slide_list.setCurrentRow(self.slide_list.currentRow()-1))
        self.next=button("›",lambda:self.slide_list.setCurrentRow(self.slide_list.currentRow()+1))
        self.counter=QLabel("—"); self.counter.setAlignment(Qt.AlignCenter)
        nav.addWidget(self.previous);nav.addWidget(self.counter,1);nav.addWidget(self.next);p.addLayout(nav)
        self.slide_list=QListWidget();self.slide_list.setMaximumHeight(125)
        self.slide_list.currentRowChanged.connect(self.show_slide);p.addWidget(self.slide_list)
        split.addWidget(preview_side);split.setStretchFactor(0,5);split.setStretchFactor(1,6)
        split.setSizes([510,600]);layout.addWidget(split,1)
        self.build_row=QHBoxLayout()
        self.engine=QComboBox();self.engine.addItems(["pandoc","quarto"])
        self.format=QComboBox()
        for value,title in (("pptx","PowerPoint (.pptx)"),("pptx-libreoffice","LibreOffice typeset (.pptx)"),("beamer","Beamer PDF"),("revealjs","Reveal.js HTML")):
            self.format.addItem(title,value)
        self.pdf_engine=QComboBox();self.pdf_engine.addItems(["pdflatex","xelatex","tectonic"])
        self.theme=QComboBox();self.theme.addItems(["Madrid","default","Boadilla","metropolis"])
        self.reference_btn=button("PPTX template…",self.choose_reference)
        self.build_btn=button("Build / preview",self.build,True)
        self.open_btn=button("Open export",self.open_export);self.open_btn.setEnabled(False)
        for widget in (self.engine,self.format,self.pdf_engine,self.theme,self.reference_btn,self.build_btn,self.open_btn):
            self.build_row.addWidget(widget)
        layout.addLayout(self.build_row)
        self.format.currentIndexChanged.connect(self.format_changed);self.format_changed()
        self.log=QPlainTextEdit();self.log.setReadOnly(True);self.log.setFont(font);self.log.setMaximumHeight(115)
        self.log.document().setMaximumBlockCount(600);layout.addWidget(self.log)
        self.progress=QProgressBar();self.progress.setTextVisible(True);self.progress.setRange(0,1);self.progress.setValue(0)
        self.progress.setFormat("Ready");layout.addWidget(self.progress)
        self.load_new(TEMPLATE)
        self.refresh_tools()
        self.show_slide(-1)

    def refresh_tools(self):
        tools=md.available()
        self.tools.setText(" · ".join(f"{k.capitalize()} {'ready' if tools[k] else 'missing'}" for k in ("pandoc","quarto")))
        self.tools.setToolTip("Tools detected on PATH. Beamer requires a working TeX installation.")

    def format_changed(self,*_):
        beamer=self.format.currentData()=="beamer"
        self.pdf_engine.setVisible(beamer);self.theme.setVisible(beamer)
        self.reference_btn.setVisible(self.format.currentData() in ("pptx","pptx-libreoffice"))
        if self.format.currentData()=="pptx-libreoffice":
            self.engine.setCurrentText("pandoc")
        self.engine.setEnabled(self.format.currentData()!="pptx-libreoffice")

    def dirty(self):return self.editor.toPlainText()!=self.saved

    def confirm(self):
        if self.running():
            self.problem("Wait for the current Markdown build before replacing its source.")
            return False
        if not self.dirty():return True
        ans=QMessageBox.question(self,"Unsaved Markdown","Save your Markdown before replacing or closing it?",
            QMessageBox.Save|QMessageBox.Discard|QMessageBox.Cancel,QMessageBox.Save)
        return ans==QMessageBox.Discard or (ans==QMessageBox.Save and self.save())

    def load_new(self,contents):
        self.path=None;self.disk_hash=None;self.saved=contents;self.editor.setPlainText(contents)
        self.clear_preview();self.changed()

    def new(self):
        if self.confirm():self.load_new(TEMPLATE)

    def open(self):
        if not self.confirm():return
        file,_=QFileDialog.getOpenFileName(self,"Open lecture Markdown",str(self.window.workspace),"Markdown (*.md *.markdown *.qmd)")
        if file:
            try:self.load(file)
            except (ValueError,OSError) as exc:self.problem(exc)

    def load(self,file):
        path=Path(file).resolve(strict=True)
        if path.stat().st_size>md.MAX_BYTES:raise ValueError("Open an individual lecture file.")
        content=path.read_text(encoding="utf-8")
        self.path=path;self.disk_hash=sha256(path.read_bytes()).hexdigest();self.saved=content
        self.editor.setPlainText(content);self.clear_preview();self.changed()

    def save(self):
        if not self.path:return self.save_as()
        try:
            contents=self.editor.toPlainText()
            md.atomic_text(self.path,contents,expected=self.disk_hash)
            self.saved=contents
            self.disk_hash=sha256(self.path.read_bytes()).hexdigest();self.changed()
            return True
        except (ValueError,OSError) as exc:
            # Do not mark unsaved work as saved after a failed write.
            self.changed();self.problem(exc);return False

    def save_as(self):
        name,_=QFileDialog.getSaveFileName(self,"Save lecture",str(self.path or self.window.workspace/"lecture.md"),"Markdown (*.md *.qmd)")
        if not name:return False
        path=Path(name)
        if not path.suffix:path=path.with_suffix(".md")
        if path.suffix.lower() not in (".md",".markdown",".qmd"):
            self.problem("Choose a Markdown filename.");return False
        if self.path and path.resolve()==self.path:return self.save()
        # Relative images are not silently moved. Use a lecture folder or copy assets first.
        if self.path and path.resolve().parent!=self.path.parent and re.search(r"!\[[^\]]*\]\(",self.editor.toPlainText()):
            self.problem("Save As in this lecture folder, or create a new folder with its referenced figures first.");return False
        try:
            if path.exists():raise FileExistsError("Choose an unused filename.")
            md.atomic_text(path,self.editor.toPlainText(),new=True)
            self.load(path);return True
        except (ValueError,OSError) as exc:self.problem(exc);return False

    def seed(self):
        if not self.confirm():return
        p=self.window.course_panel.project
        if not p:self.problem("Create or open a textbook course first.");return
        try:
            filename=md.seed_course(p,self.window.course_panel.selected,p.root/"markdown")
            self.load(filename)
            self.log.appendPlainText("Created a separate Markdown draft. Existing lecture and approval were not changed.")
        except (ValueError,OSError,RuntimeError,KeyError) as exc:self.problem(exc)

    def import_run(self):
        if not self.confirm():return
        if not self.window.run_dir:self.problem("Open a Research IDE run and draft its slide plan first.");return
        try:
            from b2s_research_pipeline import ResearchRun
            self.load(md.import_research(ResearchRun(self.window.run_dir),self.window.workspace/"markdown"))
            self.log.appendPlainText("Imported the research draft and local crops. Review crop accuracy before teaching.")
        except (ValueError,OSError,RuntimeError,KeyError) as exc:self.problem(exc)

    def insert_figure(self):
        if not self.path and not self.save_as():return
        name,_=QFileDialog.getOpenFileName(self,"Insert local scientific figure",str(self.path.parent),"Images (*.png *.jpg *.jpeg)")
        if not name:return
        try:
            source=Path(name);digest=sha256(source.read_bytes()).hexdigest()[:10]
            folder=self.path.parent/"figures";folder.mkdir(exist_ok=True)
            target=folder/(digest+source.suffix.lower())
            if not target.exists():shutil.copyfile(source,target)
            self.editor.insertPlainText(f"\n\n![Figure](figures/{target.name}){{width=70%}}\n\n")
        except OSError as exc:self.problem(exc)

    def changed(self):
        value=self.editor.toPlainText()
        self.path_label.setText((str(self.path) if self.path else "Untitled lecture")+("  • Unsaved" if self.dirty() else ""))
        headings=len(re.findall(r"(?m)^##\s+",value))
        self.source_stats.setText(f"{headings} slide headings · {len(value.split())} words · Markdown + LaTeX")
        if self.manifest:
            current=sha256(value.encode()).hexdigest()
            state="current" if current==self.manifest["source_sha256"] else "stale · rebuild"
            self.preview_state.setText(f"{self.manifest['engine'].capitalize()} · {self.manifest['format']} · {state}")

    def choose_reference(self):
        filename,_=QFileDialog.getOpenFileName(self,"Select a Pandoc PowerPoint reference template","","PowerPoint (*.pptx)")
        if filename:
            self.reference=filename;self.reference_btn.setToolTip(filename)
            self.reference_btn.setText("Template selected")

    def running(self):return self.process.state()!=QProcess.NotRunning

    def build(self):
        if self.running():return
        if not self.save():return
        self.refresh_tools()
        if not md.engine_path(self.engine.currentText()):
            self.problem("Selected renderer is missing. See docs/markdown-studio.md.");return
        self.output_buffer="";self.log.clear()
        self.progress.setRange(0,0);self.progress.setFormat("Rendering…")
        self.build_btn.setEnabled(False);self.open_btn.setEnabled(False)
        self.clear_preview();self.preview_state.setText("Building…")
        target=self.path.parent/"exports"
        args=["-m","b2s_markdown","build",str(self.path),str(target),"--engine",self.engine.currentText(),
              "--format",self.format.currentData(),"--pdf-engine",self.pdf_engine.currentText(),
              "--theme",self.theme.currentText()]
        if self.reference and self.format.currentData() in ("pptx","pptx-libreoffice"):args+=["--reference",self.reference]
        self.process.setProgram(sys.executable);self.process.setArguments(args);self.process.start()

    def read_output(self):
        value=bytes(self.process.readAllStandardOutput()).decode("utf-8","replace")
        self.output_buffer+=value;self.log.appendPlainText(value.rstrip())

    def finished(self,code,status):
        self.read_output();self.build_btn.setEnabled(True);self.progress.setRange(0,1)
        paths=re.findall(r"(?m)^B2S_MARKDOWN_BUILD=(.*)$",self.output_buffer)
        if code==0 and paths:
            try:
                self.load_build(Path(paths[-1]))
                self.progress.setValue(1);self.progress.setFormat("Build complete")
                return
            except (ValueError,OSError,KeyError) as exc:self.log.appendPlainText(str(exc))
        self.progress.setValue(0);self.progress.setFormat("Build failed · see console")
        self.preview_state.setText("Build failed")

    def process_error(self,error):
        if error==QProcess.FailedToStart:
            self.build_btn.setEnabled(True);self.progress.setRange(0,1)
            self.progress.setFormat("Unable to start renderer");self.log.appendPlainText(self.process.errorString())

    def load_build(self,manifest_path):
        self.clear_preview()
        self.revision=Path(manifest_path).parent
        self.manifest=json.loads(Path(manifest_path).read_text(encoding="utf-8"))
        names=self.manifest["previews"]
        headings=self.manifest["statistics"]["headings"]
        titles=(["Title slide"]+headings if len(names)==len(headings)+1 else headings)
        for i,name in enumerate(names,1):
            title=titles[i-1] if len(titles)==len(names) else f"Rendered slide {i}"
            self.slide_list.addItem(f"{i:02}  {title}")
        self.open_btn.setEnabled(True)
        if names:self.slide_list.setCurrentRow(0)
        else:self.preview.setText("Export complete. Open the generated file in its native viewer.")
        self.changed()

    def clear_preview(self):
        self.revision=None;self.manifest=None;self.pix=QPixmap();self.slide_list.clear()
        self.preview.clear();self.preview.setText("Build the lecture to preview the rendered slides.")
        self.preview_state.setText("No build yet");self.open_btn.setEnabled(False)
        self.show_slide(-1)

    def show_slide(self,row):
        names=self.manifest["previews"] if self.manifest else []
        self.previous.setEnabled(row>0);self.next.setEnabled(0<=row<len(names)-1)
        self.counter.setText(f"{row+1} / {len(names)}" if 0<=row<len(names) else "—")
        if 0<=row<len(names):
            self.pix=QPixmap(str(self.revision/names[row]));self.scale_preview()

    def scale_preview(self):
        if not self.pix.isNull():
            self.preview.setPixmap(self.pix.scaled(self.preview.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation))

    def resizeEvent(self,event):
        super().resizeEvent(event);QTimer.singleShot(0,self.scale_preview)

    def open_export(self):
        if self.revision and self.manifest:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.revision/self.manifest["artifact"])))

    def problem(self,message):
        self.log.appendPlainText(str(message))
        QMessageBox.warning(self,"Markdown Studio",str(message))
