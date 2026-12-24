"""Kuma local multitrack editor."""

import json
import os
import subprocess
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QElapsedTimer, QProcess, QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from edit_canvas import Monitor, Tracks, stamp
from edit_sequence import (
    HZ,
    MEDIA,
    SIZES,
    duration,
    end,
    local,
    piece,
    probe,
    script_option,
    render,
    save,
    valid,
)
from image_tools import UPSCALERS
from interface import Combo
from video_local import ffmpeg
import seedvr2
from lang import tr

MODES = {
    "off": tr("끄기"),
    "quick2": tr("일반 2×"),
    "quick4": tr("일반 4×"),
    **{key: f"SeedVR2 · {factor}×" for key, factor in seedvr2.SCALES.items()},
    "photo2": tr("AI 실사 2×"),
    "photo4": tr("AI 실사 4×"),
    "anime2": tr("AI 애니 2×"),
    "anime4": tr("AI 애니 4×"),
}

STYLE = """
QWidget#editor {background:#111319}
QWidget {color:#dce2ed; font-family:'Malgun Gothic';font-size:13px}
QFrame#panel {background:#20242d;border:1px solid #333945;border-radius:7px}
QLabel#head {color:#f1f5fb;font-weight:700;font-size:14px}
QLabel#clock {color:#7bd6ff;font: bold 16px Consolas}
QPushButton {background:#303642;border:1px solid #404858;border-radius:5px;padding:6px 10px}
QPushButton:hover {background:#414959;color:white}
QPushButton:checked,QPushButton#primary {background:#92d5ff;color:#0e2533;border:none;font-weight:bold}
QPushButton:disabled {color:#697384;background:#272c35}
QListWidget,QScrollArea {background:transparent;border:none}
QListWidget::item {padding:6px;border-radius:4px}
QListWidget::item:selected {background:#304865;color:white}
QLineEdit,QDoubleSpinBox,QComboBox {background:#151920;border:1px solid #383e4c;border-radius:4px;padding:5px}
QComboBox QAbstractItemView {background:#242936;selection-background-color:#405065}
QSlider::sub-page:horizontal {background:#84ccff}
QSlider::handle:horizontal {background:#c5e8ff}
QProgressBar {border:none;background:#353b46;text-align:center}
QProgressBar::chunk {background:#267fb0}
QMenu {background:#242934;border:1px solid #424856;padding:5px}
QMenu::item {padding:7px 19px}
QMenu::item:selected {background:#3e526a}
QPushButton#make {background:#ffb478;color:#21180e;font-weight:bold}
QFrame#composer {background:#1c2029;border:1px solid #394353;border-radius:9px}
QPlainTextEdit#input {background:#151922;border-radius:6px;padding:5px}
"""


def button(text, fn, tip="", key=""):
    b = QPushButton(text)
    b.clicked.connect(lambda: fn())
    b.setToolTip(tip or text)
    b.setObjectName(key)
    b.setCursor(Qt.PointingHandCursor)
    return b


def label(text, key="head"):
    w = QLabel(text)
    w.setObjectName(key)
    w.setTextFormat(Qt.PlainText)
    return w


def row(*widgets):
    l = QHBoxLayout()
    l.setSpacing(6)
    for w in widgets:
        if w is None:
            l.addStretch()
        else:
            l.addWidget(w)
    return l


def panel():
    w = QFrame()
    w.setObjectName("panel")
    v = QVBoxLayout(w)
    v.setContentsMargins(10, 9, 10, 9)
    v.setSpacing(7)
    return w, v


