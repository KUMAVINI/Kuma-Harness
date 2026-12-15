"""A simple timeline for the video studio: put clips in order, trim them,
split them, play them through and save them as one video.

Pieces are frame ranges of the AVIs sd-cli writes. Each picture is its own
JPEG with its sound right after it, so cutting needs no new encoding.
"""

import itertools
import json
import struct
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
)

from interface import btn, frame, label
from lang import tr
from video import index_video, join_videos

FPS = 24
KEYS = itertools.count(1)  # Tells pieces apart while they are moved.


def cut_video(source, dest, start, end):
    """Frames start to end (not included) of an AVI, with their sound."""
    with source.open("rb") as src:
        head = bytearray(src.read(65536))
        movi = head.index(b"movi")
        head = head[: movi + 4]
        src.seek(movi + 4)
        length = source.stat().st_size
        kept, at, sound = [], -1, 0
        while src.tell() < length:
            kind, n = struct.unpack("<4sI", src.read(8))
            if kind == b"idx1":
                break
            data = src.read(n)
            src.seek(n % 2, 1)
            if kind == b"00dc":
                at += 1
            if kind in (b"00dc", b"01wb") and start <= at < end:
                kept.append((kind, data))
                sound += len(data) if kind == b"01wb" else 0
    frames = sum(kind == b"00dc" for kind, _ in kept)
    if not frames:
        raise ValueError(tr("남은 장면이 없습니다."))
    struct.pack_into("<I", head, head.index(b"avih") + 8 + 16, frames)
    spot = head.find(b"strh")
    while spot != -1:
        kind = bytes(head[spot + 8 : spot + 12])
        if kind == b"vids":
            struct.pack_into("<I", head, spot + 8 + 32, frames)
        elif kind == b"auds":
            scale = struct.unpack_from("<I", head, spot + 8 + 20)[0] or 1
            struct.pack_into("<I", head, spot + 8 + 32, sound // scale)
        spot = head.find(b"strh", spot + 1)
    dmlh = head.find(b"dmlh")
    if dmlh != -1:
        struct.pack_into("<I", head, dmlh + 8, frames)
    with dest.open("wb") as out:
        out.write(head)
        index = bytearray()
        for kind, data in kept:
            index += struct.pack("<4sIII", kind, 16, out.tell() - movi, len(data))
            out.write(struct.pack("<4sI", kind, len(data)) + data + bytes(len(data) % 2))
        last = out.tell()
        out.write(struct.pack("<4sI", b"idx1", len(index)) + index)
        size = out.tell()
        out.seek(4)
        out.write(struct.pack("<I", size - 8))
        out.seek(movi - 4)
        out.write(struct.pack("<I", last - movi))
    return dest


def seconds(frames):
    return f"{frames / FPS:.1f}" + tr("초")


class Timeline:
    """The strip of pieces under the preview, and the buttons that work on it."""

    def __init__(self, page):
        self.page = page
        self.path = page.folder / "timeline.json"
        self.pieces = []  # dict(path, start, end, count): frames start..end-1.
        self.playing = []  # (piece index, frame) still to show.
        self.box, v = frame("settings", 10, 5)
        top = QHBoxLayout()
        top.addWidget(label(tr("타임라인"), "cardtitle"))
        self.total = label("")
        top.addWidget(self.total)
        self.empty = label(tr("최근 영상을 고르고 '고른 영상 넣기'를 누르세요. 카드를 끌어 순서를 바꿉니다."))
        self.empty.setWordWrap(True)
        top.addWidget(self.empty, 1)
        top.addStretch()
        self.add_button = btn(tr("고른 영상 넣기"), self.add_current, "plus", "soft")
        self.add_button.setToolTip(tr("최근 영상에서 고른 영상을 끝에 넣습니다."))
        top.addWidget(self.add_button)
        self.play_button = btn(tr("전체 재생"), self.play_all, "video", "soft")
        top.addWidget(self.play_button)
        self.save_button = btn(tr("영상 하나로 저장"), self.save_all, "save", "soft", "#72d9b5")
        self.save_button.setToolTip(tr("자른 부분을 빼고 순서대로 이어 새 영상으로 저장합니다."))
        top.addWidget(self.save_button)
        v.addLayout(top)
        self.strip = QListWidget()
        self.strip.setFlow(QListWidget.LeftToRight)
        self.strip.setWrapping(False)
        self.strip.setViewMode(QListWidget.IconMode)
        self.strip.setMovement(QListWidget.Snap)
        self.strip.setDragDropMode(QAbstractItemView.InternalMove)
        self.strip.setDefaultDropAction(Qt.MoveAction)
        self.strip.setIconSize(QSize(96, 54))
        self.strip.setGridSize(QSize(108, 80))
        self.strip.setFixedHeight(88)
        self.strip.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.strip.setAccessibleName(tr("타임라인"))
        self.strip.currentRowChanged.connect(self.pick)
        self.strip.model().rowsMoved.connect(self.moved)
        v.addWidget(self.strip)
        tools = QHBoxLayout()
        tools.setSpacing(6)
        self.edits = []
        for text, act, tip in (
            (tr("여기서 시작"), self.trim_start, tr("막대 위치 앞부분을 잘라 냅니다.")),
            (tr("여기서 끝"), self.trim_end, tr("막대 위치 뒷부분을 잘라 냅니다.")),
            (tr("둘로 나누기"), self.split, tr("막대 위치에서 두 조각으로 나눕니다.")),
            (tr("자른 것 되돌리기"), self.reset, tr("이 조각을 원래 길이로 되돌립니다.")),
            (tr("빼기"), self.remove, tr("타임라인에서 뺍니다. 원본 파일은 그대로 둡니다.")),
        ):
            b = btn(text, act, kind="soft")
            b.setToolTip(tip)
            b.setAutoDefault(False)
            tools.addWidget(b)
            self.edits.append(b)
        v.addLayout(tools)
        self.clock = QTimer(page)
        self.clock.setTimerType(Qt.PreciseTimer)
        self.clock.timeout.connect(self.step)
        self.load()

    # Keeping the pieces

    def load(self):
        try:
            data = json.loads(self.path.read_text("utf8"))
        except (OSError, ValueError):
            data = []
        for x in data if isinstance(data, list) else []:
            try:
                path = Path(x["path"])
                count = len(index_video(path)[1])
                start, end = int(x["start"]), int(x["end"])
            except (KeyError, TypeError, ValueError, OSError, struct.error):
                continue  # The file is gone or changed.
            if 0 <= start < end <= count:
                self.pieces.append(self.piece(path=path, start=start, end=end, count=count))
        self.show()

    @staticmethod
    def piece(**values):
        return dict(values, key=next(KEYS))

    def keep(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fields = ("start", "end", "count")
            data = [dict({k: p[k] for k in fields}, path=str(p["path"])) for p in self.pieces]
            self.path.write_text(json.dumps(data, ensure_ascii=False), "utf8")
        except OSError:
            pass

    def show(self, select=None):
        self.strip.blockSignals(True)
        self.strip.clear()
        for p in self.pieces:
            item = QListWidgetItem(f"{seconds(p['end'] - p['start'])}")
            item.setIcon(QIcon(self.thumb(p)))
            item.setToolTip(
                tr("{0} · {1}~{2} 프레임", p["path"].name, p["start"] + 1, p["end"])
            )
            item.setTextAlignment(Qt.AlignHCenter)
            item.setData(Qt.UserRole, p["key"])
            self.strip.addItem(item)
        self.strip.blockSignals(False)
        total = sum(p["end"] - p["start"] for p in self.pieces)
        self.total.setText(tr("{0}개 · {1}", len(self.pieces), seconds(total)) if self.pieces else "")
        self.empty.setVisible(not self.pieces)
        for b in (*self.edits, self.play_button, self.save_button, self.strip):
            b.setVisible(bool(self.pieces))
        if select is not None and self.pieces:
            self.strip.setCurrentRow(min(select, len(self.pieces) - 1))
        self.keep()

    def thumb(self, p):
        from video_ui import read_frame

        size = self.strip.iconSize()
        pix = QPixmap(size)
        pix.fill(QColor("#111319"))
        try:
            positions = index_video(p["path"])[1]
            shot = read_frame(p["path"], positions[(p["start"] + p["end"]) // 2])
            shot = shot.scaled(size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            paint = QPainter(pix)
            paint.drawPixmap((size.width() - shot.width()) // 2, (size.height() - shot.height()) // 2, shot)
            if p["start"] or p["end"] < p["count"]:
                paint.fillRect(0, size.height() - 4, size.width(), 4, QColor("#e0a774"))
            paint.end()
        except (OSError, ValueError, struct.error):
            pass
        return pix

    def moved(self, *_):
        keys = {p["key"]: p for p in self.pieces}
        self.pieces = [keys[self.strip.item(i).data(Qt.UserRole)] for i in range(self.strip.count())]
        QTimer.singleShot(0, lambda: self.show(self.strip.currentRow()))

    # Working on pieces

    def add_current(self):
        path = self.page.result
        if not path or not path.is_file():
            self.page.info.setText(tr("먼저 최근 영상에서 영상을 고르세요."))
            return
        try:
            count = len(index_video(path)[1])
        except (OSError, ValueError, struct.error):
            self.page.info.setText(tr("미리보기를 열 수 없습니다."))
            return
        self.pieces.append(self.piece(path=path, start=0, end=count, count=count))
        self.show(len(self.pieces) - 1)

    def current(self):
        i = self.strip.currentRow()
        return self.pieces[i] if 0 <= i < len(self.pieces) else None

    def pick(self, i):
        """Show the chosen piece in the preview, its own frames only."""
        self.stop()
        p = self.current()
        if p:
            self.page.show_piece(p["path"], p["start"], p["end"])

    def at(self):
        """The frame under the bar, within the chosen piece."""
        p = self.current()
        if not p or self.page.result != p["path"]:
            self.page.info.setText(tr("타임라인에서 조각을 고르세요."))
            return None, None
        return p, self.page.seek.value()

    def trim_start(self):
        p, frame = self.at()
        if p and p["start"] <= frame < p["end"]:
            p["start"] = frame
            self.show(self.strip.currentRow())

    def trim_end(self):
        p, frame = self.at()
        if p and p["start"] <= frame < p["end"]:
            p["end"] = frame + 1
            self.show(self.strip.currentRow())

    def split(self):
        p, frame = self.at()
        if p and p["start"] < frame < p["end"]:
            i = self.pieces.index(p)
            self.pieces.insert(i + 1, dict(p, start=frame, key=next(KEYS)))
            p["end"] = frame
            self.show(i + 1)

    def reset(self):
        p = self.current()
        if p:
            p["start"], p["end"] = 0, p["count"]
            self.show(self.strip.currentRow())

    def remove(self):
        p = self.current()
        if p:
            i = self.pieces.index(p)
            self.pieces.remove(p)
            self.show(i)

    # Playing and saving

    def play_all(self):
        if self.clock.isActive():
            self.stop()
            return
        self.page.pause()
        self.playing = [
            (i, f) for i, p in enumerate(self.pieces) for f in range(p["start"], p["end"])
        ]
        self.positions = {}
        self.play_button.setText(tr("멈춤"))
        self.clock.start(round(1000 / FPS))

    def stop(self):
        if self.clock.isActive():
            self.clock.stop()
            self.play_button.setText(tr("전체 재생"))

    def step(self):
        from video_ui import read_frame

        if not self.playing or not self.page.isVisible():
            self.stop()
            return
        i, f = self.playing.pop(0)
        p = self.pieces[i]
        try:
            if p["path"] not in self.positions:
                self.positions[p["path"]] = index_video(p["path"])[1]
            pix = read_frame(p["path"], self.positions[p["path"]][f])
        except (OSError, ValueError, IndexError, struct.error):
            self.stop()
            return
        canvas = self.page.canvas
        canvas.setPixmap(pix.scaled(canvas.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        done = sum(x["end"] - x["start"] for x in self.pieces[:i]) + f - p["start"] + 1
        total = sum(x["end"] - x["start"] for x in self.pieces)
        self.page.clock.setText(f"{done / FPS:.2f} / {total / FPS:.2f}")

    def save_all(self):
        """Cut each piece and join them into a new clip in the recent list."""
        page = self.page
        if not self.pieces or page.process is not None:
            return
        self.stop()
        try:
            found = {index_video(p["path"])[0::2] for p in self.pieces}
            if len(found) != 1:
                raise ValueError(tr("합칠 영상의 해상도와 소리 유무를 맞춰 주세요."))
            page.folder.mkdir(parents=True, exist_ok=True)
            dest = page.folder / f"Edit_{datetime.now():%Y%m%d_%H%M%S_%f}.avi"
            with TemporaryDirectory(dir=page.folder, ignore_cleanup_errors=True) as temp:
                parts = [
                    cut_video(p["path"], Path(temp) / f"{i}.avi", p["start"], p["end"])
                    for i, p in enumerate(self.pieces)
                ]
                join_videos(parts, dest)
        except (OSError, ValueError, struct.error) as exc:
            page.info.setText(str(exc) or tr("영상을 저장하지 못했습니다."))
            return
        page.result = dest
        page.reload_history()
        page.w.result_ready(dest)
        page.info.setText(tr("편집본을 저장했습니다 · {0}  ·  MP4는 '내보내기'에서 만듭니다.", dest.name))
