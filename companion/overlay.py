"""Native desktop surfaces. Logical pixels are mapped by Qt per monitor."""
import math
from pathlib import Path
import time

from PySide6.QtCore import Qt, QPointF, QRect, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QCursor, QFont, QImage, QPainter, QRadialGradient
from PySide6.QtWidgets import (QApplication, QFrame, QGraphicsDropShadowEffect,
    QHBoxLayout, QLabel, QPushButton, QTextBrowser, QVBoxLayout, QWidget)
import win32api
from answer_view import Reader
import win32gui


def screen():
    try:
        monitor = win32api.MonitorFromWindow(win32gui.GetForegroundWindow(),2)
        name = win32api.GetMonitorInfo(monitor)['Device']
        for display in QApplication.screens():
            if display.name() == name:
                return display
    except Exception:
        pass
    return QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()


class Motion:
    def __init__(self, reduced=False):
        self.state = 'hidden'
        self.reduced = reduced
        self.angle = self.speed = self.start = self.last = self.origin = 0.

    def enter(self, state, now):
        self.advance(now)
        self.start = self.last = now
        self.state = state
        if state in ('hidden','listening'):
            self.angle = self.speed = 0.
        if state in ('answer','done'):
            self.origin = self.angle - 360*round(self.angle/360)
            self.speed = 0.

    def advance(self, now):
        dt = min(.055,max(0,now-self.last))
        self.last = now
        t = max(0,now-self.start)
        if self.reduced or self.state == 'hidden':
            self.angle = self.speed = 0.
        elif self.state in ('listening','processing'):
            target = 155 if self.state == 'listening' else -224
            self.speed += (target-self.speed)*(1-math.exp(-dt/.085))
            self.angle = (self.angle+self.speed*dt)%360
        else:
            self.angle = self.origin*max(0,1-t/.23)**3
        return t


def paint_logo(painter, image, angle, scale=1., art=True):
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    painter.setRenderHint(QPainter.Antialiasing)
    center = 66.
    radius = 76*.79
    gradient = QRadialGradient(center,center,radius)
    for position, alpha in ((0,.93),(.43,.87),(.62,.72),(.81,.28),(1,0)):
        gradient.setColorAt(position,QColor(3,6,12,round(alpha*255)))
    painter.fillRect(QRect(0,0,132,132),gradient)
    if art:
        painter.save()
        painter.translate(center,center)
        painter.rotate(angle)
        ratio = 76/310*scale
        painter.scale(ratio,ratio)
        painter.drawImage(QPointF(-263,-191.5),image)
        painter.restore()