class Editor(QWidget):
    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.exe = ffmpeg(page.w.store.root)
        self.folder = page.folder / "Projects"
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path = self.folder / "자동 저장.kumaedit"
        self.setFocusPolicy(Qt.StrongFocus)
        self.setObjectName("editor")
        self.setStyleSheet(STYLE)
        self.setAcceptDrops(True)
        self.clips = []
        self.auto_insert = set()
        self.upscale = "off"
        self.ai_job = None
        self.ai_running = False
        self.muted = [False] * 4
        self.selected = None
        self.pos = 0
        self.history = []
        self.index = -1
        self.assets = {}
        self.thumbs = {}
        self.pool = ThreadPoolExecutor(max_workers=2)
        self.pending = {}
        self.loading = False
        self.process = None
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.advance)
        self.elapsed = QElapsedTimer()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(9)
        self.project = label("")
        self.project.setMaximumWidth(180)
        self.project.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.exportBtn = button(tr("MP4 내보내기"), self.export, key="primary")
        self.cancelBtn = button(tr("중지"), self.cancel)
        self.cancelBtn.hide()
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(95)
        self.progress.setMinimumWidth(35)
        self.progress.hide()
        project_btn = button(tr("프로젝트"), lambda: None)
        menu = QMenu(project_btn)
        for caption, fn in (
            (tr("새 프로젝트"), self.new),
            (tr("열기"), self.open),
            (tr("다른 이름으로 저장"), self.save_as),
            (tr("기존 컷 가져오기"), self.old),
            (tr("원본 영상 도구"), page.show_generator),
        ):
            menu.addAction(caption, fn)
        project_btn.setMenu(menu)
        self.sizeBox = Combo(self)
        self.sizeBox.hide()
        for name in SIZES:  # Projects keep the Korean name.
            self.sizeBox.addItem(tr(name), name)
        self.rate = Combo(self)
        self.rate.hide()
        self.rate.addItems(["24 FPS", "30 FPS", "60 FPS"])
        self.output_btn = button(tr("출력"), lambda: None)
        export_menu = QMenu(self.output_btn)
        self.output_btn.setMenu(export_menu)
        export_menu.aboutToShow.connect(self.output_menu)
        self.scale_btn = button(tr("업스케일"), lambda: None)
        scale_menu = QMenu(self.scale_btn)
        self.scale_btn.setMenu(scale_menu)
        scale_menu.aboutToShow.connect(self.scale_menu)
        outer.addLayout(
            row(
                project_btn,
                self.project,
                None,
                self.output_btn,
                self.scale_btn,
                self.progress,
                self.cancelBtn,
                self.exportBtn,
            )
        )
        split = self.splitter = QSplitter(Qt.Vertical)
        split.setChildrenCollapsible(False)
        outer.addWidget(split, 1)
        top = QSplitter()
        top.setChildrenCollapsible(False)
        split.addWidget(top)
        left, l = panel()
        self.media_panel = left
        left.setStyleSheet(STYLE)
        l.setContentsMargins(6, 8, 6, 8)
        left.setAcceptDrops(True)
        left.dragEnterEvent = self.dragEnterEvent
        left.dropEvent = self.dropEvent
        l.addLayout(row(label(tr("미디어")), None, button(tr("＋ 가져오기"), self.browse)))
        self.filter = QLineEdit()
        self.filter.setPlaceholderText(tr("이름으로 검색"))
        self.filter.textChanged.connect(self.filter_bin)
        l.addWidget(self.filter)
        self.bin = QListWidget()
        self.bin.setIconSize(QSize(76, 46))
        self.bin.setDragEnabled(True)
        self.bin.setDragDropMode(QAbstractItemView.DragOnly)
        self.bin.itemDoubleClicked.connect(lambda item: self.add(item))
        self.bin.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.bin.setTextElideMode(Qt.ElideRight)
        self.bin.setContextMenuPolicy(Qt.CustomContextMenu)
        self.bin.customContextMenuRequested.connect(self.bin_menu)
        l.addWidget(self.bin, 1)
        l.addWidget(
            button(tr("선택한 미디어 추가"), lambda: self.add(self.bin.currentItem()))
        )
        center, v = panel()
        top.addWidget(center)
        self.original = button(tr("생성 화면"), lambda: self.source_view(True))
        self.edited = button(tr("편집본"), lambda: self.source_view(False))
        for btn in (self.original, self.edited):
            btn.setCheckable(True)
        self.use_result = button(tr("＋ 컷 추가"), self.add_result)
        v.addLayout(row(self.original, self.edited, None, self.use_result))
        self.views = QStackedWidget()
        v.addWidget(self.views, 1)
        self.program = QWidget()
        layout = QVBoxLayout(self.program)
        layout.setContentsMargins(0, 0, 0, 0)
        self.views.addWidget(self.program)
        self.compose_area = v
        self.monitor = Monitor(self)
        layout.addWidget(self.monitor, 1)
        self.clock = label("", "clock")
        self.length = label("", "")
        self.play = button("▶", self.toggle, tr("재생 / 일시정지  Space"))
        layout.addLayout(
            row(
                self.clock,
                None,
                button("|◀", lambda: self.seek(0), tr("처음으로")),
                button("‹", lambda: self.step(-1), tr("이전 프레임")),
                self.play,
                button("›", lambda: self.step(1), tr("다음 프레임")),
                None,
                self.length,
            )
        )
        self.panels = QStackedWidget()
        top.addWidget(self.panels)
        right, r = panel()
        self.details = right
        self.panels.addWidget(right)
        right.setMinimumWidth(216)
        r.addWidget(label(tr("클립 속성")))
        self.name = label(tr("클립을 선택하세요"), "")
        self.name.setWordWrap(True)
        r.addWidget(self.name)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        r.addWidget(scroll)
        self.form = QWidget()
        scroll.setWidget(self.form)
        f = QFormLayout(self.form)
        f.setContentsMargins(1, 3, 5, 4)
        self.text = QLineEdit()
        self.text.setMaxLength(500)
        self.text.editingFinished.connect(self.apply)
        f.addRow(tr("자막"), self.text)
        self.fields = {}
        for key, name, lo, hi in (
            ("start", tr("시작"), 0, 86400),
            ("duration", tr("길이"), 0.008, 86400),
            ("scale", tr("크기"), 5, 200),
            ("x", tr("가로 위치"), 0, 100),
            ("y", tr("세로 위치"), 0, 100),
            ("opacity", tr("불투명도"), 0, 100),
            ("volume", tr("음량"), 0, 100),
            ("fade_in", tr("페이드 인"), 0, 60),
            ("fade_out", tr("페이드 아웃"), 0, 60),
        ):
            box = QDoubleSpinBox()
            seconds = key in ("start", "duration", "fade_in", "fade_out")
            box.setDecimals(3 if seconds else 0)
            box.setRange(lo, hi)
            box.setSuffix(tr(" 초") if seconds else " %")
            box.setSingleStep(1 / 24 if seconds else 1)
            box.editingFinished.connect(self.apply)
            self.fields[key] = box
            f.addRow(name, box)
        top.setSizes([740, 292])
        top.setStretchFactor(0, 1)
        bottom, b = panel()
        self.bottom = bottom
        split.addWidget(bottom)
        self.tracks = Tracks(self)
        self.zoom = QSlider(Qt.Horizontal)
        self.zoom.setRange(4, 420)
        self.zoom.setValue(self.tracks.zoom)
        self.zoom.setMinimumWidth(42)
        self.zoom.setMaximumWidth(104)
        self.zoom.valueChanged.connect(self.rescale)
        self.snap = button(tr("스냅"), lambda: None, tr("클립 경계에 자동 맞춤"))
        self.snap.setCheckable(True)
        self.snap.setChecked(True)
        self.undo = button("↶", lambda: self.restore(-1), tr("실행 취소  Ctrl+Z"))
        self.redo = button("↷", lambda: self.restore(1), tr("다시 실행  Ctrl+Y"))
        self.more = button(tr("상세 편집"), lambda: None)
        self.more.setCheckable(True)
        self.more.toggled.connect(self.detail_mode)
        self.extras = QWidget()
        tools = row(
            button(tr("복제"), self.duplicate), button(tr("＋ 자막"), self.caption), self.snap
        )
        tools.setContentsMargins(0, 0, 0, 0)
        self.extras.setLayout(tools)
        b.addLayout(
            row(
                label(tr("컷 편집")),
                self.undo,
                self.redo,
                button(tr("분할"), self.cut, "S"),
                button(tr("삭제"), self.remove, tr("Delete 삭제 · Shift+Delete 빈틈 닫기")),
                self.extras,
                None,
                button(tr("맞춤"), self.fit),
                self.zoom,
                self.more,
            )
        )
        b.addWidget(self.tracks, 1)
        self.detail_mode(False)
        self.note = label("", "")
        self.note.setMinimumWidth(0)
        self.note.setMaximumHeight(22)
        self.note.setWordWrap(True)
        outer.addWidget(self.note)

        self.rate.currentIndexChanged.connect(self.change)
        self.sizeBox.currentIndexChanged.connect(self.change)
        for key, fn in (
            ("Space", self.toggle),
            ("S", self.cut),
            ("Delete", self.remove),
            ("Shift+Delete", self.ripple),
            ("Left", lambda: self.step(-1)),
            ("Right", lambda: self.step(1)),
            ("Ctrl+Z", lambda: self.restore(-1)),
            ("Ctrl+Y", lambda: self.restore(1)),
            ("Ctrl+Shift+S", self.save_as),
            ("Ctrl+O", self.open),
            ("Ctrl+I", self.browse),
        ):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(fn)
        self.poll = QTimer(self)
        self.poll.timeout.connect(self.collect)
        self.poll.start(90)
        if not self.load(self.path):
            self.path = self.unique()
            self.reset()

    def unique(self):
        return self.folder / (tr("편집-") + uuid.uuid4().hex[:8] + ".kumaedit")

    def mount(self):
        p = self.page
        if self.views.indexOf(p.gen_stage) < 0:
            self.views.addWidget(p.gen_stage)
            self.panels.addWidget(p.gen_scroll)
            self.compose_area.addWidget(p.gen_composer)
            p.gen_composer.show()
            p.start.setObjectName("make")
            p.export_button.hide()
            p.caption.hide()
            p.gen_composer.layout().setContentsMargins(7, 6, 7, 6)
            p.gen_composer.layout().setSpacing(3)
            p.info.setMaximumHeight(40)
            p.prompt.setFixedHeight(54)
            if not getattr(self, "size_connected", False):
                p.resolution.currentTextChanged.connect(self.update_output)
                self.size_connected = True
        self.detail_mode(self.more.isChecked())
        self.source_view(not self.clips or p.process is not None)
        self.update_output()

    def source_view(self, original):
        if self.views.indexOf(self.page.gen_stage) < 0:
            return
        self.original.setChecked(original)
        self.edited.setChecked(not original)
        self.use_result.setVisible(original and bool(self.page.result))
        self.views.setCurrentWidget(self.page.gen_stage if original else self.program)
        if original:
            self.pause()
            QTimer.singleShot(0, self.page, self.page.show_frame)
        else:
            self.page.pause()
            self.page.timeline.stop()
            self.update_time(True)

    def add_result(self):
        if self.page.result:
            self.generated(self.page.result)
        else:
            self.note.setText(tr("먼저 영상을 생성하거나 왼쪽 미디어를 선택하세요."))

    def generated(self, path):
        key = str(path)
        if key in self.assets:
            a = self.assets[key]
            self.insert(piece(a, 2, self.tail(2)))
        else:
            self.auto_insert.add(key)
            self.queue([key])

    def detail_mode(self, detailed):
        self.extras.setVisible(detailed)
        self.more.setText(tr("기본 화면") if detailed else tr("상세 편집"))
        self.tracks.lanes = [0, 1, 2, 3] if detailed else [2]
        self.tracks.gutter = 112 if detailed else 78
        self.tracks.setMinimumHeight(159 if detailed else 78)
        self.bottom.setMaximumHeight(16777215 if detailed else 154)
        self.splitter.setSizes([540, 300 if detailed else 153])
        self.tracks.refresh()
        if detailed:
            self.panels.setCurrentWidget(self.details)
            self.source_view(False)
        elif self.panels.indexOf(self.page.gen_scroll) >= 0:
            self.panels.setCurrentWidget(self.page.gen_scroll)
        if self.page.gen_composer.parentWidget() != self.page.generator:
            self.page.gen_composer.setVisible(not detailed)

    def size_px(self):
        if self.sizeBox.currentData() == "원본 맞춤":
            main = next(
                (c for c in self.clips if c["lane"] == 2 and c.get("pixels")), None
            )
            pixels = (
                main["pixels"] if main else self.page.requested_size() or (512, 288)
            )
            return tuple(n + n % 2 for n in pixels)
        return SIZES[self.sizeBox.currentData()]

    def factor(self):
        return 1 if self.upscale == "off" else int(self.upscale[-1])

    def update_output(self):
        w, h = self.size_px()
        f = self.factor()
        self.output_btn.setText(f"{w * f} × {h * f} · {self.fps()} FPS")
        self.output_btn.setToolTip(tr("기준 {0} × {1}  /  MP4 출력 {2} × {3}", w, h, w * f, h * f))
        self.scale_btn.setText(tr("업스케일") if f == 1 else MODES[self.upscale])
        self.scale_btn.setToolTip(
            tr("MP4 내보내기 · 기준 화면의 가로와 세로를 확대합니다.")
        )
        self.monitor.update()

    def output_menu(self):
        menu = self.output_btn.menu()
        menu.clear()
        for box in (self.sizeBox, self.rate):
            for i in range(box.count()):
                act = menu.addAction(box.itemText(i))
                act.setCheckable(True)
                act.setChecked(i == box.currentIndex())
                act.triggered.connect(lambda checked, b=box, n=i: b.setCurrentIndex(n))
            menu.addSeparator()

    def scale_menu(self):
        menu = self.scale_btn.menu()
        menu.clear()
        w, h = self.size_px()
        for key, name in MODES.items():
            f = 1 if key == "off" else int(key[-1])
            act = menu.addAction(f"{name}     {w * f} × {h * f}")
            act.setCheckable(True)
            act.setChecked(key == self.upscale)
            act.triggered.connect(lambda checked, k=key: self.set_upscale(k))
        menu.addSeparator()
        menu.addAction(tr("SeedVR2 · 3B FP8 CUDA  /  AI 실사·애니 · Real-ESRGAN  /  일반 · Lanczos")).setEnabled(False)

    def set_upscale(self, key):
        self.upscale = key
        self.commit()

    def fps(self):
        return int(self.rate.currentText()[:2])

    def current(self):
        return next((c for c in self.clips if c["id"] == self.selected), None)

    def snapshot(self):
        return json.dumps(
            {
                "version": 1,
                "clips": self.clips,
                "muted": self.muted,
                "size": self.sizeBox.currentData(),
                "upscale": self.upscale,
                "fps": self.fps(),
            },
            ensure_ascii=False,
        )

    def apply_state(self, data):
        self.loading = True
        self.monitor.clear()
        self.clips = data["clips"]
        self.muted = data["muted"]
        self.upscale = data.get("upscale", "off")
        self.sizeBox.setCurrentIndex(self.sizeBox.findData(data["size"]))
        self.rate.setCurrentText(str(data["fps"]) + " FPS")
        self.loading = False

    def reset(self, data=None):
        self.pause()
        self.apply_state(
            data or {"clips": [], "muted": [False] * 4, "size": "원본 맞춤", "fps": 24}
        )
        self.bin.clear()
        self.pending.clear()
        self.auto_insert.clear()
        self.assets.clear()
        self.thumbs.clear()
        self.filter.clear()
        self.pos = 0
        self.selected = None
        self.history = []
        self.index = -1
        self.queue(
            [c["path"] for c in self.clips if c["kind"] != "text"]
            + (data or {}).get("media", [])
        )
        self.recent()
        self.commit()
        self.more.setChecked(False)
        self.source_view(not self.clips)

    def load(self, path):
        try:
            data = json.loads(path.read_text("utf8")) if path.exists() else None
            if data is not None:
                if (
                    data["version"] != 1
                    or data["size"] not in SIZES
                    or data.get("upscale", "off") not in MODES
                    or data["fps"] not in (24, 30, 60)
                    or len(data["muted"]) != 4
                    or not all(type(m) == bool for m in data["muted"])
                ):
                    raise ValueError(tr("프로젝트 형식 오류"))
                for c in data["clips"]:
                    c.setdefault("fade_in", 0)
                    c.setdefault("fade_out", 0)
                    if type(c["sound"]) != bool or not isinstance(c["path"], str):
                        raise ValueError(tr("파일 정보 오류"))
                for pathstr in data.get("media", []):
                    local(pathstr)
                valid(data["clips"])
        except (KeyError, TypeError, ValueError, OSError) as err:
            QMessageBox.warning(self, tr("열기 실패"), str(err))
            return False
        self.path = path
        if (
            data
            and not data["clips"]
            and data["size"] == next(iter(SIZES))
            and "upscale" not in data
        ):
            data["size"] = "원본 맞춤"
        self.reset(data)
        return True

    def keep(self):
        data = json.loads(self.snapshot())
        data["media"] = list(dict.fromkeys([*self.assets, *self.pending]))
        try:
            save(self.path, data)
        except OSError as err:
            self.note.setText(tr("저장 실패 · ") + str(err))
            return False
        self.project.setText(self.path.stem if self.path.stem != "자동 저장" else "")
        self.project.setToolTip(str(self.path))
        return True

    def new(self):
        if self.keep():
            self.path = self.unique()
            self.reset()

    def open(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("프로젝트 열기"), str(self.folder), "Kuma (*.kumaedit)"
        )
        if path and self.keep():
            self.load(Path(path))

    def save_as(self):
        path, _ = QFileDialog.getSaveFileName(
            self,
            tr("프로젝트 저장"),
            str(self.folder / tr("편집.kumaedit")),
            "Kuma (*.kumaedit)",
        )
        if path:
            old = self.path
            self.path = Path(path)
            if not self.keep():
                self.path = old

    def change(self):
        if not self.loading:
            self.monitor.clear()
            self.commit()

    def commit(self):
        self.pause()
        try:
            valid(self.clips)
        except ValueError as err:
            self.apply_state(json.loads(self.history[self.index]))
            self.refresh()
            self.note.setText(str(err))
            return
        state = self.snapshot()
        if not self.history or self.history[self.index] != state:
            self.history = (self.history[: self.index + 1] + [state])[-100:]
            self.index = len(self.history) - 1
        self.refresh()
        if self.keep():
            self.note.setText(
                tr("자동 저장됨   ·   클립 양끝을 끌어 길이 조절   ·   S 분할   ·   Ctrl+Z 실행 취소")
            )

    def restore(self, d):
        if 0 <= self.index + d < len(self.history):
            self.pause()
            self.index += d
            self.apply_state(json.loads(self.history[self.index]))
            self.refresh()
            self.keep()

    def refresh(self):
        self.update_output()
        self.undo.setEnabled(self.index > 0)
        self.redo.setEnabled(self.index + 1 < len(self.history))
        self.select(self.selected)
        self.tracks.refresh()
        if not self.more.isChecked():
            self.more.setText(
                tr("상세 편집 •")
                if any(c["lane"] != 2 for c in self.clips)
                else tr("상세 편집")
            )
        self.seek(min(self.pos, max(0, duration(self.clips) - 1)))
        self.length.setText(stamp(duration(self.clips), self.fps()))

    def recent(self):
        self.queue(
            [
                self.page.history.item(i).data(Qt.UserRole)
                for i in range(min(30, self.page.history.count()))
            ]
        )

    def queue(self, paths):
        for p in paths:
            if not p:
                continue
            path = str(p)
            if path not in self.assets and path not in self.pending:
                self.pending[path] = self.pool.submit(probe, self.exe, path)

    def collect(self):
        for path, job in list(self.pending.items()):
            if not job.done():
                continue
            del self.pending[path]
            try:
                a, img = job.result()
            except (OSError, ValueError, subprocess.SubprocessError) as err:
                self.note.setText(f"{Path(path).name} · {err}")
                continue
            self.assets[path] = a
            item = QListWidgetItem()
            if img:
                pix = QPixmap()
                pix.loadFromData(img)
                self.thumbs[path] = pix
                item.setIcon(QIcon(pix))
            item.setText(
                Path(path).stem[:19]
                + "\n"
                + {"image": tr("사진"), "audio": tr("♫ 오디오"), "video": tr("영상")}[a["kind"]]
                + f"   {a['length'] / HZ:.2f}s"
            )
            item.setToolTip(path)
            item.setData(Qt.UserRole, path)
            self.bin.addItem(item)
            if path in self.auto_insert:
                self.auto_insert.remove(path)
                self.add(item)
            self.filter_bin()
            self.tracks.viewport().update()
            if not self.pending:
                self.keep()

    def bin_menu(self, pos):
        item = self.bin.itemAt(pos)
        if not item:
            return
        menu = QMenu(self)
        menu.addAction(tr("컷에 추가"), lambda: self.add(item))
        if Path(item.data(Qt.UserRole)).parent == self.page.folder:
            menu.addAction(tr("휴지통으로 삭제"), lambda: self.page.delete_clip(item.data(Qt.UserRole)))
        else:
            menu.addAction(tr("목록에서 빼기"), lambda: self.forget(item.data(Qt.UserRole), []))
        menu.exec(self.bin.viewport().mapToGlobal(pos))

    def forget(self, path, cuts):
        """Drop a file from the media list, and the cuts that use it."""
        key = str(path)
        for i in reversed(range(self.bin.count())):
            if self.bin.item(i).data(Qt.UserRole) == key:
                self.bin.takeItem(i)
        self.assets.pop(key, None)
        self.thumbs.pop(key, None)
        self.pending.pop(key, None)
        self.auto_insert.discard(key)
        if cuts:
            self.clips = [c for c in self.clips if c.get("path") != key]
            if self.selected not in {c["id"] for c in self.clips}:
                self.selected = None
            self.commit()
        else:
            self.keep()

    def filter_bin(self):
        for i in range(self.bin.count()):
            item = self.bin.item(i)
            item.setHidden(
                self.filter.text().lower() not in Path(item.toolTip()).name.lower()
            )

    def browse(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            tr("미디어 가져오기"),
            "",
            tr("미디어 (") + " ".join("*" + x for x in sorted(MEDIA)) + ")",
        )
        self.queue(paths)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.queue(
            [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        )
        event.acceptProposedAction()

    def tail(self, lane):
        return duration([c for c in self.clips if c["lane"] == lane])

    def insert(self, c):
        if c["lane"] != 2:
            self.more.setChecked(True)
        self.source_view(False)
        self.selected = c["id"]
        self.pos = c["start"]
        self.clips.append(c)
        self.commit()
        self.follow()

    def add(self, item, lane=None, start=None):
        if not item:
            self.note.setText(tr("왼쪽에서 미디어를 먼저 고르세요."))
            return
        a = self.assets[item.data(Qt.UserRole)]
        if a["kind"] == "audio":
            lane = 3
        elif lane not in (1, 2):
            lane = 2
        self.insert(piece(a, lane, self.tail(lane) if start is None else start))

    def old(self):
        pieces = self.page.timeline.pieces
        if not pieces:
            self.note.setText(tr("생성 화면의 타임라인이 비어 있습니다."))
            return
        if any(str(p["path"]) not in self.assets for p in pieces):
            self.queue([p["path"] for p in pieces])
            self.note.setText(tr("소스를 불러온 후 다시 눌러 주세요."))
            return
        at = self.tail(2)
        for p in pieces:
            c = piece(self.assets[str(p["path"])], 2, at)
            c.update(offset=p["start"] * 5, duration=(p["end"] - p["start"]) * 5)
            c["length"] = max(c["length"], p["end"] * 5)
            self.clips.append(c)
            at = end(c)
        self.commit()
        self.fit()

    def caption(self):
        text, ok = QInputDialog.getText(self, tr("자막 추가"), tr("재생 위치에 표시할 문구"))
        if ok and text.strip():
            c = piece(
                {
                    "path": "",
                    "text": text.strip(),
                    "kind": "text",
                    "length": 3 * HZ,
                    "sound": False,
                },
                0,
                self.pos,
            )
            c["y"] = 82
            self.insert(c)

    def select(self, key):
        self.selected = key
        c = self.current()
        self.form.setEnabled(bool(c))
        self.name.setText(
            (c.get("text") or Path(c["path"]).name)[:40] if c else tr("클립을 선택하세요")
        )
        self.text.setEnabled(bool(c and c["kind"] == "text"))
        self.text.setText(c.get("text", "") if c else "")
        for k, box in self.fields.items():
            sec = k in ("start", "duration", "fade_in", "fade_out")
            box.setEnabled(
                bool(
                    c
                    and (sec or (c["sound"] if k == "volume" else c["kind"] != "audio"))
                )
            )
            if sec:
                box.setSingleStep(1 / self.fps())
            box.setValue(c[k] / (HZ if sec else 1) if c else 0)
        self.tracks.viewport().update()

    def apply(self):
        c = self.current()
        if not c or self.loading:
            return
        before = c.copy()
        if c["kind"] == "text" and self.text.text().strip():
            c["text"] = self.text.text().strip()
        for k, box in self.fields.items():
            if box.isEnabled():
                c[k] = round(
                    box.value()
                    * (HZ if k in ("start", "duration", "fade_in", "fade_out") else 1)
                )
        if c != before:
            if c["kind"] == "text":
                self.monitor.images.pop(c["id"], None)
            self.commit()

    def cut(self):
        c = self.current()
        if not c or not c["start"] < self.pos < end(c):
            self.note.setText(tr("클립을 선택하고 위쪽 눈금을 눌러 분할 위치를 정하세요."))
            return
        d = self.pos - c["start"]
        other = dict(
            c,
            id=uuid.uuid4().hex,
            start=self.pos,
            duration=c["duration"] - d,
            offset=c["offset"] + d if c["kind"] in ("video", "audio") else 0,
        )
        c["duration"] = d
        other["fade_in"] = 0
        c["fade_out"] = 0
        self.insert(other)

    def duplicate(self):
        c = self.current()
        if c:
            self.insert(dict(c, id=uuid.uuid4().hex, start=self.tail(c["lane"])))

    def ripple(self):
        c = self.current()
        if c:
            for other in self.clips:
                if other["lane"] == c["lane"] and other["start"] >= end(c):
                    other["start"] -= c["duration"]
            self.remove()

    def remove(self):
        item = self.bin.currentItem()
        if self.bin.hasFocus() and item:  # Delete on the media list.
            if Path(item.data(Qt.UserRole)).parent == self.page.folder:
                self.page.delete_clip(item.data(Qt.UserRole))
            else:
                self.forget(item.data(Qt.UserRole), [])
            return
        c = self.current()
        if c:
            self.clips.remove(c)
            self.selected = None
            self.commit()

    def rescale(self, z):
        self.tracks.zoom = z
        self.tracks.refresh()
        self.follow()

    def fit(self):
        self.zoom.setValue(
            int(
                (self.tracks.viewport().width() - 145)
                * HZ
                / max(HZ, duration(self.clips))
            )
        )
        self.tracks.horizontalScrollBar().setValue(0)

    def follow(self):
        x = self.tracks.x(self.pos)
        if x < self.tracks.gutter or x > self.tracks.viewport().width() - 10:
            b = self.tracks.horizontalScrollBar()
            b.setValue(b.value() + x - self.tracks.gutter - 20)

    def seek(self, t):
        self.pause()
        self.pos = max(0, t)
        self.update_time(True)

    def update_time(self, force=False):
        self.clock.setText(stamp(self.pos, self.fps()))
        self.tracks.viewport().update()
        self.monitor.sync(self.timer.isActive(), force)

    def step(self, d):
        self.seek(self.pos + d * (HZ // self.fps()))
        self.follow()

    def toggle(self):
        if self.original.isChecked() and self.page.pictures:
            self.page.toggle_preview()
            return
        if self.original.isChecked():
            self.source_view(False)
        if self.timer.isActive():
            self.pause()
            return
        if not self.clips:
            return
        if self.pos >= duration(self.clips) - 1:
            self.pos = 0
        self.base = self.pos
        self.elapsed.start()
        self.timer.start(round(1000 / self.fps()))
        self.play.setText("Ⅱ")
        self.update_time(True)

    def advance(self):
        self.pos = self.base + round(self.elapsed.elapsed() * HZ / 1000)
        if self.pos >= duration(self.clips):
            self.seek(duration(self.clips) - 1)
        else:
            self.update_time()
        self.follow()

    def pause(self):
        self.timer.stop()
        self.play.setText("▶")
        for p in self.monitor.live.values():
            p.pause()

    def export(self):
        if self.process:
            return
        if not self.clips:
            self.note.setText(tr("타임라인에 클립을 추가하세요."))
            return
        self.source_view(False)
        self.pause()
        folder = self.page.folder / "Exports"
        folder.mkdir(exist_ok=True, parents=True)
        name, _ = QFileDialog.getSaveFileName(
            self, tr("MP4 내보내기"), str(folder / (self.path.stem + ".mp4")), "MP4 (*.mp4)"
        )
        if not name:
            return
        self.output = Path(name)
        if self.output.suffix.lower() != ".mp4":
            self.output = Path(name + ".mp4")
        if any(
            c["path"] and Path(c["path"]).resolve() == self.output.resolve()
            for c in self.clips
        ):
            QMessageBox.warning(self, tr("내보내기"), tr("원본과 다른 이름을 선택하세요."))
            return
        self.render_to(self.output)

    def render_to(self, out):
        self.output = out
        try:
            self.temp = TemporaryDirectory(dir=out.parent, ignore_cleanup_errors=True)
        except OSError as err:
            self.note.setText(str(err))
            return
        temp = Path(self.temp.name)
        self.partial = temp / "output.mp4"
        self.ai_job = None
        self.ai_running = False
        self.ai_model = self.upscale[:-1]
        target = self.partial
        w, h = self.size_px()
        try:
            if w * h * self.factor() ** 2 > 7680 * 4320:
                raise ValueError(
                    tr("출력이 8K를 초과합니다. 기준 해상도나 배율을 낮춰 주세요.")
                )
            self.ai_python = sys.executable
            if self.upscale in seedvr2.SCALES:
                target = temp / "base.mp4"
                root = self.page.w.store.root
                cmd = seedvr2.command(root, self.exe, target, self.partial, self.upscale)
                seedvr2.prepare(self.page.w)
                self.ai_python = cmd[0]
                self.ai_job = (root / "Image/SeedVR2", cmd[1:])
            elif self.ai_model in UPSCALERS:
                engine = (self.page.w.store.root / "Image").resolve()
                model = engine / "upscalers" / UPSCALERS[self.ai_model]
                if (
                    not model.is_file()
                    or not (engine / "stable-diffusion.dll").is_file()
                ):
                    raise ValueError(
                        tr("모델 관리에서 Real-ESRGAN과 이미지 엔진을 설치하세요.")
                    )
                target = temp / "base.mp4"
                self.ai_job = (
                    engine,
                    [
                        str(x)
                        for x in (
                            "-X",
                            "utf8",
                            Path(__file__).with_name("video_upscale.py").resolve(),
                            self.exe,
                            engine,
                            model,
                            target,
                            self.partial,
                            w,
                            h,
                            self.fps(),
                            self.factor(),
                        )
                    ],
                )
            args = render(
                self.clips,
                self.muted,
                (w, h),
                self.fps(),
                temp,
                target,
                factor=1 if self.ai_job else self.factor(),
                intermediate=bool(self.ai_job),
                script=script_option(self.exe),
            )
        except (ValueError, OSError, subprocess.SubprocessError) as err:
            self.temp.cleanup()
            self.note.setText(str(err))
            return
        self.job_length = duration(self.clips) / HZ
        self.cancelled = False
        p = self.process = QProcess(self)
        p.readyReadStandardOutput.connect(self.status)
        p.readyReadStandardError.connect(self.read_errors)
        self.errors = b""
        p.finished.connect(self.done)
        p.errorOccurred.connect(
            lambda err: self.done(-1) if err == QProcess.FailedToStart else None
        )
        self.project.hide()
        self.progress.show()
        self.progress.setValue(0)
        self.cancelBtn.show()
        self.exportBtn.setEnabled(False)
        self.note.setText(
            tr("MP4 렌더링 중 · 내보내기를 시작한 시점의 편집본을 사용합니다.")
        )
        p.start(str(self.exe), args)

    def read_errors(self):
        if self.process:
            self.errors = (self.errors + bytes(self.process.readAllStandardError()))[
                -4000:
            ]

    def status(self):
        while self.process and self.process.canReadLine():
            line = bytes(self.process.readLine()).decode("utf8", "replace").strip()
            key, _, value = line.partition("=")
            if key in ("upscale_us", "out_time_us") and value.isdigit():
                fraction = int(value) / 1000000 / self.job_length
                offset, span = (
                    (10, 90) if self.ai_running else (0, 10 if self.ai_job else 100)
                )
                self.progress.setValue(min(99, offset + int(fraction * span)))

    def cancel(self):
        if self.process:
            self.cancelled = True
            if self.ai_running:
                try:
                    self.partial.with_suffix(".stop").touch()
                    self.note.setText(tr("현재 프레임을 정리하고 중지합니다."))
                    proc = self.process
                    QTimer.singleShot(
                        8000,
                        self,
                        lambda: proc.kill() if self.process is proc else None,
                    )
                    return
                except OSError:
                    pass
            self.process.kill()

    def done(self, code):
        p, self.process = self.process, None
        if not p:
            return
        if self.ai_job and not self.cancelled and not code:
            engine, args = self.ai_job
            self.ai_job = None
            self.ai_running = True
            self.process = p
            p.setWorkingDirectory(str(engine))
            self.note.setText(tr("SeedVR2 · CUDA 영상 확대 중") if self.ai_model == "seedvr2x"
                              else tr("Real-ESRGAN · 프레임 확대 중"))
            p.start(self.ai_python, args)
            return
        self.project.show()
        self.exportBtn.setEnabled(True)
        self.cancelBtn.hide()
        self.progress.hide()
        try:
            if self.cancelled:
                self.note.setText(tr("내보내기를 중지했습니다."))
            elif code or not self.partial.exists():
                msg = (self.errors + bytes(p.readAllStandardError())).decode(
                    "utf8", "replace"
                ) or p.errorString()
                self.note.setText(tr("내보내기 실패 · ") + msg[-250:])
                QMessageBox.warning(self, tr("내보내기 실패"), msg[-1400:])
            else:
                os.replace(self.partial, self.output)
                self.note.setText(tr("내보내기 완료 · ") + str(self.output))
                self.queue([self.output])
        except OSError as err:
            self.note.setText(str(err))
        finally:
            self.temp.cleanup()
            p.deleteLater()

    def hideEvent(self, event):
        self.pause()
        self.monitor.clear()
        super().hideEvent(event)

    def closeEvent(self, event):
        if self.process:
            if (
                QMessageBox.question(
                    self, tr("내보내기"), tr("진행 중인 내보내기를 중지하고 닫을까요?")
                )
                != QMessageBox.Yes
            ):
                event.ignore()
                return
            p = self.process
            self.cancel()
            if not p.waitForFinished(3000) and self.process:
                event.ignore()
                return
        if (
            not self.keep()
            and QMessageBox.question(self, tr("저장 실패"), tr("저장하지 않고 닫을까요?"))
            != QMessageBox.Yes
        ):
            event.ignore()
            return
        self.pause()
        self.monitor.clear()
        super().closeEvent(event)
