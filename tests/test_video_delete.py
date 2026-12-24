"""Made videos stay out of the cut timeline until asked, and can be deleted."""

import app_path
import os
import struct
import tempfile
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["KUMA_LANG"] = "ko"
os.environ["KUMA_STRATA_ROOT"] = temp.name
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QFile, QIODevice, QPoint, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox

app = QApplication([])
import studio
import video_editor
import video_ui
from video_local import ffmpeg

root = Path(temp.name)
studio.APP = root / "app"
studio.APP.mkdir()
clips = root / "videos"
clips.mkdir()


# Uses the real FFmpeg when it is there, so the cut editor can open.
try:
    real = ffmpeg(Path(r"F:\Strata"))
except ValueError:
    real = None

def chunk(tag, data):
    return tag + struct.pack("<I", len(data)) + data + bytes(len(data) % 2)


def movie(out, frames, shade, size=(64, 32)):
    if real:  # A file FFmpeg itself made, for the cut editor to read.
        import subprocess

        colour = f"color=c=0x{shade:02x}{shade:02x}{shade:02x}:s={size[0]}x{size[1]}:r=24"
        subprocess.run(
            [real, "-loglevel", "error", "-y", "-f", "lavfi", "-i", colour,
             "-frames:v", str(frames), "-c:v", "mjpeg", str(out)],
            check=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )  # fmt: skip
        return out
    body = b""
    for i in range(frames):
        img, buf = QImage(*size, QImage.Format_RGB32), QBuffer()
        img.fill(QColor(shade, shade, shade))
        buf.open(QIODevice.WriteOnly)
        img.save(buf, "JPEG", 95)
        body += chunk(b"00dc", bytes(buf.data()))
    head = struct.pack("<14I", 41667, 0, 0, 272, frames, 0, 1, 0, *size, 0, 0, 0, 0)
    video = struct.pack("<4s4sIHHIIIIIIII", b"vids", b"MJPG", 0, 0, 0, 0, 1, 24, 0, frames, 0, 0, 0) + bytes(8)
    hdrl = chunk(b"LIST", b"hdrl" + chunk(b"avih", head)
        + chunk(b"LIST", b"strl" + chunk(b"strh", video) + chunk(b"strf", bytes(40))))
    out.write_bytes(
        chunk(b"RIFF", b"AVI " + hdrl + chunk(b"LIST", b"movi" + body) + chunk(b"idx1", b""))
    )  # fmt: skip
    return out


old = movie(clips / "H3_20261215_120000_000000_1.avi", 12, 40)
os.utime(old, (1, 1))
trashed = []


def to_trash(path):
    try:
        Path(path).unlink()
    except OSError:
        return False  # Like the real one, when the file is in use.
    trashed.append(Path(path))
    return True


with (
    patch.object(studio, "models", lambda: ""),
    patch.object(QFile, "moveToTrash", staticmethod(to_trash)),
    patch.object(video_editor, "ffmpeg", lambda _root: real or "ffmpeg-missing"),
):
    w = studio.Studio()
    page = w.videos
    page.folder = clips
    page.timeline.path = clips / "timeline.json"
    if not real:
        page.open_editor = page.show_generator
    w.mode(2)
    editor = page.editor

    def settle():
        end = time.monotonic() + 20
        while editor and editor.pending:
            assert time.monotonic() < end, "probe"
            QTest.qWait(30)

    settle()

    # A finished video joins the list, not the cuts.
    made = movie(root / "made.avi", 10, 200)
    page.process = MagicMock()
    page.temp = MagicMock()
    page.cancelled, page.output, page.number, page.log = False, made, 7, b""
    page.dimensions, page.frames, page.with_audio = (64, 32), 10, False  # As a start sets them.
    page.clips, page.settings, page.queue = [], {}, []
    page.audio.setChecked(False)
    with patch.object(video_ui, "valid_video", return_value=True):
        page.complete(0)
    new = page.result
    assert new.parent == clips and new.exists() and "저장 완료" in page.info.text()
    assert page.history.item(0).data(Qt.UserRole) == new
    settle()
    if editor:
        assert not editor.clips and str(new) in editor.assets
        assert editor.bin.horizontalScrollBarPolicy() == Qt.ScrollBarAlwaysOff

    # The bin button next to the preview deletes the shown video.
    page.history.setCurrentRow(0)
    assert page.result == new and not page.trash.isHidden()
    page.trash.click()
    note = video_ui.film_note(new)  # What it was asked for goes along.
    assert trashed == [new, note] and not new.exists() and not note.exists()
    assert page.history.count() == 1 and page.result == old
    assert "휴지통" in page.info.text() and "휴지통" in w.status.text()
    if editor:
        assert str(new) not in editor.assets
        names = [editor.bin.item(i).data(Qt.UserRole) for i in range(editor.bin.count())]
        assert str(new) not in names

    # Nothing shown, nothing to delete.
    page.result = None
    page.delete_current()
    assert len(trashed) == 2

    if editor:
        # In the cuts: it asks first, and takes the cuts out too.
        item = next(
            editor.bin.item(i)
            for i in range(editor.bin.count())
            if editor.bin.item(i).data(Qt.UserRole) == str(old)
        )
        editor.add(item)
        assert len(editor.clips) == 1
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel) as ask:
            assert not page.delete_clip(old)
        assert "1개" in ask.call_args[0][2] and old.exists() and len(editor.clips) == 1

        # The list's menu offers it; Delete on the list does the same.
        offered = []

        class Menu(QMenu):
            def exec(self, *_):
                offered[:] = [a.text() for a in self.actions()]

        with patch.object(video_editor, "QMenu", Menu):
            editor.bin_menu(editor.bin.visualItemRect(item).center())
        assert offered == ["컷에 추가", "휴지통으로 삭제"]
        page.show()
        editor.bin.setCurrentItem(item)
        editor.bin.setFocus()
        with patch.object(editor.bin, "hasFocus", return_value=True), patch.object(
            QMessageBox, "question", return_value=QMessageBox.Yes
        ):
            editor.remove()
        assert trashed[-1] == old and not old.exists() and not editor.clips
        assert editor.bin.count() == 0 and page.history.count() == 0

        # A file brought in from elsewhere is only taken off the list.
        outside = movie(root / "outside.avi", 6, 90)
        editor.queue([str(outside)])
        settle()
        item = editor.bin.item(0)
        with patch.object(video_editor, "QMenu", Menu):
            editor.bin_menu(editor.bin.visualItemRect(item).center())
        assert offered == ["컷에 추가", "목록에서 빼기"]
        editor.bin.setCurrentItem(item)
        with patch.object(editor.bin, "hasFocus", return_value=True):
            editor.remove()
        assert outside.exists() and editor.bin.count() == 0
        print("cut editor checked with", real)
    w.close()
print("video delete OK")
