"""The workflow page: boxes for the steps, joined by dragging lines."""

import copy
import uuid
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QImage,
    QImageReader,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QGraphicsItem,
    QGraphicsPathItem,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QFrame,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from flow_presets import PRESETS, template, media_fields, video_fields
from image_tools import SHAPES, TURBO
from interface import Combo, Switch, btn, frame, label
from lang import tr
from video import FRAMES, SIZES, frame_image, length_name
from workflows import (
    FACTORS,
    HIRES,
    KINDS,
    NODES,
    SCENE_FRAMES,
    VIDEO_MODELS,
    WRITERS,
    asks,
    by_id,
    can_change,
    can_join,
    in_order,
    inputs,
    join,
    link,
    needs_upscaler,
    node,
    png,
    problem,
    titles,
)

WIDTH, TOP, PICTURE = 190, 32, 104
GAP = 60  # Between boxes placed by the app.
COLORS = {"text": "#8cc6ff", "image": "#ffb473", "video": "#c7a6ff"}
EDGE = {"running": "#ffb473", "done": "#72d9b5", "wrong": "#ff8585"}
NOVEL_CHAPTERS = (3, 5, 8, 10, 12, 15, 20, 25, 30, 40, 50, 60, 80, 100)


def clock(seconds):
    """A length as m:ss."""
    m, s = divmod(round(seconds), 60)
    return f"{m}:{s:02}"


def film_length(flow, n):
    """How many scenes reach a long video step, and how long it will be."""
    from long_video import FPS, scenes_in, total_frames

    count = 0
    for a in inputs(flow, n, "text"):
        if a["type"] == "write" and a["task"] == "scenes":
            count += a["count"]
        elif a["type"] == "text":
            count += len(scenes_in([a["words"]]))
        elif a["type"] in ("ask", "novel", "write"):
            return None, 0  # Known only when it runs.
    return count, total_frames(n["frames"], count) / FPS


class PromptBox(QPlainTextEdit):
    """What is typed for a run. Enter runs it, Shift+Enter starts a new line."""

    returnPressed = Signal()

    def __init__(self):
        super().__init__()
        self.setTabChangesFocus(True)
        self.setStyleSheet(
            "QPlainTextEdit{background:#1b1d25;border:1px solid #3a3e4b;"
            "border-radius:10px;padding:6px 8px}"
            "QPlainTextEdit:focus{border-color:#e0a774}"
            "QPlainTextEdit:disabled{color:#6b7080}"
        )
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.textChanged.connect(self.fit)
        self.fit()

    def text(self):
        return self.toPlainText()

    def setText(self, text):
        self.setPlainText(text)

    def fit(self):
        """Grow with the text, up to six lines."""
        lines = max(1, min(6, self.toPlainText().count("\n") + 1))
        height = self.fontMetrics().lineSpacing() * lines + 24
        if height != self.height():
            self.setFixedHeight(height)

    def keyPressEvent(self, e):
        enter = e.key() in (Qt.Key_Return, Qt.Key_Enter)
        if enter and not e.modifiers() & Qt.ShiftModifier:
            self.returnPressed.emit()
            return
        super().keyPressEvent(e)


