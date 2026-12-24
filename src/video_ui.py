"""Local video studio for MiniMax H3 and Wan 2.2 I2V."""

import re
import secrets
import struct
import time
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QFile, QProcess, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QIcon, QPixmap
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedLayout,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from interface import Combo, Switch, btn, frame, label
from lang import tr
from model_store import EROS, H3, is_turbo, is_wan
from video import (
    FRAMES, WAN_FRAMES,
    SIZES,
    arguments,
    clip_name,
    crop_video,
    engine_size,
    fill_frame,
    index_video,
    length_name,
    valid_video,
)
from vision import read_image
from video import frame_image
from video_local import read_profiles, aligned, modify, plan, ffmpeg
from video_panels import Advanced, Export, export
from media_library import film_note, open_library, save_film_note


def read_frame(path, position):
    offset, size = position
    pix = QPixmap()
    with path.open("rb") as stream:
        stream.seek(offset)
        if size > 16 * 1024 * 1024 or not pix.loadFromData(stream.read(size), "JPEG"):
            raise ValueError
    return pix


def trash(path, tries=30):
    """Move a file to the recycle bin. Players may take a moment to close it."""
    from PySide6.QtCore import QCoreApplication, QEvent

    for _ in range(tries):
        if QFile.moveToTrash(str(path)) or not path.exists():
            return True
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        QCoreApplication.processEvents()
        time.sleep(0.05)
    return False


