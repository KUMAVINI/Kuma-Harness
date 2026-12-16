"""Videos to GIFs and GIFs to videos, with the local ffmpeg. Results go to a GIF
folder next to the videos and never replace a file that is already there."""

import time
from pathlib import Path

from PySide6.QtCore import QProcess, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QSizePolicy,
    QVBoxLayout,
)

from interface import Combo, btn, frame, label
from lang import tr

VIDEOS = "*.mp4 *.webm *.mov *.mkv *.avi *.m4v"
GIF_RATES = (8, 10, 12, 15, 20, 24)
WIDTHS = (240, 320, 480, 640, 800, 0)  # 0 keeps the size.
LOOPS = (1, 2, 3, 5, 10)
PALETTE = (
    "split[a][b];[a]palettegen=stats_mode=diff[p];"
    "[b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle"
)


def gif_filter(fps, width):
    """Frames per second, size, then a palette made for this clip."""
    size = f"scale='min(iw,{width})':-2:flags=lanczos," if width else ""
    return f"fps={fps},{size}{PALETTE}"


def to_gif(ff, src, dest, fps=12, width=480, start=0.0, length=0.0):
    """The ffmpeg command for a looping GIF from part or all of a video."""
    cmd = [str(ff), "-hide_banner", "-nostdin", "-loglevel", "error", "-n"]
    if start:
        cmd += ["-ss", f"{start:g}"]
    if length:
        cmd += ["-t", f"{length:g}"]
    return cmd + ["-i", str(src), "-vf", gif_filter(fps, width), "-loop", "0", str(dest)]