class Logo(QWidget):
    reply = Signal()
    def __init__(self, reduced=False):
        super().__init__(None,Qt.Tool|Qt.FramelessWindowHint|Qt.WindowStaysOnTopHint|
                         Qt.WindowDoesNotAcceptFocus|Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFixedSize(132,132)
        self.image = QImage(str(Path(__file__).with_name('CHRONA.webp')))
        if self.image.isNull() or (self.image.width(),self.image.height()) != (531,366):
            raise ValueError('Original Chrona WebP unavailable')
        self.motion = Motion(reduced)
        self.scale = 1
        self.timer = QTimer(self,interval=16,timerType=Qt.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.display = None
        self.card = Card()
        self.card.dismissed.connect(self.dismiss)
        QApplication.instance().screenRemoved.connect(lambda *_:self.position(True))
        QApplication.instance().screenAdded.connect(lambda *_:self.position(True))

    def position(self, choose=False):
        if choose or self.display not in QApplication.screens():
            self.display = screen()
            for sig in (self.display.availableGeometryChanged,self.display.logicalDotsPerInchChanged,
                        self.display.geometryChanged):
                try:
                    sig.connect(self.reposition, Qt.UniqueConnection)
                except RuntimeError:
                    pass
        area = self.display.availableGeometry()
        self.move(area.x()+area.width()-27-38-66, area.y()+25+38-66)
        self.card.area = area
        if self.card.isVisible():
            self.card.layout_text()

    @Slot()
    def reposition(self,*_):
        self.position()

    def mousePressEvent(self,event):
        if self.motion.state=='answer' and event.button()==Qt.LeftButton:
            self.reply.emit()

    def enter(self,state):
        if state == 'hidden':
            self.dismiss()
            return
        if not self.isVisible():
            self.position(True)
        if state != 'answer':
            self.card.hide()
        self.setWindowFlag(Qt.WindowTransparentForInput,state!='answer')
        self.setCursor(Qt.PointingHandCursor if state=='answer' else Qt.ArrowCursor)
        self.motion.enter(state,time.monotonic())
        self.setAccessibleName('Chrona '+state)
        self.tick()
        self.show()
        if not self.motion.reduced or state == 'done':
            self.timer.start()

    def tick(self):
        m = self.motion
        t = m.advance(time.monotonic())
        progress = 1 if m.reduced else 1-max(0,1-t/.18)**3
        self.scale = 1
        opacity = 1.
        if m.state == 'listening':
            self.scale = .85+.15*progress
            opacity = progress
        if m.state == 'answer':
            self.scale = .77 if m.reduced else .77+.23*max(0,1-t/.25)**3
            if t >= .27:
                self.timer.stop()
        if m.state == 'done':
            opacity = max(0,min(1,(.57-t)/.19))
            if not opacity:
                self.dismiss()
                return
        self.setWindowOpacity(opacity)
        self.update()

    def paintEvent(self,_):
        with QPainter(self) as painter:
            paint_logo(painter,self.image,self.motion.angle,self.scale)

    def answer(self, title, text, final=True, choices=()):
        if self.motion.state != 'answer':
            self.enter('answer')
            self.card.begin(title,self.motion.reduced,choices)
        elif choices:
            self.card.actions(choices)
        self.card.update_text(text,final)

    def dismiss(self):
        self.timer.stop()
        self.card.hide()
        self.motion.enter('hidden',time.monotonic())
        self.hide()


class Card(QWidget):
    dismissed = Signal()

    def __init__(self):
        super().__init__(None,Qt.Tool|Qt.FramelessWindowHint|Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.area = QApplication.primaryScreen().availableGeometry()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20,16,20,24)
        self.body = QFrame()
        self.body.setObjectName('panel')
        outer.addWidget(self.body)
        shadow = QGraphicsDropShadowEffect(blurRadius=32,offset=QPointF(0,6),color=QColor(2,5,23,120))
        self.body.setGraphicsEffect(shadow)
        box = QVBoxLayout(self.body)
        box.setContentsMargins(21,16,21,19)
        box.setSpacing(9)
        row = QHBoxLayout()
        row.addWidget(QLabel('CHRONA  /  ANSWER'),1)
        box.addLayout(row)
        copy,self.pin,exit_button = [QPushButton(s) for s in ('Copy','Pin','×')]
        exit_button.setAccessibleName('Close')
        self.voice = QPushButton('Mute')
        self.voice.setAccessibleName('Toggle spoken answers')
        self.speaking = self.waiting = False
        for b in (self.voice,copy,self.pin,exit_button):
            row.addWidget(b)
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self.text))
        self.pin.setCheckable(True)
        self.pin.clicked.connect(lambda checked:self.pin.setText('Unpin' if checked else 'Pin'))
        exit_button.clicked.connect(self.dismissed.emit)
        self.title = QLabel()
        self.title.setObjectName('title')
        self.title.setTextFormat(Qt.PlainText)
        self.title.setWordWrap(True)
        box.addWidget(self.title)
        self.reader = Reader()
        self.reader.setOpenLinks(False)
        self.reader.setOpenExternalLinks(False)
        self.reader.setFont(QFont('Segoe UI',11))
        self.reader.setFrameShape(QFrame.NoFrame)
        self.reader.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.reader.setMinimumSize(30,24)
        box.addWidget(self.reader,1)
        self.extra = QHBoxLayout()
        box.addLayout(self.extra)
        self.setStyleSheet("""
          #panel { background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 rgba(36,46,72,244),stop:1 rgba(16,23,42,244));
                   border:1px solid #485269; border-radius:22px; }
          QLabel,QPushButton { font:600 12px 'Segoe UI'; color:#bfe9ff; }
          #title { font:600 21px 'Segoe UI'; color:white; }
          QTextBrowser { color:#e1ecff; background:transparent; selection-background-color:#416491; }
          QPushButton { padding:4px; background:transparent; border:0; }
          QPushButton:hover,QPushButton:checked { color:white; background:#39476a; border-radius:5px; }
          QScrollBar:vertical { background:transparent; width:7px; }
          QScrollBar::handle:vertical { background:#677da3; border-radius:3px; }
        """)
        self.animation = QTimer(self,interval=16)
        self.animation.timeout.connect(self.animate)
        self.reading = QTimer(self,interval=250)
        self.reading.timeout.connect(self.expire)

    def begin(self,title,reduced,choices):
        self.reduced = reduced
        self.pin.setChecked(False)
        self.pin.setText('Pin')
        self.speaking = self.waiting = False
        self.title.setText(title[:85])
        self.title.setVisible(bool(title))
        self.text = ''
        self.reader.clear()
        self.final = False
        self.height_goal = self.width_goal = 0
        self.actions(choices)
        self.started = time.monotonic()
        self.reading.start()

    def actions(self,choices):
        while self.extra.count():
            self.extra.takeAt(0).widget().deleteLater()
        for label,callback in choices:
            button = QPushButton(label)
            button.clicked.connect(callback)
            self.extra.addWidget(button)
    def update_text(self,text,final):
        # Stream cheaply as plain text and lay out Markdown once at completion.
        self.final = final
        old = self.reader.verticalScrollBar().value()
        if final:
            self.reader.render(text)
        elif text.startswith(self.text):
            cursor = self.reader.textCursor()
            cursor.movePosition(cursor.MoveOperation.End)
            cursor.insertText(text[len(self.text):])
        else:
            self.reader.setPlainText(text)
        self.text = text
        self.reader.verticalScrollBar().setValue(old)
        self.remaining = max(7,min(90,len(text.split())*.42+4))
        self.layout_text()
        self.show()

    def layout_text(self):
        doc = self.reader.document()
        width = min(680 if '|---|' in self.text else 420,self.area.width()-60)
        natural = max([self.reader.fontMetrics().horizontalAdvance(s) for s in self.text.splitlines()] +
                      [self.title.fontMetrics().horizontalAdvance(self.title.text()),200])
        # Reserve wrap width as soon as a streamed paragraph grows beyond one line.
        if not self.final and len(self.text) > 30:
            natural = width
        self.width_goal = min(width,max(self.width_goal,natural+64))
        doc.setTextWidth(max(40,self.width_goal-56))
        title = self.title.heightForWidth(self.width_goal-46)+10 if self.title.text() else 0
        needed = int(doc.size().height())+title+86+(36 if self.extra.count() else 0)
        self.height_goal = min(int(self.area.height()*.55),max(self.height_goal,needed))
        self.animate()
        if not self.reduced:
            self.animation.start()

    def animate(self):
        u = 1 if self.reduced else 1-max(0,1-(time.monotonic()-self.started)/.27)**3
        w = int(self.width_goal*(.94+.06*u))+40
        h = int(self.height_goal*(.94+.06*u))+40
        self.setGeometry(self.area.right()+1-27-w+20,self.area.top()+79-int((1-u)*8),w,h)
        self.setWindowOpacity(u)
        if u >= 1:
            self.animation.stop()

    def expire(self):
        if self.final and not (self.waiting or self.speaking or self.pin.isChecked() or self.underMouse() or
                               self.reader.textCursor().hasSelection() or self.isActiveWindow()):
            self.remaining -= .25
            if self.remaining <= 0:
                self.dismissed.emit()

    def keyPressEvent(self,event):
        if event.key() == Qt.Key_Escape:
            self.dismissed.emit()
        else:
            super().keyPressEvent(event)

    def hideEvent(self,event):
        self.animation.stop()
        self.reading.stop()
        super().hideEvent(event)
