"""Lecture-scoped visual authoring and rehearsal windows."""
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import sys
import time

from PySide6.QtCore import Qt, QSize, QTimer, QProcess, QRectF, Signal
from PySide6.QtGui import QPixmap, QIcon, QPainter, QColor, QPen, QShortcut, QKeySequence
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QListWidget,QListWidgetItem,
    QPlainTextEdit,QAbstractItemView,QTabWidget,QWidget,QComboBox,QSpinBox,
    QCheckBox,QMessageBox,QPushButton,QSizePolicy,QSplitter,QScrollArea,QHBoxLayout)
import b2s_edit
import b2s_claude as claude
from b2s_gui import cloud_environment
from b2s_connection import OPENAI
from b2s_gui import box,button,label,FigureDialog
from b2s_layout import compose
from b2s_figures import catalog,checked_path,figure_entry,settings,PLACEMENTS
from b2s_draft import check,lesson_data,load


def picture(image):
    buf = BytesIO()
    image.save(buf,"PNG")
    pix = QPixmap()
    pix.loadFromData(buf.getvalue())
    return pix


class Canvas(QWidget):
    def __init__(self,editor=None):
        super().__init__()
        self.editor = editor
        self.pix = QPixmap()
        self.regions = {}
        self.drag = None
        self.arrange_drag=None
        self.ghost=None
        self.setMinimumSize(250,160)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
        self.setMouseTracking(True)

    def update_slide(self,pix,regions):
        self.pix,self.regions = pix,regions
        self.update()

    def frame(self):
        scale = min(self.width()/960,self.height()/540)
        return (self.width()-960*scale)/2,(self.height()-540*scale)/2,scale

    def paintEvent(self,event):
        if self.pix.isNull():
            return
        x,y,s = self.frame()
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.translate(x,y)
        p.scale(s,s)
        p.drawPixmap(QRectF(0,0,960,540),self.pix,QRectF(self.pix.rect()))
        boxes={k[8:]:v for k,v in self.regions.items() if k.startswith("Arrange ")}
        if boxes:
            p.setPen(QPen(QColor("#0d9892"),2,Qt.DashLine))
            for key,b in boxes.items():
                r=QRectF(*b)
                p.drawRect(r)
                p.fillRect(QRectF(r.right()-10,r.bottom()-10,20,20),QColor("#0d9892"))
            if self.ghost:
                p.setPen(QPen(QColor("#ce8d17"),3,Qt.DashLine)); p.drawRect(QRectF(*self.ghost))
        elif self.editor and "Figure" in self.regions and self.editor.tabs.currentIndex()==1:
            rect = QRectF(*self.regions["Figure"])
            p.setPen(QPen(QColor("#00796f"),2,Qt.DashLine))
            p.drawRect(rect)
            p.fillRect(QRectF(rect.right()-8,rect.bottom()-8,16,16),QColor("#00796f"))
        p.end()

    def point(self,event):
        x,y,s = self.frame()
        return (event.position().x()-x)/s,(event.position().y()-y)/s

    def hit(self,event):
        x,y = self.point(event)
        for key,rect in self.regions.items():
            if key.startswith("Arrange ") and QRectF(*rect).adjusted(-6,-6,6,6).contains(x,y):
                return key
        if self.editor and "science" in self.editor.session.current and 222<=y<=490 and 52<=x<=908:
            return "Science"
        for key in ("Title","Body","Equation","Formula","Figure"):
            if key in self.regions and QRectF(*self.regions[key]).adjusted(-6,-6,6,6).contains(x,y):
                return key

    def mousePressEvent(self,event):
        if not self.editor or event.button()!=Qt.LeftButton:
            return
        key = self.hit(event)
        if key and key.startswith("Arrange "):
            x,y=self.point(event); a,b,w,h=self.regions[key]
            self.arrange_drag=(key[8:],x,y,(a,b,w,h),x>a+w-20 and y>b+h-20)
            self.ghost=(a,b,w,h)
            self.setCursor(Qt.SizeFDiagCursor if self.arrange_drag[-1] else Qt.ClosedHandCursor)
        elif key in ("Title","Body"):
            self.editor.tabs.setCurrentIndex(0)
            field = self.editor.fields[key.lower()]
            field.setFocus()
            field.selectAll()
        elif key in ("Equation","Formula"):
            self.editor.tabs.setCurrentIndex(1)
            self.editor.expr.setFocus()
        elif key=="Science":
            self.editor.tabs.setCurrentIndex(1)
            self.editor.lab()
        elif key=="Figure":
            self.editor.tabs.setCurrentIndex(1)
            x,y = self.point(event)
            l,t,w,h = self.regions[key]
            self.drag = (x,y,(l,t,w,h),self.regions["frame"],self.editor.scale.value(),
                         x>l+w-15 and y>t+h-15)
            self.editor.end_group()

    def mouseDoubleClickEvent(self,event):
        if self.editor and event.button()==Qt.LeftButton:
            key=self.hit(event)
            if key and key.startswith("Arrange "):
                self.arrange_drag=None;self.ghost=None;self.update()
                name=key[8:]
                if name in ("Title","Body"):
                    self.editor.tabs.setCurrentIndex(0)
                    field=self.editor.fields[name.lower()];field.setFocus();field.selectAll()
                else:self.editor.tabs.setCurrentIndex(1)

    def mouseMoveEvent(self,event):
        if not self.editor:
            return
        if self.arrange_drag:
            key,u,v,(a,b,w,h),resize=self.arrange_drag
            x,y=self.point(event)
            self.ghost=(a,b,max(100,w+x-u),max(40,h+y-v)) if resize else (a+x-u,b+y-v,w,h)
            self.update(); return
        if not self.drag:
            key = self.hit(event)
            self.setCursor(Qt.OpenHandCursor if key and (key=="Figure" or key.startswith("Arrange ")) else Qt.IBeamCursor if key else Qt.ArrowCursor)
            return
        x,y = self.point(event)
        u,v,(l,t,w,h),(a,b,fw,fh),scale,resize = self.drag
        if resize:
            self.editor.scale.setValue(round(scale*(1+(x-u)/w)))
        else:
            if fw-w>1:
                self.editor.xpos.setValue(round(100*(l-a+x-u)/(fw-w)))
            if fh-h>1:
                self.editor.ypos.setValue(round(100*(t-b+y-v)/(fh-h)))

    def mouseReleaseEvent(self,event):
        if self.arrange_drag:
            key=self.arrange_drag[0]; rect=self.ghost
            self.arrange_drag=None; self.ghost=None
            if rect and tuple(rect)!=tuple(self.regions.get("Arrange "+key,())): self.editor.move_element(key,rect)
            self.update(); return
        if self.drag:
            self.drag = None
            self.editor.end_group()
            self.editor.refresh()