class VideoPage(QWidget):
    def __init__(self, w, folder):
        super().__init__(w)
        self.w, self.folder = w, folder
        self.process = self.result = self.source = None
        self.described = ""  # What the newest video was asked for, kept next to it.
        self.profile_path = folder / "local-video-settings.json"
        self.profiles = read_profiles(self.profile_path)
        self.queue = []
        self.pictures = []
        self.sidebar = QStackedWidget()
        self.recentPanel, side = frame()
        self.sidebar.addWidget(self.recentPanel)
        self.editor = None
        head = QHBoxLayout()
        head.addWidget(label(tr("최근 영상"), "section"), 1)
        self.libraryButton = btn(tr("모두 보기"), lambda: open_library(w, "film"), "layers", "tiny")
        self.libraryButton.setToolTip(tr("보관함 · 검색, 즐겨찾기, 비교 · Ctrl+G"))
        head.addWidget(self.libraryButton)
        side.addLayout(head)
        self.history = QListWidget()
        self.history.setSpacing(2)
        self.history.setIconSize(QSize(60, 46))
        self.history.currentItemChanged.connect(self.select_clip)
        self.history.itemDoubleClicked.connect(
            lambda item: self.open_path(item.data(Qt.UserRole))
        )
        side.addWidget(self.history, 1)
        self.play = btn(
            tr("영상 열기"), lambda: self.open_path(self.result), "video", "soft"
        )
        side.addWidget(self.play)
        self.workspace = QStackedLayout(self)
        self.generator = QWidget()
        self.workspace.addWidget(self.generator)
        body = self.gen_body = QVBoxLayout(self.generator)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(12)
        from studio_home import video_bar

        body.addLayout(video_bar(self))
        top = self.gen_top = QHBoxLayout()
        top.setSpacing(12)
        body.addLayout(top, 1)
        from timeline import Timeline

        self.timeline = Timeline(self)
        body.addWidget(self.timeline.box)
        stage, view = frame()
        self.gen_stage=stage
        top.addWidget(stage, 1)
        self.canvas = label(tr("영상 미리보기"), "canvas")
        self.canvas.setAlignment(Qt.AlignCenter)
        self.canvas.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.canvas.setMinimumSize(80, 54)
        view.addWidget(self.canvas, 1)
        self.caption = label(tr("영상 미리보기"))
        self.caption.setAlignment(Qt.AlignCenter)
        view.addWidget(self.caption)
        bar = QHBoxLayout()
        self.toggle = btn("▶", self.toggle_preview, kind="soft")
        self.toggle.setToolTip(tr("무음 미리보기"))
        self.seek = QSlider(Qt.Horizontal)
        self.seek.valueChanged.connect(self.show_frame)
        self.clock = label("0.00 / 0.00")
        self.clock.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.clock.setMinimumWidth(85)
        self.clock.setMaximumWidth(206)
        for widget in (self.toggle, self.seek, self.clock):
            bar.addWidget(widget)
        bar.setStretch(1, 2)
        bar.setStretch(2, 1)
        self.gen_bar = bar
        view.addLayout(bar)
        self.go_on = btn(
            tr("이 장면부터 새 영상 만들기"), self.use_frame, "video", "soft"
        )
        self.go_on.setToolTip(tr("막대로 고른 장면을 새 영상의 첫 이미지로 씁니다."))
        self.go_on.setAutoDefault(False)
        self.go_on.setText("")
        self.go_on.setFixedWidth(38)
        bar.addWidget(self.go_on)
        self.trash = btn("", self.delete_current, "trash", "soft")
        self.trash.setToolTip(tr("이 영상을 휴지통으로 옮깁니다."))
        self.trash.setAccessibleName(tr("영상 삭제"))
        self.trash.setAutoDefault(False)
        self.trash.setFixedWidth(38)
        bar.addWidget(self.trash)
        self.loop = QTimer(self)
        self.loop.setTimerType(Qt.PreciseTimer)
        self.loop.timeout.connect(self.advance)
        self.controls, settings = frame("settings", 12, 7)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFixedWidth(292)
        self.gen_scroll=scroll
        scroll.setWidget(self.controls)
        top.addWidget(scroll)
        settings.addWidget(label(tr("영상 설정"), "cardtitle"))

        def heading(text, hint=""):
            """A step of the settings, with a line on what it does."""
            settings.addSpacing(6)
            title = label(text, "section")
            settings.addWidget(title)
            if hint:
                words = label(hint, "muted")
                words.setWordWrap(True)
                settings.addWidget(words)
                return title, words

        heading(tr("모델"))
        self.model = Combo()
        self.model.setSizeAdjustPolicy(Combo.AdjustToMinimumContentsLengthWithIcon)
        self.model.addItem(H3)
        # 10Eros is not offered for download; it shows only when already there.
        if not w.store.missing(EROS):
            self.model.addItem(EROS)
            if w.store.missing(H3):
                self.model.setCurrentText(EROS)
        from model_store import custom_videos

        self.model.addItems([name for name in custom_videos() if not w.store.missing(name)])
        pick = QHBoxLayout()
        pick.setSpacing(6)
        pick.addWidget(self.model, 1)
        self.addModel = btn("+", self.add_model, kind="soft")
        self.addModel.setFixedWidth(40)
        self.addModel.setToolTip(tr("MiniMax H3 또는 Wan 2.2 I2V GGUF 모델 추가"))
        pick.addWidget(self.addModel)
        settings.addLayout(pick)

        heading(tr("화면 크기"))
        self.preset = Combo()
        self.preset.addItems(
            [
                tr("직접 입력"),
                tr("가로 16:9 · 512 × 288"),
                tr("세로 9:16 · 288 × 512"),
                tr("정사각형 · 384 × 384"),
                tr("저용량 · 320 × 192"),
                tr("넓은 화면 · 864 × 480"),
            ]
        )
        self.preset.setToolTip(tr("자주 쓰는 크기를 고릅니다. 아래 칸에 직접 적어도 됩니다."))
        self.preset.activated.connect(self.apply_ratio)
        settings.addWidget(self.preset)
        sizes = QHBoxLayout()
        settings.addLayout(sizes)
        self.resolution = Combo()
        self.resolution.setEditable(True)
        self.resolution.setInsertPolicy(Combo.NoInsert)
        self.resolution.setCompleter(None)
        self.resolution.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.resolution.setToolTip(tr("가로 × 세로 픽셀. 예시 640 x 360"))
        sizes.addWidget(self.resolution, 1)
        self.swap = btn("⇄", self.swap_size, kind="soft")
        self.swap.setToolTip(tr("가로와 세로 바꾸기"))
        self.swap.setFixedWidth(39)
        sizes.addWidget(self.swap)
        self.size_hint = label("")
        self.size_hint.setWordWrap(True)
        settings.addWidget(self.size_hint)
        for width, height in SIZES:
            self.resolution.addItem(f"{width} × {height}", (width, height))

        heading(tr("길이와 소리"))
        self.duration = Combo()
        for count in FRAMES:
            self.duration.addItem(length_name(count), count)
        self.duration.setToolTip(tr("길수록 오래 걸립니다."))
        settings.addWidget(self.duration)
        self.audio = Switch(tr("소리 생성"))
        self.audio.setChecked(True)
        settings.addWidget(self.audio)

        self.firstTitle, self.firstHint = heading(
            tr("시작 이미지 · 선택"),
            tr("넣으면 이 이미지에서 영상이 시작됩니다. 없으면 설명만으로 만듭니다."),
        )
        self.preview = label(tr("첫 이미지 · 선택"))
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setFixedSize(222, 68)
        self.preview.setStyleSheet("background:#111319;border-radius:8px")
        source = QHBoxLayout()
        source.addWidget(btn(tr("이미지 열기"), self.pick, "image", "soft"), 1)
        self.current = btn(tr("스튜디오 이미지"), self.choose_studio_image, kind="soft")
        self.current.setToolTip(tr("이미지 스튜디오에서 만든 이미지 중에서 고릅니다."))
        source.addWidget(self.current, 1)
        settings.addLayout(source)
        clearRow = QHBoxLayout()
        clearRow.addWidget(self.preview, 1, Qt.AlignCenter)
        self.clear = btn("", lambda: self.attach(None), "trash", "soft")
        self.clear.setToolTip(tr("이미지 빼기"))
        self.clear.setAccessibleName(tr("이미지 빼기"))
        clearRow.addWidget(self.clear, 0, Qt.AlignTop)
        settings.addLayout(clearRow)
        refs = QHBoxLayout()
        self.refButton = btn(tr("참조 이미지 여러 장"), self.pick_refs, "image", "soft")
        self.refButton.setToolTip(
            tr("정면도와 측면도처럼 영상에 나올 모습을 여러 장 넣습니다. 첫 이미지와는 함께 쓰지 않습니다.")
        )
        refs.addWidget(self.refButton, 1)
        self.dropRefs = btn("", self.clear_refs, "trash", "soft")
        self.dropRefs.setToolTip(tr("참조 이미지 빼기"))
        self.dropRefs.setAccessibleName(tr("참조 이미지 빼기"))
        refs.addWidget(self.dropRefs)
        settings.addLayout(refs)
        clips = QHBoxLayout()
        self.refVideoButton = btn(tr("참조 영상"), self.pick_ref_videos, "video", "soft")
        self.refVideoButton.setToolTip(
            tr("움직임, 인물, 목소리를 따라 할 영상을 넣습니다. MP4도 됩니다. 앞 10초를 씁니다. 첫 이미지와는 함께 쓰지 않습니다.")
        )
        clips.addWidget(self.refVideoButton, 1)
        self.dropRefVideos = btn("", self.clear_ref_videos, "trash", "soft")
        self.dropRefVideos.setToolTip(tr("참조 영상 빼기"))
        self.dropRefVideos.setAccessibleName(tr("참조 영상 빼기"))
        clips.addWidget(self.dropRefVideos)
        settings.addLayout(clips)

        # Rarely needed: folded away until asked for.
        settings.addSpacing(6)
        self.moreButton = btn(tr("고급 설정") + "  ▸", self.toggle_more, kind="soft")
        settings.addWidget(self.moreButton)
        self.more = QWidget()
        mv = QVBoxLayout(self.more)
        mv.setContentsMargins(0, 2, 0, 0)
        mv.setSpacing(7)
        self.seed = QSpinBox()
        self.seed.setRange(-1, 2147483647)
        self.seed.setSpecialValueText(tr("무작위"))
        self.seed.setValue(-1)
        self.seed.setButtonSymbols(QSpinBox.NoButtons)
        self.seed.setToolTip(tr("같은 시드와 설명이면 비슷한 영상이 나옵니다."))
        grid = QGridLayout()
        grid.addWidget(label(tr("시드")), 0, 0)
        grid.addWidget(self.seed, 0, 1)
        grid.setColumnStretch(1, 1)
        mv.addLayout(grid)
        self.detail = label("")
        self.detail.setWordWrap(True)
        self.detail.setToolTip(tr("단계 수 · 샘플러 · 스케줄러"))
        mv.addWidget(self.detail)
        self.advancedButton = btn(tr("세부 설정 · 대기열"), lambda: Advanced(self).exec(), "settings", "soft")
        mv.addWidget(self.advancedButton)
        self.wanSteps = QSpinBox()
        self.wanSteps.setRange(2, 200)
        self.wanSteps.setPrefix(tr("총 생성 스텝  "))
        self.wanSteps.setValue(4)
        self.wanSteps.editingFinished.connect(self.save_wan_steps)
        self.wanSteps.hide()
        mv.addWidget(self.wanSteps)
        self.wanActive = False
        self.workbenchButton = btn(tr("엔진 도구 · DGL"), self.workbench, "terminal", "flat")
        mv.addWidget(self.workbenchButton)
        self.more.hide()
        settings.addWidget(self.more)
        self.export_button = btn(
            tr("내보내기"), lambda: Export(self).exec(), "save", "soft", "#72d9b5"
        )
        bar.addWidget(self.export_button)
        self.summary()
        settings.addStretch()
        composer, entry = frame("composer", 12, 6)
        self.gen_composer=composer
        body.addWidget(composer)
        self.prompt = QPlainTextEdit()
        self.prompt.setObjectName("input")
        self.prompt.setFixedHeight(62)
        self.prompt.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        self.prompt.setPlaceholderText(
            tr("어떤 장면인지 적으세요. 예시  호수 위로 해가 떠오르고 카메라가 천천히 이동한다.")
        )
        entry.addWidget(self.prompt)
        self.info = label("")
        self.info.setWordWrap(True)
        foot = QHBoxLayout()
        foot.addWidget(self.info, 1)
        self.stop = btn(tr("중지"), self.cancel, "stop", "stopAction")
        self.stop.hide()
        self.start = btn("", self.run, "video", "primary", "#231914")
        foot.addWidget(self.stop)
        foot.addWidget(self.start)
        entry.addLayout(foot)
        self.model.currentIndexChanged.connect(self.refresh)
        self.resolution.currentTextChanged.connect(self.update_preview)
        for button in (self.current, self.start, self.stop, self.play, self.clear):
            button.setAutoDefault(False)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.start.setShortcut("Ctrl+Return")
        self.reset_preview()

    def enter(self):
        self.refresh()
        self.reload_history()
        self.open_editor()

    def reload_history(self):
        previous = self.result
        try:
            paths = sorted(
                self.folder.glob("*.avi"),
                key=lambda p: p.stat().st_mtime_ns,
                reverse=True,
            )
        except OSError:
            paths = []
        self.history.blockSignals(True)
        self.history.clear()
        for index, path in enumerate(paths):
            parts = path.stem.split("_")
            title = path.stem
            if len(parts) >= 3:
                try:
                    stamp = datetime.strptime(parts[1] + parts[2], "%Y%m%d%H%M%S")
                    title = f"{parts[0]}\n{stamp:%m/%d  %H:%M:%S}"
                except ValueError:
                    pass
            item = QListWidgetItem(title)
            if index < 24:
                try:
                    _, positions, _ = index_video(path)
                    thumb = read_frame(path, positions[len(positions) // 2])
                    item.setIcon(
                        QIcon(
                            thumb.scaled(
                                self.history.iconSize(),
                                Qt.KeepAspectRatio,
                                Qt.SmoothTransformation,
                            )
                        )
                    )
                except (ValueError, OSError):
                    pass
            item.setData(Qt.UserRole, path)
            item.setToolTip(path.name)
            self.history.addItem(item)
        self.history.blockSignals(False)
        if self.editor:
            self.editor.recent()
        if self.source is not None and previous is None:
            self.reset_preview()
            self.show_frame()
        elif paths:
            self.history.setCurrentRow(
                paths.index(previous) if previous in paths else 0
            )
        else:
            self.result = None
            self.reset_preview()

    def reset_preview(self):
        self.pause()
        self.pictures = []
        self.seek.setEnabled(False)
        self.toggle.setEnabled(False)
        self.go_on.hide()
        self.trash.hide()
        self.play.setEnabled(False)
        self.canvas.setText(
            tr("어떤 장면을 만들까요?")
        )
        self.caption.setText(tr("원본 영상 미리보기"))
        self.clock.setText("0.00 / 0.00")

    def select_clip(self, item):
        self.reset_preview()
        if not item:
            return
        self.result = item.data(Qt.UserRole)
        self.play.setEnabled(True)
        try:
            (width, height), self.pictures, _ = index_video(self.result)
        except (OSError, ValueError):
            self.caption.setText(tr("미리보기를 열 수 없습니다."))
            return
        self.caption.setText(
            f"{width} × {height}  ·  24 FPS  ·  " + tr("무음 미리보기")
        )
        self.seek.setEnabled(True)
        self.toggle.setEnabled(True)
        self.go_on.show()
        self.trash.show()
        self.seek.setRange(0, len(self.pictures) - 1)
        self.seek.setValue(0)
        self.show_frame()

    def show_frame(self):
        if not self.pictures:
            if self.source is not None and self.result is None:
                self.caption.setText(tr("첫 이미지 · 가운데 맞춤"))
                self.canvas.setPixmap(
                    QPixmap.fromImage(self.crop).scaled(
                        self.canvas.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
                    )
                )
            return
        i = self.seek.value()
        try:
            pix = read_frame(self.result, self.pictures[i])
        except (OSError, ValueError):
            self.pause()
            self.canvas.setText(tr("미리보기를 열 수 없습니다."))
            return
        self.clock.setText(
            tr("{0} / {1} 프레임", i + 1, len(self.pictures))
            + f"  ·  {(i + 1) / 24:.2f} / {len(self.pictures) / 24:.2f}"
        )
        self.canvas.setPixmap(
            pix.scaled(self.canvas.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        QTimer.singleShot(0, self, self.show_frame)

    def hideEvent(self, event):
        self.pause()
        super().hideEvent(event)

    def pause(self):
        self.loop.stop()
        self.toggle.setText("▶")

    def toggle_preview(self):
        if self.loop.isActive():
            self.pause()
        elif self.pictures:
            self.toggle.setText("Ⅱ")
            self.loop.start(round(1000 / 24))

    def advance(self):
        if self.pictures:
            ahead = self.seek.value() + 1
            self.seek.setValue(self.seek.minimum() if ahead > self.seek.maximum() else ahead)

    def show_piece(self, path, start, end):
        """Show part of a clip, from the timeline."""
        self.reset_preview()
        self.result = path
        try:
            (width, height), self.pictures, _ = index_video(path)
        except (OSError, ValueError, struct.error):
            self.caption.setText(tr("미리보기를 열 수 없습니다."))
            return
        self.play.setEnabled(True)
        self.caption.setText(
            f"{width} × {height}  ·  " + tr("타임라인 조각 · {0}~{1} 프레임", start + 1, end)
        )
        self.seek.setEnabled(True)
        self.toggle.setEnabled(True)
        self.go_on.show()
        self.seek.setRange(start, end - 1)
        self.seek.setValue(start)
        self.show_frame()

    def delete_current(self):
        if self.result:
            self.delete_clip(Path(self.result))

    def delete_clip(self, path):
        """Move a video to the recycle bin, and take it out of the app's lists."""
        path = Path(path)
        if self.process is not None and path == getattr(self, "output", None):
            return False
        cuts = [c for c in (self.editor.clips if self.editor else []) if c.get("path") == str(path)]
        if cuts:
            answer = QMessageBox.question(
                self,
                tr("영상 삭제"),
                tr("이 영상은 컷 편집에 {0}개 쓰이고 있습니다. 컷에서도 빼고 휴지통으로 옮길까요?", len(cuts)),
                QMessageBox.Yes | QMessageBox.Cancel,
                QMessageBox.Cancel,
            )
            if answer != QMessageBox.Yes:
                return False
        self.pause()
        self.timeline.stop()
        if self.editor:  # Its preview players must let go of the file first.
            self.editor.pause()
            self.editor.forget(path, cuts)
            self.editor.monitor.clear()
        gone = trash(path)
        if gone and film_note(path).is_file():
            QFile.moveToTrash(str(film_note(path)))
        if not gone:
            self.info.setText(tr("영상을 지우지 못했습니다. 다른 프로그램에서 열려 있는지 확인하세요."))
            self.reload_history()
            return False
        line = self.timeline
        if any(p["path"] == path for p in line.pieces):
            line.pieces = [p for p in line.pieces if p["path"] != path]
            line.show()
        if self.result == path:
            self.result = None
        self.reload_history()
        self.info.setText(tr("휴지통으로 옮겼습니다 · {0}", path.name))
        self.w.status.setText(self.info.text())
        return True

    def image_source(self):
        return self.w.lastimg or self.w.preview or self.w.base

    def from_image(self):
        if not self.image_source():
            self.w.status.setText(
                tr("먼저 이미지를 만들거나 최근 이미지에서 선택하세요.")
            )
            return
        self.w.mode(2)
        self.use_current()

    def options(self):
        return self.profiles.get(self.model.currentText(), {})

    def open_editor(self):
        self.pause()
        self.timeline.stop()
        try:
            from video_editor import Editor
            if self.editor is None:
                self.editor = Editor(self)
                self.workspace.addWidget(self.editor)
                self.sidebar.addWidget(self.editor.media_panel)
            self.editor.mount()
            self.sidebar.setCurrentWidget(self.editor.media_panel)
            self.workspace.setCurrentWidget(self.editor)
            self.editor.recent()
            self.editor.update_time(True)
            self.prompt.setFocus()
        except (ImportError, OSError, ValueError) as err:
            self.show_generator()
            self.info.setText(tr("편집 도구를 불러오지 못했습니다 · {0}", err))

    def show_generator(self):
        if self.editor:
            self.export_button.show()
            self.caption.show()
            self.gen_top.addWidget(self.gen_stage,1)
            self.gen_top.addWidget(self.gen_scroll)
            self.gen_body.addWidget(self.gen_composer)
            for widget in (self.gen_stage,self.gen_scroll,self.gen_composer):
                widget.show()
        self.workspace.setCurrentWidget(self.generator)
        self.sidebar.setCurrentWidget(self.recentPanel)
        self.prompt.setFocus()

    def workbench(self):
        from local_workbench import Workbench

        if self.w.busy or self.w.waiting:
            self.info.setText(tr("현재 작업을 마친 후 엔진 도구를 열어 주세요."))
            return
        Workbench(self).exec()
        self.reload_history()

    def pick_refs(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, tr("참조 이미지 선택"), "", "Images (*.jpg *.png *.jpeg *.webp *.bmp)"
        )
        if not paths:
            return
        self.profiles.setdefault(self.model.currentText(), {})["ref-image"] = paths[:6]
        if self.source is not None:
            self.attach(None)  # The engine takes one or the other.
            self.info.setText(tr("참조 이미지를 쓰려고 첫 이미지를 뺐습니다."))
        self.summary()

    def pick_ref_videos(self):
        from PySide6.QtGui import QGuiApplication
        from video_local import ref_options

        paths, _ = QFileDialog.getOpenFileNames(
            self, tr("참조 영상 선택"), str(self.folder),
            tr("영상") + " (*.mp4 *.mov *.mkv *.avi *.webm *.webp *.gif *.m4v)",
        )  # fmt: skip
        if not paths:
            return
        self.info.setText(tr("참조 영상을 준비하는 중입니다…"))
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            found = ref_options(self.w.store.root, paths[:3], self.folder / "ref-videos")
        except (OSError, ValueError) as e:
            self.info.setText(str(e))
            return
        finally:
            QGuiApplication.restoreOverrideCursor()
        o = self.profiles.setdefault(self.model.currentText(), {})
        o.pop("ref-video-audio", None)
        o.update(found)
        if self.source is not None:
            self.attach(None)  # The engine takes one or the other.
        self.info.setText(
            tr("참조 영상 {0}개를 넣었습니다.", len(found["ref-video"]))
            + ("" if "ref-video-audio" in found else " " + tr("소리가 없는 영상이 있어 소리는 참조하지 않습니다."))
        )
        self.summary()

    def clear_ref_videos(self):
        o = self.profiles.get(self.model.currentText(), {})
        o.pop("ref-video", None)
        o.pop("ref-video-audio", None)
        self.summary()

    def clear_refs(self):
        self.profiles.get(self.model.currentText(), {}).pop("ref-image", None)
        self.summary()

    def save_wan_steps(self):
        from video_local import save_profile
        model = self.model.currentText()
        if is_wan(model):
            settings = {"steps": self.wanSteps.value()}
            self.profiles[model] = settings
            self.summary()
            try:
                save_profile(self.profile_path, model, settings)
            except OSError as error:
                self.info.setText(str(error))

    def configure_family(self):
        wan = is_wan(self.model.currentText())
        if wan != self.wanActive:
            self.wanActive = wan
            self.duration.clear()
            for frames in WAN_FRAMES if wan else FRAMES:
                self.duration.addItem(length_name(frames), frames)
            self.duration.setCurrentIndex(1 if wan else 0)
            self.audio.setVisible(not wan)
            self.refButton.setVisible(not wan)
            self.refVideoButton.setVisible(not wan)
            self.advancedButton.setVisible(not wan)
            self.workbenchButton.setVisible(not wan)
            self.wanSteps.setVisible(wan)
            self.firstTitle.setText(tr("시작 이미지 · 필수") if wan else tr("시작 이미지 · 선택"))
            self.firstHint.setText(tr("Wan 2.2 I2V · 첫 이미지에서 시작하는 무음 영상입니다.") if wan else
                                   tr("넣으면 이 이미지에서 영상이 시작됩니다. 없으면 설명만으로 만듭니다."))
        if wan:
            self.wanSteps.setValue(self.options().get("steps", 4))

    def summary(self):
        o = self.options()
        count = len(o.get("ref-image", []))
        self.refButton.setText(tr("참조 이미지 {0}장", count) if count else tr("참조 이미지 여러 장"))
        self.dropRefs.setVisible(bool(count))
        clips = len(o.get("ref-video", []))
        self.refVideoButton.setText(tr("참조 영상 {0}개", clips) if clips else tr("참조 영상"))
        self.dropRefVideos.setVisible(bool(clips))
        n = o.get("frames", 0)
        self.duration.setEnabled(not n)
        if self.wanActive:
            steps = self.wanSteps.value()
            self.detail.setText(f"High {steps//2} + Low {steps-steps//2} · Euler / Simple · CFG 1")
            return
        steps = o.get("steps", 8 if is_turbo(self.model.currentText()) else 20)
        parts = [
            tr("{0}단계", steps),
            o.get("sampling-method") or tr("자동"),
            o.get("scheduler") or tr("자동"),
        ]
        if n:
            parts.append(tr("{0}장 ({1}초)", aligned(n), f"{aligned(n) / 24:.2f}"))
        count = (
            1 + len([x for x in o.get("jobs", "").splitlines() if x.strip()])
        ) * o.get("repeat", 1)
        if count > 1:
            parts.append(tr("대기열 {0}개", count))
        if o.get("end"):
            parts.append(tr("끝 이미지"))
        if o.get("checkpoint"):
            parts.append(Path(o["checkpoint"]).name)
        self.detail.setText(" · ".join(parts))

    def open_gif(self):
        from gif_tools import open_gif_tool

        self.gifDialog = open_gif_tool(self.w)

    def missing(self):
        files = self.w.store.missing(self.model.currentText())
        if self.options().get("checkpoint"):
            from model_store import MODELS

            main = MODELS[self.model.currentText()]["files"][0]["dest"]
            return [x for x in files if x["dest"] != main]
        return files

    def refresh(self):
        self.configure_family()
        self.summary()
        if self.process is not None:
            return
        from image_picker import recent_images

        self.current.setVisible(self.image_source() is not None or bool(recent_images(self.w)))
        self.update_preview()
        self.play.setEnabled(bool(self.result and self.result.is_file()))
        missing = self.missing()
        from model_store import offered

        self.start.setText(
            (tr("모델 받기") if offered(self.model.currentText()) else tr("받을 수 없는 모델"))
            if missing
            else tr("영상 만들기")
        )
        self.start.setShortcut("Ctrl+Return")  # Qt drops it when the text changes.
        if missing:
            self.info.setText(
                tr("필요한 파일 · {0:.1f} GB", sum(f["size"] for f in missing) / 1e9)
            )
        else:
            self.info.setText(tr("이 PC에서 만듭니다  ·  Ctrl + Enter"))

    def pick(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("이미지 열기"), "", "Images (*.jpg *.png *.jpeg *.webp *.bmp)"
        )
        if path:
            self.attach(path)

    def use_frame(self):
        """Go on from the frame in view."""
        if self.process is not None or not self.pictures:
            return
        try:
            picture = read_frame(self.result, self.pictures[self.seek.value()])
        except (OSError, ValueError):
            self.info.setText(tr("미리보기를 열 수 없습니다."))
            return
        self.attach(picture)
        self.info.setText(
            tr("고른 장면을 첫 이미지로 넣었습니다. 이어질 움직임을 적으세요.")
        )
        self.prompt.setFocus()

    def use_current(self):
        self.attach(self.image_source())

    def choose_studio_image(self):
        """Show the studio's images to pick the first one from."""
        from image_picker import pick_image, recent_images

        if not recent_images(self.w):
            self.use_current()  # Only an unsaved image, if any.
            return
        path = pick_image(self, self.w, tr("첫 이미지로 쓸 이미지"))
        if path:
            self.attach(str(path))

    def attach(self, source):
        try:
            self.source = read_image(source, 2048) if source is not None else None
        except (ValueError, OSError) as exc:
            self.info.setText(str(exc))
            return
        if self.source is not None:
            self.history.setCurrentRow(-1)
            self.result = None
            self.reset_preview()
        elif self.result is None:
            self.reset_preview()
            if self.history.count():
                self.history.setCurrentRow(0)
        self.update_preview()
        if self.editor and self.source is not None:
            self.editor.more.setChecked(False)
            self.editor.source_view(True)

    def apply_ratio(self, i):
        if i:
            self.resolution.setCurrentIndex((0, 0, 1, 2, 5, 3)[i])

    def match_preset(self):
        """Show the preset the size is, or 직접 입력."""
        size = self.requested_size()
        at = 0
        for i, k in enumerate((0, 0, 1, 2, 5, 3)):
            if i and size == SIZES[k]:
                at = i
        self.preset.setCurrentIndex(at)

    def toggle_more(self):
        on = self.more.isHidden()
        self.more.setVisible(on)
        self.moreButton.setText(tr("고급 설정") + ("  ▾" if on else "  ▸"))

    def requested_size(self):
        match = re.fullmatch(
            r"\s*(\d{1,4})\s*[xX×*]\s*(\d{1,4})\s*", self.resolution.currentText()
        )
        if match:
            w, h = map(int, match.groups())
            if min(w, h) >= 64 and max(w, h) <= 4096:
                return w, h
        return None

    def add_model(self):
        """Use a MiniMax H3 finetune or merge as its own video model."""
        from PySide6.QtWidgets import QFileDialog, QMessageBox
        from model_store import inspect_h3

        path, _ = QFileDialog.getOpenFileName(
            self, tr("영상 모델 추가"), "", tr("영상 모델 (*.safetensors *.gguf)")
        )
        if not path:
            return
        try:
            if Path(path).suffix.lower() == ".gguf":
                from library import inspect_model
                info = inspect_model(Path(path), self.w.store.root)
                if info["kind"] != "video":
                    raise ValueError(tr("영상용 GGUF 파일을 선택하세요."))
            else:
                info = inspect_h3(path)
            self.register_video(path, info, self)
        except (OSError, ValueError, struct.error) as e:
            QMessageBox.warning(self, tr("영상 모델 추가"), str(e) or tr("MiniMax H3 영상 모델 파일이 아닙니다."))

    def register_video(self, path, info, parent):
        if info.get("family") == "wan":
            from model_store import MODELS, add_wan
            from PySide6.QtWidgets import QInputDialog

            selected = Path(path).resolve()
            for name, entry in MODELS.items():
                if is_wan(name) and any(Path(f["dest"]) == selected for f in entry["files"][:2]):
                    if not self.w.store.missing(name):
                        self.model.setCurrentText(name)
                        return True
            high, low = (None, selected) if "low" in selected.stem.lower() else (selected, None)
            folder = self.w.store.root / "Image"
            def pick(title, base, pattern):
                return QFileDialog.getOpenFileName(parent, title, str(base), pattern)[0]

            if high is None:
                high = pick(tr("Wan 2.2 I2V · High 선택"), selected.parent, "GGUF (*.gguf)")
            else:
                low = pick(tr("Wan 2.2 I2V · Low 선택"), selected.parent, "GGUF (*.gguf)")
            if not high or not low:
                return False
            encoder = pick(tr("UMT5-XXL 선택"), folder / "wan22", "Model (*.gguf *.safetensors)")
            if not encoder:
                return False
            vae = pick(tr("Wan 2.1 VAE 선택"), folder / "krea2", "VAE (*.safetensors)")
            if not vae:
                return False
            name, ok = QInputDialog.getText(parent, "Wan 2.2 I2V", tr("표시 이름"), text=selected.stem[:60])
            if not ok or not name.strip():
                return False
            name = name.strip()
            if self.w.model.findText(name) >= 0 or self.w.artModel.findText(name) >= 0:
                raise ValueError(tr("같은 이름의 모델이 있습니다. 다른 이름을 쓰세요."))
            add_wan(name, high, low, encoder, vae)
            self.model.addItem(name)
            self.model.setCurrentText(name)
            return True
        return self.register_h3(path, info, parent)

    def register_h3(self, path, info, parent):
        """One registration path for the model manager and Video Studio."""
        from PySide6.QtWidgets import QInputDialog, QMessageBox
        from model_store import MODELS, add_video

        path = Path(path).resolve(strict=True)
        for existing, item in MODELS.items():
            if item.get("kind") == "video" and (self.w.store.root / item["files"][0]["dest"]).resolve() == path:
                QMessageBox.information(parent, tr("영상 모델 추가"), tr("이미 등록한 파일입니다."))
                return False
        family = "MiniMax H3 · Ref2VA" if info["ref2va"] else "MiniMax H3"
        name, ok = QInputDialog.getText(parent, tr("영상 모델 추가") + " · " + family,
                                       tr("표시 이름"), text=path.stem[:60])
        name = name.strip()
        if not ok or not name:
            return False
        if name in MODELS or self.w.model.findText(name) >= 0 or self.w.artModel.findText(name) >= 0:
            QMessageBox.information(parent, tr("영상 모델 추가"), tr("같은 이름의 모델이 있습니다. 다른 이름을 쓰세요."))
            return False
        add_video(path, name, info["turbo"], ref2va=info["ref2va"])
        self.model.addItem(name)
        if self.process is None:
            self.model.setCurrentText(name)
        self.info.setText(
            tr("{0}을(를) 추가했습니다 · {1}단계 · H3 인코더와 VAE를 함께 씁니다.", name, 8 if info["turbo"] else 20)
        )
        return True

    def swap_size(self):
        size = self.requested_size()
        if size:
            self.resolution.setCurrentText(f"{size[1]} × {size[0]}")

    def update_preview(self):
        self.match_preset()
        size = self.requested_size()
        self.swap.setEnabled(bool(size))
        if not size:
            self.size_hint.show()
            self.size_hint.setText(tr("64~4096 px · 예시 640 x 360"))
            return
        w, h = size
        width, height = engine_size(size)
        hint = f"{width} × {height}"
        if size != (width, height):
            hint = tr("{0} 생성 후 중앙 자르기", hint)
        if width * height > 864 * 480:
            hint += tr("   ·   고부하")
        self.size_hint.setText(hint)
        self.size_hint.setVisible(size != (width, height) or width * height > 864 * 480)
        self.clear.setVisible(self.source is not None)
        self.clear.setEnabled(self.source is not None)
        self.preview.setVisible(self.source is not None)
        if self.source is None:
            self.preview.setText(tr("첫 이미지 · 선택"))
            return
        self.initial = fill_frame(self.source, (width, height))
        self.crop = self.initial.copy((width - w) // 2, (height - h) // 2, w, h)
        self.preview.setPixmap(
            QPixmap.fromImage(self.crop).scaled(
                self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
            )
        )

        if self.result is None:
            self.show_frame()

    def open_path(self, path):
        if not path.exists() or not QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(path))
        ):
            self.info.setText(tr("파일을 열 수 없습니다. {0}", path))

    def browse(self):
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            self.open_path(self.folder)
        except OSError as exc:
            self.info.setText(str(exc))

    def run(self):
        model = self.model.currentText()
        store = self.w.store
        if self.process is not None:
            return
        if self.missing() and is_wan(model):
            self.info.setText(tr("Wan 파일 확인 · ") + ", ".join(Path(f["dest"]).name for f in self.missing()))
            return
        if self.missing():
            from model_store import offered

            if not offered(model):
                self.info.setText(tr("이 모델은 자동으로 받을 수 없습니다. 다른 모델을 고르세요."))
                return
            store.show(3)
            action = store.dialog.rows[model]["action"]
            store.dialog.findChild(QScrollArea).ensureWidgetVisible(action)
            action.setFocus()
            return
        prompt = self.prompt.toPlainText().strip()
        if not prompt:
            self.info.setText(tr("장면 설명을 입력하세요."))
            self.prompt.setFocus()
            return
        exe = store.root / "Image/sd-cli.exe"
        if not exe.is_file():
            self.info.setText(tr("영상 엔진이 없습니다. {0}", exe))
            return
        if self.w.busy or self.w.waiting:
            self.info.setText(tr("현재 작업이 끝나면 영상을 만들 수 있습니다."))
            return
        if is_wan(model) and self.source is None:
            self.info.setText(tr("Wan 2.2 I2V · 먼저 시작 이미지를 선택하세요."))
            return
        self.settings = {"steps": self.wanSteps.value()} if is_wan(model) else self.options().copy()
        self.with_audio = not is_wan(model) and self.audio.isChecked()
        try:
            self.queue = plan(prompt, self.settings)
            if self.settings.get("join") and len(self.queue) > 1:
                ffmpeg(store.root)
        except ValueError as exc:
            self.info.setText(str(exc))
            return
        if (
            self.settings.get("chain")
            and len(self.queue) > 1
            and any(
                self.settings.get(k)
                for k in ("ref-image", "ref-video", "ref-audio", "ref-video-audio")
            )
        ):
            self.info.setText(
                tr("연속 생성은 첫 프레임 모드입니다. 참조 파일을 비우거나 연속 생성을 꺼 주세요.")
            )
            self.queue.clear()
            return
        self.clips = []
        self.job_count = len(self.queue)
        self.next_job()

    def next_job(self):
        store = self.w.store
        model = self.model.currentText()
        exe = store.root / "Image/sd-cli.exe"
        prompt = self.queue.pop(0)
        self.described = prompt
        self.number = self.seed.value()
        if self.number >= 0:
            self.number = (self.number + len(self.clips)) % 2147483648
        if self.number < 0:
            self.number = secrets.randbelow(2147483647)
        self.dimensions = self.requested_size()
        if not self.dimensions:
            self.info.setText(tr("64~4096 px · 예시 640 x 360"))
            self.resolution.setFocus()
            return
        n = self.settings.get("frames", 0)
        self.frames = aligned(n) if n else self.duration.currentData()
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            self.temp = TemporaryDirectory(dir=self.folder)
            target = Path(self.temp.name)
            initial = None
            image = self.initial if self.source is not None else None
            if self.settings.get("chain") and self.clips:
                image = fill_frame(
                    frame_image(self.clips[-1], "last"), engine_size(self.dimensions)
                )
            if image is not None:
                initial = target / "first.png"
                if not image.save(str(initial)):
                    self.temp.cleanup()
                    self.info.setText(tr("첫 이미지를 저장할 수 없습니다."))
                    return
            self.output = target / "clip.avi"
        except (ValueError, OSError) as exc:
            if getattr(self, "temp", None):
                self.temp.cleanup()
            self.info.setText(str(exc) or tr("첫 이미지 준비 실패"))
            self.queue.clear()
            return
        args = arguments(
            store.root,
            model,
            prompt,
            engine_size(self.dimensions),
            self.frames,
            self.number,
            self.output,
            initial,
            self.with_audio,
        )
        try:
            args = modify(
                args, store.root, model, self.settings, target, self.dimensions
            )
        except (ValueError, OSError) as exc:
            self.temp.cleanup()
            self.queue.clear()
            self.info.setText(str(exc))
            return
        self.preview_time = None
        if self.w.server or self.w.painter.running():
            self.w.release()
        self.w.toVideo.setEnabled(False)
        self.w.go.setEnabled(False)
        self.w.videoButton.setText(tr("  영상 생성 중"))
        self.prompt.setReadOnly(True)
        self.pause()
        self.controls.setEnabled(False)
        self.export_button.setEnabled(False)
        self.start.hide()
        self.stop.setEnabled(True)
        self.stop.show()
        self.cancelled = False
        self.log = bytearray()
        self.step = ""
        self.since = time.monotonic()
        self.tick()
        self.timer.start(1000)
        if self.editor:
            self.editor.more.setChecked(False)
            self.editor.source_view(True)
        proc = self.process = QProcess(self)
        proc.setWorkingDirectory(str(exe.parent))
        proc.setProcessChannelMode(QProcess.MergedChannels)
        proc.readyReadStandardOutput.connect(self.read)
        proc.finished.connect(self.finish)
        proc.errorOccurred.connect(self.error)
        proc.start(str(exe), args)
        self.w.task_controls()

    def tick(self):
        if self.settings.get("preview"):
            path = self.output.with_name("preview.avi")
            try:
                stamp = path.stat().st_mtime_ns
                if stamp != self.preview_time:
                    pictures = index_video(path)[1]
                    pix = read_frame(path, pictures[len(pictures) // 2])
                    self.canvas.setPixmap(
                        pix.scaled(
                            self.canvas.size(),
                            Qt.KeepAspectRatio,
                            Qt.SmoothTransformation,
                        )
                    )
                    self.preview_time = stamp
            except (OSError, ValueError, struct.error):
                pass
        self.info.setText(
            (f"[{len(self.clips) + 1}/{self.job_count}] " if self.job_count > 1 else "")
            + tr(
                "영상 생성 중 · {0}초 · 시드 {1}",
                int(time.monotonic() - self.since),
                self.number,
            )
            + self.step
        )

        self.w.status.setText(self.info.text())
        self.w.task_controls()

    def read(self):
        self.log.extend(self.process.readAllStandardOutput().data())
        del self.log[:-8192]
        progress = re.findall(rb"\|\s*(\d+)/(\d+)\s*-", self.log)
        if progress:
            n, total = progress[-1]
            self.step = f"  ·  {int(n)}/{int(total)}"

    def error(self, error):
        if error == QProcess.FailedToStart:
            self.log.extend(self.process.errorString().encode())
            self.finish(-1)

    def finish(self, code, status=QProcess.NormalExit):
        self.timer.stop()
        self.read()
        native = engine_size(self.dimensions)
        if (
            not self.cancelled
            and code == 0
            and status == QProcess.NormalExit
            and native != self.dimensions
            and valid_video(self.output, native, self.frames, self.with_audio)
        ):
            self.info.setText(tr("영상 크기를 맞추는 중"))
            self.cropped = self.output.with_name("cropped.avi")
            self.writer = crop_video(self.output, self.cropped, self.dimensions)
            self.crop_next()
            return
        self.complete(code, status)

    def crop_next(self):
        if self.cancelled:
            self.writer.close()
            self.complete(-1)
            return
        try:
            next(self.writer)
        except StopIteration:
            self.output = self.cropped
            self.complete(0)
        except (ValueError, OSError, struct.error) as exc:
            self.log.extend(str(exc).encode())
            self.complete(-1)
        else:
            QTimer.singleShot(0, self, self.crop_next)

    def complete(self, code, status=QProcess.NormalExit):
        self.process.deleteLater()
        self.process = None
        self.stop.hide()
        self.start.show()
        self.controls.setEnabled(True)
        self.export_button.setEnabled(True)
        self.prompt.setReadOnly(False)
        self.w.go.setEnabled(True)
        self.w.videoButton.setText(tr("  영상 스튜디오"))
        saved = False
        self.w.toVideo.setEnabled(True)
        try:
            if self.cancelled:
                self.info.setText(tr("영상 생성을 중지했습니다."))
            elif (
                code == 0
                and status == QProcess.NormalExit
                and valid_video(
                    self.output, self.dimensions, self.frames, self.with_audio
                )
            ):
                dest = clip_name(self.folder, self.model.currentText(), self.number)
                self.output.rename(dest)
                save_film_note(
                    dest, prompt=self.described, model=self.model.currentText(), seed=self.number,
                    size=f"{self.dimensions[0]} × {self.dimensions[1]}",
                )
                saved = True
                self.result = dest
                self.w.result_ready(dest)
                self.reload_history()
                self.info.setText(tr("저장 완료 · {0}", dest.name))
            else:
                self.info.setText(
                    tr("영상을 저장하지 못했습니다. 해상도와 길이를 줄여 보세요.")
                )
                box = QMessageBox(
                    QMessageBox.Warning,
                    self.windowTitle(),
                    self.info.text(),
                    parent=self,
                )
                box.setDetailedText(self.log.decode("utf8", "replace") or str(code))
                box.exec()
        except OSError as exc:
            self.info.setText(str(exc))
        finally:
            self.w.status.setText(self.info.text())
            self.w.task_controls()
            self.temp.cleanup()
        if not saved or self.cancelled:
            self.queue.clear()
            self.show_frame()
            return
        self.clips.append(dest)
        if self.queue:
            self.next_job()
        elif self.settings.get("join") and len(self.clips) > 1:
            try:
                export(
                    self,
                    self.clips,
                    dict(fmt="mp4", fps=24, method="motion", scale=1, quality=18),
                )
            except (ValueError, OSError) as exc:
                self.info.setText(str(exc))

    def cancel(self):
        self.cancelled = True
        self.stop.setEnabled(False)
        self.process.kill()
