"""Local desktop workspace and message components."""

import re
from pathlib import Path
from lang import CODE, FONTS, tr
from PySide6.QtCore import Qt, QSize, QTimer
from PySide6.QtGui import QIcon, QPainter, QPixmap, QTextDocument, QDesktopServices
from PySide6.QtGui import QImageReader
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import *
from PySide6.QtCore import QPointF, QUrl

paths = {
    "video": "M3 5h12v14H3zM15 10l6-4v12l-6-4z",
    "overview": "M3 3h7v9H3zM14 3h7v5h-7zM3 16h7v5H3zM14 12h7v9h-7z",
    "pulse": "M2 12h5l3-8 4 16 3-8h5",
    "save": "M4 3h12l5 5v13H3V3zM8 3v6h8V3M8 21v-7h8v7",
    "dice": "M3 3h18v18H3zM8 8h.1M16 8h.1M8 16h.1M16 16h.1M12 12h.1",
    "chart": "M3 3v18h18M8 16v-5M13 16V5M18 16V8",
    "settings": "M3 7h5m4 0h9M3 17h10m4 0h4M8 7a2 2 0 1 1 4 0a2 2 0 1 1-4 0M13 17a2 2 0 1 1 4 0a2 2 0 1 1-4 0",
    "plus": "M12 5v14M5 12h14",
    "chat": "M5 4h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9l-6 3V6a2 2 0 0 1 2-2M8 9h8M8 13h5",
    "image": "M5 3h14q2 0 2 2v14q0 2-2 2H5q-2 0-2-2V5q0-2 2-2M3 17l5-5 4 4 4-6 5 6M10 8a1.5 1.5 0 1 1-3 0 1.5 1.5 0 1 1 3 0",
    "folder": "M3 6q0-2 2-2h5l2 3h7q2 0 2 2v9q0 2-2 2H5q-2 0-2-2ZM4 10h16",
    "send": "M12 20V4M5 11l7-7 7 7",
    "history": "M3 5v5h5M4 9a9 9 0 1 1 0 7M12 7v6l4 2",
    "code": "M7 6l-5 6 5 6M17 6l5 6-5 6M14 4l-4 16",
    "bug": "M7 9q0-4 5-4t5 4v7q0 5-5 5t-5-5ZM7 11h10M4 8l3 2M20 8l-3 2M3 14h4M17 14h4M4 20l3-3M20 20l-3-3M8 3l2 2M16 3l-2 2",
    "test": "M8 3h8M10 3v7L4 19q-1 2 2 2h12q3 0 2-2l-6-9V3M8 14h8",
    "copy": "M9 9h12v12H9zM15 6V3H3v12h3",
    "cpu": "M5 5h14v14H5zM9 9h6v6H9zM9 2v3M15 2v3M9 19v3M15 19v3M2 9h3M2 15h3M19 9h3M19 15h3",
    "terminal": "M4 5l7 7-7 7M13 19h7",
    "stop": "M6 6h12v12H6z",
    "arrow": "M5 19 19 5M7 5h12v12",
    "undo": "M9 5 3 11l6 6M4 11h10q7 0 7 8",
    "redo": "M15 5l6 6-6 6M20 11H10q-7 0-7 8",
    "star": "M10 4q0 8 8 8-8 0-8 8 0-8-8-8 8 0 8-8M19 2v6M16 5h6",
    "plug": "M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0ZM12 17v4",
    "trash": "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5",
    "panel": "M3 4h18v16H3zM10 4v16",
    "flow": "M3 4h8v5H3zM13 15h8v5h-8zM7 9v8.5h6",
    "tag": "M3 12V3h9l9 9-9 9ZM7.5 7.5h.1",
    "layers": "M12 3l9 5-9 5-9-5ZM3 13l9 5 9-5M3 17l9 5 9-5",
    "phone": "M7 2h10q2 0 2 2v16q0 2-2 2H7q-2 0-2-2V4q0-2 2-2M11 18h2",
}


class Spin(QSpinBox):
    """A number field with the same chevrons as Combo. The wheel scrolls the panel instead."""

    def __init__(self):
        super().__init__()
        self.setStyleSheet(
            "QSpinBox{padding-right:28px}"
            "QSpinBox::up-button,QSpinBox::down-button{subcontrol-origin:border;width:26px;"
            "border:none;background:transparent}"
            "QSpinBox::up-button{subcontrol-position:top right}"
            "QSpinBox::down-button{subcontrol-position:bottom right}"
            "QSpinBox::up-arrow,QSpinBox::down-arrow{image:none;width:0;height:0}"
        )

    def wheelEvent(self, event):
        event.ignore()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.buttonSymbols() == QSpinBox.NoButtons:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#a9b0c0" if self.isEnabled() else "#5a5f6d"), 1.6))
        x, y = self.width() - 14, self.height() / 2
        for way in (-1, 1):
            tip = y + way * 8
            painter.drawPolyline([QPointF(x - 4, tip - way * 4), QPointF(x, tip), QPointF(x + 4, tip - way * 4)])