class Presenter(QDialog):
    def __init__(self,parent,rows,start,render):
        super().__init__(parent)
        self.setWindowTitle("Presenter view")
        self.setStyleSheet("QDialog,QFrame {background:#0d2032;color:white} QLabel {color:#ebf4fa} "
                           "QPlainTextEdit {background:#172f43;color:white;font-size:19px;border:0;padding:14px}"
                           "QPushButton {color:#113344} QPushButton#main {color:white}")
        self.resize(1240,760)
        self.rows,self.index,self.render = rows,start,render
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18,15,18,15)
        header = box(layout,horizontal=True)
        self.counter = label("","section")
        header.addWidget(self.counter,1)
        self.clock = label("00:00","section")
        header.addWidget(self.clock)
        header.addWidget(button("Show / hide notes",self.toggle))
        header.addWidget(button("Exit",self.reject))
        body = box(layout,horizontal=True,stretch=1,gap=20)
        self.slide = Canvas()
        body.addWidget(self.slide,7)
        self.panel = QWidget()
        side = QVBoxLayout(self.panel)
        side.addWidget(label("UP NEXT","section"))
        self.next_slide = Canvas()
        side.addWidget(self.next_slide,2)
        side.addWidget(label("SPEAKER NOTES","section"))
        self.notes = QPlainTextEdit()
        self.notes.setReadOnly(True)
        side.addWidget(self.notes,4)
        body.addWidget(self.panel,3)
        bar = box(layout,horizontal=True)
        self.prev = button("←  Previous",lambda:self.step(-1))
        self.next = button("Next  →",lambda:self.step(1),"main")
        bar.addWidget(self.prev)
        bar.addWidget(label("Arrow keys to navigate     ·     N   Notes     ·     F   Full screen     ·     Esc   Exit"),1)
        bar.addWidget(self.next)
        self.started = time.monotonic()
        timer = QTimer(self)
        timer.timeout.connect(self.tick)
        timer.start(1000)
        for key,callback in (("Right",lambda:self.step(1)),("Left",lambda:self.step(-1)),
                             ("Space",lambda:self.step(1)),("N",self.toggle),
                             ("F",lambda:self.showNormal() if self.isFullScreen() else self.showFullScreen())):
            QShortcut(QKeySequence(key),self,activated=callback)
        self.step(0)

    def tick(self):
        elapsed = int(time.monotonic()-self.started)
        self.clock.setText(f"{elapsed//60:02}:{elapsed%60:02}")

    def toggle(self):
        self.panel.setVisible(self.panel.isHidden())

    def step(self,delta):
        self.index = max(0,min(self.index+delta,len(self.rows)-1))
        i = self.index
        self.counter.setText(f"Presenter view    /    Slide {i+1} of {len(self.rows)}")
        self.slide.update_slide(self.render(i),{})
        self.notes.setPlainText(self.rows[i]["notes"])
        self.prev.setEnabled(i>0)
        self.next.setEnabled(i+1<len(self.rows))
        self.next_slide.update_slide(self.render(i+1) if i+1<len(self.rows) else QPixmap(),{})


