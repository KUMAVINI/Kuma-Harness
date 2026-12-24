"""The workflow page: boxes for the steps, joined by dragging lines."""

import re
import json
import struct
import copy
import uuid
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QImage,
    QImageReader,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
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
    QProgressBar,
    QPushButton,
    QScrollArea,
    QFrame,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from flow_presets import PRESETS, template, media_fields, video_fields
from image_tools import SHAPES, TURBO
from interface import Combo, Spin, Switch, btn, frame, label
from lang import tr
from video import FRAMES, WAN_FRAMES, SIZES, frame_image, length_name, wan_frames
from model_store import is_wan
from workflows import (
    FACTORS,
    HIRES,
    KINDS,
    NODES,
    SCENE_FRAMES,
    SCENES_MAX,
    IMAGE_SIDES,
    VIDEO_SIDES,
    typed_size,
    VIDEO_MODELS,
    WRITERS,
    asks,
    by_id,
    can_change,
    can_join,
    draws,
    in_order,
    inputs,
    join,
    link,
    needs_upscaler,
    node,
    png,
    problem,
    scene_lines,
    titles,
)

WIDTH, TOP, PICTURE = 190, 32, 104
GAP = 60  # Between boxes placed by the app.
COLORS = {"text": "#8cc6ff", "image": "#ffb473", "video": "#c7a6ff"}
PREVIEWED = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".avi")  # Files a box can show.
PREVIEWS_KEPT = 400
EDGE = {"running": "#ffb473", "done": "#72d9b5", "wrong": "#ff8585"}


GROUPS = (  # How the steps are sorted in the menus.
    ("글", ("ask", "text", "scene_text", "write", "novel")),
    ("이미지", ("open", "make", "edit", "enlarge")),
    ("영상", ("clip", "video", "long_video", "frame", "hires_video")),
    ("마무리", ("export",)),
)


def about():
    """What each step does, in a few words."""
    return {
        "ask": tr("실행할 때마다 적는 글"),
        "text": tr("늘 똑같이 붙는 글"),
        "scene_text": tr("장면을 직접 나눠 적기"),
        "write": tr("LLM이 장면이나 프롬프트 작성"),
        "novel": tr("LLM이 여러 장의 소설 작성"),
        "open": tr("가진 이미지로 시작"),
        "make": tr("글로 새 이미지 생성"),
        "edit": tr("이미지를 글로 고치기"),
        "enlarge": tr("이미지를 크고 선명하게"),
        "clip": tr("가진 AVI 영상 불러오기"),
        "video": tr("짧은 영상 하나 생성"),
        "long_video": tr("장면 여러 개를 이은 긴 영상"),
        "frame": tr("영상에서 한 장면을 이미지로"),
        "hires_video": tr("영상을 만들며 두 배로 확대"),
        "export": tr("MP4·GIF 저장, 합치기, FPS 변환"),
    }


def port_names():
    return {"text": tr("글"), "image": tr("이미지"), "video": tr("영상")}


def orientation(a, b):
    kind = tr("가로") if a > b else tr("세로") if b > a else tr("정사각")
    return f"{kind}  ·  {a} × {b}"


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
        elif a["type"] == "scene_text":
            count += len(scenes_in([scene_lines(a)]))
        elif a["type"] in ("ask", "novel", "write"):
            return None, 0  # Known only when it runs.
    from scene_guides import cuts
    from long_video import carried
    slots = n.get("guides", {}).get("slots", {})
    from video import wan_tail
    # A cut keeps every frame: nothing repeated, and the scene before keeps its end.
    kept = 1 + wan_tail(n["frames"]) if is_wan(n["model"]) else carried(n["frames"])
    extra = sum(kept for i in range(2, count + 1) if cuts(slots.get(str(i), {}), n["model"]))
    return count, (total_frames(n["frames"], count, n["model"]) + extra) / FPS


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



class AskBox(PromptBox):
    """The side panel copy of the bottom box, so what to draw can be typed
    where the box is set up. Both always hold the same words."""

    def __init__(self, source):
        super().__init__()
        self.source = source
        self.setPlainText(source.text())
        self.setFixedHeight(120)
        self.textChanged.connect(self.push)
        source.textChanged.connect(self.pull)  # Dropped when this box goes.

    def fit(self):
        pass  # Keeps its fixed height.

    def push(self):
        if self.source.text() != self.text():
            self.source.setText(self.text())

    def pull(self):
        if self.source.text() != self.text():
            self.setPlainText(self.source.text())

SMALL = {}  # (file, time, size): picture. A long AVI is slow to read each time the chart is drawn.


def small_picture(file):
    """The picture a box shows for a file: the middle of a video. None if it cannot be read."""
    try:
        stat = Path(file).stat()
    except OSError:
        return None
    key = (str(file), stat.st_mtime_ns, stat.st_size)
    if key not in SMALL:
        if str(file).lower().endswith(".avi"):
            try:
                image = frame_image(Path(file), "middle").scaled(
                    WIDTH - 24, PICTURE, Qt.KeepAspectRatio, Qt.SmoothTransformation
                )
            except (OSError, ValueError, struct.error):
                image = QImage()
        else:
            reader = QImageReader(str(file))
            reader.setScaledSize(reader.size().scaled(WIDTH - 24, PICTURE, Qt.KeepAspectRatio))
            image = reader.read()
        picture = QPixmap.fromImage(image)
        if len(SMALL) > 200:
            SMALL.clear()
        SMALL[key] = None if picture.isNull() else picture
    return SMALL[key]