def icon(name, color="#a9b0c0", size=18):
    if name == "bear":
        body = """<g fill="#ffb36d"><circle cx="5.4" cy="6.4" r="4"/><circle cx="18.6" cy="6.4" r="4"/><rect x="2" y="4" width="20" height="18" rx="8.6"/></g>
        <g fill="#342238"><circle cx="7.9" cy="11.8" r="1.12"/><circle cx="16.1" cy="11.8" r="1.12"/></g>
        <ellipse cx="12" cy="16.1" rx="4.9" ry="3.7" fill="#ffe5bb"/><path fill="#342238" d="M10.2 14.6Q12 13.5 13.8 14.6Q12 18.2 10.2 14.6"/>
        <path stroke="#342238" stroke-width=".8" stroke-linecap="round" fill="none" d="M12 16v.9q-1 1.5-2 .4M12 16.9q1 1.5 2 .4"/>"""
    else:
        body = f'<path d="{paths[name]}" fill="none" stroke="{color}" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"/>'
    import theme

    svg = QSvgRenderer(
        theme.css(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">{body}</svg>').encode()
    )
    pix = QPixmap(size * 3, size * 3)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    svg.render(painter)
    painter.end()
    pix.setDevicePixelRatio(3)
    return QIcon(pix)


def label(text, kind="muted"):
    w = QLabel(text)
    w.setObjectName(kind)
    w.setTextFormat(Qt.PlainText)
    return w


def add_recent_row(w):
    b = btn("", lambda: w.switch_chat(b.target), kind="recent")
    b.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
    b.setCheckable(True)
    b.clicked.connect(lambda: b.setChecked(b.target is w.talk or b.target == w.book.current))
    b.target = None
    b.setContextMenuPolicy(Qt.CustomContextMenu)
    b.customContextMenuRequested.connect(lambda pos: w.recent_menu(b, pos))
    line, layout = frame("", 0, 2, True)
    layout.addWidget(b, 1)
    # A reply may finish and reorder the rows between mouse down and release.
    def capture():
        remove.chat = (b.target, b.toolTip())

    remove = btn("", lambda: w.delete_chat(*remove.chat), "trash", "bin", "#9aa2b3")
    remove.pressed.connect(capture)
    remove.setToolTip(tr("대화 전체 삭제 · 답변과 대기를 취소하고 휴지통으로 이동"))
    remove.setAccessibleName(tr("대화 삭제"))
    layout.addWidget(remove)
    w.quick.append(b)
    w.recentRows.addWidget(line)


def btn(text, callback, glyph="", kind="flat", color="#a9b0c0"):
    w = QPushButton(text)
    w.setObjectName(kind)
    if kind in ("primary","soft","stopAction","danger","flat"):
        w.setMinimumHeight(42 if kind=="primary" else 36)
    if glyph:
        w.setIcon(icon(glyph, color))
        w.setIconSize(QSize(17, 17))
    w.clicked.connect(lambda: callback())
    w.setCursor(Qt.PointingHandCursor)
    return w


def frame(key="", pad=0, gap=8, horizontal=False):
    box = QFrame()
    box.setObjectName(key)
    lay = (QHBoxLayout if horizontal else QVBoxLayout)(box)
    lay.setContentsMargins(pad, pad, pad, pad)
    lay.setSpacing(gap)
    return box, lay


def face(size):
    w = QLabel()
    w.setPixmap(icon("bear", size=size).pixmap(size, size))
    return w


def copy_button(content):
    def copy():
        QApplication.clipboard().setText(content)
        w.setText(tr("복사됨"))
        QTimer.singleShot(1400, w, lambda: w.setText(tr("복사")))

    w = btn(tr("복사"), copy, "copy", "tiny")
    return w


from PySide6.QtGui import (
    QSyntaxHighlighter,
    QShortcut,
    QColor,
    QPen,
    QTextCursor,
    QTextBlockFormat,
    QTextCharFormat,
    QTextFormat,
    QTextFrameFormat,
    QTextTable,
)


class Switch(QCheckBox):
    """Use the native checkbox for input, signals and accessibility."""

    def __init__(self, text):
        super().__init__(text)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setAttribute(Qt.WA_Hover)

    def sizeHint(self):
        fm = self.fontMetrics()
        return QSize(78 + fm.horizontalAdvance(self.text()), max(34, fm.height() + 8))

    def minimumSizeHint(self):
        return self.sizeHint()

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        on = self.isChecked()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        active = self.isEnabled()
        if not active:
            p.setOpacity(0.69)
        y = (self.height() - 26) // 2
        if self.hasFocus() and self.testAttribute(Qt.WA_KeyboardFocusChange):
            p.setPen(QPen(QColor("#ffbf85"), 1.5))
            p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 8, 8)
        track = QColor("#72d9b5" if on else "#414b5e")
        if not active:
            track = QColor("#38404d")
        elif self.isDown():
            track = track.darker(115)
        elif self.underMouse():
            track = track.lighter(115)
        p.setPen(QPen(QColor("#99efcf" if on and active else "#8290a7"), 1))
        p.setBrush(track)
        p.drawRoundedRect(4, y, 62, 26, 13, 13)
        ink = QColor("#11392e" if on and active else "#f2f5fc")
        p.setPen(Qt.NoPen)
        p.setBrush(ink)
        p.drawEllipse(44 if on else 7, y + 3, 20, 20)
        p.setPen(ink)
        font = self.font()
        font.setPixelSize(12)
        font.setBold(True)
        p.setFont(font)
        p.drawText(
            7 if on else 27, y, 36, 26, Qt.AlignCenter, tr("켜짐") if on else tr("꺼짐")
        )
        p.setFont(self.font())
        p.setPen(QColor("#abf3d9" if on and active else "#e3e7f0"))
        p.drawText(
            74,
            0,
            self.width() - 74,
            self.height(),
            Qt.AlignVCenter | Qt.AlignLeft,
            self.text(),
        )
        p.end()


class Combo(QComboBox):
    """Combo box with a plain chevron that matches the rest of the icons."""

    def wheelEvent(self, event):
        # Scrolling the settings panel should never change the selected model.
        if self.view().isVisible():
            super().wheelEvent(event)
        else:
            event.ignore()

    def showPopup(self):
        # The list shows about ten rows with a scroll bar, as wide as its longest item.
        view = self.view()
        widest = max((view.sizeHintForColumn(0), 0)) + view.verticalScrollBar().sizeHint().width() + 24
        view.setMinimumWidth(min(max(self.width(), widest), 640))
        super().showPopup()

    def initStyleOption(self, option):
        super().initStyleOption(option)
        option.currentText = self.fontMetrics().elidedText(
            option.currentText, Qt.ElideRight, self.width() - 48
        )

    def paintEvent(self, e):
        super().paintEvent(e)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#b7bdcb" if self.isEnabled() else "#6f7789"), 1.75))
        x, y = self.width() - 16, self.height() / 2
        painter.drawPolyline(
            [QPointF(x - 4, y - 2), QPointF(x, y + 2), QPointF(x + 4, y - 2)]
        )


def line_height(document, percent):
    fmt = QTextBlockFormat()
    fmt.setLineHeight(percent, QTextBlockFormat.ProportionalHeight.value)
    cursor = QTextCursor(document)
    cursor.select(QTextCursor.Document)
    cursor.mergeBlockFormat(fmt)


def polish(document, start=0):
    """Give rendered Markdown readable spacing, heading sizes and tables."""
    block = document.findBlock(start)
    first = block.position()
    while block.isValid():
        fmt = block.blockFormat()
        cursor = QTextCursor(block)
        level = fmt.headingLevel()
        table = cursor.currentTable()
        code = fmt.hasProperty(QTextFormat.BlockCodeFence) or fmt.hasProperty(
            QTextFormat.BlockCodeLanguage
        )
        new = QTextBlockFormat()
        new.setLineHeight(
            100 if table else 120 if level or code else 130,
            QTextBlockFormat.ProportionalHeight.value,
        )
        if not table:
            new.setTopMargin(16 if level and block.position() > first else 0)
            new.setBottomMargin(
                6 if level else 0 if code else 5 if block.textList() else 10
            )
        if code:
            new.setBackground(QColor("#101218"))
        cursor.mergeBlockFormat(new)
        spans = []
        it = block.begin()
        while not it.atEnd():
            part = it.fragment()
            spans.append((part.position(), part.length(), part.charFormat()))
            it += 1
        for position, length, style in spans:
            if level:
                # A relative size would override the pixel size, so drop it.
                style.clearProperty(QTextFormat.FontSizeAdjustment)
                style.setProperty(
                    QTextFormat.FontPixelSize, {1: 21, 2: 18}.get(level, 16)
                )
            if style.fontFixedPitch():
                style.setFontFamilies(
                    ["Consolas", "Malgun Gothic", "Microsoft YaHei UI"]
                )
                if not code:
                    style.setBackground(QColor("#2d313c"))
                    style.setForeground(QColor("#ffd3a7"))
            elif not level:
                continue
            cursor.setPosition(position)
            cursor.setPosition(position + length, QTextCursor.KeepAnchor)
            cursor.setCharFormat(style)
        block = block.next()
    for child in document.rootFrame().childFrames():
        if isinstance(child, QTextTable) and child.firstPosition() >= start:
            table = child.format()
            table.setBorder(1)
            table.setBorderCollapse(True)
            table.setBorderStyle(QTextFrameFormat.BorderStyle_Solid)
            table.setBorderBrush(QColor("#474c5a"))
            table.setCellPadding(7)
            table.setTopMargin(4)
            table.setBottomMargin(12)
            child.setFormat(table)


