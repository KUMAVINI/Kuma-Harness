"""Program monitor and frame-aligned timeline widgets."""

from pathlib import Path

from PySide6.QtCore import QPoint, QRect, Qt, QUrl
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPolygon
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
from PySide6.QtWidgets import QAbstractScrollArea, QWidget

from edit_sequence import COLORS, HZ, LANES, duration, end, gain, title
from lang import tr


def stamp(t, fps):
    sec, sub = divmod(t, HZ)
    return f"{sec // 3600:02}:{sec // 60 % 60:02}:{sec % 60:02}:{sub * fps // HZ:02}"


class Monitor(QWidget):
    def __init__(self, e):
        super().__init__()
        self.e = e
        self.live = {}
        self.images = {}
        self.setMinimumSize(246, 90)

    def dispose(self, player):
        player.stop()
        player.setAudioOutput(None)
        player.setVideoSink(None)
        player.setSource(QUrl())
        player.deleteLater()

    def clear(self):
        for player in self.live.values():
            self.dispose(player)
        self.live.clear()
        self.images.clear()

    def sync(self, playing, force=False):
        e = self.e
        active = {
            c["id"]: c
            for c in e.clips
            if not e.muted[c["lane"]] and c["start"] <= e.pos < end(c)
        }
        for k in list(self.live):
            if k not in active:
                player = self.live.pop(k)
                reuse = next(
                    (
                        key
                        for key, clip in active.items()
                        if key not in self.live
                        and clip["kind"] in ("video", "audio")
                        and Path(clip["path"]) == Path(player.source().toLocalFile())
                    ),
                    None,
                )
                if reuse:
                    self.live[reuse] = player
                else:
                    self.dispose(player)
        for k in list(self.images):
            if k not in active:
                self.images.pop(k)
        for k, c in active.items():
            if c["kind"] in ("image", "text"):
                if k not in self.images:
                    self.images[k] = (
                        title(c["text"], *e.size_px())
                        if c["kind"] == "text"
                        else QImage(c["path"])
                    )
                continue
            new = k not in self.live
            if new:
                p = self.live[k] = QMediaPlayer(self)
                p.audio = QAudioOutput(p)
                p.setAudioOutput(p.audio)
                if c["kind"] == "video":
                    p.sink = QVideoSink(p)
                    p.setVideoSink(p.sink)
                    p.sink.videoFrameChanged.connect(self.update, Qt.QueuedConnection)
                p.errorOccurred.connect(
                    lambda err, msg: e.note.setText(tr("미리보기 오류 · ") + msg)
                )
                p.setSource(QUrl.fromLocalFile(c["path"]))
            p = self.live[k]
            p.audio.setVolume(c["volume"] / 100 * gain(c, e.pos))
            ms = round((e.pos - c["start"] + c["offset"]) * 1000 / HZ)
            if new or force or abs(ms - p.position()) > 180:
                p.setPosition(ms)
            if playing and not p.isPlaying():
                p.play()
            if not playing:
                p.pause()
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#101116"))
        w, h = self.e.size_px()
        factor = min((self.width() - 16) / w, (self.height() - 16) / h)
        w, h = round(w * factor), round(h * factor)
        box = QRect((self.width() - w) // 2, (self.height() - h) // 2, w, h)
        p.setClipRect(box)
        p.fillRect(box, Qt.black)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        if not self.e.clips:
            p.setPen(QColor("#9ba8bc"))
            p.drawText(
                box,
                Qt.AlignCenter,
                tr("미디어를 타임라인으로 끌어오세요\n또는 더블클릭으로 추가"),
            )
        for c in sorted(self.e.clips, key=lambda v: -v["lane"]):
            img = self.images.get(c["id"])
            if c["kind"] == "video" and c["id"] in self.live:
                img = self.live[c["id"]].sink.videoFrame().toImage()
            if img is None or img.isNull() or self.e.muted[c["lane"]]:
                continue
            scale = min(w / img.width(), h / img.height()) * c["scale"] / 100
            a, b = round(img.width() * scale), round(img.height() * scale)
            p.setOpacity(c["opacity"] / 100 * gain(c, self.e.pos))
            p.drawImage(
                QRect(
                    box.x() + round(w * c["x"] / 100 - a / 2),
                    box.y() + round(h * c["y"] / 100 - b / 2),
                    a,
                    b,
                ),
                img,
            )
        p.end()


class Tracks(QAbstractScrollArea):
    gutter = 126
    ruler = 32

    def __init__(self, e):
        super().__init__()
        self.e = e
        self.zoom = 82
        self.drag = None
        self.lanes = [2]
        self.setMinimumHeight(90)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setToolTip(
            tr("눈금 클릭 · 재생 위치 이동     클립 양 끝 · 길이 조절     가운데 · 이동     Ctrl + 휠 · 확대")
        )

    def scrollContentsBy(self, *args):
        self.viewport().update()

    def resizeEvent(self, event):
        self.refresh()

    def refresh(self):
        self.rh = max(25, (self.viewport().height() - self.ruler) // len(self.lanes))
        b = self.horizontalScrollBar()
        b.setPageStep(max(1, self.viewport().width() - self.gutter))
        b.setRange(
            0,
            max(
                0,
                round((duration(self.e.clips) / HZ + 0.25) * self.zoom) - b.pageStep(),
            ),
        )
        self.viewport().update()

    def x(self, t):
        return (
            self.gutter + round(t * self.zoom / HZ) - self.horizontalScrollBar().value()
        )

    def tick(self, x):
        step = HZ // self.e.fps()
        return max(0, round((x - self.x(0)) * HZ / self.zoom / step) * step)

    def lane(self, y):
        i = (y - self.ruler) // self.rh
        return self.lanes[i] if 0 <= i < len(self.lanes) else -1

    def rect(self, c):
        if c["lane"] not in self.lanes:
            return QRect()
        return QRect(
            self.x(c["start"]),
            self.ruler + self.rh * self.lanes.index(c["lane"]) + 3,
            max(3, self.x(end(c)) - self.x(c["start"])),
            self.rh - 6,
        )

    def paintEvent(self, event):
        e = self.e
        p = QPainter(self.viewport())
        width, height = self.viewport().width(), self.viewport().height()
        p.fillRect(self.viewport().rect(), QColor("#16191f"))
        p.setClipRect(self.gutter, 0, width, height)
        inc = next(n for n in (1, 2, 5, 10, 20, 60) if n * self.zoom >= 68)
        for s in range(
            self.tick(self.gutter) // HZ // inc * inc, self.tick(width) // HZ + inc, inc
        ):
            x = self.x(s * HZ)
            p.setPen(QColor("#313642"))
            p.drawLine(x, 20, x, height)
            for j in range(1, 5):
                a = x + int(j * self.zoom * inc / 5)
                p.drawLine(a, 25, a, 31)
            p.setPen(QColor("#9ba6b8"))
            p.drawText(x + 5, 17, f"{s // 60:02}:{s % 60:02}")
        for i in range(len(self.lanes)):
            y = self.ruler + self.rh * i
            p.setPen(QColor("#303440"))
            p.drawLine(0, y, width, y)
        if not e.clips:
            p.setPen(QColor("#97a5bb"))
            p.drawText(
                self.gutter + 16,
                self.ruler + self.rh // 2 + 4,
                tr("영상을 생성하거나 왼쪽 미디어를 끌어 놓으세요."),
            )
        p.setRenderHint(QPainter.Antialiasing)
        for c in e.clips:
            r = self.rect(c)
            if not r.intersects(self.viewport().rect()):
                continue
            col = QColor(COLORS[c["lane"]])
            p.setOpacity(0.35 if e.muted[c["lane"]] else 1.0)
            p.setBrush(col.darker(245))
            p.setPen(
                QPen(
                    QColor("white") if c["id"] == e.selected else col,
                    2 if c["id"] == e.selected else 1,
                )
            )
            p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 4, 4)
            p.save()
            p.setClipRect(r.adjusted(3, 2, -3, -2), Qt.IntersectClip)
            thumb = e.thumbs.get(c["path"])
            left = r.left() + 7
            if thumb and c["kind"] == "audio":
                width = thumb.width()
                section = QRect(
                    round(width * c["offset"] / c["length"]),
                    0,
                    max(1, round(width * c["duration"] / c["length"])),
                    thumb.height(),
                )
                p.drawPixmap(r.adjusted(2, 14, -2, -2), thumb, section)
            elif thumb and r.width() > 96:
                p.drawPixmap(QRect(left - 3, r.y() + 4, 58, r.height() - 8), thumb)
                left += 62
            p.setPen(QColor("#f1f5ff"))
            p.drawText(
                left,
                r.top() + 15 if c["kind"] == "audio" else r.center().y() + 4,
                c.get("text") or Path(c["path"]).stem,
            )
            p.restore()
        p.setOpacity(1)
        x = self.x(e.pos)
        red = QColor("#ff745f")
        p.setPen(QPen(red, 2))
        p.drawLine(x, 8, x, height)
        p.setBrush(red)
        p.drawPolygon(
            QPolygon(
                [
                    QPoint(x - 5, 2),
                    QPoint(x + 5, 2),
                    QPoint(x + 5, 12),
                    QPoint(x, 18),
                    QPoint(x - 5, 12),
                ]
            )
        )
        p.setClipping(False)
        p.fillRect(0, 0, self.gutter, height, QColor("#20242e"))
        p.setPen(QColor("#a6b2c4"))
        p.drawText(12, 20, tr("트랙") if len(self.lanes) == 1 else tr("트랙  /  켜기"))
        for n, i in enumerate(self.lanes):
            name = LANES[i] if len(self.lanes) > 1 else tr("영상")
            y = self.ruler + self.rh * n
            p.fillRect(0, y, self.gutter, 1, QColor("#343b48"))
            p.setPen(QColor("#717989" if e.muted[i] else COLORS[i]))
            p.drawText(10, y + self.rh // 2 + 5, name)
            p.drawText(
                self.gutter - 27, y + self.rh // 2 + 5, "○" if e.muted[i] else "●"
            )
        p.end()

    def mousePressEvent(self, event):
        e = self.e
        e.pause()
        if e.clips:
            e.source_view(False)
        pt = event.position().toPoint()
        i = self.lane(pt.y())
        if pt.x() < self.gutter:
            if 0 <= i < 4:
                e.muted[i] = not e.muted[i]
                e.commit()
            return
        c = next((v for v in e.clips if self.rect(v).contains(pt)), None)
        if c:
            r = self.rect(c)
            m = min(7, r.width() // 4)
            mode = (
                "left"
                if pt.x() - r.left() < m
                else "right"
                if r.right() - pt.x() < m
                else "move"
            )
            e.select(c["id"])
            self.drag = (mode, self.tick(pt.x()), c.copy())
        else:
            self.drag = ("seek", 0, None)
            e.seek(self.tick(pt.x()))

    def mouseMoveEvent(self, event):
        pt = event.position().toPoint()
        if not self.drag:
            self.setCursor(Qt.ArrowCursor)
            for c in self.e.clips:
                r = self.rect(c)
                if pt.x() >= self.gutter and r.contains(pt):
                    self.setCursor(
                        Qt.SizeHorCursor
                        if min(pt.x() - r.left(), r.right() - pt.x())
                        < min(7, r.width() // 4)
                        else Qt.OpenHandCursor
                    )
            return
        mode, t, old = self.drag
        now = self.tick(pt.x())
        e = self.e
        if mode == "seek":
            e.seek(now)
            return
        c = e.current()
        if not c:
            return
        d = now - t
        step = HZ // e.fps()
        fixed = c["kind"] in ("audio", "video")
        if mode == "move":
            start = max(0, old["start"] + d)
            i = self.lane(pt.y())
            if c["lane"] in (1, 2) and i in (1, 2):
                c["lane"] = i
            if e.snap.isChecked():
                marks = [0, e.pos] + [
                    v for a in e.clips if a != c for v in (a["start"], end(a))
                ]
                target = min(
                    (
                        v
                        for mark in marks
                        for v in (mark, mark - c["duration"])
                        if v >= 0
                    ),
                    key=lambda v: abs(v - start),
                )
                if abs(target - start) * self.zoom / HZ < 8:
                    start = target
            c["start"] = start
        elif mode == "left":
            d = max(
                -old["start"],
                -old["offset"] if fixed else -old["start"],
                min(old["duration"] - step, d),
            )
            c.update(
                start=old["start"] + d,
                duration=old["duration"] - d,
                offset=old["offset"] + d if fixed else 0,
            )
        else:
            c["duration"] = min(
                c["length"] - c["offset"] if fixed else HZ * 86400,
                max(step, old["duration"] + d),
            )
        self.viewport().update()

    def mouseReleaseEvent(self, event):
        drag, self.drag = self.drag, None
        if drag and drag[0] != "seek":
            self.e.commit()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            self.e.zoom.setValue(
                self.zoom + (12 if event.angleDelta().y() > 0 else -12)
            )
        else:
            b = self.horizontalScrollBar()
            b.setValue(b.value() - event.angleDelta().y())

    def dragEnterEvent(self, event):
        if event.source() == self.e.bin or event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        event.acceptProposedAction()

    def dropEvent(self, event):
        pt = event.position().toPoint()
        if event.source() == self.e.bin:
            self.e.add(self.e.bin.currentItem(), self.lane(pt.y()), self.tick(pt.x()))
        else:
            self.e.dropEvent(event)
            return
        event.acceptProposedAction()
