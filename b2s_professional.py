"""Professional workspace controller: shared course, local PDF viewer, deck editor and dashboard."""
from __future__ import annotations
import re

from copy import deepcopy
from pathlib import Path
import json

from PySide6.QtCore import Qt, QSignalBlocker, QSettings, QTimer
from PySide6.QtGui import QActionGroup, QBrush, QColor, QPen, QPixmap, QShortcut, QPainter
from PySide6.QtWidgets import (
    QWidget, QLabel, QVBoxLayout, QHBoxLayout, QPushButton, QComboBox, QSpinBox,
    QLineEdit, QGraphicsView, QGraphicsScene, QFileDialog, QMessageBox, QPlainTextEdit,
    QProgressBar, QToolBar, QTreeWidgetItem, QFormLayout, QScrollArea, QFrame, QDialog, QCheckBox,
)
from PySide6.QtGui import QKeySequence
from b2s_textbook_gui import label, button
from b2s_pdf import document, render_page
from b2s_theme import Design, THEMES, MODES
from b2s_research_pipeline import read_json, write_json

# Workspaces share existing project data; UI settings are not part of approved content.
LIGHT = """
QWidget {background:#f2f5f8;color:#203349;font-size:12px}
QMainWindow::separator {background:#c9d4df;width:5px;height:5px}
QDockWidget::title {background:#e0e8f0;padding:7px}
QToolBar,QMenuBar,QStatusBar {background:#e8eef4;border:0;spacing:5px}
QPlainTextEdit,QLineEdit,QListWidget,QTreeWidget,QTableWidget,QComboBox,QSpinBox {
 background:white;color:#182d40;border:1px solid #bfcddb;selection-background-color:#cce9e5;
 selection-color:#17334b;padding:4px}
QHeaderView::section {background:#e0e8f0;padding:5px;border:0}
QPushButton,QToolButton {background:#e4ebf2;border:1px solid #bacbd8;border-radius:4px;padding:6px 9px}
QPushButton:hover,QToolButton:hover {background:#d2e3ee}
QPushButton:disabled,QToolButton:disabled {color:#8999a8}
QPushButton#primary,QPushButton#main,QToolButton:checked {background:#087f86;color:white;font-weight:600}
QPushButton#primary:disabled,QPushButton#main:disabled {background:#e4ebf2;color:#8999a8}
QTabBar::tab {padding:7px 12px;color:#52697b;background:#e3eaf1}
QTabBar::tab:selected {background:white;color:#086e72;border-top:2px solid #0c9696}
QLabel#heading {color:#087478;font-size:16px;font-weight:600}
QLabel#muted {color:#617689}
QLabel#section {font-size:15px;font-weight:600;color:#203f58}
QLabel#eyebrow {font-size:11px;font-weight:600;color:#617689}
QFrame#card {background:#ffffff;border:1px solid #c7d4df;border-radius:5px}
QProgressBar {background:#dfe8ef;border:1px solid #c4d0da;border-radius:4px;text-align:center;color:#203349}
QProgressBar::chunk {background:#0b9696}
"""
DARK_EXTRAS = """
QComboBox,QSpinBox,QDoubleSpinBox {background:#172129;color:#dbe7f0;border:1px solid #3a4b59;padding:4px}
QToolButton:checked,QPushButton#main {background:#087f86;color:white;font-weight:600}
QPushButton#primary:disabled,QPushButton#main:disabled {background:#293641;color:#8a9aa8}
QLabel#section {font-size:15px;font-weight:600;color:#dce9ef}
QLabel#eyebrow {font-size:11px;font-weight:600;color:#a8bac8}
QFrame#card {border:1px solid #3b4a55;border-radius:5px;background:#242e37}
QProgressBar {background:#162029;border:1px solid #394c59;border-radius:4px;text-align:center}
QProgressBar::chunk {background:#159c94}
QListWidget::item {padding:5px}
"""


