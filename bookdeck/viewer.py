"""Read the book beside the lecture: turn pages, zoom, search, and mark the pages to teach."""
import pymupdf
from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QImage, QPainter, QColor, QPixmap
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QVBoxLayout, QWidget

from bookdeck import source


class Viewer(QWidget):
    start_here, end_here, open_file = Signal(int), Signal(int), Signal()

    def __init__(self):
        super().__init__()
        self.doc, self.hits, self.hit, self.term = None, [], -1, ""
        self.page = QSpinBox(minimum=1, maximum=1, prefix="Page ")
        self.page.setKeyboardTracking(False)
        self.page.valueChanged.connect(self.turned)
        self.zoom = QComboBox()
        self.zoom.addItems(["Fit page", "Fit width", "100%", "150%", "200%", "300%"])
        self.zoom.currentIndexChanged.connect(self.draw)
        self.search = QLineEdit(placeholderText="Search the book (Ctrl+F)", clearButtonEnabled=True)
        self.search.returnPressed.connect(lambda: self.find(1))
        self.found = QLabel()
        self.image = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.area = QScrollArea(widgetResizable=True)
        self.area.setWidget(self.image)
        self.area.viewport().installEventFilter(self)
        for widget in (self.page, self.search, self.zoom):    # Let the pane be narrow.
            widget.setMinimumWidth(60)
            widget.setSizePolicy(QSizePolicy.Policy.Ignored if widget is not self.zoom else QSizePolicy.Policy.Maximum, widget.sizePolicy().verticalPolicy())
        layout = QVBoxLayout(self)
        back, forward, before, after, first, last, other = self.buttons = [
            self.button("‹", lambda: self.page.stepDown(), "Previous page"), self.button("›", lambda: self.page.stepUp(), "Next page"),
            self.button("▲", lambda: self.find(-1), "Previous match"), self.button("▼", lambda: self.find(1), "Next match"),
            self.button("Start here", lambda: self.start_here.emit(self.page.value()), "Teach from this page"),
            self.button("End here", lambda: self.end_here.emit(self.page.value()), "Teach up to this page"),
            self.button("PDF app", self.open_file.emit, "Open the whole book in your usual PDF program")]
        for widgets, wide in (((back, self.page, forward, self.zoom), self.page), ((self.search, before, after), self.search)):
            row = QHBoxLayout()
            for widget in widgets:
                row.addWidget(widget, 1 if widget is wide else 0)
            layout.addLayout(row)
        layout.addWidget(self.found)
        layout.addWidget(self.area, 1)
        row = QHBoxLayout()
        for widget in (first, last, other):
            widget.setMinimumWidth(50)
            row.addWidget(widget)
        layout.addLayout(row)
        self.found.hide()
        self.setEnabled(False)

    @staticmethod
    def button(text, action, tip):
        made = QPushButton(text, toolTip=tip)
        made.clicked.connect(lambda: action())
        if len(text) == 1:
            made.setFixedWidth(36)
        return made

    def load(self, path):
        if self.doc:
            self.doc.close()
        self.doc = source.open_pdf(path)
        self.hits, self.hit, self.term = [], -1, ""
        self.found.hide()
        self.page.setMaximum(len(self.doc))
        self.page.setSuffix(f" of {len(self.doc)}")
        self.setEnabled(True)
        self.page.setValue(1)
        self.draw()

    def show_page(self, number):
        self.page.setValue(number)

    def turned(self, *_):
        self.hit = -1
        self.hits = self.matches(self.page.value()) if self.term else []
        self.draw()
        self.area.verticalScrollBar().setValue(0)

    def matches(self, number):
        return self.doc[number-1].search_for(self.term)

    def find(self, step):
        """Go to the next or previous match, continuing from the other end of the book."""
        term = self.search.text().strip()
        if not self.doc or not term:
            self.term, self.hits, self.hit = "", [], -1
            self.found.hide()
            self.draw()
            return
        if term != self.term:
            self.term, self.hit = term, -1
            self.hits = self.matches(self.page.value())
        here = self.hit+step if self.hit >= 0 else (0 if step > 0 else len(self.hits)-1)
        if not 0 <= here < len(self.hits):
            count, now = len(self.doc), self.page.value()
            for distance in range(1, count+1):
                number = (now-1+step*distance) % count+1
                hits = self.matches(number)
                if hits:
                    self.page.setValue(number)
                    self.hits, here = hits, 0 if step > 0 else len(hits)-1
                    break
            else:
                self.found.setText(f"“{term}” was not found. Scanned pages cannot be searched.")
                self.found.show()
                self.draw()
                return
        self.hit = here
        self.found.setText(f"Match {here+1} of {len(self.hits)} on PDF page {self.page.value()}")
        self.found.show()
        self.draw()
        point = self.hits[here].tl*self.scale()
        self.area.ensureVisible(int(point.x), int(point.y), 80, 120)

    def scale(self):
        """Screen points per PDF point."""
        size, room, choice = self.doc[self.page.value()-1].rect, self.area.viewport().size(), self.zoom.currentText()
        if choice.endswith("%"):
            return int(choice[:-1])/100*96/72
        wide = max(60, room.width()-4)/size.width
        return wide if choice == "Fit width" else min(wide, max(60, room.height()-4)/size.height)

    def draw(self, *_):
        if not self.doc:
            return
        scale, ratio = self.scale(), self.devicePixelRatioF()
        pix = self.doc[self.page.value()-1].get_pixmap(matrix=pymupdf.Matrix(scale*ratio, scale*ratio), alpha=False)
        image = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
        painter = QPainter(image)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
        for i, box in enumerate(self.hits):
            painter.fillRect(*(int(v*scale*ratio) for v in (box.x0, box.y0, box.width, box.height)), QColor("#ffb84d" if i == self.hit else "#fff3a0"))
        painter.end()
        image.setDevicePixelRatio(ratio)
        self.image.setPixmap(QPixmap.fromImage(image))
        self.image.setMinimumSize(1, 1) if self.zoom.currentIndex() < 1 else self.image.setMinimumSize(image.deviceIndependentSize().toSize())

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize and self.zoom.currentIndex() < 2:
            self.draw()
        return super().eventFilter(watched, event)