class Syntax(QSyntaxHighlighter):
    tokens = re.compile(
        r"""(?P<string>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|(?P<comment>//.*|\#.*)|(?P<keyword>\b(?:from|import|return|def|class|if|else|elif|for|in|of|while|try|catch|except|raise|with|as|async|await|let|var|const|function|export|new|break|continue|yield|pass)\b)|(?P<number>\b(?:\d+(?:\.\d+)?|True|False|true|false|None|null)\b)|(?P<call>\b\w+(?=\())"""
    )
    colors = {
        "string": "#a9dbaf",
        "comment": "#8896a4",
        "keyword": "#d8acff",
        "number": "#ffca8e",
        "call": "#8ccaff",
    }

    def highlightBlock(self, line):
        if len(line) > 12000:
            return
        offset = 0
        prev = 0
        for match in self.tokens.finditer(line):
            offset += sum(ord(c) > 65535 for c in line[prev : match.start()])
            length = len(match[0].encode("utf-16-le")) // 2
            self.setFormat(
                match.start() + offset, length, QColor(self.colors[match.lastgroup])
            )
            offset += length - len(match[0])
            prev = match.end()


class MessageBody(QTextBrowser):
    def loadResource(self, kind, url):
        return None

    def __init__(self, text, code=False, plain=False):
        super().__init__()
        self.setObjectName("source" if code else "body")
        self.setFrameShape(QFrame.NoFrame)
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(0)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.document().documentLayout().documentSizeChanged.connect(self.fit)
        if plain or code:
            self.setPlainText(text)
            line_height(self.document(), 120 if code else 130)
            if code:
                self.syntax = Syntax(self.document())
        else:
            self.document().setMarkdown(
                text,
                QTextDocument.MarkdownFeature.MarkdownDialectGitHub
                | QTextDocument.MarkdownFeature.MarkdownNoHTML,
            )
            polish(self.document())

    def fit(self, size):
        h = int(size.height()) + 7
        self.setFixedHeight(min(1200, h))
        if h > 1200:
            self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.document().setTextWidth(max(60, self.viewport().width()))
        self.fit(self.document().size())


def tool_name(name):
    """Built-in image tools by what they do; other tools keep their own names."""
    return {
        "generate_image": tr("이미지 만들기"),
        "edit_image": tr("이미지 수정"),
        "save_image": tr("프로젝트에 저장"),
        "run_workflow": tr("워크플로 실행"),
        "run_command": tr("명령 실행"),
        "check_code": tr("코드 검사"),
        "dev_tools": tr("개발 도구 확인"),
        "find_in_program": tr("프로그램 코드 찾기"),
        "read_program_code": tr("프로그램 코드 읽기"),
    }.get(name, name)


def thumbnail(path):
    """A small picture that opens the original file."""
    reader = QImageReader(str(path))
    size = reader.size()
    if size.width() > 300 or size.height() > 300:
        reader.setScaledSize(size.scaled(300, 300, Qt.KeepAspectRatio))
    pixmap = QPixmap.fromImage(reader.read())
    b = QPushButton()
    b.setObjectName("thumbnail")
    b.setFlat(True)
    b.setCursor(Qt.PointingHandCursor)
    b.setStyleSheet("border:0;padding:0;background:transparent")
    b.setIcon(QIcon(pixmap))
    b.setIconSize(pixmap.size())
    b.setFixedSize(pixmap.size())
    b.setToolTip(tr("원본 열기 · {0}", Path(path).name))
    b.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))))
    return b