class PDFViewer(QWidget):
    """One-page-at-a-time PDF browser. Search and asset crops are entirely local."""
    def __init__(self,parent=None):
        super().__init__(parent)
        self.path=None
        self.region_items=[]
        self._signature=None
        self._page_size=None
        self.fit_mode=True
        self.current_crop=None
        self.regions=[]
        self.setMinimumWidth(240)
        col=QVBoxLayout(self); col.setContentsMargins(7,7,7,7); col.setSpacing(6)
        self.title=label("No textbook PDF selected",True); col.addWidget(self.title)
        row=QHBoxLayout()
        self.previous=button("‹",lambda:self.page.setValue(self.page.value()-1))
        self.page=QSpinBox(); self.page.setRange(1,1); self.page.setPrefix("p. ")
        self.pages=label("/ —")
        self.next=button("›",lambda:self.page.setValue(self.page.value()+1))
        for w in (self.previous,self.page,self.pages,self.next): row.addWidget(w)
        col.addLayout(row)
        row=QHBoxLayout()
        self.zoom=QComboBox()
        self.zoom.addItems(["Fit page","Fit width","75%","100%","125%","150%","200%"])
        self.zoom.currentIndexChanged.connect(self.apply_zoom)
        row.addWidget(self.zoom,1)
        self.scope=label(""); row.addWidget(self.scope,1); col.addLayout(row)
        row=QHBoxLayout()
        self.search=QLineEdit(); self.search.setPlaceholderText("Highlight text on page")
        self.search.returnPressed.connect(self.highlight)
        row.addWidget(self.search,1); row.addWidget(button("Find",self.highlight))
        col.addLayout(row)
        self.scene=QGraphicsScene(self)
        self.view=QGraphicsView(self.scene)
        self.view.setDragMode(QGraphicsView.ScrollHandDrag)
        self.view.setRenderHint(QPainter.SmoothPixmapTransform)
        self.view.setMinimumHeight(170)
        self.view.setStyleSheet("QGraphicsView{background:#111a22;border:1px solid #40515d}")
        col.addWidget(self.view,1)
        self.asset=QComboBox(); self.asset.addItem("Detected scientific regions")
        self.asset.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.asset.setMinimumContentsLength(15)
        self.asset.currentIndexChanged.connect(self.select_asset)
        col.addWidget(self.asset)
        row=QHBoxLayout()
        self.crop_btn=button("Save region PNG…",self.save_crop)
        self.crop_btn.setEnabled(False);row.addWidget(self.crop_btn)
        col.addLayout(row)
        self.message=label("Source files are read-only."); col.addWidget(self.message)
        self.page.valueChanged.connect(self.render)
        self.page.setEnabled(False)
        self.previous.setEnabled(False); self.next.setEnabled(False)

    def set_source(self,path,number=1,regions=None,scope=""):
        self.regions=regions or []
        self.scope.setText(scope)
        path=Path(path) if path else None
        if path is None or path.suffix.lower()!=".pdf":
            self.path=None;self.scene.clear();self.region_items=[];self.asset.clear()
            self.title.setText("PDF preview unavailable")
            self.page.setEnabled(False);self.previous.setEnabled(False);self.next.setEnabled(False)
            self.crop_btn.setEnabled(False)
            self.message.setText("Choose a PDF source to browse its original pages.")
            return
        try:
            with document(path) as doc:
                count=doc.page_count
            stat=path.stat()
            signature=(stat.st_size,stat.st_mtime_ns)
            changed=self.path!=path or self._signature!=signature or self.page.value()!=number or not self.scene.items()
            self._signature=signature
            self.path=path
            self.title.setText(path.name);self.title.setToolTip(str(path))
            with QSignalBlocker(self.page):
                self.page.setRange(1,count);self.page.setValue(min(max(1,number),count))
            self.pages.setText(f"/ {count}")
            self.page.setEnabled(True)
            if changed: self.render()
            else: self.populate_assets()
        except (ValueError,OSError,RuntimeError) as exc:
            self.path=None;self.scene.clear();self.region_items=[];self.page.setEnabled(False)
            self.previous.setEnabled(False);self.next.setEnabled(False);self.crop_btn.setEnabled(False)
            self.message.setText(str(exc))

    def render(self,*_):
        if not self.path:return
        try:
            import pymupdf as fitz
            with document(self.path) as doc:
                page=doc[self.page.value()-1]
                # Bound memory independently of the textbook's length.
                scale=min(1100/page.rect.width,1600/page.rect.height,3)
                p=page.get_pixmap(matrix=fitz.Matrix(scale,scale),annots=False)
                self._page_size=(page.rect.width,page.rect.height)
                image=QPixmap();image.loadFromData(p.tobytes("png"))
            self.scene.clear();self.region_items=[]
            self.pix=self.scene.addPixmap(image);self.scene.setSceneRect(self.pix.boundingRect())
            self.current_crop=None
            self.previous.setEnabled(self.page.value()>1)
            self.next.setEnabled(self.page.value()<self.page.maximum())
            self.populate_assets();self.apply_zoom();self.highlight()
            if not self.search.text().strip():
                self.message.setText(f"Page {self.page.value()} · {image.width()} × {image.height()} px")
        except (OSError,ValueError,RuntimeError) as exc:
            self.scene.clear();self.region_items=[];self.crop_btn.setEnabled(False)
            self.message.setText(str(exc))

    def populate_assets(self):
        with QSignalBlocker(self.asset):
            self.asset.clear();self.asset.addItem("Detected scientific regions",None)
            for info in self.regions:
                if info.get("page")==self.page.value():
                    self.asset.addItem(f"{info.get('kind','Figure')} · {info.get('caption','Source region')[:50]}",info)
        self.select_asset()

    def clear_marks(self):
        for item in self.region_items:
            self.scene.removeItem(item)
        self.region_items=[]

    def add_mark(self,rect,color):
        if not self._page_size:return
        sx=self.scene.sceneRect().width()/self._page_size[0]
        sy=self.scene.sceneRect().height()/self._page_size[1]
        mark=self.scene.addRect(rect.x0*sx,rect.y0*sy,rect.width*sx,rect.height*sy,
                                QPen(QColor(color),2),QBrush(QColor(10,170,150,55)))
        self.region_items.append(mark)

    def highlight(self):
        self.clear_marks()
        if not self.path or not self.scene.items():return
        try:
            with document(self.path) as doc:
                page=doc[self.page.value()-1]
                query=self.search.text().strip()[:200]
                hits=page.search_for(query)[:150] if query else []
                for r in hits:self.add_mark(r*page.rotation_matrix,"#e8ab30")
                if self.current_crop:
                    import pymupdf as fitz
                    self.add_mark(fitz.Rect(self.current_crop["box"])*page.rotation_matrix,"#05b8a8")
                if query:self.message.setText(f"{len(hits)} match(es) on page {self.page.value()}")
        except (ValueError,OSError,RuntimeError) as exc:self.message.setText(str(exc))

    def select_asset(self,*_):
        self.current_crop=self.asset.currentData()
        self.crop_btn.setEnabled(bool(self.current_crop and self.path))
        self.highlight()

    def save_crop(self):
        if not self.current_crop or not self.path:return
        name,_=QFileDialog.getSaveFileName(self,"Save scientific region",f"page-{self.page.value()}-region.png","PNG (*.png)")
        if name:
            try:
                from b2s_pdf import fingerprint
                target=Path(name)
                if not target.suffix:target=target.with_suffix(".png")
                if target.suffix.lower()!=".png" or target.resolve()==self.path.resolve():
                    raise ValueError("Choose a new PNG filename; never overwrite a source PDF.")
                if self.current_crop.get("sha256")!=fingerprint(self.path):
                    raise ValueError("The source PDF has changed. Rebuild its source index before extracting.")
                data=render_page(self.path,self.page.value(),self.current_crop["box"])
                with target.open("xb") as output:output.write(data)
                self.message.setText("Saved source region: "+target.name)
            except (OSError,ValueError,RuntimeError) as exc:self.message.setText(str(exc))

    def apply_zoom(self,*_):
        rect=self.scene.sceneRect()
        if rect.isEmpty():return
        self.view.resetTransform()
        mode=self.zoom.currentIndex()
        if mode==0:self.view.fitInView(rect,Qt.KeepAspectRatio)
        elif mode==1:
            scale=max(.01,(self.view.viewport().width()-8)/rect.width())
            self.view.scale(scale,scale)
        else:
            scale=(.75,1,1.25,1.5,2)[mode-2]
            self.view.scale(scale,scale)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if self.zoom.currentIndex()<2:QTimer.singleShot(0,self.apply_zoom)


