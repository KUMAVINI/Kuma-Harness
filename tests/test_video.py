"""Local video controls, engine inputs and AVI verification without a GPU."""

import os
import struct
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["KUMA_LANG"] = "ko"
import app_path  # noqa: F401
from PySide6.QtCore import QProcess
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import studio
from model_store import EROS, H3, MODELS
from video import arguments, crop_video, engine_size, index_video, valid_video


def chunk(tag, data):
    return tag + struct.pack("<I", len(data)) + data + b"\0" * (len(data) % 2)


def movie():
    header = struct.pack("<14I", 41667, 0, 0, 272, 2, 0, 2, 0, 320, 192, 0, 0, 0, 0)
    frame = chunk(b"00dc", b"\xff\xd8\xff\xd9")
    return chunk(
        b"RIFF",
        b"AVI "
        + chunk(b"avih", header)
        + chunk(b"LIST", b"movi" + frame * 2 + chunk(b"01wb", b"data")),
    )


app = QApplication([])
with tempfile.TemporaryDirectory() as tmp:
    studio.APP = studio.OUT = root = Path(tmp).resolve()
    out = root / "clip.avi"
    out.write_bytes(movie())
    assert valid_video(out, (320, 192), 2, True)
    assert not valid_video(out, (320, 192), 1)
    assert not valid_video(out, (512, 288), 2)
    out.write_bytes(movie()[:-1])
    assert not valid_video(out, (320, 192), 2)
    out.write_bytes(movie().replace(b"01wb", b"junk"))
    assert not valid_video(out, (320, 192), 2, True)
    assert valid_video(out, (320, 192), 2)
    # Exercise a real JPEG and verify the AVI index and unchanged audio.
    assert engine_size((313, 177)) == (320, 192)
    jpg = root / "first.jpg"
    picture = QImage(320, 192, QImage.Format_RGB32)
    picture.fill(0xFF441122)
    assert picture.save(str(jpg))
    jpeg = chunk(b"00dc", jpg.read_bytes())
    out.write_bytes(
        chunk(
            b"RIFF",
            b"AVI "
            + movie()[12:76]
            + chunk(b"strh", b"vidsMJPG" + bytes(48))
            + chunk(b"strf", bytes(40))
            + chunk(b"LIST", b"movi" + jpeg * 2 + chunk(b"01wb", b"data"))
            + chunk(b"idx1", b""),
        )
    )
    target = root / "cropped.avi"
    assert len(list(crop_video(out, target, (313, 177)))) == 2
    assert valid_video(target, (313, 177), 2, True)
    data = target.read_bytes()
    assert chunk(b"01wb", b"data") in data
    offset, n = index_video(target)[1][0]
    frame = QImage.fromData(data[offset : offset + n])
    assert (frame.width(), frame.height()) == (313, 177)
    assert struct.unpack_from("<I", data, data.rindex(b"idx1") + 16)[
        0
    ] == offset - 8 - data.index(b"movi")
    for key, steps in [(H3, "20"), (EROS, "8")]:
        args = arguments(root, key, "boat", (320, 192), 22, 123, out, audio=False)
        assert args[args.index("--steps") + 1] == steps
        assert args[args.index("--diffusion-model") + 1] == str(
            root / MODELS[key]["files"][0]["dest"]
        )
        assert not {"--llm_vision", "--audio-vae", "--init-img"}.intersection(args)
        args = arguments(
            root, key, "boat", (320, 192), 22, 123, out, root / "first.png"
        )
        assert {"--init-img", "--llm_vision", "--audio-vae"}.issubset(args)
    from model_store import add_wan
    from video_local import modify
    from video import wan_frames
    from workflows import node, clean

    wan = "Wan test I2V"
    with patch.dict(MODELS):
        add_wan(wan, root/"high.gguf", root/"low.gguf", root/"encoder.gguf", root/"vae.safetensors", save=False)
        assert wan_frames(22) == 25 and wan_frames(81) == 81
        args = arguments(root, wan, "boat", (320, 192), 81, 123, out, root/"first.png")
        assert args[args.index("--high-noise-diffusion-model")+1] == str(root/"high.gguf")
        assert args[args.index("--diffusion-model")+1] == str(root/"low.gguf")
        assert "--audio-vae" not in args
        args = modify(args, root, wan, {"steps": 5}, root, (320, 192))
        assert args[args.index("--high-noise-steps")+1] == "2"
        assert args[args.index("--steps")+1] == "3"
        step = node("video", model=wan, frames=81)
        restored = clean(dict(name="Wan", nodes=[step], links=[]))["nodes"][0]
        assert restored["frames"] == 81 and not restored["audio"]
    w = studio.Studio()
    w.input.setPlainText("chat")
    w.mode(1)
    w.input.setPlainText("image")
    w.videoButton.click()
    d = w.videos
    assert w.pages.currentWidget() is d and w.composer.isHidden()
    d.prompt.setPlainText("video")
    w.mode(0)
    assert w.input.toPlainText() == "chat"
    w.mode(1)
    assert w.input.toPlainText() == "image"
    w.mode(2)
    assert d.prompt.toPlainText() == "video"
    d.prompt.clear()
    image = QImage(256, 256, QImage.Format_RGB32)
    image.fill(0xFFAA0000)
    w.mode(1)
    w.base = image
    w.toVideo.click()
    assert w.pages.currentWidget() is d and not d.canvas.pixmap().isNull()
    w.base = None
    assert (d.crop.width(), d.crop.height()) == (512, 288)
    d.resolution.setCurrentIndex(1)
    assert (d.crop.width(), d.crop.height()) == (288, 512)
    d.resolution.setCurrentText("640 x 360")
    assert d.requested_size() == (640, 360)
    assert (d.initial.width(), d.initial.height()) == (640, 384)
    assert (d.crop.width(), d.crop.height()) == (640, 360)
    d.swap.click()
    assert d.requested_size() == (360, 640)
    d.resolution.setCurrentText("640xx")
    assert d.requested_size() is None
    d.resolution.setCurrentText("320 x 192")
    d.clear.click()
    assert d.source is None
    d.model.setCurrentText(H3)
    with patch.object(w.store, "missing", return_value=MODELS[H3]["files"]):
        d.refresh()
        assert d.start.text() == "모델 받기"
        with patch.object(w.store, "show", wraps=w.store.show) as show:
            d.start.click()
            show.assert_called_once()
            w.store.dialog.close()
        assert d.process is None
    if d.model.findText(EROS) < 0:
        d.model.addItem(EROS)  # Simulate a previously installed model whose files disappeared.
    d.model.setCurrentText(EROS)  # Not offered for download any more.
    with patch.object(w.store, "missing", return_value=MODELS[EROS]["files"]):
        d.refresh()
        assert d.start.text() == "받을 수 없는 모델"
        with patch.object(w.store, "show") as show:
            d.start.click()
            show.assert_not_called()
        assert "자동으로 받을 수 없습니다" in d.info.text() and d.process is None
    assert EROS not in w.store.dialog.rows and H3 in w.store.dialog.rows
    # Not listed even with its files here; they still work for making videos.
    from model_store import StoreDialog

    with patch.object(w.store, "missing", return_value=[]):
        here = StoreDialog(w.store)
        assert EROS not in here.rows and H3 in here.rows
        here.deleteLater()
    with patch.object(w.store, "missing", return_value=[]):
        d.refresh()
        d.start.click()
        assert d.process is None and not d.play.isEnabled()

    # Exercise completion and cancellation without starting a model.
    class FakeEngine(QProcess):
        def start(self, program, args):
            data = movie()
            if "sleep" in args:
                self.command = "import time; time.sleep(20)"
            else:
                self.command = f"from pathlib import Path;Path({args[args.index('-o') + 1]!r}).write_bytes({data!r})"
            super().start(sys.executable, ["-c", self.command])

    with (
        patch.object(w.store, "missing", return_value=[]),
        patch("video_ui.QProcess", FakeEngine),
        patch.object(w, "server", None),
    ):
        w.store.root = root
        (root / "Image").mkdir(exist_ok=True)
        (root / "Image/sd-cli.exe").touch()
        d.resolution.setCurrentIndex(5)
        d.duration.addItem("test", 2)
        d.duration.setCurrentIndex(d.duration.count() - 1)
        d.prompt.setPlainText("boat")
        d.start.click()
        for _ in range(200):
            if d.process is None:
                break
            QTest.qWait(25)
        assert d.result and d.result.read_bytes() == movie() and d.play.isEnabled()
        # Any frame in view can start the next video.
        good = root / "Videos/H3_20260101_000000_1_1.avi"
        good.write_bytes(target.read_bytes())
        d.result = good
        d.reload_history()
        assert not d.go_on.isHidden() and "1 / 2 프레임" in d.clock.text()
        d.seek.setValue(1)
        d.go_on.click()
        assert (d.source.width(), d.source.height()) == (313, 177)
        assert d.result is None and d.go_on.isHidden() and "움직임" in d.info.text()
        good.unlink()
        d.source = None
        d.reload_history()
        saved = d.result
        d.prompt.setPlainText("sleep")
        d.start.click()
        w.mode(0)
        assert not w.go.isEnabled()
        w.mode(2)
        assert d.prompt.toPlainText() == "sleep"
        d.stop.click()
        for _ in range(200):
            if d.process is None:
                break
            QTest.qWait(25)
        assert d.process is None and d.play.isEnabled() and saved.is_file()
    w.close()
    QTest.qWait(600)  # Let the timeline release its AVI handle on Windows.
print("video OK")
