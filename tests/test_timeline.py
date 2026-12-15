"""The video studio timeline: trim, split, reorder, keep and save as one clip."""

import app_path
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["KUMA_LANG"] = "ko"
os.environ["KUMA_STRATA_ROOT"] = temp.name
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import struct

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

app = QApplication([])
import studio
import timeline
from video import frame_image, index_video

def chunk(tag, data):
    return tag + struct.pack("<I", len(data)) + data + bytes(len(data) % 2)


def movie(out, frames, shade, sound=True, size=(64, 32)):
    """An AVI laid out like sd-cli's, with a sound stream."""
    body = b""
    for i in range(frames):
        img, buf = QImage(*size, QImage.Format_RGB32), QBuffer()
        img.fill(QColor(shade + i, shade + i, shade + i))
        buf.open(QIODevice.WriteOnly)
        img.save(buf, "JPEG", 95)
        body += chunk(b"00dc", bytes(buf.data()))
        if sound:
            body += chunk(b"01wb", bytes(80))
    head = struct.pack("<14I", 41667, 0, 0, 272, frames, 0, 2, 0, *size, 0, 0, 0, 0)
    video = struct.pack("<4s4sIHHIIIIIIII", b"vids", b"MJPG", 0, 0, 0, 0, 1, 24, 0, frames, 0, 0, 0) + bytes(8)
    audio = struct.pack("<4s4sIHHIIIIIIII", b"auds", bytes(4), 0, 0, 0, 0, 8, 256000, 0, frames * 10, 0, 0, 8) + bytes(8)
    streams = chunk(b"LIST", b"strl" + chunk(b"strh", video) + chunk(b"strf", bytes(40)))
    if sound:
        streams += chunk(b"LIST", b"strl" + chunk(b"strh", audio) + chunk(b"strf", bytes(16)))
    out.write_bytes(
        chunk(
            b"RIFF",
            b"AVI " + chunk(b"LIST", b"hdrl" + chunk(b"avih", head) + streams)
            + chunk(b"LIST", b"movi" + body) + chunk(b"idx1", b""),
        )
    )  # fmt: skip
    return out


root = Path(temp.name)
studio.APP = root / "app"
studio.APP.mkdir()
clips = root / "videos"
clips.mkdir()
a = movie(clips / "H3_20261215_120000_000000_1.avi", 10, 0)
b = movie(clips / "H3_20261215_120001_000000_2.avi", 6, 100)
os.utime(a, (1, 1))  # b is the newest, so it comes first in the list.


def shade(path, i):
    return frame_image(path, i).pixelColor(3, 3).red()


# Cutting keeps the frames asked for, each with its sound.
part = timeline.cut_video(a, root / "part.avi", 3, 7)
size, pictures, sound = index_video(part)
assert len(pictures) == 4 and sound and abs(shade(part, 1) - 3) <= 2
try:
    timeline.cut_video(a, root / "none.avi", 20, 30)
    raise AssertionError("cut nothing")
except ValueError:
    pass

with patch.object(studio, "models", lambda: ""):
    w = studio.Studio()
    page = w.videos
    page.folder = clips
    line = page.timeline
    line.path = clips / "timeline.json"
    w.mode(2)
    page.reload_history()
    assert line.strip.isHidden() and not line.empty.isHidden()  # One line while empty.
    page.history.setCurrentRow(-1)
    page.result = None
    line.add_current()
    assert not line.pieces and "고르세요" in page.info.text()
    for row in (1, 0):  # a, then b.
        page.history.setCurrentRow(row)
        line.add_current()
    assert [(p["path"], p["start"], p["end"]) for p in line.pieces] == [(a, 0, 10), (b, 0, 6)]
    assert line.total.text() == "2개 · 0.7초"

    # Choosing a piece shows only its frames; the bar sets where it starts and ends.
    line.strip.setCurrentRow(0)
    assert page.result == a and page.seek.minimum() == 0 and page.seek.maximum() == 9
    page.seek.setValue(2)
    line.trim_start()
    page.seek.setValue(7)
    line.trim_end()
    assert (line.pieces[0]["start"], line.pieces[0]["end"]) == (2, 8)
    assert (page.seek.minimum(), page.seek.maximum()) == (2, 7)
    page.seek.setValue(5)
    line.split()
    assert [(p["start"], p["end"]) for p in line.pieces[:2]] == [(2, 5), (5, 8)]
    assert line.strip.currentRow() == 1
    line.reset()
    assert (line.pieces[1]["start"], line.pieces[1]["end"]) == (0, 10)
    line.remove()
    assert len(line.pieces) == 2 and line.strip.count() == 2

    # Dragging a card changes the order.
    line.strip.model().moveRow(line.strip.rootIndex(), 1, line.strip.rootIndex(), 0)
    QTest.qWait(20)
    assert [p["path"] for p in line.pieces] == [b, a]
    assert [line.strip.item(i).data(Qt.UserRole) for i in range(2)] == [p["key"] for p in line.pieces]

    # Playing goes through every kept frame once.
    page.show()
    line.play_all()
    assert len(line.playing) == 6 + 3 and line.play_button.text() == "멈춤"
    line.play_all()
    assert not line.clock.isActive()

    # Saving makes one new clip in the recent list.
    line.save_all()
    saved = page.result
    assert saved.name.startswith("Edit_") and saved.parent == clips
    assert len(index_video(saved)[1]) == 9 and index_video(saved)[2]
    assert shade(saved, 1) > 90 and abs(shade(saved, 7) - 2) <= 2
    assert page.history.item(0).data(Qt.UserRole) == saved

    # The timeline is still there after the app starts again; a lost file drops out.
    kept = [(p["path"], p["start"], p["end"]) for p in line.pieces]
    again = timeline.Timeline(page)
    assert [(p["path"], p["start"], p["end"]) for p in again.pieces] == kept
    b.unlink()
    again = timeline.Timeline(page)
    assert [p["path"] for p in again.pieces] == [a]

    # Clips of another size are refused rather than joined badly.
    other = movie(clips / "H3_20261215_120002_000000_3.avi", 4, 50, size=(32, 32))
    page.result = other
    again.add_current()
    again.save_all()
    assert "해상도" in page.info.text()

    # Several reference pictures for the video model, from the settings.
    pics = [str(root / "front.png"), str(root / "side.png")]
    with patch("video_ui.QFileDialog.getOpenFileNames", lambda *a: (pics, "")):
        page.refButton.click()
    assert page.options()["ref-image"] == pics and page.refButton.text() == "참조 이미지 2장"
    assert not page.dropRefs.isHidden()
    page.dropRefs.click()
    assert "ref-image" not in page.options() and page.dropRefs.isHidden()

print("timeline OK")