class Box(QGraphicsItem):
    """One step on the chart."""

    def __init__(self, canvas, n):
        super().__init__()
        self.canvas, self.n = canvas, n
        self.state, self.file, self.picture, self.written = "", "", None, ""
        self.setFlags(
            QGraphicsItem.ItemIsMovable
            | QGraphicsItem.ItemIsSelectable
            | QGraphicsItem.ItemSendsGeometryChanges
        )
        self.setCursor(Qt.SizeAllCursor)
        self.setZValue(1)
        self.setPos(n["x"], n["y"])

    def height(self):
        lines = len(self.lines())
        ports = len(KINDS[self.n["type"]][0])
        text = TOP + 12 + 20 * max(lines, ports, 1)
        return text + (PICTURE + 8 if self.picture else 0)

    def lines(self):
        n = self.n
        short = lambda s: " ".join(s.split())
        if n["type"] == "ask":
            return [tr("실행할 때 적은 말")]
        if n["type"] == "text":
            return [short(n["words"]) or tr("비어 있음")]
        if n["type"] == "clip":
            return [Path(n["path"]).name if n["path"] else tr("AVI를 선택하세요")]
        if n["type"] == "export":
            rate = {"wav": tr("소리만"), "gif": "12 FPS"}.get(n["fmt"], f"{n['fps']} FPS")
            return [n["fmt"].upper() + "  ·  " + rate]
        if n["type"] == "open":
            return [Path(n["path"]).name if n["path"] else tr("스튜디오 이미지")]
        if n["type"] == "enlarge":
            return [tr("{0}배", n["factor"])]
        if n["type"] == "write":
            task = self.canvas.window_.tasks()[n["task"]]
            if n["task"] == "scenes":
                task += "  ·  " + tr("{0}개", n["count"])
            shown = self.written.splitlines()[:3] if self.written else []
            return [task] + (shown or ([short(n["words"])] if n["words"].strip() else []))
        if n["type"] == "novel":
            shown = self.written.splitlines()[:3] if self.written else []
            about = tr("{0}장 · 장마다 약 {1}단어", n["chapters"], n["length"])
            return [about] + (shown or ([short(n["words"])] if n["words"].strip() else []))
        if n["type"] == "long_video":
            from long_video import new_frames

            return [
                n["model"] or tr("모델 선택"),
                n["size"] + "  ·  " + tr("장면마다 {0}초 추가", f"{new_frames(n['frames'], False) / 24:.1f}"),
            ] + ([short(n["words"])] if n["words"].strip() else [])
        if n["type"] == "frame":
            if n["at"] == "number":
                return [tr("{0}번째 프레임", n["number"])]
            return [self.canvas.window_.moments()[n["at"]]]
        found = [n["model"] or tr("모델 선택")]
        if n["type"] == "make":
            found.append(self.canvas.window_.shapes()[n["shape"]])
        if n["type"] in ("video", "hires_video"):
            found.append(n["size"] + "  ·  " + length_name(n["frames"]))
        return found + ([short(n["words"])] if n["words"].strip() else [])

    def boundingRect(self):
        return QRectF(-9, -3, WIDTH + 18, self.height() + 6)

    def port(self, name):
        """Where a line starts ("out") or ends, on this box."""
        if name == "out":
            return QPointF(WIDTH, TOP + 16)
        return QPointF(0, TOP + 16 + 20 * KINDS[self.n["type"]][0].index(name))

    def paint(self, p, *_):
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(0, 0, WIDTH, self.height())
        edge = EDGE.get(self.state) or ("#e0a774" if self.isSelected() else "#3d4250")
        strong = bool(self.state) or self.isSelected()
        p.setPen(QPen(QColor(edge), 2 if strong else 1))
        p.setBrush(QColor("#22252e"))
        p.drawRoundedRect(rect, 12, 12)
        font = self.canvas.font()
        font.setPixelSize(14)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor("#f0f1f5"))
        p.drawText(
            QRectF(14, 0, WIDTH - 28, TOP), Qt.AlignVCenter, titles()[self.n["type"]]
        )
        if self.state in ("running", "done"):
            font.setPixelSize(12)
            p.setFont(font)
            p.setPen(QColor(EDGE[self.state]))
            p.drawText(
                QRectF(14, 0, WIDTH - 28, TOP),
                Qt.AlignVCenter | Qt.AlignRight,
                tr("진행 중") if self.state == "running" else tr("완료"),
            )
        p.setPen(QPen(QColor("#343844"), 1))
        p.drawLine(QPointF(1, TOP), QPointF(WIDTH - 1, TOP))
        font.setPixelSize(13)
        font.setBold(False)
        p.setFont(font)
        p.setPen(QColor("#b4bac8"))
        fm = p.fontMetrics()
        for i, text in enumerate(self.lines()):
            p.drawText(
                QRectF(16, TOP + 6 + 20 * i, WIDTH - 32, 20),
                Qt.AlignVCenter,
                fm.elidedText(text, Qt.ElideRight, WIDTH - 32),
            )
        if self.picture:
            size = self.picture.size()
            p.drawPixmap(
                QPointF(
                    (WIDTH - size.width()) / 2, rect.height() - PICTURE - 8
                    + (PICTURE - size.height()) / 2,
                ),
                self.picture,
            )  # fmt: skip
        taken, gives = KINDS[self.n["type"]]
        for name, kind in [(x, x) for x in taken] + ([("out", gives)] if gives else []):
            p.setPen(QPen(QColor("#17191f"), 2))
            p.setBrush(QColor(COLORS[kind]))
            p.drawEllipse(self.port(name), 6.5, 6.5)

    def changed(self):
        self.prepareGeometryChange()
        self.update()
        self.canvas.follow(self)

    def show_result(self, state, file="", text=""):
        self.prepareGeometryChange()
        self.state = state
        if state == "done" and self.n["type"] in WRITERS:
            self.written = text
        if file:
            self.file = file
            if self.n["type"] == "export":
                self.picture = None
                self.update()
                return
            if file.endswith(".txt"):
                self.update()
                return
            if file.endswith(".avi"):
                try:
                    image = frame_image(Path(file), "middle").scaled(
                        WIDTH - 24, PICTURE, Qt.KeepAspectRatio, Qt.SmoothTransformation
                    )
                except (OSError, ValueError):
                    image = QImage()
            else:
                reader = QImageReader(file)
                size = reader.size().scaled(WIDTH - 24, PICTURE, Qt.KeepAspectRatio)
                reader.setScaledSize(size)
                image = reader.read()
            picture = QPixmap.fromImage(image)
            self.picture = None if picture.isNull() else picture
        self.update()

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionHasChanged:
            self.n["x"], self.n["y"] = round(value.x()), round(value.y())
            self.canvas.follow(self)
        return super().itemChange(change, value)

    def mouseDoubleClickEvent(self, _):
        if self.file and Path(self.file).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.file))


def curve(a, b):
    path = QPainterPath(a)
    bend = max(36, abs(b.x() - a.x()) / 2)
    path.cubicTo(a + QPointF(bend, 0), b - QPointF(bend, 0), b)
    return path


class Line(QGraphicsPathItem):
    def __init__(self, data):
        super().__init__()
        self.data_ = data
        self.setFlag(QGraphicsItem.ItemIsSelectable)
        self.setCursor(Qt.PointingHandCursor)

    def shape(self):
        wide = QPainterPathStroker()
        wide.setWidth(14)  # Easier to hit than the line itself.
        return wide.createStroke(self.path())

    def boundingRect(self):
        return self.shape().boundingRect()

    def paint(self, p, *_):
        p.setRenderHint(QPainter.Antialiasing)
        on = self.isSelected()
        color = "#ffffff" if on else COLORS[self.data_["port"]]
        p.setPen(QPen(QColor(color), 3.5 if on else 2.2))
        p.drawPath(self.path())