class Thread(QScrollArea):
    def __init__(self):
        super().__init__()
        self.setFrameShape(QFrame.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.inner, self.flow = frame("", 3, 22)
        self.setWidget(self.inner)
        self.flow.setAlignment(Qt.AlignTop)
        self.live = None
        self.pin = None
        self.follow = True
        self.release = QTimer(self)
        self.release.setSingleShot(True)
        self.release.setInterval(150)
        self.release.timeout.connect(self.unpin)
        bar = self.verticalScrollBar()
        bar.rangeChanged.connect(self.grown)
        bar.valueChanged.connect(self.moved)

    def grown(self, low, high):
        # Heights settle after the text is set, so keep up with each change.
        if self.pin is not None or self.follow:
            self.verticalScrollBar().setValue(high if self.pin is None else self.pin)

    def moved(self, value):
        self.follow = self.verticalScrollBar().maximum() - value < 90

    def unpin(self):
        self.pin = None

    def hold(self, position):
        """Rebuild around a reading position, or follow the end if None."""
        self.pin = position
        self.follow = position is None
        self.release.start()

    def reading(self):
        """Scroll position if the user has moved away from the end."""
        bar = self.verticalScrollBar()
        return None if self.follow else bar.value()

    def clear(self):
        self.live = None
        while self.flow.count():
            w = self.flow.takeAt(0).widget()
            w.hide()
            w.deleteLater()

    def bottom(self):
        if self.pin is None and not self.follow:
            return
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum() if self.pin is None else self.pin)

    def message(
        self, user, text, name="Qwen4", live=False, note="", resume=None, steps=None,
        changes=None,
    ):  # fmt: skip
        row, r = frame("", 0, 10, True)
        if user:
            r.addStretch(1)
        else:
            r.addWidget(face(29), 0, Qt.AlignTop)
        bubble, v = frame("userBubble" if user else "answer", 14 if user else 0, 7)
        if user:
            bubble.setMaximumWidth(max(300, int(self.width() * 0.8)))
            body = label(text, "question")
            body.setWordWrap(True)
            body.setTextInteractionFlags(Qt.TextSelectableByMouse)
            v.addWidget(body)
        else:
            h = QHBoxLayout()
            who = label(name, "author")
            who.ensurePolished()
            # A long file name would push the answer out of a small window.
            who.setText(who.fontMetrics().elidedText(name, Qt.ElideMiddle, 320))
            who.setToolTip(name)
            h.addWidget(who)
            h.addStretch()
            if not live:
                h.addWidget(copy_button(text))
            v.addLayout(h)
            if live:
                self.live = MessageBody(tr("답변을 준비하고 있습니다…"), plain=True)
                v.addWidget(self.live)
            else:
                fence = chr(96) * 3
                parts = re.split(fence + r"([^\n]*)\n([\s\S]*?)" + fence, text)
                for i in range(0, len(parts), 3):
                    if parts[i].strip():
                        v.addWidget(MessageBody(parts[i].strip()))
                    if i + 2 < len(parts):
                        snippet = parts[i + 2].rstrip("\n")
                        card, c = frame("snippet", 14, 10)
                        top = QHBoxLayout()
                        top.addWidget(label(parts[i + 1].strip() or "Code", "language"))
                        top.addStretch()
                        top.addWidget(copy_button(snippet))
                        c.addLayout(top)
                        c.addWidget(MessageBody(snippet, code=True))
                        v.addWidget(card)
        made = [p for s in steps or [] for p in s.get("pictures", [])]
        made = [p for p in made if Path(p).is_file()]
        if made:
            grid = QGridLayout()
            grid.setSpacing(8)
            for i, p in enumerate(made):
                grid.addWidget(thumbnail(p), i // 2, i % 2)
            grid.setColumnStretch(2, 1)
            v.addLayout(grid)
        if changes:
            from review import card, valid

            changes = valid(changes)
        if changes:
            v.addWidget(
                card(changes, lambda: self.window().review_changes(changes))
            )
        if steps:
            used = {}
            for s in steps:
                name = tool_name(s["name"])
                used[name] = used.get(name, 0) + 1
            line = QHBoxLayout()
            names = ", ".join(f"{k} ×{n}" if n > 1 else k for k, n in used.items())
            line.addWidget(label(tr("도구 사용 · ") + names))
            line.addWidget(
                btn(tr("실행 내역"), lambda: self.details(steps), kind="tiny")
            )
            line.addStretch()
            v.addLayout(line)
        if note:
            end = QHBoxLayout()
            end.addWidget(label(note))
            if resume:
                end.addWidget(btn(tr("이어서 작성"), resume, "arrow", "soft"))
            end.addStretch()
            v.addLayout(end)
        r.addWidget(bubble, 4 if user else 1)
        self.flow.addWidget(row)
        QTimer.singleShot(20, self, self.bottom)

    def begun(self):
        return getattr(self.live, "begun", False)

    def details(self, steps):
        from mcp_ui import show_steps

        show_steps(self.window(), steps)

    def picture(self, path):
        """Show an image a tool just made, under the running reply."""
        row, r = frame("", 0, 10, True)
        r.addSpacing(39)
        r.addWidget(thumbnail(path))
        r.addStretch()
        self.flow.addWidget(row)
        QTimer.singleShot(20, self, self.bottom)

    def ask(self, title, text, answer):
        """Show a tool call inline and wait for the user to allow it."""
        row, r = frame("", 0, 10, True)
        r.addSpacing(39)
        card, v = frame("approval", 16, 10)
        v.addWidget(label(title, "cardtitle"))
        body = MessageBody(text, code=True)
        if "\n+++ " in text:
            from review import tint

            tint(body)
        v.addWidget(body)

        def choose(value):
            row.setEnabled(False)
            row.hide()
            row.deleteLater()
            self.hold(None)
            answer(value)

        buttons = QHBoxLayout()
        allow = btn(tr("실행"), lambda: choose("yes"), kind="primary")
        buttons.addWidget(allow)
        buttons.addWidget(
            btn(tr("이번 답변은 모두 허용"), lambda: choose("all"), kind="soft")
        )
        buttons.addWidget(btn(tr("거부"), lambda: choose("no"), kind="danger"))
        buttons.addStretch()
        v.addLayout(buttons)
        r.addWidget(card, 1)
        self.flow.addWidget(row)
        self.hold(None)
        QTimer.singleShot(20, self, self.bottom)

    def stream(self, s):
        if self.live:
            follow = self.follow
            if not getattr(self.live, "begun", False):
                self.live.clear()
                self.live.begun = True
            self.live.moveCursor(QTextCursor.End)
            self.live.insertPlainText(s)
            if follow:
                QTimer.singleShot(0, self, self.bottom)


def build(w, models, out):
    outer, row = frame("window", 0, 0, True)
    w.setCentralWidget(outer)
    rail, side = frame("rail", 16, 8)
    rail.setFixedWidth(259)
    w.rail = rail
    row.addWidget(rail)
    logo = QHBoxLayout()
    logo.setContentsMargins(6, 4, 4, 10)
    logo.addWidget(face(34))
    logo.addSpacing(4)
    logo.addWidget(label("kuma", "brand"))
    logo.addWidget(label("harness", "subbrand"))
    logo.addStretch()
    side.addLayout(logo)
    w.nav = []
    for i, (title, glyph) in enumerate(
        [
            (tr("  코드 · 대화"), "chat"),
            (tr("  이미지 스튜디오"), "image"),
            (tr("  영상 스튜디오"), "video"),
        ]
    ):
        b = btn(title, lambda i=i: w.mode(i), glyph, "nav")
        b.setCheckable(True)
        side.addWidget(b)
        w.nav.append(b)
    w.videoButton = w.nav[2]
    flows = btn("  " + tr("워크플로"), lambda: w.mode(3), "flow", "nav", "#bea4ff")
    flows.setCheckable(True)
    side.addWidget(flows)
    w.nav.append(flows)
    side.addSpacing(6)
    w.sidepages = QStackedWidget()
    side.addWidget(w.sidepages, 1)
    code, cp = frame()
    w.new = btn(tr("새 대화"), w.reset, "plus", "soft")
    w.new.setShortcut("Ctrl+N")
    chats = QHBoxLayout()
    chats.setSpacing(6)
    chats.addWidget(w.new, 1)
    w.sessions = btn(tr("대화 기록"), w.restore_chat, "history", "soft")
    w.sessions.setShortcut("Ctrl+H")
    w.sessions.setToolTip(tr("대화 검색 · Ctrl+H"))
    chats.addWidget(w.sessions, 1)
    cp.addLayout(chats)
    w.recentBox, recent = frame("", 0, 1)
    recent.addWidget(label(tr("대화 목록"), "section"))
    w.quick = []
    w.recentScroll = QScrollArea()
    w.recentScroll.setWidgetResizable(True)
    w.recentScroll.setFrameShape(QFrame.NoFrame)
    w.recentScroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    contents, w.recentRows = frame("", 0, 1)
    w.recentRows.setAlignment(Qt.AlignTop)
    w.recentRows.setSizeConstraint(QLayout.SetMinimumSize)
    w.recentScroll.setWidget(contents)
    recent.addWidget(w.recentScroll)
    cp.addWidget(w.recentBox)
    cp.addSpacing(9)
    cp.addWidget(label(tr("프로젝트"), "section"))
    w.project = btn(tr("  프로젝트 열기"), w.choose, "folder", "nav")
    w.project.setShortcut("Ctrl+O")
    w.project.setToolTip(tr("프로젝트 열기 · Ctrl+O"))
    project_row = QHBoxLayout()
    project_row.setSpacing(4)
    w.terminalButton = btn("", w.terminal, "terminal", "soft")
    w.terminalButton.setToolTip(tr("폴더에서 터미널 열기"))
    w.terminalButton.setAccessibleName(w.terminalButton.toolTip())
    w.terminalButton.setEnabled(False)
    w.project.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
    project_row.addWidget(w.project, 1)
    project_row.addWidget(w.terminalButton)
    w.closeProject = btn("×", w.close_project, kind="soft")
    w.closeProject.setToolTip(tr("목록에서 빼기 · 파일은 지우지 않습니다"))
    w.closeProject.setAccessibleName(tr("프로젝트를 목록에서 빼기"))
    w.closeProject.hide()
    project_row.addWidget(w.closeProject)
    cp.addLayout(project_row)
    w.search = QLineEdit()
    w.search.setPlaceholderText(tr("파일 검색"))
    w.search.textChanged.connect(w.filter_files)
    cp.addWidget(w.search)
    w.files = QTreeWidget()
    w.files.setHeaderHidden(True)
    w.files.setRootIsDecorated(False)
    w.files.setSelectionMode(QAbstractItemView.ExtendedSelection)
    w.files.itemSelectionChanged.connect(w.pick)
    w.files.itemClicked.connect(lambda *_: w.pick())
    cp.addWidget(w.files, 1)
    w.hint = label(tr("Ctrl + 클릭으로 참조 파일 추가"))
    cp.addWidget(w.hint)
    w.files.setMinimumHeight(120)
    for x in (w.files, w.hint, w.search):
        x.hide()
    # Takes the room below while no project is open, so the rows stay together at the top.
    w.sideFiller = QWidget()
    w.sideFiller.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
    cp.addWidget(w.sideFiller, 1)
    cp.setAlignment(Qt.AlignTop)
    cp.setSizeConstraint(QLayout.SetMinimumSize)
    scrollCode = QScrollArea()
    scrollCode.setWidgetResizable(True)
    scrollCode.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    scrollCode.setFrameShape(QFrame.NoFrame)
    scrollCode.setWidget(code)
    w.sidepages.addWidget(scrollCode)
    art, gp = frame()
    from media_library import open_library as open_results

    recent_head = QHBoxLayout()
    recent_head.addWidget(label(tr("최근 이미지"), "section"), 1)
    w.libraryButton = btn(tr("모두 보기"), lambda: open_results(w, "image"), "layers", "tiny")
    w.libraryButton.setToolTip(tr("보관함 · 검색, 즐겨찾기, 비교 · Ctrl+G"))
    recent_head.addWidget(w.libraryButton)
    gp.addLayout(recent_head)
    QShortcut("Ctrl+G", w, activated=lambda: open_results(w, "film" if w.pages.currentIndex() == 2 else ""))
    w.gallery = QListWidget()
    w.gallery.setIconSize(QSize(63, 63))
    w.gallery.setSpacing(2)
    w.gallery.currentItemChanged.connect(w.view_image)
    w.gallery.itemDoubleClicked.connect(w.reuse)
    QShortcut(
        "Delete",
        w.gallery,
        activated=w.delete_selected_image,
        context=Qt.WidgetShortcut,
    )
    gp.addWidget(w.gallery)
    w.loadButton = btn(tr("생성 설정 불러오기"), w.load_settings, "undo", "soft")
    w.loadButton.setToolTip(
        tr(
            "이 이미지의 설명, 시드, 해상도를 불러옵니다. 작성 중인 설명은 바뀝니다. · 더블클릭"
        )
    )
    gp.addWidget(w.loadButton)
    w.sidepages.addWidget(art)
    w.toolsButton = btn(tr("  도구와 권한"), w.open_tools, "plug", "nav")
    w.toolsButton.setToolTip(tr("파일 권한과 Blender 같은 프로그램 연결 (MCP)"))
    rule = QFrame()
    rule.setFixedHeight(1)
    rule.setStyleSheet("background:#333741")
    side.addWidget(rule)
    side.addWidget(w.toolsButton)
    from phone_link import open_phone, setup

    setup(w)
    from monitor import prefs
    from settings_ui import settings_window
    from usage_ui import open_usage

    w.metrics = w.usageWindow = None
    w.usageButton = btn(
        tr("  사용 통계"), lambda: open_usage(w), "chart", "nav", "#72d9b5"
    )
    w.usageButton.setShortcut("Ctrl+Shift+U")
    w.usageButton.setToolTip(
        tr("모델별 사용량과 생성 속도 · Ctrl+Shift+U")
        + "\n"
        + tr("실시간 성능 분석 · Ctrl+Shift+M")
    )
    QShortcut("Ctrl+Shift+M", w, activated=lambda: open_usage(w, performance=True))
    side.addWidget(w.usageButton)
    from updates import open_page

    w.updateButton = btn("", open_page, "arrow", "nav", "#ffb473")
    w.updateButton.hide()
    side.addWidget(w.updateButton)
    system = QHBoxLayout()
    w.localState=label("")
    w.localState.setWordWrap(True)
    system.addWidget(w.localState,1)
    # Beside settings, so a short window keeps the project button in view.
    w.phoneButton = btn("", lambda: open_phone(w), "phone", "flat")
    w.phoneButton.setToolTip(tr("휴대폰 연결") + "\n" + tr("같은 와이파이의 휴대폰 브라우저에서 이미지를 만들고 봅니다."))
    w.phoneButton.setAccessibleName(tr("휴대폰 연결"))
    system.addWidget(w.phoneButton)
    w.settingsButton = btn(tr("설정"), lambda: settings_window(w), "settings", "flat")
    system.addWidget(w.settingsButton)
    side.addLayout(system)
    page, main = frame("main", 0, 0)
    row.addWidget(page, 1)
    head, h = frame("head", 14, 10, True)
    toggle = btn("", w.toggle_rail, "panel")
    toggle.setToolTip(tr("사이드바 접기 / 펼치기"))
    h.addWidget(toggle)
    w.title = label("", "title")
    h.addWidget(w.title)
    h.addStretch()
    w.model = Combo()
    w.model.setMaximumWidth(195)
    w.model.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    w.model.setCurrentText(prefs().value("default_model", "Compact"))
    w.model.setMinimumWidth(140)
    from library import manage

    w.addModel = btn(tr("모델 관리"), lambda: manage(w), "plus", "soft")
    w.addModel.setToolTip(tr("로컬 모델 추가 및 관리"))
    h.addWidget(w.model)
    w.badge = label("256K", "badge")
    h.addWidget(w.badge)
    h.addWidget(w.addModel)
    w.unload = btn(tr("모델 종료"), w.release, "cpu")
    w.unload.setToolTip(tr("앱이 실행한 모델을 종료해 GPU 메모리를 비웁니다"))
    h.addWidget(w.unload)
    from workflow_ui import open_workflows

    w.flowButton = btn(tr("워크플로"), lambda: open_workflows(w), "flow", "soft")
    w.flowButton.setToolTip(tr("순서도로 이어서 한 번에 실행"))
    h.addWidget(w.flowButton)
    w.resultsButton = btn(
        tr("결과 폴더"),
        lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(out))),
        "folder",
        "soft",
    )
    w.resultsButton.setToolTip(tr("결과 폴더") + "  ·  " + str(out))
    h.addWidget(w.resultsButton)
    w.undoButton = btn(tr("적용 취소"), w.undo_edit, "undo")
    w.undoButton.setEnabled(False)
    w.copy = btn(
        tr("답변 복사"),
        lambda: QApplication.clipboard().setText(
            w.history[-1]["content"] if w.history else ""
        ),
        "copy",
    )
    w.copy.setParent(w)
    w.copy.hide()  # Each answer already has its own copy button.
    w.undoButton.setToolTip(tr("마지막 적용 취소"))
    w.copy.setToolTip(tr("마지막 답변 복사"))
    w.headerButtons = [
        (b, b.text()) for b in (w.addModel, w.unload, w.resultsButton, w.copy)
    ]
    for b, text in w.headerButtons:
        b.setAccessibleName(text.strip())
    w.openImage = btn(tr("이미지 열기"), w.openpic, "arrow", "soft")
    w.openImage.setToolTip(tr("이미지 열기"))
    w.upscaleImage = btn(tr("업스케일"), lambda: w.extras.upscale_menu(w.upscaleImage), "image", "soft")
    w.upscaleImage.setToolTip(
        tr("Real-ESRGAN으로 해상도를 2배나 4배로 키웁니다. 원본은 그대로 남습니다.")
    )

    w.toVideo = btn(
        tr("영상으로 만들기"), lambda: w.videos.from_image(), "video", "soft"
    )
    w.toVideo.setToolTip(tr("영상으로 만들기"))


    w.gifButton = btn(tr("GIF 변환"), lambda: w.videos.open_gif(), "video", "soft")
    w.gifButton.setToolTip(tr("영상을 GIF로, GIF를 영상으로 바꿉니다."))
    h.addWidget(w.gifButton)
    w.videoFolder = btn(tr("영상 폴더"), lambda: w.videos.browse(), "folder", "soft")
    h.addWidget(w.videoFolder)
    main.addWidget(head)
    center = QHBoxLayout()
    center.setContentsMargins(24, 12, 24, 16)
    body, mid = frame("", 0, 12)
    body.setMaximumWidth(980)
    # The chat stays in the middle of its side; changed code can open beside it.
    w.split = QSplitter(Qt.Horizontal)
    w.split.setChildrenCollapsible(False)
    w.split.setHandleWidth(14)
    w.split.setStyleSheet("QSplitter::handle{background:transparent}")
    holder = QWidget()
    middle = QHBoxLayout(holder)
    middle.setContentsMargins(0, 0, 0, 0)
    middle.addWidget(body)
    w.split.addWidget(holder)
    center.addWidget(w.split)
    main.addLayout(center, 1)
    w.pages = QStackedWidget()
    mid.addWidget(w.pages, 1)
    chat, c = frame()
    w.pages.addWidget(chat)
    w.text = Thread()
    c.addWidget(w.text, 1)
    def onboarding(layout,tab):
        panel,v=frame("",8,14)
        v.addStretch()
        v.addWidget(face(58),0,Qt.AlignCenter)
        title=label(tr("사용할 모델을 준비해 주세요"),"hero")
        title.setWordWrap(True)
        title.setAlignment(Qt.AlignCenter)
        v.addWidget(title)
        line=QHBoxLayout()
        line.addStretch()
        get=btn(tr("모델 받기"),lambda:w.store.show(tab),"arrow","primary","#231914")
        local=btn(tr("내 모델 불러오기"),w.import_model,"folder","soft")
        line.addWidget(get)
        line.addWidget(local)
        line.addStretch()
        v.addLayout(line)
        v.addWidget(label(tr("모델은 이 컴퓨터에서 실행됩니다.")),0,Qt.AlignCenter)
        v.addStretch()
        layout.addWidget(panel,1)
        return panel,get,local

    w.welcome,w.getChat,w.importChat=onboarding(c,1)
    w.suggest, hero = frame("", 6, 10)
    c.addWidget(w.suggest, 1)
    hero.addStretch(3)
    hero.addWidget(face(74), 0, Qt.AlignCenter)
    hero.addWidget(label(tr("무엇을 도와드릴까요?"), "hero"), 0, Qt.AlignCenter)
    hero.addSpacing(18)
    from studio_home import landing
    landing(w, hero)
    w.starters = [
        tr("선택한 코드의 실행 흐름과 핵심 함수를 설명해 줘."),
        tr("선택한 코드에서 실제 버그와 경계 조건을 찾아 근거와 수정 방법을 알려줘."),
        tr("선택한 코드의 핵심 동작과 예외 상황을 검증하는 테스트를 작성해 줘."),
    ]
    hero.addStretch(4)
    image, iv = frame("", 0, 12, True)
    w.pages.addWidget(image)
    w.canvas = label(tr("이미지 미리보기"), "canvas")
    w.canvas.setAlignment(Qt.AlignCenter)
    w.canvas.setMinimumSize(160, 130)
    w.canvas.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
    stage,preview=frame()
    iv.addWidget(stage,1)
    w.imageWelcome,w.getImage,w.importImage=onboarding(preview,2)
    preview.addWidget(w.canvas,1)
    w.imageActions,actions=frame("",0,6,True)
    actions.addStretch()
    actions.addWidget(w.openImage)
    actions.addWidget(w.upscaleImage)
    actions.addWidget(w.toVideo)
    actions.addStretch()
    preview.addWidget(w.imageActions)
    panel, settings = frame("settings", 12, 7)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    w.imagePanel=scroll
    scroll.setFixedWidth(292)
    scroll.setWidget(panel)
    iv.addWidget(scroll)
    defaults = QHBoxLayout()
    defaults.setSpacing(5)
    defaults.addWidget(label(tr("생성 설정"), "cardtitle"), 1)
    w.saveImageDefaults = btn(tr("저장"), w.save_image_defaults, kind="soft")
    w.saveImageDefaults.setAccessibleName(tr("기본 설정 저장"))
    w.saveImageDefaults.setToolTip(
        tr("기본 설정 저장")
        + "\n"
        + tr("변경은 이번 작업에 적용됩니다. 기본값은 저장할 때만 바뀝니다.")
    )
    w.restoreImageDefaults = btn("", w.restore_image_defaults, "undo", "soft")
    w.restoreImageDefaults.setToolTip(tr("저장한 기본값 복원"))
    w.restoreImageDefaults.setAccessibleName(w.restoreImageDefaults.toolTip())
    defaults.addWidget(w.saveImageDefaults)
    defaults.addWidget(w.restoreImageDefaults)
    settings.addLayout(defaults)
    from tag_search import open_tags

    w.tagsButton = btn(tr("태그 찾기"), lambda: open_tags(w), "tag", "soft")
    w.tagsButton.setToolTip(tr("태그 모음에서 찾아 설명에 넣습니다."))
    settings.addWidget(w.tagsButton)
    from lora_library import open_library

    w.loraButton = btn(tr("LoRA 설정"), lambda: open_library(w), "layers", "soft")
    w.loraButton.setToolTip(tr("LoRA와 그림체 예시 이미지를 함께 보고 이미지에 넣습니다."))
    settings.addWidget(w.loraButton)
    w.artModel = Combo()
    w.engineButton = btn("", w.switch_engine, kind="soft")
    w.engineButton.setFixedWidth(72)
    w.artModel.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    w.sizebox = Combo()
    w.sizebox.setEditable(True)
    w.sizebox.setInsertPolicy(QComboBox.NoInsert)
    w.sizebox.setCompleter(None)
    w.sizebox.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
    w.sizebox.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    w.sizebox.setToolTip(
        tr(
            "목록에서 선택하거나 1024 x 1536처럼 입력하세요. 가로와 세로는 8의 배수입니다."
        )
    )
    w.sizeInfo = label("")
    w.sizeInfo.setWordWrap(True)
    w.sizebox.currentTextChanged.connect(w.describe_size)
    w.flipButton = btn("⇄", w.flip_size, kind="soft")
    w.flipButton.setToolTip(tr("가로와 세로 바꾸기"))
    w.flipButton.setFixedWidth(39)
    w.randomSeed = btn("", lambda: w.seed.setValue(-1), "dice", "soft")
    w.randomSeed.setToolTip(tr("무작위 시드"))
    w.randomSeed.setAccessibleName(w.randomSeed.toolTip())
    w.randomSeed.setFixedWidth(39)
    w.seed = QSpinBox()
    w.seed.setRange(-1, 2147483647)
    w.seed.setValue(-1)
    w.seed.setSpecialValueText(tr("무작위"))
    w.seed.setButtonSymbols(QAbstractSpinBox.NoButtons)
    w.negative = QPlainTextEdit("low quality, blurry, watermark, text, bad anatomy")
    w.negative.setFixedHeight(74)
    w.negative.setObjectName("negative")
    # Let files dropped here reach the window instead of becoming text.
    w.negative.setAcceptDrops(False)
    w.search.setAcceptDrops(False)
    for t, x in [
        (tr("이미지 모델"), w.artModel),
        (tr("해상도"), w.sizebox),
        (tr("시드"), w.seed),
    ]:
        if x is w.sizebox:
            settings.addWidget(label(tr("해상도 · 직접 입력 가능")))
            dims = QHBoxLayout()
            dims.addWidget(x, 1)
            dims.addWidget(w.flipButton)
            settings.addLayout(dims)
            settings.addWidget(w.sizeInfo)
        elif x is w.seed:
            settings.addWidget(label(t))
            seed_row = QHBoxLayout()
            seed_row.addWidget(w.seed, 1)
            seed_row.addWidget(w.randomSeed)
            settings.addLayout(seed_row)
        elif x is w.artModel:
            settings.addWidget(label(t))
            model_row = QHBoxLayout()
            model_row.addWidget(x, 1)
            model_row.addWidget(w.engineButton)
            settings.addLayout(model_row)
        else:
            settings.addWidget(label(t))
            settings.addWidget(x)
    w.negLabel = label(tr("제외할 요소"))
    settings.addWidget(w.negLabel)
    settings.addWidget(w.negative)
    w.artModel.currentIndexChanged.connect(w.artOptions)

    w.editBox, eb = frame("", 0, 7)
    w.editLabel = label(tr("참고 이미지"))
    w.editLabel.setWordWrap(True)
    eb.addWidget(w.editLabel)
    w.baseDetail, bd = frame("", 0, 7)
    thumb = QHBoxLayout()
    w.baseThumb = QLabel()
    thumb.addWidget(w.baseThumb, 1)
    drop = btn("×", w.clear_base, kind="tiny")
    drop.setToolTip(tr("참고 이미지 빼기"))
    thumb.addWidget(drop, 0, Qt.AlignTop)
    bd.addLayout(thumb)
    w.strengthInfo = label("")
    w.strengthInfo.setWordWrap(True)
    bd.addWidget(w.strengthInfo)
    w.strength = QSlider(Qt.Horizontal)
    w.strength.setRange(10, 95)
    w.strength.setSingleStep(5)
    w.strength.setPageStep(10)
    w.strength.setToolTip(tr("낮추면 원본에 가깝고, 높이면 설명에 맞춰 크게 바뀝니다."))
    w.strength.valueChanged.connect(w.describe_strength)
    w.strength.setValue(55)
    bd.addWidget(w.strength)
    w.editLoraLabel = label(tr("수정용 LoRA"))
    w.editLora = Combo()
    w.editLora.setToolTip(tr("General: 일반 수정 · Identity: 인물 유지"))
    w.editLora.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    bd.addWidget(w.editLoraLabel)
    bd.addWidget(w.editLora)
    w.maskSlot = QVBoxLayout()
    bd.addLayout(w.maskSlot)
    w.baseDetail.hide()

    sources = QHBoxLayout()
    sources.setSpacing(5)
    w.fromCanvas = btn(tr("현재 이미지"), w.base_from_canvas, "image", "soft")
    w.fromCanvas.setToolTip(tr("보이는 이미지 수정"))
    w.fromDisk = btn(tr("파일 선택"), w.choose_base, "folder", "soft")
    w.fromDisk.setToolTip(tr("파일에서 선택"))
    sources.addWidget(w.fromCanvas, 1)
    sources.addWidget(w.fromDisk, 1)
    eb.addLayout(sources)
    w.fitButton=btn(tr("원본 비율에 맞추기"),w.fit_size,kind="tiny")
    bd.insertWidget(1,w.fitButton)
    eb.addWidget(w.baseDetail)
    w.refBox, rb = frame("", 0, 6)
    w.refStrip = QHBoxLayout()
    w.refStrip.setSpacing(4)
    rb.addLayout(w.refStrip)
    w.addRef = btn(tr("참조 이미지 추가"), w.add_ref, "plus", "soft")
    w.addRef.setToolTip(tr("정면도와 측면도, 인물과 소품처럼 함께 따를 이미지를 여러 장 넣습니다."))
    rb.addWidget(w.addRef)
    w.refHint = label(tr("설명에서 '첫 번째 이미지의 로봇'처럼 가리키면 잘 따릅니다. 한 장에 2분쯤 걸립니다."))
    w.refHint.setWordWrap(True)
    w.refHint.hide()
    rb.addWidget(w.refHint)
    eb.addWidget(w.refBox)
    settings.insertWidget(settings.indexOf(w.sizeInfo)+1,w.editBox)

    w.translate = Switch(tr("한국어 자동 번역"))
    w.translate.setChecked(True)
    settings.addWidget(w.translate)
    w.translator = Combo()
    w.translator.setToolTip(tr("한국어 설명을 영어로 바꿀 모델"))
    w.translator.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    settings.addWidget(w.translator)
    w.translate.toggled.connect(w.translator.setVisible)
    w.translator.currentIndexChanged.connect(
        lambda i: i >= 0 and prefs().setValue("translator", w.translator.itemData(i) or "")
    )
    w.extrasSlot = QVBoxLayout()
    settings.addLayout(w.extrasSlot)
    settings.addStretch()
    settings.setSizeConstraint(QLayout.SetMinimumSize)
    composer, cv = frame("composer", 12, 6)
    w.composer = composer
    mid.addWidget(composer)
    from vision import VisionInput

    w.input = VisionInput(w)
    w.waitBox, w.waitList = frame("", 0, 3)
    w.waitBox.hide()
    cv.addWidget(w.waitBox)
    cv.addWidget(w.input.tray)
    w.input.setObjectName("input")
    w.input.setFixedHeight(74)
    cv.addWidget(w.input)
    tools = QHBoxLayout()
    tools.setSpacing(7)
    w.attachment = btn("", w.detach, "folder", "soft")
    w.attachment.setMaximumWidth(180)
    w.attachment.hide()
    tools.addWidget(w.input.attach)
    w.edit = Switch(tr("수정안"))
    w.edit.setToolTip(tr("선택한 기본 파일의 변경안 만들기"))
    w.toolsBox = Switch(tr("도구"))
    w.toolsBox.setChecked(str(prefs().value("tools",False)).lower()=="true")
    w.edit.toggled.connect(w.edit_toggled)
    w.toolsBox.clicked.connect(w.tools_clicked)
    w.toolsBox.toggled.connect(w.refresh_tool_label)
    w.refresh_tool_label()
    w.review = btn(tr("변경 검토"), w.diff, "code", "soft")
    w.review.setToolTip(tr("변경 검토"))
    w.review.setEnabled(False)
    from guides import GuideButton

    w.guideButton = GuideButton(w)
    w.chatTools = [w.edit, w.toolsBox, w.guideButton]
    changes = QHBoxLayout()
    changes.addWidget(w.attachment)
    changes.addStretch()
    changes.addWidget(w.undoButton)
    changes.addWidget(w.review)
    w.undoButton.hide()
    w.review.hide()
    cv.addLayout(changes)
    tools.addSpacing(5)
    tools.addWidget(w.toolsBox)
    tools.addSpacing(7)
    tools.addWidget(w.edit)
    tools.addSpacing(5)
    tools.addWidget(w.guideButton)
    tools.addStretch()
    w.abort = btn(tr("중지"), w.interrupt, "stop", "stopAction", "#ff8585")
    w.abort.hide()
    w.go = btn("", w.start, "send", "primary", "#2c1d16")
    w.go.setShortcut("Ctrl+Return")
    w.go.setFixedSize(126, 42)
    w.abort.setFixedSize(92, 42)
    tools.addWidget(w.abort)
    tools.addWidget(w.go)
    cv.addLayout(tools)
    foot = QHBoxLayout()
    w.status = label("")
    w.status.setWordWrap(True)
    foot.addWidget(w.status, 1)
    w.viewResult=btn(tr("결과 열기"),w.open_result,"arrow","tiny")
    w.viewResult.hide()
    foot.addWidget(w.viewResult)
    w.downloadButton = btn("", lambda: w.store.show(), kind="tiny")
    w.downloadButton.setToolTip(tr("모델 관리 열기"))
    w.downloadButton.hide()
    foot.addWidget(w.downloadButton)
    w.memoryButton = btn("", w.chat_options, kind="tiny")
    w.memoryButton.setToolTip(tr("모델이 기억하는 대화의 양 · 누르면 바꿀 수 있습니다"))
    w.memoryButton.hide()
    foot.addWidget(w.memoryButton)
    w.logButton = btn(tr("로그 열기"), w.open_log, kind="tiny")
    w.logButton.hide()
    foot.addWidget(w.logButton)
    w.progress = QProgressBar()
    w.progress.setFixedSize(105, 5)
    w.progress.setTextVisible(False)
    w.progress.hide()
    foot.addWidget(w.progress)
    w.globalStop=btn(tr("중지"),lambda:w.videos.cancel() if w.videos.process is not None else w.interrupt(),"stop","stopAction")
    w.globalStop.hide()
    foot.addWidget(w.globalStop)
    w.sendHint=label(tr("Enter 보내기 · Shift+Enter 줄바꿈"))
    foot.addWidget(w.sendHint)
    mid.addLayout(foot)