def checkpoint_states(project):
    """Read only saved revision-scoped state; do not instantiate or generate all teams."""
    if not project or not project.is_approved():return {}
    approved=project.approved()
    folder=project.root/"agents"/approved["revision"]
    states={}
    for number in range(1,len(approved["lessons"])+1):
        file=folder/f"lecture-{number:03}"/"team.json"
        if file.is_file():
            try:states[number]=read_json(file)
            except (OSError,ValueError,KeyError):continue
    return states


def rows_for(state):
    return state.get("edited",state.get("results",{}).get("slides",{}).get("slides",[]))


class Dashboard(QWidget):
    def __init__(self,controller):
        super().__init__()
        self.controller=controller
        layout=QVBoxLayout(self);layout.setContentsMargins(9,9,9,9)
        self.heading=label("Course overview",True);layout.addWidget(self.heading)
        self.stats=QLabel("Open or build a textbook project.");self.stats.setWordWrap(True);layout.addWidget(self.stats)
        self.progress=QProgressBar();self.progress.setRange(0,1);layout.addWidget(self.progress)
        self.detail=QPlainTextEdit();self.detail.setReadOnly(True);layout.addWidget(self.detail,1)
        layout.addWidget(button("Open AI production",lambda:controller.set_mode("production")))
        layout.addWidget(button("Refresh overview",controller.update_dashboard))

    def update_data(self,project,states,production):
        if not project:
            self.stats.setText("Open or build a textbook project.");self.progress.setValue(0);self.detail.clear();return
        from b2s_agents import ROLES
        from b2s_price import dollars,total
        stats=project.stats()
        count=len(project.targets)
        complete=sum(all(r in st.get("results",{}) for r in ROLES) for st in states.values())
        calls=sum(sum(r in st.get("results",{}) for r in ROLES) for st in states.values())
        slides=sum(len(rows_for(st)) for st in states.values())
        self.stats.setText(f"{stats['chapters']} chapters  ·  {count} lectures\n{complete} complete  ·  {count-complete} remaining\n{slides} generated slides  ·  ~{stats['slides']} target slides")
        self.progress.setRange(0,max(count*len(ROLES),1));self.progress.setValue(calls)
        rows=[f"Completed agent stages: {calls} of {count*len(ROLES)}",
              "Outline: "+("Approved" if project.is_approved() else "Draft"),
              f"Source pages: {stats['pages']} · words: {stats['words']:,}"]
        if production:
            ledger=production.course.ledger.summary()
            rows += [f"Production spend: {dollars(ledger['spent'])}",
                     f"Remaining scope estimate: {total([e for n,r,e in production.estimates if r not in production.course.teams[n-1].results]) if production.estimates is not None else 'Unavailable'}",
                     f"Uncertain calls: {ledger['uncertain']} · unpriced: {ledger['unknown']}",
                     production.findings.text()]
        else:
            if (project.root/"production-budget.sqlite3").is_file():
                from b2s_budget import Ledger
                ledger=Ledger(project.root).summary()
                rows += [f"Production spend: {dollars(ledger['spent'])}",
                         f"Uncertain calls: {ledger['uncertain']} · unpriced: {ledger['unknown']}"]
            rows+=["Open AI production for current scoped cost estimates and quality checks."]
        rows+=["","LECTURE PROGRESS"]
        for n,l in enumerate(project.outline["lessons"],1):
            st=states.get(n,{})
            done=len(st.get("results",{}))
            warnings=len(l["review"])+len(l["warnings"])
            rows.append(f"{n:03} · {l['title']}\n       {done}/6 agents · {len(rows_for(st))} slides · {warnings} outline flags")
        self.detail.setPlainText("\n".join(rows))


