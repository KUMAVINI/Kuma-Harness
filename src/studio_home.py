"""Compact landing page controls shared by the workspace and Video Studio."""

from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QColor, QPainter, QLinearGradient, QPen
from PySide6.QtWidgets import QPushButton, QSizePolicy, QHBoxLayout
from interface import btn, label, icon
from lang import CODE


class StartCard(QPushButton):
    def __init__(self, title, caption, kind, color, action):
        super().__init__()
        self.kind = kind
        self.title = title
        self.caption = caption
        self.accent = QColor(color)
        self.setAccessibleName(title)
        self.setToolTip(caption)
        self.setMinimumSize(120, 118)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)
        self.clicked.connect(lambda: action())

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        c = QColor(self.accent)
        active = self.underMouse() or self.hasFocus()
        shade = QLinearGradient(0, h, w, 0)
        shade.setColorAt(0, QColor("#21252e"))
        shade.setColorAt(1, c.darker(340 if active else 440))
        p.setBrush(shade)
        p.setPen(QPen(c if active else QColor("#39404e"), 1.5 if active else 1))
        p.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), 15, 15)
        p.setPen(Qt.NoPen)
        tint = QColor(c)
        tint.setAlpha(34)
        p.setBrush(tint)
        p.drawRoundedRect(QRectF(15, 13, 34, 34), 10, 10)
        p.drawPixmap(21, 19, icon(self.kind, c.name(), 22).pixmap(22, 22))
        p.drawPixmap(w - 34, 14, icon("arrow", c.name(), 16).pixmap(16, 16))
        if w > 192:
            p.setPen(QPen(c, 1.6))
            p.setBrush(tint)
            p.translate(w - 112, 16)
            if self.kind == "flow":
                for x, y in [(0, 0), (28, 17), (56, 0)]:
                    p.drawRoundedRect(QRectF(x, y, 16, 12), 3, 3)
                p.drawLine(QPointF(16, 6), QPointF(28, 23))
                p.drawLine(QPointF(44, 23), QPointF(56, 6))
            elif self.kind == "video":
                for i, v in enumerate((6, 14, 25, 12, 20, 32, 22, 9, 16, 25, 12, 5)):
                    p.drawLine(QPointF(i * 6, 15 - v / 2), QPointF(i * 6, 15 + v / 2))
            else:
                p.drawRoundedRect(QRectF(9, 0, 52, 31), 5, 5)
                p.drawEllipse(QPointF(23, 10), 3, 3)
                p.drawPolyline(
                    [
                        QPointF(10, 26),
                        QPointF(25, 17),
                        QPointF(34, 22),
                        QPointF(46, 10),
                        QPointF(60, 23),
                    ]
                )
            p.resetTransform()
        font = self.font()
        for s, y, size, bold, color in [
            (self.title, 55, 17, True, "#f6f7ff"),
            (self.caption, 83, 13, False, "#bdc6d7"),
        ]:
            font.setPixelSize(size)
            font.setBold(bold)
            p.setFont(font)
            p.setPen(QColor(color))
            p.drawText(
                QRectF(16, y, w - 30, 23),
                Qt.AlignVCenter,
                p.fontMetrics().elidedText(s, Qt.ElideRight, w - 30),
            )
        p.end()


def landing(w, hero):
    from workflow_ui import open_workflows

    head = QHBoxLayout()
    head.addWidget(label("작업 시작" if CODE == "ko" else "Quick start", "hero"))
    head.addStretch()
    head.addWidget(
        btn(
            "프로젝트 열기" if CODE == "ko" else "Open project",
            w.project.click,
            "folder",
            "soft",
        )
    )
    hero.addLayout(head)
    cards = QHBoxLayout()
    cards.setSpacing(12)
    for kr, en, kind, color, fn in [
        (
            ("이미지 만들기", "그림 생성과 사진 편집"),
            ("Image studio", "Create and edit"),
            "image",
            "#77dfbf",
            lambda: w.mode(1),
        ),
        (
            ("영상 만들기", "글이나 사진으로 시작"),
            ("Video studio", "Start with text or an image"),
            "video",
            "#ffb477",
            lambda: w.mode(2),
        ),
        (
            ("워크플로", "반복 작업을 한 번에"),
            ("Workflows", "Reuse a sequence"),
            "flow",
            "#bea4ff",
            lambda: open_workflows(w),
        ),
    ]:
        cards.addWidget(StartCard(*(kr if CODE == "ko" else en), kind, color, fn), 1)
    hero.addLayout(cards)


def video_bar(page):
    from workflow_ui import open_workflows

    bar = QHBoxLayout()
    bar.setSpacing(8)
    bar.addWidget(btn("편집으로 돌아가기", page.open_editor, "video", "primary", "#231914"))
    for title, key in [
        ("사진 → 영상", "animate"),
        ("이어 만들기", "pair"),
        ("60 FPS", "smooth"),
    ]:
        bar.addWidget(btn(title, lambda k=key: open_workflows(page.w, k), kind="soft"))
    bar.addStretch()
    return bar