STYLE = """
QWidget {background:transparent;color:#f0f1f5;font-family:"Malgun Gothic";font-size:14px}
QMainWindow,QDialog,QMessageBox,#window {background:#17191f}
#rail {background:#121419;border-right:1px solid #292c34}
#head {border-bottom:1px solid #2c2e36}
#brand {font-family:"Segoe UI";font-size:24px;font-weight:800;color:#fff1de}
#subbrand {font-family:"Segoe UI";font-weight:500;color:#a3a6b3;font-size:17px}
#muted,#section {font-size:13px;color:#a9b0c0}
#section {font-weight:700;padding-left:7px}
#local {font-size:13px;color:#89cfb4;padding:6px}
#title {font-weight:700;font-size:20px}
#hero {font-weight:800;font-size:24px;letter-spacing:-1px;color:#fff7ef}
#lead {font-size:15px;color:#bec3d0}
#cardtitle,#author {font-size:16px;font-weight:700}
#author {color:#ffd3a7}
#badge,#language {font-family:"Consolas";font-size:13px;font-weight:700;color:#e9b783}
#badge {border-radius:5px;background:#372e29;padding:5px 8px}
#chosen,#running {border-radius:5px;padding:4px 8px;font-size:13px;font-weight:700}
#chosen {color:#ffc28b;background:#392d26}
#running {color:#72d9b5;background:#1f3630}
QPushButton {border:none;border-radius:8px;padding:8px 10px;color:#c9ced9}
QPushButton#recent:checked {background:#343945;color:#ffffff}
QPushButton#recent {text-align:left;padding:6px 7px;font-size:13px;color:#ccd1df}
#conversations::item {border-radius:8px}
#conversations::item:selected {background:#47362b}
#conversations::item:hover {background:#33323a}
QPushButton#danger {color:#ff8585}
QPushButton#bin {padding:6px}
QPushButton#bin:hover {background:#4a2b2e}
QPushButton#danger:hover {background:#4a2b2e;color:#ffc0b9}
QMenu {background:#252934;border:1px solid #454a58;padding:5px}
QMenu::item {padding:8px 22px;border-radius:6px}
QMenu::item:selected {background:#4c4138}
QPushButton#nav {text-align:left;padding:11px 10px}
QPushButton#soft,QPushButton#card,#settings {background:#22252e;border:1px solid #343844}
#settings,#card {border-radius:14px}
QPushButton:hover,QPushButton#soft:hover,QPushButton#card:hover {background:#30333e;border-color:#656073}
QPushButton#nav:checked {background:#392d26;color:#ffc28b;font-weight:700}
QPushButton#primary {background:#ffb473;color:#231914;padding:10px 18px;font-weight:800;border-radius:10px}
QPushButton#stopAction {color:#ffc2ba;background:#492f36;border:1px solid #b4605e;font-weight:700;border-radius:10px}
QPushButton#stopAction:hover {background:#64363b}
QPushButton#primary:hover {background:#ffd19f}
QPushButton#tiny {font-size:13px;padding:4px 8px;color:#bdc3d1}
QPushButton:disabled,QPushButton#soft:disabled,QPushButton#primary:disabled,QPushButton#danger:disabled {color:#8b93a6;background:#21242c}
QComboBox,QLineEdit,QSpinBox,QDoubleSpinBox {padding:8px 10px;border:1px solid #383d49;border-radius:8px;background:#1c1f27}
QComboBox::drop-down {border:none;width:26px}
QComboBox::down-arrow {image:none}
QComboBox QAbstractItemView {background:#252934;selection-background-color:#4c4138}
QComboBox {combobox-popup:0}
QComboBox QAbstractItemView::item {min-height:30px;padding:0 8px}
QLineEdit:focus,QComboBox:focus {border-color:#cf915e}
QAbstractItemView {border:none;outline:none}
QTreeWidget::item,QListWidget::item {padding:6px;border-radius:6px}
QTreeWidget::item:hover,QListWidget::item:hover {background:#2a2f39}
QTreeWidget::item:selected,QListWidget::item:selected {background:#42372e;color:#ffcc9e}
#composer {background:#242731;border:1px solid #414553;border-radius:18px}
#composer[drop="true"] {background:#30281f;border:1px solid #ffb36d}
#chip {background:#30343f;border-radius:9px}
#notice {font-size:13px;color:#ffc48f}
#input {font-size:15px;border:0;padding:4px;selection-background-color:#654531}
#snippet {background:#101218;border:1px solid #30333d;border-radius:12px}
#source {font-family:Consolas,"Malgun Gothic";color:#bce7db;font-size:14px;border:none}
#userBubble {background:#37313a;border:1px solid #50444c;border-radius:15px}
#body,#question {font-size:16px;color:#eeeef4}
#canvas {background:#101216;border-radius:15px;color:#a8b1c3;padding:10px}
QScrollBar:vertical {width:8px;background:transparent}
QScrollBar::handle:vertical {background:#4e5260;border-radius:4px;min-height:32px}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0}
QScrollBar:horizontal {height:8px;background:transparent}
QScrollBar::handle:horizontal {background:#4e5260;border-radius:4px;min-width:32px}
QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal {width:0}
QScrollBar::add-page,QScrollBar::sub-page {background:transparent}
QSlider::groove:horizontal {height:4px;background:#383d49;border-radius:2px}
QSlider::sub-page:horizontal {background:#ffb473;border-radius:2px}
QSlider::handle:horizontal {width:14px;height:14px;margin:-5px 0;background:#ffd19f;border-radius:7px}
QProgressBar {background:#323641;border-radius:2px}
QProgressBar::chunk {background:#ffb473}
#approval {background:#2a2622;border:1px solid #7b5a3c;border-radius:12px}
QListWidget::indicator {width:15px;height:15px;border:1px solid #757d90;background:#17191f;border-radius:4px}
QListWidget::indicator:checked {background:#72d9b5;border-color:#72d9b5}
QTabWidget::pane {border:1px solid #343844;border-radius:8px}
QTabBar::tab {background:#22252e;border:none;border-bottom:2px solid #343844;padding:9px 16px;color:#a9b0c0}
QTabBar::tab:selected {color:#ffc28b;font-weight:700}
#negative {background:#1c1f27;border:1px solid #383d49;border-radius:8px;padding:6px;font-size:13px}
QToolTip {background:#282c35;color:#f1f1f4;border:1px solid #4b5160;padding:5px}
""".replace('"Malgun Gothic"', FONTS[CODE])