class ProfessionalWorkspace:
    """Coordinate preset switching and one shared, revision-checked editor."""
    def __init__(self,window):
        self.w=window;self.panel=window.course_panel
        self.settings=QSettings("Book2Slides","TextbookStudio")
        self.mode="planning";self.editor=None;self.team=None;self.changed=False
        self.switching=False;self.updating=False
        self.states={}
        self.project_token=None
        self.step_focus=None;self.guide_dialog=None
        self.author=QWidget();self.author_layout=QVBoxLayout(self.author)
        self.author_layout.setContentsMargins(0,0,0,0)
        self.placeholder=label("Approve a course outline and generate the selected lecture’s slides, notes and visuals in AI production.",True)
        self.placeholder.setAlignment(Qt.AlignCenter)
        self.author_layout.addWidget(self.placeholder,1)
        self.author_layout.addWidget(button("Open AI production",lambda:self.set_mode("production")))
        self.author_layout.itemAt(1).widget().setObjectName("primary")
        self.placeholder_action=self.author_layout.itemAt(1).widget()
        window.workspace_tabs.addTab(self.author,"Slide authoring")
        from b2s_markdown_gui import MarkdownPanel
        self.markdown=MarkdownPanel(window)
        window.workspace_tabs.addTab(self.markdown,"Markdown studio")

        self.pdf=PDFViewer(window)
        self.pdf_dock=window.dock("Source PDF",self.pdf,Qt.RightDockWidgetArea)
        self.dashboard=Dashboard(self)
        self.dashboard_dock=window.dock("Project overview",self.dashboard,Qt.RightDockWidgetArea)
        window.tabifyDockWidget(self.pdf_dock,self.dashboard_dock)
        # Workspace bar is movable by the user and distinct from script-specific tools.
        self.bar=QToolBar("Workspace presets",window);self.bar.setObjectName("WorkspacePresets")
        window.insertToolBar(window.toolbar,self.bar)
        window.insertToolBarBreak(window.toolbar)
        self.group=QActionGroup(window);self.group.setExclusive(True);self.actions={}
        tools = window.menuBar().addMenu("&Tools")
        window.workspace_tabs.tabBar().hide()
        self.steps={}
        for number, title, hint in (
            (1, "Import", "Choose a textbook or open an existing project."),
            (2, "Outline", "Set page range and audience, then build the outline locally."),
            (3, "Approve", "Review lecture titles, scope and sources before approval."),
            (4, "Generate", "Choose a chapter or lecture and review costs before generating."),
            (5, "Review", "Inspect and edit generated slides, equations, visuals and narration."),
            (6, "Export", "Export the completed course and optionally produce narrated videos."),
        ):
            a=self.bar.addAction(f"Step {number} · {title}")
            a.setCheckable(True);a.setToolTip(hint)
            self.group.addAction(a);self.steps[number]=a
            a.triggered.connect(lambda checked=False,n=number:self.open_step(n))
        self.actions.update(planning=self.steps[1], production=self.steps[4], authoring=self.steps[5])
        for mode,title in (("markdown","Markdown studio"),("research","Research IDE")):
            a=tools.addAction(title);a.setCheckable(True);self.group.addAction(a);self.actions[mode]=a
            a.triggered.connect(lambda checked=False,m=mode:self.set_mode(m))
        self.bar.addSeparator()
        self.bar.addAction("Source PDF",lambda:self.toggle(self.pdf_dock))
        guide=self.bar.addAction("What’s next?",self.show_guide)
        guide.setToolTip("Open the interactive workflow assistant for the current course.")
        tools.addAction("Save",self.save)
        tools.addAction("Focus canvas",self.focus)
        options=window.menuBar().addMenu("&Settings")
        theme=options.addMenu("Interface theme")
        theme.addAction("Dark",lambda:self.theme("dark"))
        theme.addAction("Light",lambda:self.theme("light"))
        font=options.addMenu("Interface font")
        for n in (12, 14, 15, 16, 18):
            font.addAction(f"{n} px",lambda n=n:self.font(n))
        options.addAction("Slide design…",self.choose_design)
        self.tips_action=options.addAction("Show workflow assistant automatically")
        self.tips_action.setCheckable(True)
        self.tips_action.setChecked(self.settings.value("workflow_tips",True,type=bool))
        self.tips_action.toggled.connect(lambda value:self.settings.setValue("workflow_tips",value))
        # Existing research keyboard controls remain, but are mode-specific.
        for a in window.toolbar.actions():
            if a.text() in ("Save script","Run file","Run cell / selection"):
                a.setShortcut(QKeySequence())
        QShortcut(QKeySequence("Ctrl+S"),window,activated=self.save)
        QShortcut(QKeySequence("F5"),window,activated=self.run)
        QShortcut(QKeySequence("Ctrl+Return"),window,activated=lambda:window.run_cell() if self.mode=="research" else None)
        self.default=window.saveState()
        self.theme(str(self.settings.value("theme","dark")))
        self.panel.tabs.currentChanged.connect(self.course_tab_changed)
        self.set_mode("planning",force=True)
        self.project_changed()

    def source_waiting(self):
        p=self.panel
        return bool(p.source and (not p.project or p.source!=p.project.source))

    def slide_ready(self, number):
        return all(role in self.states.get(number,{}).get("results",{})
                   for role in ("slides","notes","visuals"))

    def recommended_step(self):
        """Suggest the next useful action without sending requests or changing a project."""
        p=self.panel
        if not p.source:return 1
        if self.source_waiting():return 2
        if not p.project:return 2
        if not p.approved_now:return 3
        from b2s_agents import ROLES
        complete=all(all(r in self.states.get(n,{}).get("results",{}) for r in ROLES)
                     for n in range(1,len(p.project.targets)+1))
        if self.mode=="authoring":return 6 if complete else 4
        if p.production and p.production.destination and p.production.video.isEnabled():return 6
        if self.step_focus==6 and complete:return 6
        if self.slide_ready(p.selected):return 5
        return 4

    def refresh_steps(self):
        """Keep the numbered bar aligned with real state, including resumed projects."""
        p=self.panel
        if not hasattr(self,"steps"):return
        ready=bool(p.project and p.approved_now); idle=not p.is_busy()
        for n,enabled in ((1,idle),(2,idle and bool(p.source)),(3,idle and bool(p.project)),
                          (4,ready),(5,idle and ready),(6,idle and ready)):
            self.steps[n].setEnabled(enabled)
        if self.mode=="planning":
            number=self.step_focus if self.step_focus in (1,2,3) else (
                2 if self.source_waiting() else 3 if p.project else 1)
        elif self.mode=="production":number=6 if self.step_focus==6 else 4
        elif self.mode=="authoring":number=5
        else:
            self.actions[self.mode].setChecked(True)
            return
        self.steps[number].setChecked(True)

    def open_step(self, number):
        if number in (1,2,3):
            if self.set_mode("planning"):
                self.step_focus=number;self.refresh_steps()
                self.show_guide(number)
        elif number in (4,5):
            self.step_focus=None
            self.set_mode("production" if number==4 else "authoring")
        elif number==6:
            self.show_guide(6)
            self.refresh_steps()

    def dismiss_guide(self):
        if self.guide_dialog:self.guide_dialog.close()

    def workflow_notice(self, number):
        self.step_focus=None
        self.refresh_steps()
        if self.tips_action.isChecked():
            self.show_guide(number)

    def show_guide(self, number=None):
        """A single non-modal assistant; next actions use existing guarded UI controls."""
        if number is None or isinstance(number,bool):number=self.recommended_step()
        p=self.panel
        if not p.source and number>1:number=1
        elif not p.project and number>2:number=2
        elif not p.approved_now and number>3:number=3
        self.dismiss_guide()
        d=QDialog(self.w);self.guide_dialog=d
        d.setObjectName("WorkflowAssistant")
        d.setWindowTitle("Book2Slides · Workflow assistant")
        d.setAttribute(Qt.WA_DeleteOnClose)
        d.setMinimumWidth(430);d.setMaximumWidth(520)
        layout=QVBoxLayout(d);layout.setContentsMargins(19,16,19,16);layout.setSpacing(11)
        layout.addWidget(label(f"Step {number} of 6"))
        def setup_outline():
            if self.set_mode("planning"):
                self.step_focus=2;self.refresh_steps();p.pages.setFocus();p.pages.selectAll()
        def approval():
            if self.set_mode("planning"):
                self.step_focus=3;self.refresh_steps();p.approve()
        def export_workspace():
            if self.set_mode("production"):
                self.step_focus=6;self.refresh_steps()
                if p.production and p.production.publish.isEnabled():p.production.publish.setFocus()
                return True
            return False
        def export_action(name):
            if export_workspace() and p.production:
                control=getattr(p.production,name)
                if control.isEnabled():control.click()
        if number==1:
            title="Import your textbook"
            detail="Choose a PDF, LaTeX, Markdown or text source. You can also open a saved project to continue where you left off."
            action="Choose textbook"; callback=lambda: p.choose_source() if self.set_mode("planning") else None
        elif number==2:
            title="Plan your course"
            detail="Textbook selected. Decide which PDF pages to teach and who the audience is. Then click Build course outline. This is local and does not use API credits."
            if p.source and p.source.suffix.lower()!=".pdf":
                detail="Textbook selected. Choose your audience, then click Build course outline. This is local and does not use API credits."
            action="Set up outline";callback=setup_outline
        elif number==3:
            title="Review the course outline"
            detail="The outline is available. Check chapter boundaries, lecture titles, learning objectives and slide targets. Mark front matter for exclusion if needed, then approve the outline."
            action="Review outline";callback=approval
        elif number==4:
            title="Generate slides by chapter"
            detail="Your outline is approved. Choose a lecture, chapter or the whole course. Claude is the default; switch to OpenAI in AI provider if desired. Review the cost before clicking Review and run."
            action="Open generation";callback=lambda:self.set_mode("production")
        elif number==5:
            title="Review your generated slides"
            detail="Select a lecture with a completed slide draft. Check equations and figures against the PDF, edit the slides and speaker notes, then save your changes."
            action="Review slides";callback=lambda:self.set_mode("authoring")
        else:
            title="Export slides and optional video"
            production=p.production
            if production and production.destination and production.video.isEnabled():
                detail="Course materials are exported. Produce narrated videos from the saved slides and speaker notes, or open the materials folder."
                action="Produce videos";callback=lambda:export_action("video")
            elif production and production.publish.isEnabled():
                detail="All required production stages are complete. Export the course with its speaker notes and study materials. Review the export confirmation first."
                action="Export course";callback=lambda:export_action("publish")
            else:
                detail="Open the production workspace. Export course is available after all required lecture generation and review stages are complete. Video production becomes available after export."
                action="Open export workspace";callback=export_workspace
        layout.addWidget(label(title,True))
        detail_label=label(detail);detail_label.setObjectName("WorkflowDetail")
        layout.addWidget(detail_label)
        later=QCheckBox("Show these tips automatically");later.setChecked(self.tips_action.isChecked())
        later.toggled.connect(self.tips_action.setChecked);layout.addWidget(later)
        row=QHBoxLayout();row.addWidget(button("Later",d.close));row.addStretch()
        def proceed():
            d.close()
            callback()
        primary=button(action,proceed,True);primary.setProperty("workflowContinue",True)
        primary.setEnabled(not p.is_busy() or number==4)
        row.addWidget(primary);layout.addLayout(row)
        d.finished.connect(lambda _:setattr(self,"guide_dialog",None) if self.guide_dialog is d else None)
        # Non-modal means users can compare the instruction with the main window.
        d.show();d.raise_();d.activateWindow()
        return d

    def toggle(self,dock):
        if dock.isVisible():dock.hide()
        else:
            dock.show();dock.raise_()

    def can_leave(self):
        if not self.editor or self.editor.session.rows==self.editor.original:return True
        answer=QMessageBox.question(self.w,"Unsaved slide edits","Save or discard the changes to this lecture before switching?",
            QMessageBox.Save|QMessageBox.Discard|QMessageBox.Cancel,QMessageBox.Save)
        if answer==QMessageBox.Cancel:return False
        if answer==QMessageBox.Save:
            self.editor.save()
            return self.editor.session.rows==self.editor.original
        self.editor.session.rows=deepcopy(self.editor.original)
        self.editor.session.index=min(self.editor.session.index,len(self.editor.session.rows)-1)
        self.editor.populate()
        return True

    def course_tab_changed(self,index):
        if self.switching:return
        if self.w.workspace_tabs.currentWidget() is self.panel:
            mode="production" if self.panel.production and self.panel.tabs.currentWidget() is self.panel.production else "planning"
            if mode!=self.mode:self.set_mode(mode,force=True)

    def tab_changed(self,index):
        if self.switching:return
        current=self.w.workspace_tabs.currentWidget()
        mode="research" if current is self.w.editors else "authoring" if current is self.author else "markdown" if current is self.markdown else (
            "production" if self.panel.production and self.panel.tabs.currentWidget() is self.panel.production else "planning")
        self.set_mode(mode)

    def set_mode(self,mode,force=False):
        if self.switching:return
        if mode!=self.mode and not self.panel.saved_or_discard():
            self.switching=True
            previous=self.w.editors if self.mode=="research" else self.author if self.mode=="authoring" else self.markdown if self.mode=="markdown" else self.panel
            self.w.workspace_tabs.setCurrentWidget(previous)
            if self.mode=="planning":self.panel.tabs.setCurrentWidget(self.panel.editor)
            elif self.mode=="production" and self.panel.production:self.panel.tabs.setCurrentWidget(self.panel.production)
            self.actions[self.mode].setChecked(True)
            self.switching=False
            self.refresh_steps()
            return False
        if mode=="production" and (not self.panel.project or not self.panel.approved_now):
            self.w.status.setText("Approve the course outline before opening AI production.")
            mode="planning"
        self.switching=True
        try:
            if mode!=self.mode:
                self.step_focus=None
                self.dismiss_guide()
            self.mode=mode
            self.actions[mode].setChecked(True)
            w=self.w
            if mode=="research":w.workspace_tabs.setCurrentWidget(w.editors)
            elif mode=="authoring":
                w.workspace_tabs.setCurrentWidget(self.author)
                self.open_author()
            elif mode=="markdown":
                w.workspace_tabs.setCurrentWidget(self.markdown)
                self.markdown.refresh_tools()
            else:
                w.workspace_tabs.setCurrentWidget(self.panel)
                if mode=="production":
                    if self.panel.production:self.panel.tabs.setCurrentWidget(self.panel.production)
                    else:self.panel.open_production()
                else:self.panel.tabs.setCurrentWidget(self.panel.editor)
            # Keep the established research docks and offer adjustable planning/authoring views.
            for dock in (w.pipeline_dock,w.course_dock,w.variables_dock,w.results_dock,w.console_dock,self.pdf_dock,self.dashboard_dock):
                dock.hide()
            if w.diagnostics_dock is not None:
                w.diagnostics_dock.hide()
            w.toolbar.setVisible(mode=="research")
            if mode=="research":
                for dock in (w.pipeline_dock,w.variables_dock,w.results_dock,w.console_dock):dock.show()
                w.pipeline_dock.raise_()
                w.resizeDocks([w.pipeline_dock,w.results_dock],[268,420],Qt.Horizontal)
            elif mode=="planning":
                w.course_dock.show();w.course_dock.raise_();self.pdf_dock.show();self.pdf_dock.raise_()
                w.resizeDocks([w.course_dock,self.pdf_dock],[290,333],Qt.Horizontal)
                self.sync_pdf()
            elif mode=="markdown":
                w.course_dock.show();w.course_dock.raise_()
                w.resizeDocks([w.course_dock],[225],Qt.Horizontal)
            elif mode=="authoring":
                # Maximize the visual editor; source/explorer can be shown beside it from the toolbar/menu.
                w.course_dock.show();w.course_dock.raise_()
                w.resizeDocks([w.course_dock],[253],Qt.Horizontal)
                self.sync_pdf()
            else:
                self.update_dashboard()
            self.actions[mode].setChecked(True)
        finally:self.switching=False
        self.refresh_steps()
        return True

    def project_changed(self):
        p=self.panel.project
        token=(str(p.root),p.outline.get("source_hash"),p.approved()["revision"] if p.is_approved() else None) if p else None
        if token!=self.project_token:
            self.clear_editor();self.project_token=token
            self.step_focus=None
        self.refresh_tree()
        self.refresh_steps()
        if self.mode in ("planning","authoring"):self.sync_pdf()

    def refresh_tree(self):
        if self.updating:return
        self.updating=True
        try:
            p=self.panel.project
            self.states=checkpoint_states(p)
            if p:
                from b2s_agents import ROLES
                tree=self.panel.tree
                with QSignalBlocker(tree):
                    old=tree.currentItem()
                    chosen=(old.data(0,Qt.UserRole),old.data(0,Qt.UserRole+1)) if old else (None,None)
                    for n,item in self.panel.items.items():
                        state=self.states.get(n,{})
                        results=state.get("results",{})
                        rows=rows_for(state)
                        text=f"{n:03}  {p.outline['lessons'][n-1]['title']}"
                        item.setText(0,("✓ " if all(r in results for r in ROLES) else "◐ " if results else "○ ")+text)
                        item.setToolTip(0,text+f" · {len(results)}/6 agents · {len(rows)} slides")
                        if len(rows)!=item.childCount() or any(item.child(i).text(0)!=f"{i+1:02}  {r['title']}" for i,r in enumerate(rows)):
                            item.takeChildren()
                            for i,r in enumerate(rows):
                                child=QTreeWidgetItem(item,[f"{i+1:02}  {r['title']}","Slide"])
                                child.setData(0,Qt.UserRole,n);child.setData(0,Qt.UserRole+1,i)
                                if chosen==(n,i):tree.setCurrentItem(child)
                    self.panel.filter_tree(self.panel.search.text())
            self.update_dashboard()
        finally:self.updating=False
        self.refresh_steps()

    def update_dashboard(self):
        self.dashboard.update_data(self.panel.project,self.states,self.panel.production)

    def sync_pdf(self):
        p=self.panel.project
        source=p.source if p else self.panel.source
        number=1;regions=[];scope=""
        if p and source.suffix.lower()==".pdf":
            blocks=p.range_info(self.panel.selected)
            if blocks:number=blocks[0].start
            scope=f"Lecture {self.panel.selected:03}"
            for b in blocks:
                for f in b.figures:
                    if "pdf" in f:regions.append(dict(f["pdf"],caption=f.get("caption",""),sha256=f.get("sha256")))
            if self.editor and self.mode=="authoring":
                cited=self.editor.session.current["source_ids"]
                pages=sorted(self.editor.blocks[k]["start"] for k in cited if k in self.editor.blocks)
                if pages:number=pages[0]
        self.pdf.set_source(source,number,regions,scope)

    def lecture_selected(self,slide=None):
        if slide is not None:
            if self.mode!="authoring" and not self.set_mode("authoring"):return
            self.open_author(slide)
        elif self.mode=="authoring":self.open_author()
        if self.mode in ("planning","authoring"):self.sync_pdf()

    def clear_editor(self):
        if self.editor:
            self.author_layout.removeWidget(self.editor)
            self.editor.deleteLater()
        self.editor=None;self.team=None
        self.placeholder.show();self.placeholder_action.show()

    def open_author(self,slide=None):
        if self.panel.is_busy():
            self.clear_editor()
            self.placeholder.setText("Pause course production before editing its slides.")
            return
        p=self.panel.project
        if not p or not p.is_approved():
            self.clear_editor();self.placeholder.setText("Approve a course outline, then generate a lecture’s slides, notes and visuals.");return
        n=self.panel.selected
        if self.team and self.team.number==n and self.team.plan["revision"]==p.approved()["revision"] and self.states.get(n)==self.saved_state:
            if slide is not None and 0<=slide<len(self.editor.session.rows):self.editor.list.setCurrentRow(slide)
            return
        if not self.can_leave():return
        self.clear_editor()
        try:
            from b2s_agents import Team
            from b2s_studio import Editor
            team=Team(p.root,p.approved(),n)
            if not all(k in team.results for k in ("slides","notes","visuals")):
                self.placeholder.setText(f"Lecture {n:03} has no complete slide draft yet. Generate its slides, notes and visuals in AI production.")
                return
            board=team.board()
            self.saved_state=deepcopy(team.state)
            self.team=team
            editor=Editor(self.panel,board,min(slide or 0,len(board["slides"])-1),embedded=True,
                          on_save=self.save_rows,on_close=lambda:self.set_mode("planning"))
            editor.wpm=team.brief["wpm"]
            self.editor=editor;self.placeholder.hide();self.placeholder_action.hide()
            self.author_layout.addWidget(editor,1)
            editor.slide_changed.connect(lambda _:self.sync_pdf() if self.mode=="authoring" else None)
            editor.refresh();self.sync_pdf()
        except (ValueError,OSError,KeyError,TypeError) as exc:
            self.clear_editor();self.placeholder.setText(str(exc))

    def save_rows(self,rows):
        if not self.team or self.panel.is_busy():raise ValueError("Pause production before saving the lecture.")
        self.panel.check_current()
        from b2s_agents import Team
        fresh=Team(self.panel.root,self.panel.project.approved(),self.team.number)
        if fresh.state!=self.saved_state:raise ValueError("The lecture changed outside the editor. Reopen it to avoid overwriting newer work.")
        fresh.edit(rows)
        self.team=fresh;self.saved_state=deepcopy(fresh.state)
        if self.panel.production:
            self.panel.production.course.teams[fresh.number-1]=fresh
            self.panel.production.refresh()
        self.refresh_tree()

    def save(self):
        if self.mode=="research":self.w.save_script()
        elif self.mode=="authoring" and self.editor:self.editor.save()
        elif self.mode=="markdown":self.markdown.save()
        elif self.mode=="planning":self.panel.save_edit()

    def run(self):
        if self.mode=="research":self.w.run_file()
        elif self.mode=="authoring" and self.editor:self.editor.present()
        elif self.mode=="markdown":self.markdown.build()

    def focus(self):
        if self.mode in ("authoring","markdown"):
            for dock in (self.w.course_dock,self.pdf_dock,self.dashboard_dock):dock.hide()
        else:self.w.status.setText("Switch to Slide authoring to focus the canvas.")

    def theme(self,mode):
        from b2s_research_gui import STYLE
        mode="light" if mode=="light" else "dark"
        self.settings.setValue("theme",mode)
        size=int(self.settings.value("interface_font",15))
        css=LIGHT if mode=="light" else STYLE+DARK_EXTRAS
        sizes = {11: size-1, 12: size, 15: size+2, 16: size+4}
        self.w.setStyleSheet(re.sub(r"font-size:\s*(11|12|15|16)px",
                                    lambda match: f"font-size:{sizes[int(match[1])]}px", css))
        self.markdown.highlighter.set_theme(mode)
        for i in range(self.w.editors.count()):
            self.w.editors.widget(i).highlighter.set_theme(mode)

    def font(self,n):
        self.settings.setValue("interface_font",n);self.theme(str(self.settings.value("theme","dark")))

    def choose_design(self):
        if not self.panel.project or self.panel.is_busy():return
        if not self.can_leave():return
        from PySide6.QtWidgets import QDialog,QDialogButtonBox
        dialog=QDialog(self.w);dialog.setWindowTitle("Course slide design")
        layout=QFormLayout(dialog);theme=QComboBox();mode=QComboBox()
        for key,t in THEMES.items(): theme.addItem(t.name,key)
        mode.addItems(MODES)
        design=self.panel.design()
        theme.setCurrentIndex(theme.findData(design.theme));mode.setCurrentText(design.mode)
        layout.addRow("Theme",theme);layout.addRow("Color mode",mode)
        btn=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        btn.accepted.connect(dialog.accept);btn.rejected.connect(dialog.reject);layout.addRow(btn)
        if dialog.exec():
            self.panel.set_design(Design(theme.currentData(),mode.currentText()))
            if self.editor:
                self.editor.design=self.panel.design();self.editor.populate()
            if self.panel.production:self.panel.production.refresh()