class Editor(QDialog):
    slide_changed=Signal(int)
    def __init__(self,parent,board,index, *, embedded=False, on_save=None, on_close=None):
        super().__init__(parent)
        self.host=parent
        self.embedded=embedded
        self.on_save=on_save
        self.on_close=on_close
        if embedded:
            self.setWindowFlags(Qt.Widget)
        self.setWindowTitle("Visual authoring studio")
        self.setObjectName("base")
        self.resize(1380,840)
        self.setStyleSheet("""QTabWidget::pane {border:0;background:white}
        QTabBar::tab {padding:10px 12px;color:#516c80;background:#eff3f7}
        QTabBar::tab:selected {color:#006e63;background:#dff5ef;font-weight:700}
        QListWidget::item {padding:8px}""")
        if embedded:
            self.setStyleSheet("")
        self.original = deepcopy(board["slides"])
        self.session = b2s_edit.Session(self.original,index)
        lesson,self.blocks,self.visuals = lesson_data(load(parent.root/"approved.json"),board["lesson"])
        self.lesson_title = lesson["title"]
        self.images = catalog(self.blocks)
        self.wpm = load(parent.root/"approved.json")["wpm"]
        self.target_words = board.get("target_words",sum(len(r["notes"].split()) for r in self.original))
        self.source = Path(parent.data["source"]).resolve()
        self.root = self.source if self.source.is_dir() else self.source.parent
        self.design = parent.design()
        self.loading = True
        self.group = None
        self.proc = None
        self.file_cache = {}
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.refresh)
        self.pause = QTimer(self)
        self.pause.setSingleShot(True)
        self.pause.timeout.connect(self.end_group)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(*((8,8,8,8) if embedded else (18,15,18,15)))
        layout.setSpacing(7 if embedded else 12)
        top = box(layout,horizontal=True)
        top.addWidget(label("Visual studio","heading"))
        top.addWidget(label(lesson["title"][:51],"muted"),1)
        self.undo_btn = button("↶  Undo",lambda:self.undo(False))
        self.redo_btn = button("↷  Redo",lambda:self.undo(True))
        self.arrange=QCheckBox("Arrange elements")
        self.arrange.toggled.connect(self.toggle_arrange)
        top.addWidget(self.arrange)
        top.addWidget(button("Cited visuals",self.cited,"main"))
        top.addWidget(button("Visual coverage",self.coverage,"main"))
        top.addWidget(button("Preview & optimize",self.optimize))
        top.addWidget(self.undo_btn)
        top.addWidget(self.redo_btn)
        top.addWidget(button("▶  Present",self.present,"dark"))
        self.workspace = QWidget()
        layout.addWidget(self.workspace,1)
        main = QVBoxLayout(self.workspace)
        main.setContentsMargins(0,0,0,0)
        body = box(main,horizontal=True,stretch=1,gap=12)
        left = box(body,"card",pad=7 if embedded else 12,stretch=2 if embedded else 3,gap=7)
        self.heading = label("","eyebrow")
        left.addWidget(self.heading)
        left.addWidget(label("Drag to reorder","muted"))
        self.list = QListWidget()
        self.list.setIconSize(QSize(104,59))
        if embedded:
            self.list.setMinimumWidth(115)
            self.list.setIconSize(QSize(96,54))
        self.list.setWordWrap(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        self.list.setDefaultDropAction(Qt.MoveAction)
        self.list.model().rowsMoved.connect(self.moved)
        self.list.currentRowChanged.connect(self.select)
        left.addWidget(self.list,1)
        tools = box(left,horizontal=True,gap=5)
        for name,fn in [("+  Add",lambda:self.insert(False)),("Copy",lambda:self.insert(True)),("Delete",self.delete)]:
            control = button(name,fn)
            control.setStyleSheet("padding:7px")
            tools.addWidget(control)
        middle = box(body,stretch=8,gap=10)
        self.canvas = Canvas(self)
        middle.addWidget(self.canvas,6)
        notes = box(middle,"card",pad=14,stretch=3,gap=8)
        row = box(notes,horizontal=True)
        row.addWidget(label("Speaker notes","section"),1)
        self.duration = label("","muted")
        row.addWidget(self.duration)
        self.fields = {"notes":QPlainTextEdit()}
        notes.addWidget(self.fields["notes"],1)
        side = box(body,"card",pad=7 if embedded else 12,stretch=4,gap=7)
        side.addWidget(label("SLIDE INSPECTOR","eyebrow"))
        self.tabs = QTabWidget()
        side.addWidget(self.tabs,1)
        def tab(title):
            w = QWidget()
            if embedded and title!="Sources":
                scroll=QScrollArea();scroll.setWidgetResizable(True)
                scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
                scroll.setWidget(w);self.tabs.addTab(scroll,title)
            else:self.tabs.addTab(w,title)
            col = QVBoxLayout(w)
            col.setContentsMargins(3,14,3,5)
            return col
        content = tab("Text")
        for key,title,h in [("title","Title",78),("body","Slide text",120)]:
            content.addWidget(label(title,"section"))
            field = self.fields[key] = QPlainTextEdit()
            field.setFixedHeight(h)
            content.addWidget(field)
        self.lock = QCheckBox("Lock against AI changes")
        content.addWidget(self.lock)
        self.lock.toggled.connect(lambda:self.change("lock"))
        content.addStretch()
        for key,widget in self.fields.items():
            widget.setUndoRedoEnabled(False)
            widget.textChanged.connect(lambda k=key:self.change(k))
            widget.selectionChanged.connect(lambda k=key:self.selected_text(k))
        visual = tab("Visual")
        self.kind = QComboBox()
        self.kind.addItem("No visual",None)
        self.kind.addItem("Write an equation","custom")
        for key,info in self.visuals.items():
            title = ("Equation   ·   "+info["equation"]) if "equation" in info else "Figure   ·   "+self.images[key]["caption"]
            self.kind.addItem(title[:60],key)
        self.kind.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        visual.addWidget(self.kind)
        self.lab_btn = button("Scientific visuals…",self.lab,"dark")
        visual.addWidget(self.lab_btn)
        visual.addWidget(button("Scientific animation…",self.motion,"main"))
        visual.addWidget(button("Visual story · Attention…",self.story,"main"))
        self.science_summary = label("","muted",True)
        visual.addWidget(self.science_summary)
        self.math = QWidget()
        math = QVBoxLayout(self.math)
        math.setContentsMargins(0,8,0,0)
        math.addWidget(label("Equation","section"))
        math.addWidget(label("Enter one MathText expression without dollar signs.","muted",True))
        self.expr = QPlainTextEdit()
        self.expr.setUndoRedoEnabled(False)
        self.expr.setStyleSheet("font-family:monospace;font-size:15px")
        self.expr.setMaximumHeight(125)
        math.addWidget(self.expr)
        snippets = box(math,horizontal=True,gap=5)
        for name,expr in [("a / b",r"\frac{a}{b}"),("√x",r"\sqrt{x}"),("Σ",r"\sum_{i=1}^{N}")]:
            snippets.addWidget(button(name,lambda e=expr:self.expr.insertPlainText(e)))
        math.addWidget(button("Restore source",self.restore_equation))
        math.addStretch()
        visual.addWidget(self.math)
        self.fig = QWidget()
        fig = QVBoxLayout(self.fig)
        fig.setContentsMargins(0,8,0,0)
        self.placement = QComboBox()
        self.placement.addItems(["Automatic","Side by side","Wide","Full screen"])
        fig.addWidget(self.placement)
        self.scale,self.xpos,self.ypos = QSpinBox(),QSpinBox(),QSpinBox()
        for name,widget in [("Size",self.scale),("Horizontal",self.xpos),("Vertical",self.ypos)]:
            bar = box(fig,horizontal=True)
            bar.addWidget(label(name),1)
            widget.setRange(25 if widget==self.scale else 0,100)
            widget.setSuffix("%")
            bar.addWidget(widget)
            widget.valueChanged.connect(lambda:self.change("position"))
        fig.addWidget(button("Crop figure…",self.crop))
        self.figure_hint=label("Drag the figure within its frame. Drag the corner to resize.","muted",True)
        fig.addWidget(self.figure_hint)
        visual.addWidget(self.fig)
        visual.addStretch()
        self.placement.currentIndexChanged.connect(lambda:self.change("position"))
        self.kind.currentIndexChanged.connect(self.choose_visual)
        self.expr.textChanged.connect(lambda:self.change("equation"))
        appearance=tab("Style")
        appearance.addWidget(label("Slide layout","section"))
        self.layout_choice=QComboBox();appearance.addWidget(self.layout_choice)
        self.layout_choice.currentIndexChanged.connect(self.change_style)
        appearance.addWidget(label("Text family","section"))
        self.font_choice=QComboBox()
        for name,value in (("Automatic","auto"),("DejaVu Sans","sans"),("DejaVu Serif","serif")):
            self.font_choice.addItem(name,value)
        appearance.addWidget(self.font_choice);self.font_choice.currentIndexChanged.connect(self.change_style)
        self.style_sizes={};self.style_colors={}
        for key,title,lo,hi in (("title","Title",26,54),("body","Body",18,36)):
            bar=box(appearance,horizontal=True,gap=4)
            bar.addWidget(label(title+" max. size"),1)
            size=QSpinBox();size.setRange(lo-1,hi);size.setSpecialValueText("Auto");size.setSuffix(" pt")
            self.style_sizes[key]=size;bar.addWidget(size);size.valueChanged.connect(self.change_style)
            color=QComboBox()
            for name,value in (("Automatic",None),("Dark ink","102D42"),("Teal","006D69"),("Indigo","234CCC"),("White","FFFFFF"),("Warm gold","FFB858")):
                color.addItem(name,value)
            appearance.addWidget(label(title+" color"));appearance.addWidget(color)
            self.style_colors[key]=color;color.currentIndexChanged.connect(self.change_style)
        appearance.addWidget(button("Reset text properties",self.reset_style))
        appearance.addWidget(label("Text fits automatically up to the selected sizes. Invalid contrast or overlap is rejected on save.","muted",True))
        appearance.addStretch()
        sources = tab("Sources")
        sources.addWidget(label("Check passages used on this slide.","muted",True))
        self.citations = QListWidget()
        self.citations.setWordWrap(True)
        self.citations.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for key,block in self.blocks.items():
            unit = "page" if block["file"].lower().endswith(".pdf") else "line"
            item = QListWidgetItem(f'{block["file"]} · {unit} {block["start"]}\n{block["text"][:145]}')
            item.setData(Qt.UserRole,key)
            item.setToolTip(block["text"][:1200])
            self.citations.addItem(item)
        self.citations.itemChanged.connect(lambda:self.change("sources"))
        sources.addWidget(self.citations,1)
        self.tabs.currentChanged.connect(lambda:self.canvas.update())
        self.rewrite_label=label("AI REWRITE","eyebrow")
        side.addWidget(self.rewrite_label)
        self.action = QComboBox()
        self.action.addItems(list(b2s_edit.ACTIONS))
        side.addWidget(self.action)
        self.ai = button("Rewrite selection",self.rewrite)
        side.addWidget(self.ai)
        self.ai_hint = label("","muted",True)
        side.addWidget(self.ai_hint)
        if embedded:
            for widget in (self.rewrite_label,self.action,self.ai,self.ai_hint):
                widget.hide()
        if embedded:
            # Native handles give independent control over canvas, notes and inspector.
            self.author_splitter=QSplitter(Qt.Horizontal)
            for section in (left,middle,side):
                widget=section.parentWidget()
                body.removeWidget(widget);self.author_splitter.addWidget(widget)
            body.addWidget(self.author_splitter,1)
            self.author_splitter.setStretchFactor(1,1)
            self.author_splitter.setSizes([155,650,290])
            self.notes_splitter=QSplitter(Qt.Vertical)
            middle.removeWidget(self.canvas)
            panel=notes.parentWidget();middle.removeWidget(panel)
            self.notes_splitter.addWidget(self.canvas);self.notes_splitter.addWidget(panel)
            self.notes_splitter.setStretchFactor(0,3);self.notes_splitter.setStretchFactor(1,1)
            self.notes_splitter.setSizes([500,220]);middle.addWidget(self.notes_splitter,1)
        bottom = box(layout,horizontal=True)
        self.status = label("","muted",True)
        bottom.addWidget(self.status,1)
        self.stop = button("Stop",self.cancel_job)
        self.stop.hide()
        bottom.addWidget(self.stop)
        bottom.addWidget(button("Close editor" if embedded else "Cancel",self.reject))
        self.save_btn = button("Save and review",self.save,"main")
        bottom.addWidget(self.save_btn)
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        QShortcut(QKeySequence("Ctrl+Z"),self,activated=lambda:self.undo(False))
        QShortcut(QKeySequence("Ctrl+Shift+Z"),self,activated=lambda:self.undo(True))
        QShortcut(QKeySequence("Ctrl+Y"),self,activated=lambda:self.undo(True))
        if not embedded:
            QShortcut(QKeySequence("Ctrl+S"),self,activated=self.save)
            QShortcut(QKeySequence("F5"),self,activated=self.present)
        self.populate()

    def render(self,i,geometry=None,override=None,count=None):
        row = self.session.rows[i] if override is None else override
        entry = dict(title=row["title"] or "Title",body=row["body"] or "Slide text")
        for key in ("layout","element_boxes","text_style"):
            if key in row:
                entry[key] = row[key]
        pages = sorted({self.blocks[k]["start"] for k in row["source_ids"]
                        if self.blocks[k]["file"].lower().endswith(".pdf")})
        if pages:
            entry["citation"] = self.source.name+" · p. "+", ".join(map(str,pages))
        key = row["visual"]
        if "science" in row:
            entry["science"] = row["science"]
        elif "equation_edit" in row:
            if not row["equation_edit"].strip():
                raise ValueError("Enter an equation or choose No visual.")
            entry["equation"] = row["equation_edit"]
        elif key in self.images:
            image = self.images[key]
            entry.update(figure_entry(row,image))
            if key not in self.file_cache:
                self.file_cache[key] = checked_path(self.root,image)[1]
            entry["_pdf_bytes"] = self.file_cache[key]
        elif key:
            entry["equation"] = self.visuals[key]["equation"]
        return picture(compose(None,entry,i+1,len(self.session.rows) if count is None else count,self.root,self.design,geometry))

    def thumbnail(self,i,pix):
        item = self.list.item(i)
        name=self.session.rows[i]["title"] or "Untitled"
        item.setText(f"{i+1:02}" if self.embedded else f"{i+1:02}   "+name)
        item.setToolTip(f"{i+1:02} · {name}")
        item.setIcon(QIcon(pix.scaled(192,108,Qt.KeepAspectRatio,Qt.SmoothTransformation)) if not pix.isNull() else QIcon())

    def populate(self):
        self.loading = True
        self.list.clear()
        self.heading.setText(f"SLIDES    /    {len(self.session.rows)}")
        for i in range(len(self.session.rows)):
            self.list.addItem("")
            try:
                pix = self.render(i)
            except (ValueError,OSError):
                pix = QPixmap()
            self.thumbnail(i,pix)
        self.list.setCurrentRow(self.session.index)
        self.loading = False
        self.select(self.session.index)

    def select(self,i):
        if self.loading or i<0:
            return
        self.end_group()
        self.session.index = i
        row = self.session.current
        self.loading = True
        self.active = None
        for key,field in self.fields.items():
            field.setPlainText(row[key])
        self.lock.setChecked(row["locked"])
        self.arrange.setChecked("element_boxes" in row)
        self.load_style(row)
        self.arrange_controls(row)
        key = row["visual"]
        if self.kind.findData("science")>=0:
            self.kind.removeItem(self.kind.findData("science"))
        if "science" in row:
            from b2s_science import TEMPLATES
            spec = row["science"]
            self.kind.addItem(TEMPLATES[spec["kind"]][0],"science")
            self.kind.setCurrentIndex(self.kind.count()-1)
            self.science_summary.setText(spec["note"])
        else:
            self.kind.setCurrentIndex(self.kind.findData(key) if key else int("equation_edit" in row))
        self.science_summary.setVisible("science" in row)
        self.lab_btn.setText("Edit scientific visual…" if "science" in row else "Scientific visuals…")
        self.source_expr = self.visuals.get(key,{}).get("equation","")
        self.expr.setPlainText(row.get("equation_edit",self.source_expr))
        self.math.setVisible(bool(self.source_expr) or "equation_edit" in row)
        self.fig.setVisible(key in self.images)
        view = settings(row.get("figure_view",{}))
        self.placement.setCurrentIndex(PLACEMENTS.index(view["placement"]))
        self.scale.setValue(view["scale"])
        self.xpos.setValue(view["x"])
        self.ypos.setValue(view["y"])
        for j in range(self.citations.count()):
            item = self.citations.item(j)
            item.setCheckState(Qt.Checked if item.data(Qt.UserRole) in row["source_ids"] else Qt.Unchecked)
        self.loading = False
        self.refresh()
        self.slide_changed.emit(i)

    def moved(self,parent,first,last,target,dest):
        self.session.move(first,dest-int(dest>first))
        self.loading = True
        QTimer.singleShot(0,self.populate)

    def insert(self,duplicate):
        self.session.insert(duplicate)
        self.populate()
        self.tabs.setCurrentIndex(0)
        self.fields["notes" if duplicate else "title"].setFocus()

    def delete(self):
        try:
            self.session.delete()
            self.populate()
        except ValueError as exc:
            self.status.setText(str(exc))

    def undo(self,redo):
        if not self.proc and not self.loading:
            self.session.undo(redo)
            self.populate()

    def end_group(self):
        self.group = None

    def change(self,key):
        if self.loading:
            return
        row = self.session.current
        if key=="sources":
            ids = [item.data(Qt.UserRole) for item in
                   (self.citations.item(j) for j in range(self.citations.count()))
                   if item.checkState()==Qt.Checked]
            visual = row["visual"]
            if visual and self.visuals[visual]["source"] not in ids:
                self.select(self.session.index)
                self.status.setText("Remove the visual before removing its source.")
                return
        if self.group!=key or key in ("sources","lock"):
            self.session.remember()
            self.group = key
        self.pause.start(500)
        if key in self.fields:
            row[key] = self.fields[key].toPlainText()
        elif key=="lock":
            row["locked"] = self.lock.isChecked()
        elif key=="position":
            row["figure_view"] = dict(row.get("figure_view",{}),scale=self.scale.value(),
                placement=PLACEMENTS[self.placement.currentIndex()],x=self.xpos.value(),y=self.ypos.value())
        elif key=="sources":
            row["source_ids"] = ids
        elif key=="equation":
            value = self.expr.toPlainText().strip()
            if self.source_expr and self.source_expr==value:
                row.pop("equation_edit",None)
            else:
                row["equation_edit"] = value
        self.timer.start(100)

    def load_style(self,row):
        self.layout_choice.clear();self.layout_choice.addItem("Automatic",None)
        visual="science" if "science" in row else "equation" if ("equation_edit" in row or self.visuals.get(row.get("visual"),{}).get("equation")) else "figure" if row.get("visual") else None
        layouts=(visual,"worked-example") if visual else ("title","concept","worked-example","recap")
        for kind in layouts:self.layout_choice.addItem(kind.replace("-"," ").title(),kind)
        self.layout_choice.setCurrentIndex(max(0,self.layout_choice.findData(row.get("layout"))))
        style=row.get("text_style",{})
        self.font_choice.setCurrentIndex(max(0,self.font_choice.findData(style.get("font","auto"))))
        for key,w in self.style_sizes.items():
            w.setValue(style.get(key+"_size",w.minimum()))
        for key,w in self.style_colors.items():
            w.setCurrentIndex(max(0,w.findData(style.get(key+"_color"))))

    def change_style(self,*_):
        if self.loading:return
        row=self.session.current
        self.session.remember()
        style={}
        if self.font_choice.currentData()!="auto":style["font"]=self.font_choice.currentData()
        for key,w in self.style_sizes.items():
            if w.value()!=w.minimum():style[key+"_size"]=w.value()
        for key,w in self.style_colors.items():
            if w.currentData():style[key+"_color"]=w.currentData()
        if style:row["text_style"]=style
        else:row.pop("text_style",None)
        if self.layout_choice.currentData():row["layout"]=self.layout_choice.currentData()
        else:row.pop("layout",None)
        self.refresh()

    def reset_style(self):
        self.session.remember()
        self.session.current.pop("text_style",None);self.session.current.pop("layout",None)
        self.select(self.session.index)

    def arrange_controls(self,row):
        manual="element_boxes" in row
        self.placement.setEnabled(not manual)
        self.figure_hint.setText("Drag the visual frame or its resize handle; adjust the image within it with the controls above." if manual else "Drag the figure within its frame. Drag the corner to resize.")
        self.layout_choice.setEnabled(not manual)

    def toggle_arrange(self,enabled):
        if self.loading:
            return
        row=self.session.current
        if enabled:
            from b2s_layout import manual_boxes
            if row.get("science"):
                from b2s_motion import SCENES
                from b2s_story import STEPS
                if row["science"]["kind"] in SCENES or row["science"]["kind"] in STEPS:
                    self.loading=True; self.arrange.setChecked(False); self.loading=False
                    self.status.setText("Animated sequences retain their automatic layout.")
                    return
            self.session.remember()
            row["element_boxes"]=manual_boxes(bool(row.get("visual") or "science" in row or "equation_edit" in row))
            try:
                self.render(self.session.index)
            except (ValueError,OSError) as exc:
                self.session.undo(); self.select(self.session.index); self.status.setText(str(exc)); return
        elif "element_boxes" in row:
            self.session.remember()
            row.pop("element_boxes")
        self.arrange_controls(row)
        self.refresh()

    def move_element(self,key,rect):
        row=self.session.current
        if key not in row.get("element_boxes",{}):
            return False
        original=deepcopy(row["element_boxes"])
        row["element_boxes"][key]=[round(v,1) for v in rect]
        try:
            self.render(self.session.index)
        except (ValueError,OSError) as exc:
            row["element_boxes"]=original
            self.refresh(); self.status.setText(str(exc))
            return False
        changed=row["element_boxes"]
        row["element_boxes"]=original
        self.session.remember()
        row["element_boxes"]=changed
        self.refresh()
        return True

    def choose_visual(self):
        if self.loading:
            return
        self.session.remember()
        row = self.session.current
        key = self.kind.currentData()
        for k in ("figure_view","equation_edit","layout","science","element_boxes"):
            row.pop(k,None)
        row["visual"] = None if key=="custom" else key
        if key=="custom":
            row["equation_edit"] = ""
        elif key:
            source = self.visuals[key]["source"]
            if source not in row["source_ids"]:
                row["source_ids"].append(source)
        self.select(self.session.index)

    def optimize(self):
        from b2s_optimize_gui import Optimize
        self.end_group()
        dialog = Optimize(self)
        if dialog.exec():
            self.populate()
        dialog.deleteLater()

    def coverage(self):
        from b2s_coverage import Coverage
        self.end_group()
        dialog = Coverage(self)
        if dialog.exec():
            self.populate()
            self.tabs.setCurrentIndex(1)
        dialog.deleteLater()

    def cited(self):
        from b2s_lab import Library
        self.end_group()
        dialog=Library(self)
        if dialog.exec() and dialog.use.isEnabled():
            self.session.remember()
            dialog.edited.pop("element_boxes",None)
            self.session.rows[self.session.index]=dialog.edited
            self.select(self.session.index)
            self.tabs.setCurrentIndex(1)
        dialog.deleteLater()

    def motion(self):
        from b2s_motion_gui import Motion
        dialog=Motion(self)
        if dialog.exec() and dialog.edited:
            self.session.remember()
            dialog.edited.pop("element_boxes",None)
            self.session.rows[self.session.index]=dialog.edited
            self.session.current.pop("element_boxes",None)
            self.populate()
        dialog.deleteLater()

    def story(self):
        from b2s_story_gui import Story
        dialog = Story(self)
        if dialog.exec() and dialog.edited:
            self.session.remember()
            for row in dialog.edited:row.pop("element_boxes",None)
            self.session.rows[dialog.start:dialog.start+4] = dialog.edited
            self.populate()
        dialog.deleteLater()

    def lab(self):
        from b2s_lab import Lab
        dialog = Lab(self)
        if dialog.exec():
            self.session.remember()
            self.session.rows[self.session.index] = dialog.edited
            self.session.current.pop("element_boxes",None)
            self.select(self.session.index)
        dialog.deleteLater()

    def restore_equation(self):
        self.expr.setPlainText(self.source_expr)

    def crop(self):
        s = self.session
        dialog = FigureDialog(self,self.root,self.images,s.current,s.index+1,len(s.rows),self.design)
        if dialog.exec() and dialog.edited!=s.current:
            s.remember()
            s.rows[s.index] = dialog.edited
            self.select(s.index)

    def refresh(self):
        self.timer.stop()
        s = self.session
        self.undo_btn.setEnabled(bool(s.past) and not self.proc)
        self.redo_btn.setEnabled(bool(s.future) and not self.proc)
        words = len(s.current["notes"].split())
        self.duration.setText(f"{words} words   ·   ~{round(60*words/self.wpm)} sec")
        self.selected_text(self.active)
        regions = {}
        hint = "Click a slide element to edit it.    F5   Present      Ctrl+S   Save"
        try:
            pix = self.render(s.index,regions)
            equation=s.current.get("equation_edit") or self.visuals.get(s.current["visual"],{}).get("equation")
            if equation:
                from b2s_evidence import arithmetic
                hint=arithmetic(equation)
            if not s.current["notes"] or any(i!=s.index and row["notes"]==s.current["notes"] for i,row in enumerate(s.rows)):
                hint = "Write unique speaker notes for this slide before saving."
        except (ValueError,OSError) as exc:
            pix = QPixmap()
            hint = str(exc)[:155]
        self.canvas.update_slide(pix,regions)
        self.thumbnail(s.index,pix)
        if not self.proc:
            self.status.setText(hint)

    def validate(self):
        self.timer.stop()
        self.file_cache.clear()
        try:
            check(self.session.rows,self.blocks,self.visuals)
            for i in range(len(self.session.rows)):
                try:
                    self.render(i)
                except (ValueError,OSError) as exc:
                    raise ValueError(f"Slide {i+1} · {exc}") from exc
        except ValueError as exc:
            msg = str(exc)
            missing = self.blocks.keys()-{k for r in self.session.rows for k in r["source_ids"]}
            if missing:
                msg += ". In Sources, assign "+", ".join(str(self.blocks[k]["start"]) for k in sorted(missing))+" (line or page)."
            self.status.setText(msg[:220])
            return False
        return True

    def save(self):
        if not self.proc and self.validate():
            if self.embedded:
                try:
                    self.on_save(deepcopy(self.session.rows))
                except (ValueError,OSError,KeyError) as exc:
                    self.status.setText(str(exc)); return
                self.original=deepcopy(self.session.rows)
                self.status.setText("Saved locally. Run the reviewer again if the slides changed.")
            else:
                self.accept()

    def reject(self):
        if self.session.rows!=self.original and QMessageBox.question(self,"Discard edits?",
                "Discard all unsaved changes in this lecture?")!=QMessageBox.Yes:
            return
        self.cancel_job()
        if self.embedded:
            self.on_close()
        else:
            super().reject()

    def present(self):
        if not self.proc and self.validate():
            p = Presenter(self,self.session.rows,self.session.index,self.render)
            p.showFullScreen()
            p.exec()
            p.deleteLater()

    def selected_text(self,key):
        if self.loading:
            return
        if self.embedded:
            self.ai.setEnabled(False)
            return
        if key and self.fields[key].textCursor().hasSelection():
            self.active = key
        row = self.session.current
        enabled = False
        if row["locked"]:
            hint = "Unlock this slide to use AI."
        elif row["model"]=="offline-fixture":
            hint = "Select AI generation when creating your course to enable rewrites."
        elif self.active and self.fields[self.active].textCursor().hasSelection():
            hint = self.active.capitalize()+"   ·   "+row["model"]
            enabled = True
        else:
            hint = "Select words in the title, slide text or notes."
        self.ai.setEnabled(enabled)
        self.ai_hint.setText(hint)

    def rewrite(self):
        if self.proc or not self.ai.isEnabled():
            return
        row = self.session.current
        cursor = self.fields[self.active].textCursor()
        self.job = dict(model=row["model"],field=self.active,selected=cursor.selectedText().replace("\u2029","\n"),
                        action=self.action.currentText(),sources=[self.blocks[k]["text"] for k in row["source_ids"]])
        self.cursor = cursor
        self.run_job()

    def run_job(self):
        self.timer.stop()
        self.workspace.setEnabled(False)
        for b in (self.undo_btn,self.redo_btn,self.save_btn):
            b.setEnabled(False)
        self.stop.show()
        self.status.setText("Preparing rewrite with "+self.job["model"]+"…")
        p = self.proc = QProcess(self)
        provider = claude.KEY if claude.active(self.job["model"]) else OPENAI
        cloud_environment(p,self.host,provider if self.job.get("consent") else None)
        def send():
            p.write(json.dumps(self.job).encode())
            p.closeWriteChannel()
        p.started.connect(send)
        p.finished.connect(lambda *args:self.finished_job(p))
        p.errorOccurred.connect(lambda e:self.finished_job(p) if e==QProcess.FailedToStart else None)
        p.start(sys.executable,["-u",str(Path(b2s_edit.__file__).resolve())])

    def cancel_job(self):
        if self.proc:
            p = self.proc
            self.proc = None
            p.kill()
            p.waitForFinished(1500)
            p.deleteLater()
            self.reset_job()
            self.status.setText("Rewrite stopped. Selection unchanged.")

    def reset_job(self):
        self.stop.hide()
        self.workspace.setEnabled(True)
        self.save_btn.setEnabled(True)
        self.refresh()

    def finished_job(self,p):
        if self.proc is not p:
            return
        self.proc = None
        self.reset_job()
        p.deleteLater()
        try:
            result = json.loads(bytes(p.readAllStandardOutput()))
        except ValueError:
            self.status.setText(bytes(p.readAllStandardError()).decode(errors="replace")[-190:] or "Rewrite failed.")
            return
        cloud = "preview" in result
        dialog = QDialog(self)
        dialog.setWindowTitle("Confirm cloud request" if cloud else "Review rewrite")
        dialog.resize(640,440)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("Send to "+claude.provider(self.job["model"])+"?" if cloud else self.job["action"]+" selection","heading"))
        layout.addWidget(label(self.job["model"],"muted"))
        if cloud:
            layout.addWidget(label("Estimated cost    "+result["estimate"],"badge",True))
        if not cloud:
            before = QPlainTextEdit(self.job["selected"])
            before.setReadOnly(True)
            layout.addWidget(before)
            layout.addWidget(label("Suggested replacement","section"))
        value = QPlainTextEdit(json.dumps(result["preview"],indent=2,ensure_ascii=False) if cloud else result["replacement"])
        value.setReadOnly(cloud)
        layout.addWidget(value)
        buttons = box(layout,horizontal=True)
        buttons.addStretch()
        buttons.addWidget(button("Cancel",dialog.reject))
        buttons.addWidget(button("Send request" if cloud else "Apply rewrite",dialog.accept,"main"))
        if dialog.exec():
            if cloud:
                if not self.host.ensure_key(claude.KEY if claude.active(self.job["model"]) else OPENAI):
                    self.status.setText("Cancelled before sending.")
                    return
                self.job["consent"] = result["code"]
                self.run_job()
            elif value.toPlainText().strip():
                self.end_group()
                self.cursor.insertText(value.toPlainText().strip())
                self.end_group()
                self.refresh()
