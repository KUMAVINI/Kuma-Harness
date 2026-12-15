"""Exercise the editor with generated local fixtures and a real MP4 export."""

import faulthandler

faulthandler.dump_traceback_later(80, exit=True)
import app_path
import os, subprocess, tempfile, time
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["KUMA_LANG"] = "ko"
from PySide6.QtWidgets import QApplication, QMessageBox, QInputDialog
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QImage, QColor
import studio
from video_local import ffmpeg
from edit_sequence import HZ, probe, duration

app = QApplication([])
from PySide6.QtGui import QFontDatabase

for face in ("malgun", "malgunbd", "consola", "consolab", "seguisym"):
    QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + face + ".ttf")
app.setStyleSheet(studio.STYLE)
exe = ffmpeg(studio.ROOT)


def wait(cond):
    deadline = time.monotonic() + 30
    while not cond():
        assert time.monotonic() < deadline, "timed out"
        QTest.qWait(30)


def make(*args):
    subprocess.run(
        [str(exe), "-loglevel", "error", *args],
        check=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


with (
    tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp,
    patch.object(
        QMessageBox,
        "warning",
        side_effect=lambda *a: print("WARNING", a[-1], flush=True),
    ),
):
    root = Path(tmp)
    studio.APP = studio.OUT = root
    video = root / "테스트.mp4"
    music = root / "music.wav"
    photo = root / "overlay.png"
    make(
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=320x180:rate=24:duration=3",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=330:duration=3",
        "-c:v",
        "libx264",
        "-c:a",
        "aac",
        str(video),
    )
    make("-f", "lavfi", "-i", "sine=frequency=880:duration=3", str(music))
    img = QImage(320, 180, QImage.Format_RGB32)
    img.fill(QColor("#3476aa"))
    img.save(str(photo))
    w = studio.Studio()
    w.resize(1280, 860)
    w.show()
    w.videoButton.click()
    page = w.videos
    e = page.editor
    assert e and e.isVisible() and not e.isWindow() and e.window() is w
    assert e.media_panel.isVisible() and not page.generator.isVisible()
    assert page.prompt.isVisible() and page.start.isVisible() and page.model.isVisible()
    assert e.tracks.lanes == [2]
    if os.environ.get("EDITOR_SHOT"):
        QTest.qWait(150)
        w.grab().save(os.environ["EDITOR_SHOT"] + ".simple.png")
        w.resize(915, 635)
        QTest.qWait(150)
        w.grab().save(os.environ["EDITOR_SHOT"] + ".small.png")
        w.resize(1280, 860)
    page.show_generator()
    assert page.generator.isVisible() and page.history.isVisible()
    page.open_editor()
    assert e.isVisible() and e.media_panel.isVisible()
    e.queue([video, music, photo])
    wait(lambda: not e.pending)
    print("assets", list(e.assets), e.note.text(), flush=True)

    def item(p):
        return next(
            e.bin.item(i)
            for i in range(e.bin.count())
            if e.bin.item(i).toolTip() == str(p)
        )

    e.add(item(video))
    assert e.size_px() == (320, 180)
    e.seek(HZ)
    e.cut()
    assert len(e.clips) == 2 and e.current()["offset"] == HZ
    e.restore(-1)
    assert len(e.clips) == 1
    e.restore(1)
    assert len(e.clips) == 2
    e.add(item(photo), 1, HZ)
    e.fields["fade_in"].setValue(0.2)
    e.fields["scale"].setValue(35)
    e.fields["duration"].setValue(1)
    e.apply()
    e.add(item(music))
    e.fields["fade_out"].setValue(0.4)
    e.fields["volume"].setValue(25)
    e.apply()
    e.seek(0)
    with patch.object(QInputDialog, "getText", return_value=("편집 테스트", True)):
        e.caption()
    assert len(e.clips) == 5
    e.sizeBox.setCurrentIndex(1)
    e.rate.setCurrentIndex(1)
    e.zoom.setValue(205)
    e.toggle()
    wait(lambda: e.pos > 24)
    e.pause()
    assert 0 < e.pos < 3 * HZ
    e.seek(165)
    QTest.qWait(360)
    print(
        "images", len(e.monitor.images), "size", e.size(), e.monitor.size(), flush=True
    )
    if os.environ.get("EDITOR_SHOT"):
        w.grab().save(os.environ["EDITOR_SHOT"])
    if os.environ.get("EDITOR_SHOT"):
        w.resize(915, 635)
        QTest.qWait(100)
        print("compact", w.size(), e.size(), e.monitor.size(), flush=True)
        assert (
            e.tracks.rect(next(c for c in e.clips if c["lane"] == 3)).bottom()
            < e.tracks.viewport().height()
        )
        w.grab().save(os.environ["EDITOR_SHOT"] + ".compact.png")
        w.resize(1280, 860)
        QTest.qWait(100)
    snap = e.snapshot()
    view = e.tracks.viewport()
    overlay = next(c for c in e.clips if c["kind"] == "image")

    def drag(at, delta):
        QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, at)
        QTest.mouseMove(view, at + delta)
        QTest.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, at + delta)

    drag(e.tracks.rect(overlay).center(), QPoint(104, 0))
    assert overlay["start"] == 180, overlay
    area = e.tracks.rect(overlay)
    drag(QPoint(area.right() - 2, area.center().y()), QPoint(-50, 0))
    assert overlay["duration"] < HZ
    e.restore(-1)
    e.restore(-1)
    assert e.snapshot() == snap
    page.show_generator()
    assert not e.monitor.live
    page.open_editor()
    assert e.snapshot() == snap and e.window() is w
    assert e.load(e.path) and snap == e.snapshot()
    output = root / "out.mp4"
    e.render_to(output)
    wait(lambda: e.process is None)
    print(e.note.text(), flush=True)
    assert output.exists()
    result = probe(exe, output)[0]
    assert result["sound"] and abs(result["length"] - duration(e.clips)) < 6
    frame = root / "frame.png"
    make("-ss", "1.5", "-i", str(output), "-frames:v", "1", str(frame))
    out = QImage(str(frame))
    assert out.width() == 1280 and abs(out.pixelColor(640, 360).blue() - 170) < 10
    if os.environ.get("TEST_UPSCALE"):
        e.new()
        e.more.setChecked(False)
        e.queue([video])
        wait(lambda: not e.pending)
        e.generated(video)
        wait(lambda: bool(e.clips))
        e.clips[0]["duration"] = 15
        e.rate.setCurrentIndex(0)
        e.sizeBox.setCurrentIndex(4)
        e.commit()
        assert e.size_px() == (320, 180)
        e.scale_menu()
        e.scale_btn.menu().actions()[1].trigger()
        assert e.upscale == "quick2"
        assert e.load(e.path) and e.factor() == 2
        for key in ("quick2", "quick4", "anime2", "anime4", "photo2", "photo4"):
            e.set_upscale(key)
            f = e.factor()
            dest = root / (key + ".mp4")
            e.render_to(dest)
            wait(lambda: e.process is None)
            assert dest.exists(), e.note.text()
            image = root / (key + ".png")
            make("-i", str(dest), "-frames:v", "1", str(image))
            x = QImage(str(image))
            props = probe(exe, dest)[0]
            print(
                "UPSCALE",
                key,
                x.width(),
                x.height(),
                props["sound"],
                props["length"],
                flush=True,
            )
            assert (x.width(), x.height()) == tuple(k * f for k in e.size_px())
            assert props["sound"] and abs(props["length"] - 15) < 4
        e.set_upscale("anime2")
        dest = root / "cancel.mp4"
        e.render_to(dest)
        wait(lambda: e.ai_running or e.process is None)
        assert e.process
        e.cancel()
        wait(lambda: e.process is None)
        assert not dest.exists()
    w.mode(0)
    assert not e.timer.isActive() and not e.monitor.live
    w.close()
    print("editor OK")