class Canvas(QGraphicsView):
    """The chart itself. Drag a dot to join, the background to move around."""

    def __init__(self, window):
        super().__init__()
        self.window_ = window
        self.boxes, self.lines = {}, []
        self.pulling = self.panning = None
        self.unplugged = False
        self.before = None
        scene = QGraphicsScene(self)
        scene.setItemIndexMethod(QGraphicsScene.NoIndex)
        self.setScene(scene)
        self.setRenderHint(QPainter.Antialiasing)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.setMinimumSize(300, 220)
        self.setAccessibleName(tr("순서도"))
        self.wire = QGraphicsPathItem()
        self.wire.setZValue(2)
        scene.addItem(self.wire)
        scene.selectionChanged.connect(window.selected)

    def drawBackground(self, p, rect):
        p.fillRect(rect, QColor("#121419"))
        p.setPen(QPen(QColor("#2b2f39"), 2))
        step = 24 if self.transform().m11() > 0.6 else 72
        x0, y0 = int(rect.left() // step) * step, int(rect.top() // step) * step
        for x in range(x0, int(rect.right()) + step, step):
            for y in range(y0, int(rect.bottom()) + step, step):
                p.drawPoint(x, y)

    def show_flow(self, flow, keep=()):
        """Draw a workflow. Results of the boxes in keep stay."""
        old = {k: (b.state, b.file) for k, b in self.boxes.items() if k in keep}
        scene = self.scene()
        scene.blockSignals(True)
        for x in [*self.boxes.values(), *self.lines]:
            scene.removeItem(x)
        self.boxes, self.lines = {}, []
        for n in flow["nodes"]:
            box = self.boxes[n["id"]] = Box(self, n)
            scene.addItem(box)
            if n["id"] in old:
                box.show_result(*old[n["id"]])
        for x in flow["links"]:
            line = Line(x)
            self.lines.append(line)
            scene.addItem(line)
            self.route(line)
        scene.blockSignals(False)

    def route(self, line):
        a, b = self.boxes[line.data_["from"]], self.boxes[line.data_["to"]]
        line.prepareGeometryChange()
        line.setPath(
            curve(a.pos() + a.port("out"), b.pos() + b.port(line.data_["port"]))
        )

    def follow(self, box):
        for line in self.lines:
            if box.n["id"] in (line.data_["from"], line.data_["to"]):
                self.route(line)

    def fit(self, least=0.65):
        """Show the whole chart, but no smaller than least."""
        if not self.boxes:
            return
        area = QRectF()
        for b in self.boxes.values():
            area |= b.sceneBoundingRect()
        self.scene().setSceneRect(area.adjusted(-2000, -2000, 2000, 2000))
        self.resetTransform()
        view = self.viewport().rect()
        scale = min(
            1.0,
            (view.width() - 40) / area.width(),
            (view.height() - 40) / area.height(),
        )
        scale = max(least, scale)
        self.scale(scale, scale)
        self.centerOn(area.center())

    def wheelEvent(self, e):
        by = 1.12 if e.angleDelta().y() > 0 else 1 / 1.12
        now = self.transform().m11()
        if 0.35 <= now * by <= 1.8 or (by > 1 and now < 1):
            self.scale(by, by)

    def port_at(self, at):
        """The box and dot under a point of the chart."""
        for box in self.boxes.values():
            for name in ("out", *KINDS[box.n["type"]][0]):
                if name == "out" and not KINDS[box.n["type"]][1]:
                    continue
                off = box.pos() + box.port(name) - at
                if off.x() ** 2 + off.y() ** 2 <= 14**2:
                    return box, name
        return None, ""

    def box_at(self, at):
        return next(
            (
                b
                for b in self.boxes.values()
                if QRectF(b.pos().x(), b.pos().y(), WIDTH, b.height()).contains(at)
            ),
            None,
        )

    def mousePressEvent(self, e):
        self.setFocus()
        at = self.mapToScene(e.position().toPoint())
        if e.button() == Qt.LeftButton:
            box, name = self.port_at(at)
            self.unplugged = False
            if box and name != "out":
                # Pull an existing line off its end, like unplugging it.
                flow = self.window_.flow
                x = next(
                    (
                        x
                        for x in reversed(flow["links"])
                        if x["to"] == box.n["id"] and x["port"] == name
                    ),
                    None,
                )
                if not x:
                    return
                self.window_.mark()
                self.unplugged = True
                flow["links"].remove(x)
                self.window_.redraw()
                box = self.boxes[x["from"]]
            if box:
                self.pulling = box
                self.draw_wire(at)
                return
        blank = not isinstance(self.itemAt(e.position().toPoint()), (Box, Line))
        if e.button() == Qt.MiddleButton or (e.button() == Qt.LeftButton and blank):
            if e.button() == Qt.LeftButton:
                self.scene().clearSelection()
            self.panning = e.position()
            self.viewport().setCursor(Qt.ClosedHandCursor)
            return
        self.before = copy.deepcopy(self.window_.flow)
        super().mousePressEvent(e)

    def draw_wire(self, at):
        kind = KINDS[self.pulling.n["type"]][1]
        self.wire.setPen(QPen(QColor(COLORS[kind]), 2.2, Qt.DashLine))
        self.wire.setPath(curve(self.pulling.pos() + self.pulling.port("out"), at))

    def mouseMoveEvent(self, e):
        if self.pulling:
            self.draw_wire(self.mapToScene(e.position().toPoint()))
            return
        if self.panning is not None:
            by = e.position() - self.panning
            self.panning = e.position()
            for bar, n in (
                (self.horizontalScrollBar(), by.x()),
                (self.verticalScrollBar(), by.y()),
            ):
                bar.setValue(round(bar.value() - n))
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self.pulling:
            box, self.pulling = self.pulling, None
            self.wire.setPath(QPainterPath())
            at = self.mapToScene(e.position().toPoint())
            self.window_.drop_wire(box.n["id"], at, e.globalPosition().toPoint())
            return
        if self.panning is not None:
            self.panning = None
            self.viewport().unsetCursor()
            return
        super().mouseReleaseEvent(e)
        if self.before and self.before != self.window_.flow:
            self.window_.mark(self.before)
            self.window_.refresh()
        self.before = None

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.window_.take_out()
        elif e.modifiers() == Qt.ControlModifier and e.key() == Qt.Key_Z:
            self.window_.undo()
        elif e.modifiers() == Qt.ControlModifier and e.key() == Qt.Key_A:
            for b in self.boxes.values():
                b.setSelected(True)
        else:
            super().keyPressEvent(e)


class WorkflowPage(QWidget):
    """A page of the main window, like the image and video studios."""

    def __init__(self, w):
        super().__init__()
        self.w = w
        self.store = w.workflows
        self.flow = self.kept = self.untouched = None
        self.past = []
        self.running = ""  # The workflow at work, by id.
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)

        # The list on the left of the window, in place of recent chats.
        self.sidebar, side = frame()
        side.addWidget(btn(tr("새 워크플로"), self.create_flow, "plus", "soft"))
        side.addWidget(label(tr("저장한 워크플로"), "section"))
        self.savedList = QListWidget()
        self.savedList.setAccessibleName(tr("저장한 워크플로"))
        self.savedList.itemClicked.connect(
            lambda item: self.choose(self.savedList.row(item))
        )
        side.addWidget(self.savedList, 1)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.pick = self.combo()
        self.pick.setAccessibleName(tr("저장한 워크플로"))
        self.pick.setPlaceholderText(tr("저장하지 않은 워크플로"))
        self.pick.activated.connect(self.choose)
        row.addWidget(self.pick, 1)
        row.addWidget(label(tr("이름")))
        self.name = QLineEdit()
        self.name.setMaxLength(60)
        self.name.setAccessibleName(tr("이름"))
        self.name.textEdited.connect(self.rename)
        row.addWidget(self.name, 1)
        row.addWidget(btn(tr("새로 만들기"), self.create_flow, "plus", "soft"))
        self.remove = btn(tr("삭제"), self.delete, kind="danger")
        row.addWidget(self.remove)
        v.addLayout(row)

        row = QHBoxLayout()
        row.setSpacing(6)
        self.templates = self.combo()
        self.templates.setPlaceholderText(tr("템플릿으로 시작 · {0}가지", len(PRESETS)))
        self.templates.setStyleSheet(
            "QComboBox{background:#382f49;border:1px solid #745893;color:#ebddff;font-weight:700;}"
            "QComboBox QAbstractItemView{background:#252934;color:#e8e9ed;font-weight:400;"
            "selection-background-color:#4c4138}"
        )
        self.templates.setMinimumWidth(178)
        for key, (title, tip) in PRESETS.items():
            self.templates.addItem(tr(title), key)
            self.templates.setItemData(self.templates.count() - 1, tr(tip), Qt.ToolTipRole)
        self.templates.setCurrentIndex(-1)
        self.templates.activated.connect(
            lambda i: self.use_template(self.templates.itemData(i))
        )
        row.addWidget(self.templates, 1)
        self.adders = {}
        self.more = btn(
            tr("단계 추가"),
            lambda: self.menu.exec(
                self.more.mapToGlobal(self.more.rect().bottomLeft())
            ),
            "plus",
            "soft",
        )
        self.menu = QMenu(self)
        for kind, name in titles().items():
            b = btn(name, lambda k=kind: self.add(k), "plus", "soft")
            b.setToolTip(tr("'{0}' 상자 추가", name))
            b.setAccessibleName(b.toolTip())
            self.adders[kind] = b
            self.menu.addAction(name, lambda checked=False, k=kind: self.add(k))
            if kind in ("open", "video", "frame", "export"):
                row.addWidget(b)
            else:
                b.setParent(self)
                b.hide()
        row.addWidget(self.more)
        self.undoButton = btn("", self.undo, "undo", "soft")
        self.undoButton.setToolTip(tr("되돌리기 · Ctrl+Z"))
        self.undoButton.setAccessibleName(tr("되돌리기"))
        row.addWidget(self.undoButton)
        row.addWidget(btn(tr("전체 보기"), lambda: self.canvas.fit(0.1), kind="soft"))
        v.addLayout(row)

        middle = QHBoxLayout()
        middle.setSpacing(10)
        self.canvas = Canvas(self)
        middle.addWidget(self.canvas, 1)
        panel, self.fields = frame("settings", 14, 8)
        self.panel = QScrollArea()
        self.panel.setWidgetResizable(True)
        self.panel.setFrameShape(QFrame.NoFrame)
        self.panel.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.panel.setFixedWidth(280)
        self.panel.setWidget(panel)
        middle.addWidget(self.panel)
        v.addLayout(middle, 1)

        self.prompt = PromptBox()
        self.prompt.setAccessibleName(tr("그릴 것"))
        self.prompt.returnPressed.connect(self.run)
        v.addWidget(self.prompt)
        row = QHBoxLayout()
        self.note = label("")
        self.note.setWordWrap(True)
        row.addWidget(self.note, 1)
        self.saveButton = btn(tr("저장"), self.save, "save", "soft")
        self.halt = btn(tr("중지"), w.interrupt, "stop", "stopAction", "#ff8585")
        self.halt.setMinimumHeight(42)
        self.halt.hide()
        self.view_output = btn(tr("결과 열기"), self.open_output, "arrow", "soft")
        self.view_output.hide()
        row.addWidget(self.view_output)
        self.go = btn(tr("실행"), self.run, "send", "primary", "#2c1d16")
        for x in (self.saveButton, self.halt, self.go):
            row.addWidget(x)
        v.addLayout(row)
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)  # Enter belongs to the description.

    def combo(self):
        box = Combo()
        box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        box.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        return box

    @staticmethod
    def shapes():
        return {
            "square": tr("정사각형"),
            "landscape": tr("가로"),
            "portrait": tr("세로"),
        }

    @staticmethod
    def moments():
        return {
            "first": tr("첫 장면"),
            "middle": tr("가운데 장면"),
            "last": tr("마지막 장면"),
            "number": tr("프레임 번호로 고르기"),
        }

    @staticmethod
    def tasks():
        return {
            "scenes": tr("장면 나누기"),
            "prompt": tr("프롬프트 다듬기"),
            "free": tr("직접 시키기"),
        }

    def editors(self):
        return [n for n, e in self.w.image_access.entries().items() if can_change(e)]

    # Changing the chart

    def mark(self, flow=None):
        """Remember the chart as it is, so a change can be undone."""
        self.past = [*self.past[-49:], copy.deepcopy(flow or self.flow)]

    def undo(self):
        if self.past:
            name = self.flow["name"]
            self.flow = self.past.pop() | {"name": name}
            self.redraw()

    def redraw(self, select=None):
        chosen = [select] if select else self.chosen()
        self.canvas.show_flow(self.flow, set(by_id(self.flow)))
        for k in chosen:
            if k in self.canvas.boxes:
                self.canvas.boxes[k].setSelected(True)
        self.show_fields()
        self.refresh()

    def chosen(self):
        return [k for k, b in self.canvas.boxes.items() if b.isSelected()]

    def default_model(self, kind):
        entries = self.w.image_access.entries()
        if kind == "edit":
            # Krea does what it is told, so it is the easier one to start with.
            names = self.editors()
            return "Krea 2" if "Krea 2" in names else names[0] if names else ""
        now = self.w.artModel.currentText()
        return now if now in entries else self.w.image_access.default()

    def make_node(self, kind, x=0, y=0):
        n = node(kind, x, y)
        if kind in ("video", "hires_video", "long_video"):
            n["model"] = self.w.videos.model.currentText()
        elif "model" in n:
            n["model"] = self.default_model(kind)
        return n

    def add(self, kind, at=None, source=None):
        """Add a box after the selected one, joined to it where that makes sense."""
        if len(self.flow["nodes"]) >= NODES:
            self.refresh(tr("상자는 {0}개까지 넣을 수 있습니다.", NODES))
            return
        chosen = self.chosen()
        source = source or (chosen[0] if len(chosen) == 1 else None)
        self.mark()
        nodes = by_id(self.flow)
        if at is None:
            spot = nodes.get(source)
            middle = self.canvas.mapToScene(self.canvas.viewport().rect().center())
            x = spot["x"] + WIDTH + GAP if spot else middle.x() - WIDTH / 2
            y = spot["y"] if spot else middle.y() - 40
        else:
            x, y = at.x(), at.y() - TOP - 16
        taken = [
            QRectF(b.n["x"], b.n["y"], WIDTH, b.height())
            for b in self.canvas.boxes.values()
        ]
        while any(QRectF(x, y, WIDTH, 100).intersects(r) for r in taken):
            y += 30
        n = self.make_node(kind, round(x), round(y))
        self.flow["nodes"].append(n)
        if source:
            gives = KINDS[nodes[source]["type"]][1]
            join(self.flow, source, n["id"], gives)
        self.redraw(n["id"])
        self.canvas.ensureVisible(self.canvas.boxes[n["id"]], 30, 30)

    def drop_wire(self, source, at, where):
        """A line was let go: on a box it joins, elsewhere it offers a new one."""
        gives = KINDS[by_id(self.flow)[source]["type"]][1]
        target = self.canvas.port_at(at)[0] or self.canvas.box_at(at)
        if target:
            if target.n["id"] == source:
                return
            if can_join(self.flow, source, target.n["id"], gives):
                if not self.canvas.unplugged:  # Moving a line is one change.
                    self.mark()
                join(self.flow, source, target.n["id"], gives)
                self.redraw()
            else:
                self.refresh(tr("이 두 상자는 이렇게 연결할 수 없습니다."))
            return
        menu = QMenu(self)
        for kind, name in titles().items():
            if gives in KINDS[kind][0]:
                menu.addAction(name, lambda k=kind: self.add(k, at, source))
        menu.exec(where)

    def take_out(self):
        """Remove the selected boxes and lines."""
        gone = set(self.chosen())
        cut = [x.data_ for x in self.canvas.lines if x.isSelected()]
        if not gone and not cut:
            return
        self.mark()
        self.flow["nodes"] = [n for n in self.flow["nodes"] if n["id"] not in gone]
        self.flow["links"] = [
            x
            for x in self.flow["links"]
            if x not in cut and not {x["from"], x["to"]} & gone
        ]
        self.redraw()

    # The settings of the selected box

    def selected(self):
        self.show_fields()

    def select(self, n, key, choices):
        box = self.combo()
        for text, value in choices:
            box.addItem(text, value)
        box.setPlaceholderText(tr("모델 선택"))
        box.setCurrentIndex(box.findData(n[key]))

        def changed(i):
            self.mark()
            n[key] = box.itemData(i)
            self.canvas.boxes[n["id"]].changed()
            self.refresh()
            if key in ("model", "at", "fmt", "fps", "size", "frames", "task"):
                QTimer.singleShot(0, self, self.show_fields)

        box.activated.connect(changed)
        return box

    def words(self, n, hint):
        edit = QPlainTextEdit(n["words"])
        edit.setPlaceholderText(hint)
        edit.setFixedHeight(96)
        edit.setStyleSheet(
            "QPlainTextEdit{background:#1b1d25;border:1px solid #3a3e4b;"
            "border-radius:9px;padding:6px}"
            "QPlainTextEdit:focus{border-color:#e0a774}"
        )
        edit.setTabChangesFocus(True)
        marked = []

        def changed():
            if not marked:
                marked.append(1)
                self.mark()
            n["words"] = edit.toPlainText()
            self.canvas.boxes[n["id"]].changed()
            self.refresh()

        edit.textChanged.connect(changed)
        return edit

    def number(self, n):
        box = QSpinBox()
        box.setRange(1, 10001)
        box.setButtonSymbols(QSpinBox.NoButtons)
        box.setValue(n["number"])
        marked = []

        def changed(value):
            if not marked:
                marked.append(1)
                self.mark()
            n["number"] = value
            self.canvas.boxes[n["id"]].changed()
            self.refresh()

        box.valueChanged.connect(changed)
        return box

    def field(self, text, widget):
        self.fields.addWidget(label(text))
        widget.setAccessibleName(text)
        self.fields.addWidget(widget)

    def hint(self, text):
        info = label(text)
        info.setWordWrap(True)
        self.fields.addWidget(info)

    def source_image(self):
        w = self.w
        if w.videos.source is not None and any(
            n["type"] == "video"
            and any(
                a["type"] == "open" and not a["path"]
                for a in inputs(self.flow, n, "image")
            )
            for n in self.flow["nodes"]
        ):
            return w.videos.source
        return w.base

    def show_fields(self):
        while self.fields.count():
            old = self.fields.takeAt(0).widget()
            if old:
                old.hide()
                old.deleteLater()
        chosen = self.chosen()
        if len(chosen) != 1:
            self.fields.addWidget(label(tr("만드는 법"), "cardtitle"))
            for text in (
                tr("상자를 누르면 여기서 설정을 바꿉니다."),
                tr("오른쪽 점을 끌어 다른 상자에 놓으면 이어집니다."),
                tr("빈 곳에 놓으면 새 상자를 고를 수 있습니다."),
                tr("한 상자에서 여러 상자로 이을 수 있습니다."),
                tr("선이나 상자를 누르고 Delete를 누르면 지워집니다."),
                tr("빈 곳을 끌면 이동하고, 휠로 확대합니다."),
            ):
                self.hint(text)
            order = [titles()[n["type"]] for n in in_order(self.flow)] if self.flow else []
            if order:
                self.fields.addSpacing(8)
                self.fields.addWidget(label(tr("실행 순서"), "cardtitle"))
                self.hint("\n".join(f"{i}. {x}" for i, x in enumerate(order, 1)))
            self.fields.addStretch()
            return
        n = by_id(self.flow)[chosen[0]]
        kind, entries = n["type"], self.w.image_access.entries()
        self.fields.addWidget(label(titles()[kind], "cardtitle"))
        if kind in ("clip", "export"):
            media_fields(self, n)
        elif kind == "ask":
            self.hint(tr("실행할 때 아래 칸에 적은 말이 들어갑니다."))
        elif kind == "text":
            self.field(tr("매번 넣을 말"), self.words(n, tr("예: 수채화, 부드러운 빛")))
        elif kind == "open":
            self.hint(
                tr("파일: {0}", Path(n["path"]).name)
                if n["path"]
                else "영상 스튜디오에서 선택한 첫 이미지를 사용합니다."
                if self.w.videos.source is not None
                and self.source_image() is self.w.videos.source
                else tr(
                    "이미지 스튜디오의 참고 이미지를 씁니다. 없으면 보이는 이미지를 씁니다."
                )
            )
            self.fields.addWidget(
                btn(tr("파일 선택"), lambda: self.pick_file(n), "folder", "soft")
            )
            if n["path"]:
                self.fields.addWidget(
                    btn(tr("스튜디오 이미지 사용"), lambda: self.set_file(n, ""))
                )
        elif kind == "enlarge":
            self.field(
                tr("크기"),
                self.select(n, "factor", [(tr("{0}배", x), x) for x in FACTORS]),
            )
        elif kind == "frame":
            moments = [(text, k) for k, text in self.moments().items()]
            self.field(tr("꺼낼 장면"), self.select(n, "at", moments))
            if n["at"] == "number":
                self.field(tr("프레임 번호"), self.number(n))
            self.hint(
                tr("꺼낸 장면을 다음 '영상'에 이으면 그 장면부터 새 영상을 만듭니다.")
            )
        elif kind == "write":
            tasks = [(text, k) for k, text in self.tasks().items()]
            self.field(tr("할 일"), self.select(n, "task", tasks))
            if n["task"] == "scenes":
                from long_video import FPS, total_frames

                target = next(
                    (t for t in self.flow["nodes"] if t["type"] == "long_video"
                     and n in inputs(self.flow, t, "text")),
                    None,
                )  # fmt: skip
                counts = [
                    (tr("{0}개 · 약 {1}", x, clock(total_frames(target["frames"], x) / FPS))
                     if target else tr("{0}개", x), x)
                    for x in range(2, 61)
                ]  # fmt: skip
                self.field(tr("장면 수"), self.select(n, "count", counts))
                self.field(
                    tr("더 바라는 점 (선택)"),
                    self.words(n, tr("예: 따뜻한 동화 느낌, 대사는 한국어로")),
                )
                self.hint(
                    tr("이어진 글을 바탕으로 장면을 한 줄에 하나씩 씁니다. '장편 영상'에 이으세요.")
                )
            else:
                self.field(
                    tr("시킬 일") if n["task"] == "free" else tr("더 바라는 점 (선택)"),
                    self.words(
                        n,
                        tr("예: 이 내용을 세 문장으로 줄여 줘")
                        if n["task"] == "free"
                        else tr("예: 밤 장면, 영화 같은 조명"),
                    ),
                )
            self.hint(tr("대화에서 고른 모델이 씁니다. 다 쓰면 GPU를 비우고 다음 단계로 갑니다."))
            box = self.canvas.boxes.get(n["id"])
            if box and box.written:
                shown = QPlainTextEdit(box.written)
                shown.setReadOnly(True)
                shown.setFixedHeight(150)
                self.field(tr("쓴 글"), shown)
        elif kind == "novel":
            chapters = sorted(set(NOVEL_CHAPTERS) | {n["chapters"]})
            self.field(
                tr("장 수"), self.select(n, "chapters", [(str(x), x) for x in chapters])
            )
            lengths = [(tr("짧게 · 약 {0}단어", 800), 800), (tr("보통 · 약 {0}단어", 1500), 1500), (tr("길게 · 약 {0}단어", 2500), 2500)]
            self.field(tr("한 장 길이"), self.select(n, "length", lengths))
            self.field(
                tr("더 바라는 점 (선택)"),
                self.words(n, tr("예: 1인칭 시점, 따뜻한 성장 이야기, 대사 많이")),
            )
            self.hint(
                tr("줄거리를 먼저 짠 뒤 한 장씩 씁니다. 각 장은 줄거리와 앞 장의 끝을 보고 이어 씁니다. 멈추거나 실패해도 다시 실행하면 쓴 장은 건너뛰고 이어 씁니다.")
            )
            box = self.canvas.boxes.get(n["id"])
            if box and box.written:
                shown = QPlainTextEdit(box.written)
                shown.setReadOnly(True)
                shown.setFixedHeight(150)
                self.field(tr("쓴 글"), shown)
        elif kind == "long_video":
            from long_video import new_frames

            self.field(tr("영상 모델"), self.select(n, "model", [(x, x) for x in VIDEO_MODELS]))
            sizes = [(f"{a} × {b}", f"{a}x{b}") for a, b in SIZES]
            self.field(tr("크기"), self.select(n, "size", sizes))
            lengths = [
                (tr("{0} · 장면마다 {1}초 추가", length_name(x), f"{new_frames(x, False) / 24:.1f}"), x)
                for x in SCENE_FRAMES
            ]
            self.field(tr("한 장면 길이"), self.select(n, "frames", lengths))
            count, seconds = film_length(self.flow, n)
            if count:
                self.hint(tr("장면 {0}개 · 완성 길이 약 {1}", count, clock(seconds)))
            self.field(
                tr("모든 장면에 넣을 말 (선택)"),
                self.words(n, tr("예: 수채화 애니메이션, 부드러운 피아노 음악")),
            )
            from flow_presets import edit_number

            edit_number(self, n, "seed", tr("시드"), -1, 2147483647)
            self.hint(tr("멈추거나 실패해도 다시 실행하면 다 만든 장면은 건너뛰고 이어서 만듭니다."))
            self.hint(
                tr(
                    "이어진 글의 한 줄이 한 장면입니다. 각 장면은 앞 장면의 마지막 22프레임에서 이어지고, 끝나면 하나의 영상으로 합칩니다. 이미지를 이으면 그 이미지에서 시작합니다."
                )
            )
        elif kind in ("video", "hires_video"):
            names = [(x, x) for x in VIDEO_MODELS]
            self.field(tr("영상 모델"), self.select(n, "model", names))
            sizes = [(f"{a} × {b}", f"{a}x{b}") for a, b in SIZES]
            self.field(tr("크기"), self.select(n, "size", sizes))
            lengths = [(length_name(x), x) for x in sorted(set(FRAMES) | {n["frames"]})]
            self.field(tr("길이"), self.select(n, "frames", lengths))
            sound = Switch(tr("소리 생성"))
            sound.setChecked(n.get("audio", True))

            def heard(on):
                self.mark()
                n["audio"] = on
                self.refresh()

            sound.clicked.connect(heard)
            if kind == "video":
                self.fields.addWidget(sound)
            else:
                sound.deleteLater()
            self.field(
                tr("움직임과 카메라 (선택)"),
                self.words(n, tr("예: 천천히 다가가는 카메라, 바람 소리")),
            )
            video_fields(self, n)
            if kind == "video":
                self.hint(tr("이미지를 이으면 그 이미지에서 시작합니다."))
        else:
            names = entries if kind == "make" else self.editors()
            self.field(
                tr("이미지 모델"), self.select(n, "model", [(x, x) for x in names])
            )
            krea = bool(entries.get(n["model"], {}).get("krea"))
            if kind == "make":
                sizes = TURBO if entries.get(n["model"], {}).get("turbo") else SHAPES
                self.field(
                    tr("모양"),
                    self.select(
                        n,
                        "shape",
                        [
                            (f"{self.shapes()[k]}  ·  {a} × {b}", k)
                            for k, (a, b) in sizes.items()
                        ],
                    ),
                )
                self.field(
                    tr("고해상도 보정"),
                    self.select(
                        n,
                        "hires",
                        [(tr("{0}배", f"{x:g}") if x else tr("끔"), x) for x in HIRES],
                    ),
                )
                self.field(
                    tr("함께 넣을 말 (선택)"),
                    self.words(n, tr("예: 수채화, 부드러운 빛")),
                )
            else:
                if not krea:
                    self.field(
                        tr("바꾸는 정도"),
                        self.select(
                            n,
                            "change",
                            [
                                (tr("조금"), "small"),
                                (tr("적당히"), "medium"),
                                (tr("많이"), "large"),
                            ],
                        ),
                    )
                self.field(
                    tr("바꿀 내용"),
                    self.words(
                        n,
                        tr("예: 배경을 밤으로 바꿔 줘")
                        if krea
                        else tr("예: 밤, 별이 가득한 하늘"),
                    ),
                )
                if not krea and not inputs(self.flow, n, "text"):
                    self.hint(
                        tr(
                            "이 모델은 완성된 모습 전체를 봅니다. '그릴 것'도 이어 주세요."
                        )
                    )
        self.fields.addStretch()
        self.fields.addWidget(btn(tr("상자 지우기"), self.take_out, "trash", "danger"))
        for b in self.panel.findChildren(QPushButton):
            b.setAutoDefault(False)

    def pick_file(self, n):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("이미지 선택"), "", "Images (*.png *.jpg *.jpeg *.webp *.bmp)"
        )
        if path:
            self.set_file(n, path)

    def set_file(self, n, path):
        self.mark()
        n["path"] = path
        self.redraw()

    # Saved workflows

    def use_template(self, key):
        self.templates.setCurrentIndex(-1)
        if not key or self.running or not self.leave():
            return
        flow, selected, tip = template(self, key)
        self.load(flow, False)
        self.list_saved()
        self.canvas.boxes[selected["id"]].setSelected(True)
        self.prompt.setText(
            self.w.videos.prompt.toPlainText().strip()
            if asks(flow) and key not in ("picture", "novel")
            else ""
        )
        self.refresh(tip)
        if asks(flow):
            self.prompt.setFocus()
        if key == "pair":
            QTimer.singleShot(0, self.canvas, lambda: self.canvas.fit(0.4))

    def new_flow(self):
        ask = node("ask", 0, 0)
        make = self.make_node("make", WIDTH + GAP, 0)
        big = node("enlarge", 2 * (WIDTH + GAP), 0)
        taken, n = {x["name"] for x in self.store.items}, 2
        name = first = tr("새 워크플로")
        while name in taken:
            name, n = f"{first} {n}", n + 1
        return dict(
            id=uuid.uuid4().hex,
            name=name,
            nodes=[ask, make, big],
            links=[link(ask, make, "text"), link(make, big, "image")],
        )

    def dirty(self):
        return self.flow != self.kept

    def open_output(self):
        if self.output.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.output)))
        else:
            self.refresh("결과가 이동되었거나 삭제되었습니다.")
            self.view_output.hide()

    def load(self, flow, saved):
        self.view_output.hide()
        self.flow = copy.deepcopy(flow)
        self.kept = copy.deepcopy(flow) if saved else None
        self.untouched = None if saved else copy.deepcopy(flow)
        self.past = []
        self.name.setText(flow["name"])
        self.canvas.show_flow(self.flow)
        self.canvas.fit()
        QTimer.singleShot(0, self.canvas, self.canvas.fit)  # Once it has its size.
        self.show_fields()
        self.refresh()

    def list_saved(self):
        self.pick.clear()
        for x in self.store.items:
            self.pick.addItem(x["name"], x["id"])
        self.pick.setCurrentIndex(self.pick.findData(self.flow["id"]))
        self.remove.setEnabled(self.pick.currentIndex() >= 0)
        self.savedList.clear()
        for x in self.store.items:
            self.savedList.addItem(x["name"])
        self.savedList.setCurrentRow(self.pick.currentIndex())

    def refresh(self, text=""):
        for b in self.canvas.boxes.values():
            if b.state == "wrong":
                b.show_result("")
        self.note.setText(text)
        self.saveButton.setEnabled(self.dirty())
        self.undoButton.setEnabled(bool(self.past))
        self.go.setText(tr("저장하고 실행") if self.dirty() else tr("실행"))
        self.go.setVisible(not self.running)
        self.halt.setVisible(bool(self.running))
        typed = asks(self.flow)
        self.prompt.setEnabled(typed)
        self.prompt.setVisible(typed)
        kinds = {n["type"] for n in self.flow["nodes"]}
        self.prompt.setPlaceholderText(
            (
                tr("소설 아이디어를 적으세요. 예: 바다 마을 소녀가 등대지기의 비밀을 알게 되는 이야기 · Shift+Enter 줄바꿈")
                if "novel" in kinds
                else tr("이야기를 적으세요. LLM이 장면으로 나눕니다. 예: 여우가 숲에서 하루를 보내는 이야기")
                if "long_video" in kinds
                else tr("장면과 움직임을 적으세요. 예: 바닷가 위로 카메라가 천천히 올라갑니다.")
                if kinds & {"video", "hires_video"}
                else tr("이번에 그릴 것을 적으세요. 예: 눈 내리는 숲속의 여우")
            )
            if typed
            else tr("'그릴 것' 상자를 이으면 여기에 적을 수 있습니다.")
        )

    def rename(self, text):
        self.flow["name"] = text
        self.refresh()

    def leave(self):
        """Ask about unsaved changes. False if the user wants to stay."""
        if not self.flow or not self.dirty() or self.flow == self.untouched:
            return True
        answer = QMessageBox.question(
            self,
            tr("워크플로"),
            tr("바꾼 내용을 저장할까요?"),
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Save,
        )
        if answer == QMessageBox.Save:
            return self.save()
        return answer == QMessageBox.Discard

    def choose(self, i):
        wanted = self.pick.itemData(i)
        if wanted != self.flow["id"] and self.leave():
            flow = next((x for x in self.store.items if x["id"] == wanted), None)
            if flow:
                self.load(flow, True)
        self.list_saved()

    def create_flow(self):
        if self.leave():
            self.load(self.new_flow(), False)
            self.list_saved()
            self.name.setFocus()
            self.name.selectAll()

    def save(self):
        name = self.flow["name"].strip()
        others = [x for x in self.store.items if x["id"] != self.flow["id"]]
        if not name or any(x["name"] == name for x in others):
            self.refresh(
                tr("같은 이름이 있습니다. 다른 이름을 적으세요.")
                if name
                else tr("이름을 적으세요.")
            )
            self.name.setFocus()
            return False
        if not self.flow["nodes"]:
            self.refresh(tr("이미지나 영상을 만드는 상자를 추가하세요."))
            return False
        self.flow["name"] = name
        items, mine = list(self.store.items), copy.deepcopy(self.flow)
        at = next((i for i, x in enumerate(items) if x["id"] == mine["id"]), len(items))
        items[at : at + 1] = [mine]
        try:
            self.store.save(items)
        except OSError as e:
            self.refresh(str(e))
            return False
        self.kept = copy.deepcopy(self.flow)
        self.name.setText(name)
        self.list_saved()
        self.refresh(tr("저장했습니다."))
        return True

    def delete(self):
        if (
            QMessageBox.question(
                self,
                tr("워크플로 삭제"),
                tr(
                    "'{0}'을(를) 지울까요? 만든 이미지와 영상은 남습니다.",
                    self.pick.currentText(),
                ),
            )
            != QMessageBox.Yes
        ):
            return
        try:
            self.store.save([x for x in self.store.items if x["id"] != self.flow["id"]])
        except OSError as e:
            self.refresh(str(e))
            return
        self.open_first()

    def open_first(self):
        if self.store.items:
            self.load(self.store.items[0], True)
        else:
            self.load(self.new_flow(), False)
        self.list_saved()

    def present(self):
        """Coming to the page. Work in progress stays as it was left."""
        if self.flow is None:
            self.open_first()
        elif self.kept and not self.dirty():
            same = next((x for x in self.store.items if x["id"] == self.kept["id"]), None)
            if not same:  # Deleted elsewhere, from chat for example.
                self.open_first()
            elif same != self.flow:
                self.load(same, True)
        self.list_saved()
        self.prompt.setFocus()

    # Running

    def run(self):
        if self.running:
            return
        w, text = self.w, self.prompt.text().strip() if asks(self.flow) else ""
        path = w.lastimg or w.preview
        base = self.source_image()
        source = base is not None or bool(path and path.is_file())
        wrong = problem(w, self.flow, text, source)
        if wrong:
            self.refresh(wrong[0])
            box = self.canvas.boxes.get(wrong[1])
            if box:
                box.show_result("wrong")
                if box.n["type"] in ("clip", "export", "video", "hires_video", "open"):
                    self.canvas.scene().clearSelection()
                    box.setSelected(True)
                self.canvas.ensureVisible(box, 30, 30)
            return
        if w.videos.process is not None:
            self.refresh(tr("영상 생성이 끝난 뒤 다시 시도하세요."))
            return
        if needs_upscaler(self.flow) and not w.extras.need_upscaler():
            return
        if self.dirty() and not self.save():
            return
        start = (None, png(base)) if base is not None else (path, None)
        for b in self.canvas.boxes.values():
            b.show_result("")
            b.picture = None
            b.file = ""
            b.changed()
        self.view_output.hide()
        queued = w.busy or bool(w.waiting)
        w.submit_flow(copy.deepcopy(self.flow), text, start)
        self.note.setText(
            tr("앞의 작업이 끝나면 이어서 처리합니다.") if queued else tr("준비 중")
        )

    def progress(self, data):
        """News from the work thread about a running workflow."""
        state, boxes = data["state"], self.canvas.boxes
        self.running = "" if state in ("end", "failed") else data["flow"]
        if not self.flow:
            return
        if data["flow"] != self.flow["id"]:
            self.refresh(self.note.text())
            return
        if state == "failed":
            wrong = [b for b in boxes.values() if b.state == "running"]
            self.refresh(data["text"])
            for b in wrong:
                b.show_result("wrong")
        elif state == "end":
            from workflows import results

            available = [
                boxes[n["id"]].file
                for n in results(self.flow)
                if n["id"] in boxes and boxes[n["id"]].file
            ]
            if available:
                self.output = Path(available[-1])
                self.view_output.setVisible(self.output.exists())
            self.refresh(tr("모두 마쳤습니다. 상자를 두 번 누르면 결과가 열립니다."))
        else:
            if data["node"] in boxes:
                boxes[data["node"]].show_result(state, data["path"], data["text"])
                if state == "done" and data["node"] in self.chosen():
                    self.show_fields()
            running = state == "running" and data["text"]
            self.refresh(tr("실행 중 · {0}", data["text"]) if running else tr("실행 중입니다."))



WorkflowDialog = WorkflowPage  # The old name.


def open_workflows(w, key=None):
    w.mode(3)
    if key:
        w.flowDialog.use_template(key)