class Box(QGraphicsItem):
    """One step on the chart."""

    def __init__(self, canvas, n):
        super().__init__()
        self.canvas, self.n = canvas, n
        self.refresh_model()
        self.state, self.file, self.picture, self.written = "", "", None, ""
        self.target = False
        self.setFlags(
            QGraphicsItem.ItemIsMovable
            | QGraphicsItem.ItemIsSelectable
            | QGraphicsItem.ItemSendsGeometryChanges
        )
        self.setCursor(Qt.SizeAllCursor)
        self.setZValue(1)
        self.setPos(n["x"], n["y"])

    def refresh_model(self):
        if self.n["type"] == "long_video":
            name = self.n["model"]
            self.has_model = name in VIDEO_MODELS and not self.canvas.window_.w.store.missing(name)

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
            return [("NVIDIA PiD · " if n.get("upscale_kind") == "pid" else "") + tr("{0}배", n["factor"])]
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
        if n["type"] == "scene_text":
            filled = [short(x) for x in n["parts"] if x.strip()]
            return [tr("장면 {0}개", len(filled))] + filled[:3] if filled else [tr("비어 있음")]
        if n["type"] == "long_video":
            from long_video import new_frames

            return [
                n["model"] if self.has_model else tr("모델 선택"),
                n["size"] + "  ·  " + tr("장면마다 {0}초 추가", f"{new_frames(n['frames'], False, n['model']) / 24:.1f}"),
            ] + ([short(n["words"])] if n["words"].strip() else [])
        if n["type"] == "frame":
            if n["at"] == "number":
                return [tr("{0}번째 프레임", n["number"])]
            return [self.canvas.window_.moments()[n["at"]]]
        found = [n["model"] or tr("모델 선택")]
        if n["type"] == "make":
            found.append(self.canvas.window_.shapes().get(n["shape"]) or n["shape"].replace("x", " × "))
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
        if self.target:  # A line being pulled can go here.
            edge, strong = "#72d9b5", True
        p.setPen(QPen(QColor(edge), 2 if strong else 1))
        p.setBrush(QColor("#22252e"))
        p.drawRoundedRect(rect, 12, 12)
        font = self.canvas.font()
        font.setPixelSize(14)
        font.setBold(True)
        p.setFont(font)
        # The number is the order it runs in, and how the box is named elsewhere.
        number, left, right = str(self.canvas.order.get(self.n["id"], "")), 14, WIDTH - 14
        p.setPen(QColor("#9aa2b3"))
        p.drawText(QRectF(left, 0, 40, TOP), Qt.AlignVCenter, number)
        left += p.fontMetrics().horizontalAdvance(number) + 7
        status = {
            "running": tr("진행 중"), "done": tr("완료"), "wrong": tr("확인 필요")
        }.get(self.state)  # fmt: skip
        if status:
            font.setPixelSize(12)
            p.setFont(font)
            p.setPen(QColor(EDGE[self.state]))
            p.drawText(QRectF(0, 0, right, TOP), Qt.AlignVCenter | Qt.AlignRight, status)
            right -= p.fontMetrics().horizontalAdvance(status) + 6
            font.setPixelSize(14)
            p.setFont(font)
        p.setPen(QColor("#f0f1f5"))
        p.drawText(
            QRectF(left, 0, right - left, TOP), Qt.AlignVCenter,
            p.fontMetrics().elidedText(titles()[self.n["type"]], Qt.ElideRight, int(right - left)),
        )  # fmt: skip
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
        if self.n["type"] == "long_video":
            self.checkpoint = text if state == "done" else ""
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
            self.picture = small_picture(file)
        self.update()

    def show_saved(self):
        """Before a run: the picture or video a box opens, or its last result still on disk."""
        n = self.n
        if n["type"] == "open" and not n["path"]:  # The studio's picture, as the run will use it.
            image = self.canvas.window_.source_image()
            if image is not None and not image.isNull():
                small = image.scaled(WIDTH - 24, PICTURE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                self.prepareGeometryChange()
                self.picture = QPixmap.fromImage(small)
                self.update()
            else:
                path = (self.canvas.window_.w.lastimg or self.canvas.window_.w.preview) or ""
                if path and Path(path).is_file():
                    self.show_result(self.state, str(path))
            return
        if n["type"] in ("open", "clip"):
            path = n["path"]
        else:
            path = self.canvas.window_.previews().get(n["id"], "")
        if path and Path(path).suffix.lower() in PREVIEWED and Path(path).is_file():
            self.show_result(self.state, path)

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionHasChanged:
            self.n["x"], self.n["y"] = round(value.x()), round(value.y())
            self.canvas.follow(self)
        return super().itemChange(change, value)

    def result(self):
        """The file a double click opens, while it is still there."""
        return Path(self.file) if self.file and Path(self.file).exists() else None

    def mouseDoubleClickEvent(self, _):
        self.open_result()

    def open_result(self):
        if self.result():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.result())))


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
    """The chart itself. Drag a dot to join, the background to move around.
    Tab, the arrows, Enter and the menu key do the same without a mouse."""

    def __init__(self, window):
        super().__init__()
        self.window_ = window
        self.boxes, self.lines, self.order = {}, [], {}
        self.pulling = self.panning = self.pressed = None
        self.nudging = False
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
        self.setStyleSheet(
            "QGraphicsView{border:1px solid #2b2f39;border-radius:8px}"
            "QGraphicsView:focus{border-color:#6b7080}"
        )
        self.tools, row = frame("", 0, 4, True)
        self.tools.setParent(self)
        for text, tip, action in (
            ("−", tr("작게 보기 · Ctrl+-"), lambda: self.zoom(1 / 1.25)),
            ("＋", tr("크게 보기 · Ctrl++"), lambda: self.zoom(1.25)),
            (tr("전체 보기"), tr("모든 상자를 화면에 맞춥니다 · Ctrl+0"), lambda: self.fit(0.1)),
            (tr("줄 맞추기"), tr("상자를 실행 순서대로 가지런히 놓습니다."), window.tidy),
        ):
            b = btn(text, action, kind="soft")
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            row.addWidget(b)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.tools.adjustSize()
        self.tools.move(10, self.height() - self.tools.height() - 10)
        self.tools.raise_()

    def drawForeground(self, p, rect):
        if self.boxes:
            return
        p.save()
        p.resetTransform()
        p.setPen(QColor("#9aa2b3"))
        p.drawText(
            self.viewport().rect(), Qt.AlignCenter,
            tr("비어 있습니다. 위에서 템플릿을 고르거나 '단계 추가'를 누르세요."),
        )  # fmt: skip
        p.restore()

    def viewportEvent(self, e):
        if e.type() == QEvent.ToolTip:
            at = self.mapToScene(e.pos())
            box, name = self.port_at(at)
            if box:
                names = port_names()
                text = (
                    tr("{0} 나감 · 끌어서 잇거나, 눌러서 다음 단계를 고르세요", names[KINDS[box.n["type"]][1]])
                    if name == "out" else tr("{0} 들어옴 · 끌면 연결이 빠집니다", names[name])
                )
            else:
                box = self.box_at(at)
                text = "\n".join([about()[box.n["type"]], *box.lines()]) if box else ""
            QToolTip.showText(e.globalPos(), text, self.viewport())
            return True
        return super().viewportEvent(e)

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
        self.order = {n["id"]: i for i, n in enumerate(in_order(flow), 1)}
        for n in flow["nodes"]:
            box = self.boxes[n["id"]] = Box(self, n)
            scene.addItem(box)
            if n["id"] in old and old[n["id"]][1] and n["type"] not in ("open", "clip"):
                box.show_result(*old[n["id"]])
            else:  # An opened file may have just changed: show the one it opens now.
                box.state = old.get(n["id"], ("",))[0]
                box.show_saved()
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
        self.zoom(1.12 if e.angleDelta().y() > 0 else 1 / 1.12)

    def zoom(self, by):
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
                self.pulling, self.pressed = box, e.position()
                self.draw_wire(at)
                self.show_targets()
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

    def show_targets(self):
        """While a line is pulled, only the boxes it can go to stay bright."""
        for box in self.boxes.values():
            source = self.pulling
            box.target = bool(source) and box is not source and can_join(
                self.window_.flow, source.n["id"], box.n["id"], KINDS[source.n["type"]][1]
            )
            box.setOpacity(1 if not source or box is source or box.target else 0.35)
            box.update()

    def let_go(self):
        """End a pull. The box it came from."""
        box, self.pulling = self.pulling, None
        self.wire.setPath(QPainterPath())
        self.show_targets()
        return box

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
            box = self.let_go()
            where = e.globalPosition().toPoint()
            still = (e.position() - self.pressed).manhattanLength() < 5
            if still and not self.unplugged:  # A click on the dot, not a drag.
                self.window_.next_menu(box.n["id"]).exec(where)
                return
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
        page, key = self.window_, e.key()
        ctrl = bool(e.modifiers() & Qt.ControlModifier)
        shift = bool(e.modifiers() & Qt.ShiftModifier)
        moves = {
            Qt.Key_Left: (-24, 0), Qt.Key_Right: (24, 0), Qt.Key_Up: (0, -24), Qt.Key_Down: (0, 24)
        }  # fmt: skip
        if key in (Qt.Key_Delete, Qt.Key_Backspace):
            page.take_out()
        elif ctrl and (key == Qt.Key_Y or (key == Qt.Key_Z and shift)):
            page.redo()
        elif ctrl and key == Qt.Key_Z:
            page.undo()
        elif ctrl and key == Qt.Key_D:
            page.duplicate()
        elif ctrl and key == Qt.Key_A:
            for b in self.boxes.values():
                b.setSelected(True)
        elif ctrl and key in (Qt.Key_Plus, Qt.Key_Equal):
            self.zoom(1.25)
        elif ctrl and key == Qt.Key_Minus:
            self.zoom(1 / 1.25)
        elif ctrl and key == Qt.Key_0:
            self.fit(0.1)
        elif key == Qt.Key_Escape:
            if self.pulling:
                self.let_go()
            else:
                self.scene().clearSelection()
        elif key in (Qt.Key_Return, Qt.Key_Enter) and len(page.chosen()) == 1:
            page.focus_fields()
        elif key in moves and page.chosen():
            if not self.nudging:  # Holding the key down is one change.
                self.nudging = True
                page.mark()
            for k in page.chosen():
                self.boxes[k].moveBy(*moves[key])
            self.ensureVisible(self.boxes[page.chosen()[0]], 30, 30)
            page.refresh()
        else:
            super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if not e.isAutoRepeat():
            self.nudging = False
        super().keyReleaseEvent(e)

    def focusNextPrevChild(self, forward):
        """Tab goes through the boxes in the order they run, then on to the settings."""
        order = [k for k in self.order if k in self.boxes]
        chosen = self.window_.chosen()
        at = order.index(chosen[0]) if len(chosen) == 1 else -1 if forward else len(order)
        at += 1 if forward else -1
        if not 0 <= at < len(order):
            return super().focusNextPrevChild(forward)
        self.scene().clearSelection()
        self.boxes[order[at]].setSelected(True)
        self.ensureVisible(self.boxes[order[at]], 30, 30)
        return True

    def contextMenuEvent(self, e):
        page = self.window_
        chosen = page.chosen()
        if e.reason() == e.Reason.Keyboard:
            box, line = self.boxes[chosen[0]] if chosen else None, None
            corner = self.mapFromScene(box.sceneBoundingRect().center()) if box else QPoint(20, 20)
            where = self.viewport().mapToGlobal(corner)
        else:
            where = e.globalPos()
            box = self.box_at(self.mapToScene(e.pos()))
            line = self.itemAt(e.pos())
            line = line if isinstance(line, Line) and not box else None
        for item in (box, line):
            if item and not item.isSelected():
                self.scene().clearSelection()
                item.setSelected(True)
        page.chart_menu(box, line, self.mapToScene(self.viewport().mapFromGlobal(where))).exec(where)


