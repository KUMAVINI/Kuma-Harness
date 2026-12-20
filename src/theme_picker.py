"""Cards to choose the colour theme, each with a small picture of it."""

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QFont, QPainter, QPen
from PySide6.QtGui import QColor as _Color
from PySide6.QtWidgets import QButtonGroup, QGridLayout, QPushButton, QSizePolicy, QWidget

import theme


def raw(hex_color):
    """A colour exactly as given: QColor from a string follows the running theme."""
    h = hex_color.lstrip("#")[-6:]
    return _Color(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def ours(hex_color):
    """A colour of the card itself, in the theme the app is drawn with now."""
    return raw(theme.recolor(hex_color))


class ThemeCard(QPushButton):
    def __init__(self, key):
        super().__init__()
        self.key = key
        self.title, self.about = theme.SPECS[key][:2]
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(74)
        self.setMinimumWidth(210)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAccessibleName(self.title)
        self.setToolTip(self.about)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        on, over = self.isChecked(), self.underMouse()
        p.setPen(QPen(ours("#e9ebf2" if on else "#4a4f5c" if over else "#2f333d"), 1.4 if on else 1))
        p.setBrush(ours("#1d2028" if on or over else "#191b22"))
        p.drawRoundedRect(box, 10, 10)
        back, panel, accent = (raw(c) for c in theme.swatches(self.key))
        shot = QRectF(box.left() + 10, box.top() + 11, 76, box.height() - 22)
        p.setPen(QPen(ours("#3a3e49"), 1))
        p.setBrush(back)
        p.drawRoundedRect(shot, 6, 6)
        p.setPen(Qt.NoPen)
        p.setBrush(panel)
        p.drawRoundedRect(QRectF(shot.left() + 22, shot.top() + 8, shot.width() - 30, shot.height() - 16), 3, 3)
        p.setBrush(accent)
        p.drawRoundedRect(QRectF(shot.left() + 8, shot.bottom() - 13, 26, 6), 3, 3)
        left = shot.right() + 12
        right = box.right() - (34 if on else 12)
        font = QFont(self.font())
        font.setBold(True)
        p.setFont(font)
        p.setPen(ours("#f0f1f5"))
        line = QRectF(left, box.top() + 9, right - left, 20)
        p.drawText(line, Qt.AlignLeft | Qt.AlignVCenter, p.fontMetrics().elidedText(self.title, Qt.ElideRight, int(line.width())))
        font.setBold(False)
        font.setPixelSize(12)
        p.setFont(font)
        p.setPen(ours("#a9b0c0"))
        line = QRectF(left, box.top() + 30, box.right() - 12 - left, 18)
        p.drawText(line, Qt.AlignLeft | Qt.AlignVCenter, p.fontMetrics().elidedText(self.about, Qt.ElideRight, int(line.width())))
        for i, color in enumerate((back, panel, accent)):
            p.setPen(QPen(ours("#5a5f6c"), 1))
            p.setBrush(color)
            p.drawEllipse(QRectF(left + i * 13, box.bottom() - 19, 9, 9))
        if on:
            mark = QRectF(box.right() - 30, box.top() + 9, 20, 20)
            p.setPen(Qt.NoPen)
            p.setBrush(ours("#f0f1f5"))
            p.drawEllipse(mark)
            p.setPen(QPen(ours("#17191f"), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            c = mark.center()
            p.drawPolyline([c + QPointF(-5, 0), c + QPointF(-1, 4), c + QPointF(5, -4)])
        p.end()

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)


class ThemePicker(QWidget):
    """A grid of theme cards. 'picked' sends the key of the chosen theme."""

    picked = Signal(str)

    def __init__(self, current, columns=3):
        super().__init__()
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(10)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.cards = {}
        for i, key in enumerate(theme.SPECS):
            card = ThemeCard(key)
            card.clicked.connect(lambda _=False, k=key: self.choose(k))
            self.group.addButton(card)
            self.cards[key] = card
            grid.addWidget(card, i // columns, i % columns)
        self.cards.get(current, self.cards[theme.DEFAULT]).setChecked(True)

    def value(self):
        return next(k for k, c in self.cards.items() if c.isChecked())

    def choose(self, key):
        self.cards[key].setChecked(True)
        self.picked.emit(key)