def from_gif(ff, src, dest, loops=1):
    """The ffmpeg command for an MP4 or WebM of a GIF, played loops times."""
    cmd = [str(ff), "-hide_banner", "-nostdin", "-loglevel", "error", "-n"]
    if loops > 1:
        cmd += ["-stream_loop", str(loops - 1)]
    cmd += ["-i", str(src), "-an", "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2"]
    if Path(dest).suffix == ".webm":
        cmd += ["-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "30"]
    else:
        codec = "mpeg4" if Path(ff).parent.name == "Virtual Desktop Streamer" else "libx264"
        cmd += ["-c:v", codec, "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
        cmd += ["-crf", "20"] if codec == "libx264" else ["-q:v", "3"]
    return cmd + [str(dest)]


def free_name(folder, stem, suffix):
    """A new file name in folder: stem, then stem-2, stem-3 and so on."""
    folder.mkdir(parents=True, exist_ok=True)
    dest, n = folder / f"{stem}{suffix}", 2
    while dest.exists():
        dest, n = folder / f"{stem}-{n}{suffix}", n + 1
    return dest


def megabytes(path):
    return f"{path.stat().st_size / 1e6:.1f} MB"


class GifDialog(QDialog):
    """Two small conversions in one window."""

    def __init__(self, w, mode="gif", path=None):
        super().__init__(w)
        self.w = w
        self.process = None
        self.made = None
        self.paths = {"gif": None, "video": None}
        self.setWindowTitle(tr("GIF 변환"))
        self.setMinimumWidth(460)
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 18, 18, 18)
        v.setSpacing(10)

        tabs = QHBoxLayout()
        self.toGif = btn(tr("영상 → GIF"), lambda: self.set_mode("gif"), kind="soft")
        self.toVideo = btn(tr("GIF → 영상"), lambda: self.set_mode("video"), kind="soft")
        for b in (self.toGif, self.toVideo):
            b.setCheckable(True)
            b.setStyleSheet(
                "QPushButton:checked{background:#4c3a2c;border:1px solid #e0a774;color:#ffd9b5;font-weight:700}"
            )
            b.setAutoDefault(False)
            tabs.addWidget(b, 1)
        v.addLayout(tabs)

        box, inner = frame("settings", 14, 8)
        row = QHBoxLayout()
        self.name = label("")
        self.name.setWordWrap(True)
        self.name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row.addWidget(self.name, 1)
        self.pickButton = btn(tr("파일 선택"), self.pick, "folder", "soft")
        self.pickButton.setAutoDefault(False)
        row.addWidget(self.pickButton)
        inner.addLayout(row)

        self.gifOptions = QHBoxLayout()
        self.rate = Combo()
        for x in GIF_RATES:
            self.rate.addItem(tr("{0} FPS", x), x)
        self.rate.setCurrentIndex(GIF_RATES.index(12))
        self.width = Combo()
        for x in WIDTHS:
            self.width.addItem(tr("가로 {0}px", x) if x else tr("원래 크기"), x)
        self.width.setCurrentIndex(WIDTHS.index(480))
        self.part = Combo()
        for text, seconds in ((tr("전체"), 0), (tr("앞 3초"), 3), (tr("앞 5초"), 5), (tr("앞 10초"), 10)):
            self.part.addItem(text, seconds)
        self.videoOptions = QHBoxLayout()
        self.format = Combo()
        self.format.addItem("MP4", ".mp4")
        self.format.addItem("WebM", ".webm")
        self.loops = Combo()
        for x in LOOPS:
            self.loops.addItem(tr("{0}번 재생", x), x)
        for layout, widgets in (
            (self.gifOptions, (self.rate, self.width, self.part)),
            (self.videoOptions, (self.format, self.loops)),
        ):
            for x in widgets:
                x.setSizeAdjustPolicy(Combo.AdjustToMinimumContentsLengthWithIcon)
                layout.addWidget(x, 1)
            inner.addLayout(layout)
        self.tip = label("")
        self.tip.setWordWrap(True)
        inner.addWidget(self.tip)
        v.addWidget(box)

        self.note = label("")
        self.note.setWordWrap(True)
        v.addWidget(self.note)
        row = QHBoxLayout()
        self.openButton = btn(tr("결과 열기"), self.open_made, "arrow", "soft")
        self.folderButton = btn(tr("폴더 열기"), self.open_folder, "folder", "soft")
        self.stopButton = btn(tr("중지"), self.stop, "stop", "soft")
        self.go = btn(tr("변환"), self.start, "send", "primary", "#2c1d16")
        for b in (self.openButton, self.folderButton, self.stopButton):
            b.setAutoDefault(False)
            row.addWidget(b)
        row.addStretch()
        row.addWidget(self.go)
        v.addLayout(row)

        current = getattr(getattr(w, "videos", None), "result", None)
        if current and Path(current).is_file():
            self.paths["gif"] = Path(current)
        if path:
            self.paths["video" if Path(path).suffix.lower() == ".gif" else "gif"] = Path(path)
        self.set_mode(mode)

    def folder(self):
        return Path(self.w.videos.folder) / "GIF"

    def set_mode(self, mode):
        self.mode = mode
        gif = mode == "gif"
        self.toGif.setChecked(gif)
        self.toVideo.setChecked(not gif)
        for layout, shown in ((self.gifOptions, gif), (self.videoOptions, not gif)):
            for i in range(layout.count()):
                layout.itemAt(i).widget().setVisible(shown)
        self.tip.setText(
            tr("작게 만들수록 파일이 가볍습니다. 소리는 빠집니다.")
            if gif
            else tr("GIF의 움직임을 그대로 영상으로 바꿉니다. 여러 번 재생하면 그만큼 길어집니다.")
        )
        self.made = None
        self.note.setText("")
        self.refresh()

    def refresh(self):
        path, busy = self.paths[self.mode], self.process is not None
        self.name.setText(
            path.name if path else tr("변환할 영상을 고르세요.") if self.mode == "gif" else tr("변환할 GIF를 고르세요.")
        )
        self.name.setToolTip(str(path or ""))
        self.go.setEnabled(bool(path) and not busy)
        self.go.setVisible(not busy)
        self.stopButton.setVisible(busy)
        self.pickButton.setEnabled(not busy)
        self.toGif.setEnabled(not busy)
        self.toVideo.setEnabled(not busy)
        self.openButton.setVisible(bool(self.made) and not busy)
        self.folderButton.setVisible(bool(self.made) and not busy)

    def pick(self):
        start = str(self.paths[self.mode] or self.w.videos.folder)
        kinds = f"{tr('영상')} ({VIDEOS})" if self.mode == "gif" else "GIF (*.gif)"
        path, _ = QFileDialog.getOpenFileName(self, tr("파일 선택"), start, kinds)
        if path:
            self.paths[self.mode] = Path(path)
            self.made = None
            self.note.setText("")
            self.refresh()

    def command(self):
        from video_local import ffmpeg

        src = self.paths[self.mode]
        ff = ffmpeg(self.w.store.root)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        if self.mode == "gif":
            dest = free_name(self.folder(), f"{src.stem}-{stamp}", ".gif")
            cmd = to_gif(
                ff, src, dest, self.rate.currentData(), self.width.currentData(),
                length=self.part.currentData(),
            )  # fmt: skip
        else:
            dest = free_name(self.folder(), f"{src.stem}-{stamp}", self.format.currentData())
            cmd = from_gif(ff, src, dest, self.loops.currentData())
        return cmd, dest

    def start(self):
        src = self.paths[self.mode]
        if not src or not src.is_file():
            self.note.setText(tr("파일을 찾을 수 없습니다. 다시 고르세요."))
            return
        try:
            cmd, self.dest = self.command()
        except (OSError, ValueError) as e:
            self.note.setText(str(e))
            return
        self.made = None
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.MergedChannels)
        self.process.finished.connect(self.ended)
        self.process.errorOccurred.connect(self.failed_to_start)
        self.process.start(cmd[0], cmd[1:])
        self.note.setText(tr("변환 중…"))
        self.refresh()

    def failed_to_start(self, error):
        if error == QProcess.FailedToStart and self.process is not None:
            self.ended(-1)

    def ended(self, code, _status=None):
        if self.process is None:
            return
        process, self.process = self.process, None
        error = bytes(process.readAll()).decode("utf8", "replace").strip()
        done = code == 0 and self.dest.is_file() and self.dest.stat().st_size > 0
        if done:
            self.made = self.dest
            self.note.setText(tr("다 만들었습니다 · {0} · {1}", self.dest.name, megabytes(self.dest)))
        else:
            if self.dest.exists():
                self.dest.unlink()  # Only the unfinished file this run made.
            self.note.setText(
                tr("중지했습니다.") if self.stopped else tr("변환하지 못했습니다. {0}", error[-300:])
            )
        self.stopped = False
        self.refresh()

    stopped = False

    def stop(self):
        if self.process is not None:
            self.stopped = True
            self.process.kill()

    def open_made(self):
        if self.made and self.made.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.made)))

    def open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder())))

    def done(self, result):
        self.stop()
        if self.process is not None:
            self.process.waitForFinished(3000)
        super().done(result)


def open_gif_tool(w, mode="gif", path=None):
    dialog = GifDialog(w, mode, path)
    dialog.open()
    return dialog