class WorkflowPage(QWidget):
    """A page of the main window, like the image and video studios."""

    def showEvent(self, event):
        # The studio's picture may have changed while another page was shown.
        super().showEvent(event)
        if not self.running:
            for b in getattr(getattr(self, "canvas", None), "boxes", {}).values():
                if b.n["type"] in ("open", "clip"):
                    b.show_saved()
        self.fit_adders()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_adders()

    def eventFilter(self, item, event):
        if event.type() in (QEvent.Show, QEvent.Hide):  # The side bar was folded or opened.
            QTimer.singleShot(0, self, self.fit_adders)
        return super().eventFilter(item, event)

    def settle(self):
        """A number still being typed counts, even when a key is pressed instead of a button."""
        now = QApplication.focusWidget()
        if isinstance(now, (QSpinBox, QLineEdit)) and self.panel.isAncestorOf(now):
            self.canvas.setFocus()

    def fit_adders(self):
        """Show the quick add buttons that fit, in order. The rest stay under '단계 추가'."""
        row = getattr(self, "adderRow", None)
        if row is None:
            return
        listed = self.sidebar.isVisible()  # The saved ones are on the left already.
        self.pick.setVisible(not listed)
        self.newButton.setVisible(not listed)
        gap = row.spacing()
        others = [row.itemAt(i).widget() for i in range(row.count())]
        others = [x for x in others if x is not None and x not in self.rowAdders]
        room = self.width() - sum(max(x.minimumWidth(), x.minimumSizeHint().width()) + gap for x in others)
        for b in self.rowAdders:
            need = b.sizeHint().width() + gap
            b.setVisible(room >= need)
            room = room - need if room >= need else -1  # Keep the order: none after a gap.

    def __init__(self, w):
        super().__init__()
        self.w = w
        self.store = w.workflows
        self.flow = self.kept = self.untouched = None
        self.past, self.future = [], []
        self.running = ""  # The workflow at work, by id.
        self.live, self.liveNote = {}, ""  # What its boxes show, in case the user looks elsewhere.
        self.opened = set()  # Folded settings the user opened.
        self.fieldsOf = None
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)

        # The list on the left of the window, in place of recent chats.
        self.sidebar, side = frame()
        self.sidebar.installEventFilter(self)
        side.addWidget(btn(tr("새 워크플로"), self.create_flow, "plus", "soft"))
        side.addWidget(label(tr("저장한 워크플로"), "section"))
        self.savedList = QListWidget()
        self.savedList.setAccessibleName(tr("저장한 워크플로"))
        self.savedList.itemActivated.connect(
            lambda item: self.choose(self.savedList.row(item))
        )
        self.savedList.itemClicked.connect(
            lambda item: self.choose(self.savedList.row(item))
        )
        self.savedList.setContextMenuPolicy(Qt.CustomContextMenu)
        self.savedList.customContextMenuRequested.connect(self.saved_menu)
        side.addWidget(self.savedList, 1)

        row = QHBoxLayout()
        row.setSpacing(8)
        # These two repeat the list on the left, for when it is folded away.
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
        self.newButton = btn(tr("새로 만들기"), self.create_flow, "plus", "soft")
        row.addWidget(self.newButton)
        self.copyButton = btn(tr("복제"), self.copy_flow, "copy", "soft")
        self.copyButton.setToolTip(tr("이 워크플로를 새 이름으로 하나 더 만듭니다."))
        row.addWidget(self.copyButton)
        self.remove = btn(tr("삭제"), self.delete, kind="danger")
        self.remove.setToolTip(tr("이 워크플로를 목록에서 지웁니다."))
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
        self.templates.setAccessibleName(tr("템플릿"))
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
        self.menu = self.step_menu()
        for kind, name in titles().items():
            b = btn(name, lambda k=kind: self.add(k), "plus", "soft")
            b.setAccessibleName(tr("'{0}' 상자 추가", name))
            b.setToolTip(b.accessibleName() + " · " + about()[kind])
            self.adders[kind] = b
            if kind in ("open", "clip", "video", "frame", "export"):
                b.setMinimumWidth(1)  # Hidden by fit_adders instead of widening the window.
                row.addWidget(b)
            else:
                b.setParent(self)
                b.hide()
        self.rowAdders = [self.adders[k] for k in ("open", "clip", "video", "frame", "export") if k in self.adders]
        row.addWidget(self.more)
        self.undoButton = btn("", self.undo, "undo", "soft")
        self.undoButton.setToolTip(tr("되돌리기 · Ctrl+Z"))
        self.undoButton.setAccessibleName(tr("되돌리기"))
        row.addWidget(self.undoButton)
        self.redoButton = btn("", self.redo, "redo", "soft")
        self.redoButton.setToolTip(tr("다시 실행 · Ctrl+Y"))
        self.redoButton.setAccessibleName(tr("다시 실행"))
        row.addWidget(self.redoButton)
        v.addLayout(row)
        self.adderRow = row

        # The bar between the chart and the settings can be dragged.
        self.middle = QSplitter(Qt.Horizontal)
        self.middle.setHandleWidth(10)
        self.middle.setChildrenCollapsible(False)
        self.canvas = Canvas(self)
        self.middle.addWidget(self.canvas)
        panel, self.base = frame("settings", 14, 8)
        self.fields = self.base
        self.panel = QScrollArea()
        self.panel.setWidgetResizable(True)
        self.panel.setFrameShape(QFrame.NoFrame)
        self.panel.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.panel.setMinimumWidth(260)
        self.panel.setFocusPolicy(Qt.NoFocus)
        self.panel.setWidget(panel)
        self.middle.addWidget(self.panel)
        self.middle.setStretchFactor(0, 1)
        self.middle.setStretchFactor(1, 0)
        self.middle.setSizes([680, 320])
        v.addWidget(self.middle, 1)

        self.prompt = PromptBox()
        self.prompt.setAccessibleName(tr("그릴 것"))
        self.prompt.returnPressed.connect(self.run)
        self.textTimer = QTimer(self)
        self.textTimer.setSingleShot(True)
        self.textTimer.setInterval(600)
        self.textTimer.timeout.connect(self.flush_text)
        self.prompt.textChanged.connect(self.prompt_changed)
        v.addWidget(self.prompt)
        self.meter = QProgressBar()
        self.meter.setTextVisible(False)
        self.meter.setFixedHeight(5)
        self.meter.setAccessibleName(tr("진행 정도"))
        self.meter.setStyleSheet(
            "QProgressBar{background:#22252e;border:none;border-radius:2px}"
            "QProgressBar::chunk{background:#e0a774;border-radius:2px}"
        )
        self.meter.hide()
        v.addWidget(self.meter)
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
        self.saveButton.setToolTip(tr("저장 · Ctrl+S"))
        self.go.setToolTip(tr("실행 · Ctrl+Enter"))
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)  # Enter belongs to the description.
        for keys, action in (("Ctrl+S", self.save), ("Ctrl+Return", self.run)):
            short = QShortcut(QKeySequence(keys), self)
            short.setContext(Qt.WidgetWithChildrenShortcut)
            short.activated.connect(lambda act=action: (self.settle(), act()))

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


    def video_models(self, n):
        return [(x, x) for x in VIDEO_MODELS
                if (n["type"] != "hires_video" or not is_wan(x)) and not self.w.store.missing(x)]

    def editors(self):
        return [n for n, e in self.w.image_access.entries().items() if can_change(e)]

    # Changing the chart

    def mark(self, flow=None):
        """Remember the chart as it is, so a change can be undone."""
        self.past = [*self.past[-49:], copy.deepcopy(flow or self.flow)]
        self.future = []

    def undo(self):
        self.step(self.past, self.future)

    def redo(self):
        self.step(self.future, self.past)

    def step(self, come, go):
        """Take the chart from one pile of changes and lay the present one on the other."""
        if come:
            name = self.flow["name"]
            go.append(copy.deepcopy(self.flow))
            self.flow = come.pop() | {"name": name}
            # The prompt has its own editor undo history, independent of the chart.
            self.sync_prompt()
            self.redraw()
            self.schedule_text_save()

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
        if kind == "write":
            n["script_mode"] = "enhanced"
        if kind == "long_video":
            n["story_mode"] = "enhanced"
        if kind in ("video", "hires_video", "long_video"):
            choices = [name for _, name in self.video_models(n)]
            current = self.w.videos.model.currentText()
            n["model"] = current if current in choices else next(iter(choices), "")
            if is_wan(n["model"]):
                if kind == "video":
                    n.update(frames=25, audio=False, options={"steps": self.w.videos.wanSteps.value()})
                elif kind == "long_video":
                    n.update(frames=81, steps=0)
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
        self.next_steps(QMenu(self), source, at).exec(where)

    def next_steps(self, menu, source, at=None):
        """Offer the new boxes that can follow this one."""
        first = by_id(self.flow)[source]["type"]
        gives = KINDS[first][1]
        menu.setToolTipsVisible(True)
        for kind, name in titles().items():
            if gives in KINDS[kind][0] and (first == "open" or gives != "image" or kind not in WRITERS):
                a = menu.addAction(name, lambda k=kind: self.add(k, at, source))
                a.setToolTip(about()[kind])
        return menu

    def next_menu(self, source):
        """New boxes to follow this one, and the ones already there it can go to."""
        menu = self.next_steps(QMenu(self), source)
        gives = KINDS[by_id(self.flow)[source]["type"]][1]
        there = [
            n for n in self.flow["nodes"]
            if can_join(self.flow, source, n["id"], gives) and link({"id": source}, n, gives) not in self.flow["links"]
        ]  # fmt: skip
        if there:
            menu.addSeparator()
            for n in there:
                menu.addAction(
                    tr("'{0}'에 잇기", self.named(n)), lambda b=n["id"]: self.connect_boxes(source, b, gives, source)
                )
        return menu

    def before_menu(self, n):
        """The boxes already there that can lead into this one."""
        menu = QMenu(self)
        for a in in_order(self.flow):
            gives = KINDS[a["type"]][1]
            if gives and can_join(self.flow, a["id"], n["id"], gives) and link(a, n, gives) not in self.flow["links"]:
                menu.addAction(
                    self.named(a), lambda s=a["id"], g=gives: self.connect_boxes(s, n["id"], g, n["id"])
                )
        if menu.isEmpty():
            menu.addAction(tr("이을 수 있는 상자가 없습니다.")).setEnabled(False)
        return menu

    def connect_boxes(self, a, b, port, show):
        self.mark()
        join(self.flow, a, b, port)
        self.redraw(show)

    def unplug(self, a, n, port):
        self.mark()
        self.flow["links"] = [x for x in self.flow["links"] if x != link(a, n, port)]
        self.redraw(n["id"])

    def named(self, n):
        """A box by the number and title it shows."""
        return f"{self.canvas.order.get(n['id'], '?')}. {titles()[n['type']]}"

    def step_menu(self, at=None):
        """Every step, sorted, with what it does."""
        menu, about_, names = QMenu(self), about(), titles()
        menu.setStyleSheet("QMenu::item:disabled{color:#e0a774}")
        for group, kinds in GROUPS:
            head = menu.addAction(tr(group))
            head.setEnabled(False)
            bold = head.font()
            bold.setBold(True)
            head.setFont(bold)
            for kind in kinds:
                a = menu.addAction(
                    names[kind] + "\t" + about_[kind], lambda checked=False, k=kind: self.add(k, at)
                )
                a.setData(kind)
        return menu

    def chart_menu(self, box, line, at):
        """What a right click offers on a box, a line or an empty spot."""
        menu = QMenu(self)
        if box:
            n, made = box.n, box.result()
            menu.addAction(tr("결과 열기"), box.open_result).setEnabled(bool(made))
            menu.addAction(
                tr("결과 폴더 열기"),
                lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(made.parent))),
            ).setEnabled(bool(made))
            menu.addSeparator()
            if KINDS[n["type"]][1]:
                after = self.next_menu(n["id"])
                after.setTitle(tr("다음 단계"))
                menu.addMenu(after)
            if KINDS[n["type"]][0]:
                before = self.before_menu(n)
                before.setTitle(tr("앞 상자 잇기"))
                menu.addMenu(before)
            menu.addAction(tr("복제") + "\tCtrl+D", self.duplicate)
            menu.addAction(tr("상자 지우기") + "\tDelete", self.take_out)
        elif line:
            menu.addAction(tr("연결 지우기") + "\tDelete", self.take_out)
        else:
            steps = self.step_menu(at)
            steps.setTitle(tr("단계 추가"))
            menu.addMenu(steps)
            menu.addSeparator()
            menu.addAction(tr("되돌리기") + "\tCtrl+Z", self.undo).setEnabled(bool(self.past))
            menu.addAction(tr("다시 실행") + "\tCtrl+Y", self.redo).setEnabled(bool(self.future))
            menu.addSeparator()
            menu.addAction(tr("전체 보기") + "\tCtrl+0", lambda: self.canvas.fit(0.1))
            menu.addAction(tr("줄 맞추기"), self.tidy)
        return menu

    @staticmethod
    def copies(nodes, links):
        """The same boxes with ids of their own. A line from outside still comes in."""
        ids = {n["id"]: uuid.uuid4().hex for n in nodes}
        new = [copy.deepcopy(n) | {"id": ids[n["id"]]} for n in nodes]
        return new, [
            dict(x, **{"from": ids.get(x["from"], x["from"]), "to": ids[x["to"]]})
            for x in links if x["to"] in ids
        ]  # fmt: skip

    def duplicate(self):
        """Another of each selected box, just below, with the same boxes leading in."""
        chosen = [n for n in self.flow["nodes"] if n["id"] in self.chosen()]
        if not chosen:
            return
        if len(self.flow["nodes"]) + len(chosen) > NODES:
            self.refresh(tr("상자는 {0}개까지 넣을 수 있습니다.", NODES))
            return
        self.mark()
        new, links = self.copies(chosen, self.flow["links"])
        low = max(n["y"] + self.canvas.boxes[n["id"]].height() for n in chosen)
        down = round(low - min(n["y"] for n in chosen) + 30)
        for n in new:
            n["y"] += down
        self.flow["nodes"] += new
        self.flow["links"] += links
        self.redraw(new[0]["id"])
        for n in new:
            self.canvas.boxes[n["id"]].setSelected(True)
        self.canvas.ensureVisible(self.canvas.boxes[new[0]["id"]], 30, 30)

    def tidy(self):
        """Lay the boxes out in columns, each to the right of the ones it needs."""
        if not self.flow["nodes"]:
            return
        self.mark()
        depth, columns = {}, {}
        for n in in_order(self.flow):
            before = [depth[x["from"]] for x in self.flow["links"] if x["to"] == n["id"]]
            depth[n["id"]] = max(before) + 1 if before else 0
        for n in reversed(in_order(self.flow)):  # A start goes right before its first use.
            after = [depth[x["to"]] for x in self.flow["links"] if x["from"] == n["id"]]
            if after and not any(x["to"] == n["id"] for x in self.flow["links"]):
                depth[n["id"]] = min(after) - 1
        for n in self.flow["nodes"]:
            columns.setdefault(depth[n["id"]], []).append(n)
        for at, column in columns.items():
            column.sort(key=lambda n: (n["y"], n["x"]))
            tall = [self.canvas.boxes[n["id"]].height() + 30 for n in column]
            y = -(sum(tall) - 30) / 2
            for n, h in zip(column, tall):
                n["x"], n["y"] = at * (WIDTH + GAP), round(y)
                y += h
        self.redraw()
        self.canvas.fit(0.1)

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
        box.setToolTip(box.currentText())  # Long model names are cut off in the box.

        def changed(i):
            box.setToolTip(box.currentText())
            if n[key] == box.itemData(i):
                return  # Nothing to undo or save.
            self.mark()
            if key == "model" and n["type"] == "long_video":
                n["redo"] = 0
                if is_wan(n[key]) != is_wan(box.itemData(i)):
                    lengths = WAN_FRAMES if is_wan(box.itemData(i)) else SCENE_FRAMES
                    n.update(steps=0, frames=min(lengths, key=lambda x: abs(x - n["frames"])))
            if key == "model" and n["type"] == "video" and is_wan(n[key]) != is_wan(box.itemData(i)):
                if is_wan(box.itemData(i)):
                    n.update(audio=False, frames=wan_frames(n["frames"]), options={"steps": 4})
                else:
                    from video_local import aligned
                    n.update(audio=True, frames=aligned(n["frames"]), options={})
            n[key] = box.itemData(i)
            if key == "model":
                self.canvas.boxes[n["id"]].refresh_model()
            if key in ("script_mode", "pace", "camera", "reviews"):
                for target in self.flow["nodes"]:
                    if target["type"] == "long_video" and n in inputs(self.flow, target, "text"):
                        target["redo"] = 0
            if key == "story_mode":
                n["redo"] = 0  # A different mode has independent scene checkpoints.
            self.canvas.boxes[n["id"]].changed()
            self.refresh()
            if key in ("model", "at", "fmt", "fps", "size", "frames", "task", "consistent", "story_mode", "script_mode"):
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
            self.schedule_text_save()
            self.canvas.boxes[n["id"]].changed()
            self.refresh()

        edit.textChanged.connect(changed)
        return edit

    def pick_prior(self, n, path=None):
        """Choose a video for a long video to go on from: an 'Open video' box joined to it."""
        from video import index_video

        if path is None:
            path, _ = QFileDialog.getOpenFileName(
                self, tr("이어 만들 영상 선택"), str(self.w.videos.folder), "Kuma AVI (*.avi)"
            )
        if not path:
            return
        try:
            (width, height), _, sound = index_video(Path(path))
            if is_wan(n["model"]) and sound:
                self.refresh(tr("Wan은 무음 AVI에만 이어 만들 수 있습니다."))
                return
        except (OSError, ValueError, struct.error):
            self.refresh(tr("이어 만들 영상을 읽지 못했습니다. 하네스에서 만든 AVI를 고르세요."))
            return
        self.mark()
        joined = inputs(self.flow, n, "video")
        if joined and joined[0]["type"] == "clip":
            clip = joined[0]
        else:
            clip = self.make_node("clip", round(n["x"] - WIDTH - GAP), round(n["y"]))
            self.flow["nodes"].append(clip)
            join(self.flow, clip["id"], n["id"], "video")
        clip["path"] = path
        # The video's last frame starts the film now, in place of a start picture.
        dropped = [x for x in self.flow["links"] if x["to"] == n["id"] and x["port"] == "image"]
        self.flow["links"] = [x for x in self.flow["links"] if x not in dropped]
        if typed_size(f"{width}x{height}", VIDEO_SIDES):
            n["size"] = f"{width}x{height}"
        self.redraw(n["id"])
        if dropped:
            self.refresh(tr("시작 이미지 연결은 뺐습니다. 이은 영상의 마지막 장면에서 시작합니다."))

    def scene_parts(self, n):
        """A field for each scene, written by hand, with buttons to add and take out."""
        self.hint(tr("장면마다 칸 하나에 적습니다. '장편 영상' 상자에 이으면 칸 하나가 장면 하나가 됩니다."))

        def edited(edit, at):
            if not marked:
                marked.append(1)
                self.mark()
            n["parts"][at] = edit.toPlainText()
            self.schedule_text_save()
            self.canvas.boxes[n["id"]].changed()
            self.refresh()

        def rebuilt(change):
            self.mark()
            change()
            self.schedule_text_save()
            self.canvas.boxes[n["id"]].changed()
            self.refresh()
            QTimer.singleShot(0, self, self.show_fields)

        marked = []
        for at, text in enumerate(n["parts"]):
            edit = QPlainTextEdit(text)
            edit.setAccessibleName(tr("장면 {0}", at + 1))
            edit.setPlaceholderText(tr("장면 {0}에서 일어나는 일", at + 1))
            edit.setFixedHeight(78)
            edit.setTabChangesFocus(True)
            edit.setStyleSheet(
                "QPlainTextEdit{background:#1b1d25;border:1px solid #3a3e4b;"
                "border-radius:9px;padding:6px}"
                "QPlainTextEdit:focus{border-color:#e0a774}"
            )
            edit.textChanged.connect(lambda e=edit, i=at: edited(e, i))
            row = QWidget()  # One widget, so clearing the panel takes the whole row.
            head = QHBoxLayout(row)
            head.setContentsMargins(0, 0, 0, 0)
            head.addWidget(label(tr("장면 {0}", at + 1), "muted"), 1)
            if len(n["parts"]) > 1:
                drop = btn("×", lambda _=False, i=at: rebuilt(lambda: n["parts"].pop(i)), kind="tiny")
                drop.setToolTip(tr("장면 {0} 지우기", at + 1))
                drop.setAccessibleName(drop.toolTip())
                head.addWidget(drop)
            self.fields.addWidget(row)
            self.fields.addWidget(edit)
        if len(n["parts"]) < SCENES_MAX:
            self.fields.addWidget(
                btn(tr("장면 추가"), lambda: rebuilt(lambda: n["parts"].append("")), "plus", "soft")
            )

    def writer_settings(self, n):
        """Model, how freely it writes, the language, and the pictures it sees."""
        self.writer_model(n)
        heats = [(tr("정확하게"), 0.4), (tr("보통"), 0.7), (tr("자유롭게"), 1.0)]
        self.field(tr("창의성"), self.select(n, "heat", heats))
        if n["type"] == "novel":
            langs = [(tr("아이디어와 같은 언어"), ""), ("한국어", "Korean"), ("English", "English"), ("中文", "Chinese"), ("日本語", "Japanese")]
            self.field(tr("글 언어"), self.select(n, "lang", langs))
        seen = len(inputs(self.flow, n, "image"))
        self.hint(
            tr("이미지 {0}장을 보고 씁니다.", seen) if seen
            else tr("'이미지 열기' 상자를 이으면 그림을 보고 씁니다. 최대 4장, Gemma 4 또는 Qwen4 Vision이 필요합니다.")
        )

    def fold_writer(self, n):
        chat = self.w.model
        at = chat.findData(n["llm"]) if n.get("llm") else -1
        name = tr("대화에서 고른 모델") if not n.get("llm") else chat.itemText(at) if at >= 0 else tr("없는 모델")
        self.fold("writer", tr("글 쓸 모델"), name, bool(n.get("llm")) and at < 0)
        self.writer_settings(n)
        self.unfold()

    def writer_model(self, n):
        """Which language model writes this step. Empty: the chat model."""
        chat = self.w.model
        choices = [(tr("대화에서 고른 모델"), "")] + [
            (chat.itemText(i), chat.itemData(i)) for i in range(chat.count()) if chat.itemData(i)
        ]
        if n.get("llm") and chat.findData(n["llm"]) < 0:
            choices.append((tr("없는 모델"), n["llm"]))
        self.field(tr("글 쓸 모델"), self.select(n, "llm", choices))

    def film_length(self, n, target):
        """Type the length of the film; the number of scenes follows from it."""
        from long_video import FPS, total_frames

        seconds = lambda count: total_frames(target["frames"], count, target["model"]) / FPS
        box = Spin()
        box.setRange(int(seconds(2)) + 1, int(seconds(SCENES_MAX)))
        box.setSingleStep(10)
        box.setSuffix(tr("초"))
        box.setValue(round(seconds(n["count"])))
        note = label("")
        note.setWordWrap(True)
        marked = []

        def tell(count):
            note.setText(tr("장면 {0}개 · 완성 길이 약 {1}", count, clock(seconds(count))))

        def changed(goal):
            count = next((c for c in range(2, SCENES_MAX + 1) if seconds(c) >= goal - 0.5), SCENES_MAX)
            tell(count)
            if count != n["count"]:
                if not marked:
                    marked.append(1)
                    self.mark()
                n["count"] = count
                self.canvas.boxes[n["id"]].changed()
                self.refresh()

        box.valueChanged.connect(changed)
        self.field(tr("영상 길이"), box)
        self.fields.addWidget(note)
        tell(n["count"])  # Looking at the settings changes nothing.

    def size_field(self, n, key, presets, sides, named=None):
        """Pick a size or type one, such as 1280 × 720; ⇄ turns it on its side."""
        step, low, high = sides
        named = named or {}
        box = self.combo()
        box.setEditable(True)
        box.setInsertPolicy(QComboBox.NoInsert)
        box.setCompleter(None)
        for text, value in presets:
            box.addItem(text, value)
        at = box.findData(n[key])
        if at >= 0:
            box.setCurrentIndex(at)
        else:
            box.setEditText(n[key].replace("x", " × "))
        note = label("")
        note.setWordWrap(True)

        def dims():
            value = box.itemData(box.findText(box.currentText()))
            if value in named:
                return named[value]
            m = re.fullmatch(r"\s*(\d{1,4})\s*[xX×*]\s*(\d{1,4})\s*", value or box.currentText())
            return (int(m[1]), int(m[2])) if m else None

        def apply():
            value = box.itemData(box.findText(box.currentText()))
            if value is None:
                size = dims()
                if not size or typed_size(f"{size[0]}x{size[1]}", sides) is None:
                    note.setText(tr("{0}~{1} 사이, {2}의 배수로 적으세요. 예: 1280 × 720", low, high, step))
                    return
                value = f"{size[0]}x{size[1]}"
            note.setText("")
            if value != n[key]:
                self.mark()
                n[key] = value
                self.canvas.boxes[n["id"]].changed()
                self.refresh()

        def turn():
            size = dims()
            if size:
                box.setEditText(f"{size[1]} × {size[0]}")
                at = box.findData(f"{size[1]}x{size[0]}")
                if at < 0:
                    at = next((box.findData(k) for k, v in named.items() if tuple(v) == (size[1], size[0])), -1)
                if at >= 0:
                    box.setCurrentIndex(at)
                apply()

        box.activated.connect(lambda _: apply())
        box.lineEdit().editingFinished.connect(apply)
        swap = btn("⇄", turn, kind="soft")
        swap.setFixedWidth(42)
        swap.setToolTip(tr("가로와 세로를 바꿉니다."))
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.addWidget(box, 1)
        line.addWidget(swap)
        self.field(tr("크기 · 직접 적어도 됩니다"), row)
        self.fields.addWidget(note)

    def number(self, n):
        box = Spin()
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

    def chapter_count(self, n):
        """Any number of chapters, one included."""
        from novel import CHAPTERS

        box = Spin()
        box.setRange(CHAPTERS[0], CHAPTERS[-1])
        box.setSuffix(tr("장"))
        box.setValue(n["chapters"])
        marked = []

        def changed(value):
            if not marked:
                marked.append(1)
                self.mark()
            n["chapters"] = value
            self.canvas.boxes[n["id"]].changed()

        box.valueChanged.connect(changed)
        return box

    def field(self, text, widget, titled=True):
        if titled:
            self.fields.addWidget(label(text))
        widget.setAccessibleName(text)
        self.fields.addWidget(widget)

    def fold(self, key, title, now="", force=False):
        """Settings few need, folded under a line that says how they are set.
        What is added after this goes inside, until the next fold or unfold()."""
        opened = force or key in self.opened
        body, inside = frame("", 0, 8)
        body.setVisible(opened)
        words = title + (f"  ·  {now}" if now else "")
        head = btn("", lambda: None, kind="fold")
        head.setCheckable(True)
        head.setChecked(opened)
        head.setAccessibleName(words)
        head.setToolTip(words)
        head.setStyleSheet(
            "QPushButton{text-align:left;padding:7px 8px;border:1px solid #343844;border-radius:8px;"
            "background:#1b1d25;color:#d3d7e1;font-weight:600}"
            "QPushButton:hover{border-color:#6b7080}QPushButton:focus{border-color:#e0a774}"
        )
        # Never wider than the panel: the end of a long model name goes.
        head.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)

        def show(on):
            head.setText(("▾  " if on else "▸  ") + words)
            body.setVisible(on)

        def toggled(on):
            (self.opened.add if on else self.opened.discard)(key)
            show(on)

        show(opened)
        head.toggled.connect(toggled)
        self.base.addWidget(head)
        self.base.addWidget(body)
        self.fields = inside

    def unfold(self):
        self.fields = self.base

    def now(self, choices, value):
        """The words for the value chosen now."""
        return next((text for text, x in choices if x == value), "")

    def joints(self, n):
        """What is joined to this box, without having to drag a line."""
        ports, gives = KINDS[n["type"]]
        ways = [(a, port) for port in ports for a in inputs(self.flow, n, port)]
        self.fold("links", tr("연결"), tr("앞 상자 {0}개", len(ways)) if ports else "", bool(ports) and not ways)
        for a, port in ways:
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            line.addWidget(label(f"{port_names()[port]}  ←  {self.named(a)}"), 1)
            drop = btn("×", lambda a=a, port=port: self.unplug(a, n, port), kind="tiny")
            drop.setToolTip(tr("'{0}' 연결 지우기", self.named(a)))
            drop.setAccessibleName(drop.toolTip())
            line.addWidget(drop)
            self.fields.addWidget(row)
        for wanted, text, menu in (
            (ports, tr("앞 상자 잇기"), lambda: self.before_menu(n)),
            (gives, tr("다음 단계"), lambda: self.next_menu(n["id"])),
        ):
            if wanted:
                b = btn(text, lambda: None, "plus", "soft")
                b.clicked.connect(
                    lambda _=False, b=b, menu=menu: menu().exec(b.mapToGlobal(b.rect().bottomLeft()))
                )
                self.fields.addWidget(b)
        self.unfold()

    def focus_fields(self):
        """From a box on the chart to its settings."""
        first = next(
            (x for x in self.panel.findChildren(QWidget)
             if x.focusPolicy() & Qt.TabFocus and x.isVisibleTo(self.panel) and x.isEnabled()),
            None,
        )  # fmt: skip
        if first:
            first.setFocus(Qt.TabFocusReason)

    def hint(self, text):
        info = label(text)
        info.setWordWrap(True)
        self.fields.addWidget(info)

    def source_image(self):
        w = self.w
        if w.videos.source is not None and any(
            n["type"] in ("video", "long_video")
            and any(
                a["type"] == "open" and not a["path"]
                for a in inputs(self.flow, n, "image")
            )
            for n in self.flow["nodes"]
        ):
            return w.videos.source
        return w.base

    def scene_prompts(self, folder):
        """Show exactly what was sent to the video engine, including Vision edits."""
        paths = sorted(
            (p for p in folder.glob("*/prompt.txt") if p.parent.name.isdecimal()),
            key=lambda p: int(p.parent.name),
        )
        if not paths:
            return
        choices = self.combo()
        for path in paths:
            choices.addItem(tr("{0}번 장면", int(path.parent.name) + 1), str(path))
        self.field(tr("최근 결과 · 실제 생성 프롬프트"), choices)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        text.setFixedHeight(133)
        self.fields.addWidget(text)

        def display():
            try:
                text.setPlainText(Path(choices.currentData()).read_text("utf8"))
            except (OSError, ValueError):
                text.setPlainText(tr("장면 파일을 읽을 수 없습니다."))

        choices.currentIndexChanged.connect(display)
        display()

    def continuity_review(self, folder, selector):
        """Show actual seam pairs, with the selected scene ready to regenerate."""
        choices = self.combo()
        for score_path in sorted(folder.glob("[0-9]*/quality.json"), key=lambda p: p.parent.name.zfill(8)):
            try:
                number = int(score_path.parent.name) + 1
                info = json.loads(score_path.read_text("utf8"))
                attempts = info["attempts"]
                score = attempts[info["selected"]]["score"]
                state = tr("확인 권장") if score > 1 else tr("변화 작음")
                check = attempts[info["selected"]]
                if "issues" in check:
                    names = {"face": tr("외형"), "outfit": tr("의상"), "style": tr("화풍"), "background": tr("배경")}
                    if check["issues"] is None:
                        state += " · " + tr("Vision 판독 실패")
                    elif check["issues"]:
                        state += " · " + ", ".join(names[x] for x in check["issues"])
                if len(attempts) > 1:
                    state += tr(" · 재시도 {0}회", len(attempts) - 1)
                choices.addItem(tr("{0}번 장면 · {1}", number, state), number)
            except (ValueError, OSError, KeyError, IndexError, TypeError):
                continue
        if not choices.count():
            return
        self.field(tr("최근 결과 · 연결부 비교"), choices)
        pair = QWidget()
        row = QHBoxLayout(pair)
        row.setContentsMargins(0, 0, 0, 0)
        labels = [label(""), label("")]
        for view in labels:
            view.setAlignment(Qt.AlignCenter)
            row.addWidget(view)
        self.fields.addWidget(pair)

        def show_pair():
            number = choices.currentData()
            for view, index, at in zip(labels, (number-2, number-1), ("last", "first")):
                part = folder / str(index)
                clip = part / "cropped.avi"
                if not clip.exists():
                    clip = part / "scene.avi"
                try:
                    image = frame_image(clip, at).scaled(100, 112, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                    view.setPixmap(QPixmap.fromImage(image))
                except (ValueError, OSError):
                    view.clear()

        def choose():
            at = selector.findData(choices.currentData())
            if at >= 0:
                selector.setCurrentIndex(at)
                selector.activated.emit(at)

        choices.currentIndexChanged.connect(show_pair)
        show_pair()
        self.fields.addWidget(btn(tr("이 장면을 재생성 대상으로 선택"), choose, kind="soft"))

    def show_fields(self):
        """Fill the settings again, keeping the keyboard where it was."""
        now = QApplication.focusWidget()
        held = now.accessibleName() if now and self.panel.isAncestorOf(now) else ""
        self.fill_fields()
        chosen = self.chosen()
        of = chosen[0] if len(chosen) == 1 else None
        if of != self.fieldsOf:
            self.panel.verticalScrollBar().setValue(0)
        elif held:
            again = next(
                (x for x in self.panel.findChildren(QWidget)
                 if x.accessibleName() == held and x.isVisibleTo(self.panel)),
                None,
            )  # fmt: skip
            if again:
                again.setFocus()
        self.fieldsOf = of
        n = by_id(self.flow).get(of) if self.flow and of else None
        # A screen reader cannot see the boxes: say which one is chosen.
        self.canvas.setAccessibleDescription(
            ". ".join([self.named(n), *self.canvas.boxes[of].lines()]) if n else ""
        )

    def fill_fields(self):
        self.unfold()
        while self.fields.count():
            old = self.fields.takeAt(0).widget()
            if old:
                old.hide()
                old.setParent(None)
                old.deleteLater()
        chosen = self.chosen()
        if len(chosen) != 1:
            self.fields.addWidget(label(tr("만드는 법"), "cardtitle"))
            for text in (
                tr("상자를 누르면 여기서 설정을 바꿉니다."),
                tr("오른쪽 점을 누르면 다음 단계를 고릅니다. 끌어서 다른 상자에 놓으면 이어집니다."),
                tr("한 상자에서 여러 상자로 이을 수 있습니다."),
                tr("마우스 오른쪽 버튼을 누르면 복제, 연결, 지우기가 나옵니다."),
                tr("빈 곳을 끌면 이동하고, 휠로 확대합니다."),
            ):
                self.hint(text)
            self.fields.addSpacing(8)
            self.fields.addWidget(label(tr("키보드"), "cardtitle"))
            self.hint("\n".join((
                tr("Tab  다음 상자"), tr("Enter  설정으로 이동"), tr("화살표  상자 옮기기"),
                tr("Ctrl+D  복제"), tr("Delete  지우기"), tr("Ctrl+Z / Ctrl+Y  되돌리기 / 다시 실행"),
                tr("Ctrl+S  저장"), tr("Ctrl+Enter  실행"),
            )))  # fmt: skip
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
            box = AskBox(self.prompt)
            box.setPlaceholderText(self.prompt.placeholderText())
            box.returnPressed.connect(self.run)
            self.field(tr("그릴 것"), box)
            self.hint(tr("아래 입력칸과 연결됩니다. 저장한 워크플로에서는 글이 자동 저장됩니다. Enter로 실행합니다."))
        elif kind == "text":
            self.field(tr("매번 넣을 말"), self.words(n, tr("예: 수채화, 부드러운 빛")))
        elif kind == "open":
            self.hint(
                tr("파일: {0}", Path(n["path"]).name)
                if n["path"]
                else tr("영상 스튜디오에서 선택한 첫 이미지를 사용합니다.")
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
            import pid_image
            self.field(tr("확대 모델"), self.select(n, "upscale_kind", [
                ("Real-ESRGAN", ""), (pid_image.LABEL, "pid")
            ]))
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

                target = next(
                    (t for t in self.flow["nodes"] if t["type"] == "long_video"
                     and n in inputs(self.flow, t, "text")),
                    None,
                )  # fmt: skip
                if target:
                    self.film_length(n, target)
                else:
                    # Not joined to a film yet: count in seconds with the usual scene length.
                    from workflows import node as new_node

                    self.film_length(n, new_node("long_video"))
                    self.hint(tr("'장편 영상' 상자에 이으면 그 상자의 장면 길이로 다시 계산합니다."))
                self.field(
                    tr("더 바라는 점 (선택)"),
                    self.words(n, tr("예: 따뜻한 동화 느낌, 대사는 한국어로")),
                )
                self.hint(
                    tr("이어진 글을 바탕으로 장면을 한 줄에 하나씩 씁니다. '장편 영상'에 이으세요.")
                )
                modes = [
                    (tr("일반 · 한 번에 작성"), "normal"),
                    (tr("강화 · 최대 8장면씩"), "enhanced"),
                    (tr("정밀 · 최대 4장면씩"), "precise"),
                ]
                self.fold("script", tr("대본 연속성"), self.now(modes, n["script_mode"]))
                self.field(tr("대본 연속성"), self.select(n, "script_mode", modes), False)
                if n["script_mode"] != "normal":
                    self.field(tr("전개 속도"), self.select(n, "pace", [
                        (tr("느리게"), "slow"), (tr("보통"), "normal"), (tr("빠르게"), "fast")]))
                    self.field(tr("카메라 움직임"), self.select(n, "camera", [
                        (tr("고정"), "fixed"), (tr("자연스럽게"), "natural"), (tr("자유롭게"), "free")]))
                    self.field(tr("대본 검수 횟수"), self.select(n, "reviews", [
                        (tr("검수 안 함"), 0), *[(tr("{0}회", i), i) for i in range(1, 4)]]))
                    self.hint(tr("먼저 줄거리와 인물·공간을 정하고 직전 장면의 동작과 소품을 이어 씁니다. 검수 횟수가 늘면 작성 시간이 길어집니다."))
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
            self.fold_writer(n)
            self.hint(tr("다 쓰면 GPU를 비우고 다음 단계로 갑니다."))
            box = self.canvas.boxes.get(n["id"])
            if box and box.written:
                shown = QPlainTextEdit(box.written)
                shown.setReadOnly(True)
                shown.setFixedHeight(150)
                self.field(tr("쓴 글"), shown)
        elif kind == "novel":
            self.field(tr("장 수"), self.chapter_count(n))
            lengths = [(tr("짧게 · 약 {0}단어", 800), 800), (tr("보통 · 약 {0}단어", 1500), 1500), (tr("길게 · 약 {0}단어", 2500), 2500)]
            self.field(tr("한 장 길이"), self.select(n, "length", lengths))
            self.field(
                tr("더 바라는 점 (선택)"),
                self.words(n, tr("예: 1인칭 시점, 따뜻한 성장 이야기, 대사 많이")),
            )
            self.hint(
                tr("줄거리를 먼저 짠 뒤 한 장씩 씁니다. 각 장은 줄거리와 앞 장의 끝을 보고 이어 씁니다. 멈추거나 실패해도 다시 실행하면 쓴 장은 건너뛰고 이어 씁니다.")
            )
            self.fold_writer(n)
            box = self.canvas.boxes.get(n["id"])
            if box and box.written:
                shown = QPlainTextEdit(box.written)
                shown.setReadOnly(True)
                shown.setFixedHeight(150)
                self.field(tr("쓴 글"), shown)
        elif kind == "scene_text":
            self.scene_parts(n)
        elif kind == "long_video":
            from flow_presets import edit_number
            from long_video import new_frames
            from scene_guide_ui import edit_guides

            checkpoint = getattr(self.canvas.boxes[n["id"]], "checkpoint", "")
            count, seconds = film_length(self.flow, n)
            toggles = [(tr("켜기"), True), (tr("끄기"), False)]
            self.field(tr("영상 모델"), self.select(n, "model", self.video_models(n)))
            if is_wan(n["model"]):
                self.hint(tr("Wan 2.2 I2V · 무음 24 FPS · 자동 4스텝"))
            self.size_field(n, "size", [(orientation(a, b), f"{a}x{b}") for a, b in SIZES], VIDEO_SIDES)
            lengths = [
                (tr("{0} · 장면마다 {1}초 추가", length_name(x), f"{new_frames(x, False, n['model']) / 24:.1f}"), x)
                for x in sorted(set(WAN_FRAMES if is_wan(n["model"]) else SCENE_FRAMES) | {n["frames"]})
            ]
            self.field(tr("한 장면 길이"), self.select(n, "frames", lengths))
            if count:
                self.hint(tr("장면 {0}개 · 완성 길이 약 {1}", count, clock(seconds)))
            self.field(
                tr("모든 장면에 넣을 말 (선택)"),
                self.words(n, tr("예: 수채화 애니메이션, 부드러운 피아노 음악")),
            )
            assigned = sum(bool(s.get("path")) for s in n.get("guides", {}).get("slots", {}).values())
            guides_button = btn(tr("장면별 기준 이미지 · {0}장", assigned),
                                lambda: edit_guides(self, n, count, checkpoint), "image", "soft")
            guides_button.setEnabled(not self.running)
            self.fields.addWidget(guides_button)
            if n.get("guides") and n["story_mode"] == "precise" and n["consistent"]:
                self.hint(tr("Vision이 기준 이미지와 각 장면 끝의 외형·의상·화풍·배경을 비교합니다. 장면 이미지가 우선입니다."))
            joined = inputs(self.flow, n, "video")
            self.fields.addWidget(btn(
                tr("이어 만들 영상 바꾸기") if joined else tr("이어 만들 영상 고르기"),
                lambda: self.pick_prior(n), "folder", "soft",
            ))  # fmt: skip
            self.hint(
                tr("이은 영상의 마지막 장면에서 이어 만들고, 끝나면 그 영상 뒤에 붙입니다. 해상도를 이은 영상과 같게 맞추세요.")
                if joined
                else tr("시작 이미지를 연결하거나 1번 장면에 지정하세요. 이후 장면은 앞 장면의 마지막 이미지에서 이어집니다. 새 기준 이미지를 지정하면 그 장면부터 전환됩니다.")
                if is_wan(n["model"])
                else tr("이어진 글의 한 줄이 한 장면입니다. 각 장면은 앞 장면의 마지막 22프레임에서 이어지고, 끝나면 하나의 영상으로 합칩니다. 이미지를 이으면 그 이미지에서 시작합니다.")
            )
            self.hint(tr("멈추거나 실패해도 다시 실행하면 다 만든 장면은 건너뛰고 이어서 만듭니다."))

            stories = [
                (tr("일반"), "normal"), (tr("연속성 강화"), "enhanced"),
                (tr("정밀 연속성 · Vision"), "precise"),
            ]  # fmt: skip
            self.fold("story", tr("스토리 연속성"), self.now(stories, n["story_mode"]))
            self.field(tr("스토리 연속성"), self.select(n, "story_mode", stories), False)
            if n["story_mode"] == "normal":
                self.hint(tr("작성한 장면을 추가 검수 없이 그대로 사용합니다."))
            else:
                sources = inputs(self.flow, n, "text")
                if (len(sources) == 1 and sources[0].get("task") == "scenes"
                        and sources[0].get("script_mode", "normal") != "normal"):
                    self.hint(tr("장면 길이가 같으면 글쓰기에서 만든 대본과 상태를 그대로 사용합니다. 검수 횟수는 글쓰기에서 정하세요."))
                else:
                    self.hint(tr("동작을 여러 장면에 나눠 대본을 검수하고 위치·소품·카메라 상태를 다음 장면으로 넘깁니다."))
                if n["story_mode"] == "precise":
                    self.hint(tr("매 장면의 마지막 화면을 보고 다음 동작을 보정합니다. Gemma 4 또는 Qwen4 Vision이 필요하며 모델 교체로 시간이 늘어납니다."))

            self.fold("look", tr("그림체·인물 유지"), self.now(toggles, n["consistent"]))
            self.field(tr("그림체·인물 유지"), self.select(n, "consistent", toggles), False)
            if n["consistent"]:
                self.hint(tr("글쓰기 단계에서 외형을 한 번 분석해 모든 장면에 적용합니다. 기준 이미지는 글쓰기와 장편 영상 양쪽에 연결하세요."))
                self.field(tr("연결부 변화가 클 때"), self.select(n, "retries", [
                    (tr("검사만"), 0), (tr("최대 1회 재시도"), 1), (tr("최대 2회 재시도"), 2)]))
                self.field(tr("연결부 색감 보정"), self.select(n, "color_match", toggles))

            again = tr("{0}번 장면", n["redo"]) if n["redo"] and n["consistent"] else tr("안 함")
            self.fold("redo", tr("일부 장면 다시 만들기"), again)
            if n["consistent"]:
                choices = [(tr("이전 결과 사용 · 중단 시 이어서"), 0)]
                limit = max(n["redo"], min(count or SCENES_MAX, SCENES_MAX))
                choices.extend((tr("{0}번 장면", i), i) for i in range(1, limit + 1))
                selector = self.select(n, "redo", choices)
                self.field(tr("재생성 시작점"), selector)
                self.field(tr("재생성 범위"), self.select(n, "only_scene", [
                    (tr("선택한 장면부터 끝까지"), False), (tr("선택한 장면만 교체"), True)]))
                if checkpoint:
                    self.continuity_review(Path(checkpoint), selector)
                self.hint(tr("같은 입력과 설정의 중간 파일을 디스크에 보관합니다. 한 장면만 교체하면 다음 장면과의 연결을 확인하세요."))
            else:
                self.hint(tr("'그림체·인물 유지'를 켜면 다 만든 영상에서 원하는 장면만 다시 만들 수 있습니다."))

            self.fold("detail", tr("세부 설정"), tr("스텝 수 · 시드"))
            edit_number(self, n, "steps", tr("생성 스텝 수"), 0, 200)
            edit_number(self, n, "seed", tr("시드"), -1, 2147483647)
            if checkpoint:
                self.fold("sent", tr("실제로 보낸 프롬프트"))
                self.scene_prompts(Path(checkpoint))
            self.unfold()
        elif kind in ("video", "hires_video"):
            self.field(tr("영상 모델"), self.select(n, "model", self.video_models(n)))
            self.size_field(n, "size", [(orientation(a, b), f"{a}x{b}") for a, b in SIZES], VIDEO_SIDES)
            presets = WAN_FRAMES if is_wan(n["model"]) else FRAMES
            lengths = [(length_name(x), x) for x in sorted(set(presets) | {n["frames"]})]
            self.field(tr("길이"), self.select(n, "frames", lengths))
            sound = Switch(tr("소리 생성"))
            sound.setChecked(n.get("audio", True))

            def heard(on):
                self.mark()
                n["audio"] = on
                self.refresh()

            sound.clicked.connect(heard)
            if kind == "video" and not is_wan(n["model"]):
                self.fields.addWidget(sound)
            else:
                sound.deleteLater()
            self.field(
                tr("움직임과 카메라 (선택)"),
                self.words(n, tr("예: 천천히 다가가는 카메라, 바람 소리")),
            )
            if is_wan(n["model"]):
                self.hint(tr("Wan 2.2 I2V · 시작 이미지 필수 · 무음 · 24 FPS"))
            elif kind == "video":
                self.hint(tr("이미지를 이으면 그 이미지에서 시작합니다."))
            else:
                from video import engine_size

                a, b = engine_size(tuple(map(int, n["size"].split("x"))))
                self.hint(tr("2단계 생성 후 {0} × {1} · 소리 포함", a * 2, b * 2))
            self.fold("detail", tr("세부 설정"), tr("프레임 · 시드"))
            video_fields(self, n)
            self.unfold()
        else:
            names = entries if kind == "make" else self.editors()
            self.field(
                tr("이미지 모델"), self.select(n, "model", [(x, x) for x in names])
            )
            krea = bool(entries.get(n["model"], {}).get("krea"))
            if kind == "make":
                sizes = TURBO if entries.get(n["model"], {}).get("turbo") else SHAPES
                self.size_field(
                    n, "shape",
                    [(f"{self.shapes()[k]}  ·  {a} × {b}", k) for k, (a, b) in sizes.items()],
                    IMAGE_SIDES, sizes,
                )  # fmt: skip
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
                if krea:
                    self.hint(
                        tr("이미지를 최대 5장까지 이을 수 있습니다. 처음 이은 이미지를 고치고, 나머지는 참고합니다. 예: 이 옷을 입혀 줘, 이 물건을 들게 해 줘")
                    )
                elif len(inputs(self.flow, n, "image")) > 1:
                    self.hint(tr("이미지 여러 장을 참조하려면 Krea 2 계열 모델을 고르세요."))
        self.joints(n)
        self.fields.addStretch()
        ends = QWidget()
        row = QHBoxLayout(ends)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(btn(tr("상자 복제"), self.duplicate, "copy", "soft"), 1)
        row.addWidget(btn(tr("상자 지우기"), self.take_out, "trash", "danger"), 1)
        self.fields.addWidget(ends)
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
        # The template's initial video prompt is not an edit by the user.
        self.untouched = copy.deepcopy(self.flow)
        self.refresh(tip)
        if asks(flow):
            self.prompt.setFocus()
        if key == "pair":
            QTimer.singleShot(0, self.canvas, lambda: self.canvas.fit(0.4))

    def free_name(self, first):
        """This name, with a number if a saved workflow has it."""
        taken, name, n = {x["name"] for x in self.store.items}, first, 2
        while name in taken:
            name, n = f"{first[:56]} {n}", n + 1
        return name

    def copy_flow(self):
        """The workflow shown now, as a new one that is not saved yet."""
        source = copy.deepcopy(self.flow)
        if not self.leave():
            return
        nodes, links = self.copies(source["nodes"], source["links"])
        source.update(id=uuid.uuid4().hex, name=self.free_name(source["name"].strip()), nodes=nodes, links=links)
        self.load(source, False)
        self.untouched = None  # Leaving it asks first: it holds the user's own work.
        self.list_saved()
        self.name.setFocus()
        self.name.selectAll()
        self.refresh(tr("복제했습니다. 이름을 정하고 저장하세요."))

    def saved_menu(self, at):
        item = self.savedList.itemAt(at)
        if not item:
            return
        wanted = self.store.items[self.savedList.row(item)]["id"]

        def on(action):
            def act():
                self.choose(self.pick.findData(wanted))
                if self.flow["id"] == wanted:  # Not if the user chose to stay.
                    action()

            return act

        menu = QMenu(self)
        menu.addAction(tr("열기"), on(lambda: None))
        menu.addAction(tr("이름 바꾸기"), on(lambda: (self.name.setFocus(), self.name.selectAll())))
        menu.addAction(tr("복제"), on(self.copy_flow))
        menu.addSeparator()
        menu.addAction(tr("삭제"), on(self.delete))
        menu.exec(self.savedList.viewport().mapToGlobal(at))

    def new_flow(self):
        ask = node("ask", 0, 0)
        make = self.make_node("make", WIDTH + GAP, 0)
        big = node("enlarge", 2 * (WIDTH + GAP), 0)
        return dict(
            id=uuid.uuid4().hex,
            name=self.free_name(tr("새 워크플로")),
            nodes=[ask, make, big],
            links=[link(ask, make, "text"), link(make, big, "image")],
        )

    def sync_prompt(self):
        text = self.prompt.text()
        if text:
            self.flow["prompt"] = text
        else:
            self.flow.pop("prompt", None)

    def prompt_changed(self):
        if self.flow is None:
            return
        self.sync_prompt()
        self.schedule_text_save()
        self.refresh(self.note.text() if self.running else "")

    def previews(self):
        """The last result of each box, so the chart shows it again after a restart."""
        if getattr(self, "shown", None) is None:
            try:
                data = json.loads(self.store.path.with_name("workflow-previews.json").read_text("utf8"))
            except (OSError, ValueError):
                data = {}
            ok = isinstance(data, dict)
            self.shown = {k: v for k, v in data.items() if isinstance(v, str)} if ok else {}
        return self.shown

    def keep_preview(self, node_id, path):
        kept = self.previews()
        kept.pop(node_id, None)
        kept[node_id] = str(path)
        for old in list(kept)[:-PREVIEWS_KEPT]:
            del kept[old]
        target = self.store.path.with_name("workflow-previews.json")
        try:
            target.with_suffix(".tmp").write_text(json.dumps(kept, ensure_ascii=False), "utf8")
            target.with_suffix(".tmp").replace(target)
        except OSError:
            pass  # Only the picture on the box is lost.

    def schedule_text_save(self):
        if self.kept is not None:
            self.textTimer.start()

    def flush_text(self):
        """Save writing and guide assignments on existing nodes."""
        self.textTimer.stop()
        if self.kept is None or not self.dirty():
            return True
        saved = copy.deepcopy(self.kept)
        saved.pop("prompt", None)
        if self.flow.get("prompt"):
            saved["prompt"] = self.flow["prompt"]
        current = by_id(self.flow)
        for item in saved["nodes"]:
            node_now = current.get(item["id"])
            for key in ("words", "parts", "guides"):
                if key in item and node_now and item["type"] == node_now["type"]:
                    if key == "guides" and item[key] != node_now[key]:
                        item["redo"] = 0
                    item[key] = copy.deepcopy(node_now[key])
        if saved == self.kept:
            return True
        items = list(self.store.items)
        # A deleted or externally edited project must not be recreated by a timer.
        if self.kept not in items:
            return False
        items[items.index(self.kept)] = saved
        try:
            self.store.save(items)
        except OSError as error:
            self.refresh(str(error))
            return False
        self.kept = saved
        # Keep any validation error or progress message that arrived during debounce.
        self.saveButton.setEnabled(self.dirty())
        self.go.setText(tr("저장하고 실행") if self.dirty() else tr("실행"))
        if not self.running and not self.note.text():
            self.note.setText(tr("입력 내용 자동 저장됨"))
        return True

    def dirty(self):
        return self.flow != self.kept

    def open_output(self):
        if self.output.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.output)))
        else:
            self.refresh(tr("결과가 이동되었거나 삭제되었습니다."))
            self.view_output.hide()

    def load(self, flow, saved):
        self.view_output.hide()
        self.textTimer.stop()
        self.flow = None
        self.prompt.setText(flow.get("prompt", ""))
        self.flow = copy.deepcopy(flow)
        self.kept = copy.deepcopy(flow) if saved else None
        self.untouched = None if saved else copy.deepcopy(flow)
        self.past, self.future = [], []
        self.name.setText(flow["name"])
        self.canvas.show_flow(self.flow)
        self.canvas.fit()
        QTimer.singleShot(0, self.canvas, self.canvas.fit)  # Once it has its size.
        if self.running == self.flow["id"]:  # Back to the one at work: show how far it is.
            for k, shown in self.live.items():
                if k in self.canvas.boxes:
                    self.canvas.boxes[k].show_result(*shown)
        self.show_fields()
        self.refresh(self.liveNote if self.running == self.flow["id"] else "")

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
        self.redoButton.setEnabled(bool(self.future))
        self.meter.setVisible(bool(self.running) and self.running == self.flow["id"])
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
        if self.textTimer.isActive():
            self.flush_text()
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
        self.textTimer.stop()
        self.kept = copy.deepcopy(self.flow)
        self.untouched = None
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
        for box in self.canvas.boxes.values():
            box.refresh_model()
        self.canvas.viewport().update()
        self.show_fields()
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
                if asks(self.flow) and not text and wrong[0] in (tr("무엇을 그릴지 적으세요."), tr("무엇을 쓸지 적으세요.")):
                    self.prompt.setFocus()  # The answer goes in the box below.
                if box.n["type"] in ("clip", "export", "video", "hires_video", "long_video", "open"):
                    self.canvas.scene().clearSelection()
                    box.setSelected(True)
                self.canvas.ensureVisible(box, 30, 30)
            return
        if any(
            job and (job.get("flow") or {}).get("id") == self.flow["id"] and job.get("prompt") == text
            for job in (w.running, *w.waiting)
        ):  # A second click before the first one started.
            self.refresh(tr("이 워크플로는 이미 대기 중입니다."))
            return
        if w.videos.process is not None:
            self.refresh(tr("영상 생성이 끝난 뒤 다시 시도하세요."))
            return
        if needs_upscaler(self.flow) and not w.extras.need_upscaler(""):
            return
        if self.dirty() and not self.save():
            return
        start = (None, png(base)) if base is not None else (path, None)
        for b in self.canvas.boxes.values():
            b.show_result("")
            b.picture = None
            b.file = ""
            if b.n["type"] in ("open", "clip"):
                b.show_saved()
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
        if state == "start":
            self.live = {}
        elif data["node"]:
            self.live[data["node"]] = (state, data["path"], data["text"])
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
                if state == "done" and Path(data["path"] or "").suffix.lower() in PREVIEWED:
                    self.keep_preview(data["node"], data["path"])
                if state == "done" and data["node"] in self.chosen():
                    self.show_fields()
            self.liveNote = self.how_far(data)
            self.refresh(self.liveNote)

    def how_far(self, data):
        """Which step of how many, for the line below and the bar."""
        todo = draws(self.flow)
        done = sum(self.live.get(n["id"], ("",))[0] == "done" for n in todo)
        self.meter.setRange(0, max(1, len(todo)))
        self.meter.setValue(done)
        n = by_id(self.flow).get(data["node"])
        if data["state"] != "running" or not n:
            return tr("실행 중입니다.")
        text = tr("실행 중 · {0}/{1}단계 · {2}", min(done + 1, len(todo)), len(todo), titles()[n["type"]])
        return text + (f" · {data['text']}" if data["text"] else "")


WorkflowDialog = WorkflowPage  # The old name.


def open_workflows(w, key=None):
    w.mode(3)
    if key:
        w.flowDialog.use_template(key)
