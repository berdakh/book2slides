"""Edit and play bounded scientific simulations on the current slide."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPainter, QImage
from PySide6.QtWidgets import QDialog,QVBoxLayout,QSlider,QDoubleSpinBox,QPlainTextEdit
from b2s_gui import label,button,box
from b2s_studio import Canvas
from b2s_evidence import assign
import b2s_motion as motion


class Motion(QDialog):
    def __init__(self,editor):
        super().__init__(editor)
        self.editor=editor
        self.row=editor.session.current
        self.setObjectName("base")
        self.setWindowTitle("Scientific animation")
        self.resize(1330,780)
        self.timer=QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self.advance)
        self.edited=None
        self.kind=None
        self.drafts={}
        current=self.row.get("science",{})
        if current.get("kind") in motion.SCENES:
            self.drafts[current["kind"]]=current
        text=self.row["title"]+" "+self.row["body"]+" "+self.row["notes"]
        matches=[s["kind"] for s in motion.suggest(text)]
        layout=QVBoxLayout(self)
        layout.setContentsMargins(20,18,20,18)
        layout.setSpacing(14)
        header=box(layout,horizontal=True)
        header.addWidget(label("Scientific animation","heading"))
        header.addWidget(label(f"SLIDE   {editor.session.index+1:02}    /    {len(editor.session.rows):02}","eyebrow"),1)
        header.addWidget(label("Book2Slides   2.5","badge"))
        tabs=box(layout,horizontal=True)
        self.buttons={}
        for k,(title,_,_) in motion.SCENES.items():
            btn=button(title,lambda key=k:self.choose(key))
            tabs.addWidget(btn,1)
            self.buttons[k]=btn
        main=box(layout,horizontal=True,stretch=1,gap=16)
        left=box(main,"card",pad=16,stretch=3)
        left.addWidget(label("SIMULATION INPUTS","eyebrow"))
        self.hint=label("","muted",True)
        left.addWidget(self.hint)
        self.fields=[]
        for _ in range(3):
            line=box(left,horizontal=True)
            title=label("","",True)
            value=QDoubleSpinBox()
            value.setMinimumWidth(112)
            value.setKeyboardTracking(False)
            value.valueChanged.connect(self.refresh)
            line.addWidget(title,1)
            line.addWidget(value)
            self.fields.append((title,value))
        left.addWidget(button("Reset parameters",self.reset))
        left.addSpacing(8)
        left.addWidget(label("SLIDE ANNOTATION","eyebrow"))
        self.note=QPlainTextEdit()
        self.note.setMaximumHeight(102)
        self.note.textChanged.connect(self.refresh)
        left.addWidget(self.note)
        left.addStretch()
        left.addWidget(label("VIDEO TIMING","eyebrow"))
        left.addWidget(label("Preview in 10 seconds. The exported animation follows the length of your speaker notes.","muted",True))
        right=box(main,stretch=8)
        self.canvas=Canvas()
        right.addWidget(self.canvas,1)
        controls=box(right,"card",horizontal=True,pad=12)
        self.play=button("▶   Play",self.toggle,"dark")
        controls.addWidget(self.play)
        self.slider=QSlider(Qt.Horizontal)
        self.slider.setRange(0,250)
        self.slider.setValue(150)
        self.slider.valueChanged.connect(self.paint_frame)
        self.slider.sliderPressed.connect(self.pause)
        controls.addWidget(self.slider,1)
        self.percent=label("","eyebrow")
        controls.addWidget(self.percent)
        controls.addWidget(button("Restart",self.restart))
        bottom=box(layout,horizontal=True)
        self.status=label("","muted",True)
        bottom.addWidget(self.status,1)
        bottom.addWidget(button("Cancel",self.reject))
        self.apply=button("Apply animation",self.accept,"main")
        bottom.addWidget(self.apply)
        self.choose(next(iter(self.drafts),matches[0] if matches else "descent"))

    def values(self):
        return [v.value() for _,v in self.fields[:len(motion.SCENES[self.kind][2])]]

    def reset(self):
        self.drafts.pop(self.kind,None)
        key=self.kind
        self.kind=None
        self.choose(key)

    def choose(self,key):
        self.pause()
        if self.kind:
            self.drafts[self.kind]=dict(values=self.values(),note=self.note.toPlainText())
        self.kind=key
        name,note,fields=motion.SCENES[key]
        saved=self.drafts.get(key,dict(values=motion.defaults(key),note=note))
        self.hint.setText({"descent":"Minimize L(x) = x². The step size controls how quickly x changes.",
                           "valley":"Explore unequal curvature along two axes. Follow the path toward (0, 0).",
                           "oscillator":"Project a rotating point onto a vertical axis to trace a sine wave.",
                           "interference":"Combine two traveling waves. The cursor measures their sum."}[key])
        for k,b in self.buttons.items():
            b.setObjectName("dark" if k==key else "")
            b.style().unpolish(b)
            b.style().polish(b)
        for i,(title,spin) in enumerate(self.fields):
            title.setVisible(i<len(fields))
            spin.setVisible(i<len(fields))
            if i<len(fields):
                text,lo,hi,_,digits=fields[i]
                title.setText(text)
                spin.blockSignals(True)
                spin.setDecimals(digits)
                spin.setRange(lo,hi)
                spin.setSingleStep(10**-digits)
                spin.setValue(saved["values"][i])
                spin.blockSignals(False)
        self.note.setPlainText(saved["note"])
        self.refresh()

    def refresh(self):
        try:
            spec=dict(kind=self.kind,values=self.values(),note=self.note.toPlainText().strip())
            row=assign(self.row,dict(science=spec))
            self.base=self.editor.render(self.editor.session.index,override=row)
            self.edited=row
            self.status.setText("Replaces this visual. Check the illustrative inputs against your lesson before exporting.")
            self.paint_frame()
        except (ValueError,OSError) as exc:
            self.canvas.pix=type(self.canvas.pix)()
            self.canvas.update()
            self.edited=None
            self.status.setText(str(exc))
            self.pause()
        self.apply.setEnabled(bool(self.edited))
        self.play.setEnabled(bool(self.edited))

    def paint_frame(self):
        if not self.edited:
            return
        t=self.slider.value()/250
        self.percent.setText(f"{t:.0%}")
        im=motion.frame(self.kind,self.values(),min(1,t/.94))
        data=im.tobytes()
        img=QImage(data,*im.size,im.width*3,QImage.Format_RGB888)
        pix=self.base.copy()
        p=QPainter(pix)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(52,222,img.scaled(856,218,Qt.IgnoreAspectRatio,Qt.SmoothTransformation))
        p.end()
        self.canvas.update_slide(pix,{})

    def pause(self):
        self.timer.stop()
        self.play.setText("▶   Play")

    def toggle(self):
        if self.timer.isActive():
            self.pause()
        else:
            if self.slider.value()==250:
                self.slider.setValue(0)
            self.timer.start()
            self.play.setText("Ⅱ   Pause")

    def restart(self):
        self.pause()
        self.slider.setValue(0)
        if self.edited:
            self.toggle()

    def advance(self):
        self.slider.setValue(self.slider.value()+1)
        if self.slider.value()==250:
            self.pause()
