"""Exercise the offline workflow template gallery, persistence and video export."""

import os
import tempfile
import time
import subprocess
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["KUMA_LANG"] = "ko"
import app_path
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
import studio
from flow_presets import PRESETS
from video_panels import Advanced
from video_local import ffmpeg
from workflows import clean, Workflows, problem, inputs
from workflow_ui import open_workflows
from model_store import EROS
from video import index_video

app = QApplication([])
from PySide6.QtCore import QTimer


def check_dialog():
    from PySide6.QtWidgets import QMessageBox

    box = app.activeModalWidget()
    if isinstance(box, QMessageBox):
        print("Unexpected prompt", box.text(), flush=True)
        box.reject()


watch = QTimer()
watch.timeout.connect(check_dialog)
watch.start(200)
app.setStyle("Fusion")
app.setStyleSheet(studio.STYLE)
with tempfile.TemporaryDirectory() as tmp:
    studio.APP = studio.OUT = Path(tmp)
    root = app_path.ROOT.parent
    w = studio.Studio()
    w.store.root = root
    w.mode(2)
    w.videos.model.setCurrentText(EROS)
    w.videos.apply_ratio(2)
    assert w.videos.requested_size() == (288, 512)
    open_workflows(w, "movie")
    d = w.flowDialog
    QTest.qWait(30)
    for key in PRESETS:
        d.use_template(key)
        QTest.qWait(5)
        assert clean(d.flow) == d.flow, key
        if key == "animate":
            from PySide6.QtGui import QImage

            w.videos.source = QImage(32, 32, QImage.Format_RGB32)
            assert d.source_image() is w.videos.source
            w.videos.source = None
        for n in d.flow["nodes"]:
            d.canvas.scene().clearSelection()
            d.canvas.boxes[n["id"]].setSelected(True)
            d.show_fields()
            if n["type"] == "video":
                a = Advanced(d, n)
                a.set("steps", 3)
                a.accept()
                n["options"] = a.selection
                assert a.selection["steps"] == 3 and "jobs" not in a.selection
            if key in ("merge", "pair") and n["type"] == "export":
                assert len(inputs(d.flow, n, "video")) == 2
        assert d.save()
    assert Workflows(studio.APP).items == w.workflows.items
    assert len(w.workflows.items) == len(PRESETS)
    print("templates", len(PRESETS))

    def wait():
        start = time.monotonic()
        while w.busy or w.waiting:
            app.processEvents()
            time.sleep(0.02)
            assert time.monotonic() - start < 240
        QTest.qWait(60)
        assert "모두 마쳤" in d.note.text(), (d.note.text(), w.status.text())

    try:
        ff = ffmpeg(root)
    except ValueError:
        ff = None
    if ff:
        src = Path(tmp) / "test.avi"
        subprocess.run(
            [
                ff,
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=128x96:rate=24:duration=1",
                "-f",
                "lavfi",
                "-i",
                "sine=duration=1",
                "-c:v",
                "mjpeg",
                "-c:a",
                "pcm_s16le",
                src,
            ],
            check=True,
        )
        assert len(index_video(src)[1]) == 24
        for key in ("smooth", "merge", "audio", "still"):
            d.use_template(key)
            for n in d.flow["nodes"]:
                if n["type"] == "clip":
                    n["path"] = str(src)
            assert not problem(w, d.flow)
            d.run()
            wait()
            assert w.output_path.is_file() and w.output_path.stat().st_size
            print(key, w.output_path.name)
        if os.getenv("KUMA_REAL_FLOW_TEST") == "1":
            d.use_template("movie")
            n = d.flow["nodes"][1]
            n.update(size="320x192", options=dict(steps=2), seed=33)
            d.prompt.setText("A simple blue sky with white clouds")
            d.run()
            wait()
            assert w.output_path.suffix == ".mp4" and w.output_path.stat().st_size
            print("Real model to MP4 verified")
    d.close()
    w.close()
print("preset workflows OK")
