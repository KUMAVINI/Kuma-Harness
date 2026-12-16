"""Videos to GIFs and back, in the window and as a workflow export."""

import app_path
import os
import subprocess
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["KUMA_LANG"] = "ko"

from PySide6.QtGui import QImageReader
from PySide6.QtWidgets import QApplication, QWidget

import gif_tools
from video_local import ffmpeg, media_jobs

app = QApplication([])
root = app_path.ROOT.parent
try:
    ff = ffmpeg(root)
except ValueError:
    ff = None

# The commands.
cmd = gif_tools.to_gif("ff", "in.mp4", "out.gif", 10, 320, length=3)
assert cmd[cmd.index("-t") + 1] == "3" and cmd[-1] == "out.gif" and "-ss" not in cmd
assert "fps=10,scale='min(iw,320)':-2" in cmd[cmd.index("-vf") + 1]
assert "palettegen" in gif_tools.gif_filter(12, 0) and not gif_tools.gif_filter(12, 0).startswith("fps=12,scale")
cmd = gif_tools.from_gif("ff", "in.gif", "out.webm", 3)
assert cmd[cmd.index("-stream_loop") + 1] == "2" and "libvpx-vp9" in cmd
assert "-stream_loop" not in gif_tools.from_gif("ff", "in.gif", "out.mp4")

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
    temp = Path(temp)
    taken = temp / "a.gif"
    taken.write_bytes(b"x")
    assert gif_tools.free_name(temp, "a", ".gif").name == "a-2.gif"  # Never over a file.

    if ff is None:
        print("gif: no ffmpeg, window not run")
    else:
        clip = temp / "clip.mp4"
        subprocess.run(
            [str(ff), "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=160x96:rate=24:duration=2",
             "-pix_fmt", "yuv420p", str(clip)],
            check=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )  # fmt: skip

        class Window(QWidget):
            pass

        w = Window()
        w.videos = type("Videos", (), {"folder": temp / "videos", "result": clip})()
        w.store = type("Store", (), {"root": root})()

        def wait(d):
            end = time.monotonic() + 60
            while d.process is not None and time.monotonic() < end:
                app.processEvents()
                time.sleep(0.02)
            assert d.process is None

        d = gif_tools.GifDialog(w)
        assert d.mode == "gif" and d.paths["gif"] == clip and d.go.isEnabled()
        d.rate.setCurrentIndex(d.rate.findData(10))
        d.start()
        assert not d.go.isVisibleTo(d) and d.stopButton.isVisibleTo(d)
        wait(d)
        made = d.made
        assert made and made.suffix == ".gif" and made.parent == temp / "videos/GIF", d.note.text()
        reader = QImageReader(str(made))
        assert reader.imageCount() == 20 and reader.size().width() == 160  # 2 s at 10 FPS.
        assert "다 만들었습니다" in d.note.text() and d.openButton.isVisibleTo(d)

        d.set_mode("video")
        assert d.paths["video"] is None and not d.go.isEnabled()
        d.paths["video"] = made
        d.loops.setCurrentIndex(d.loops.findData(2))
        d.refresh()
        d.start()
        wait(d)
        assert d.made and d.made.suffix == ".mp4", d.note.text()
        probe = subprocess.run(
            [str(ff), "-i", str(d.made)], capture_output=True, text=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )  # fmt: skip
        assert "Duration: 00:00:04" in probe.stderr or "Duration: 00:00:03.9" in probe.stderr, probe.stderr[-400:]

        # A file that is not a video: a clear message, and nothing left behind.
        bad = temp / "bad.gif"
        bad.write_bytes(b"not a gif")
        d.paths["video"] = bad
        before = set((temp / "videos/GIF").iterdir())
        d.start()
        wait(d)
        assert "변환하지 못했습니다" in d.note.text() and not d.made
        assert set((temp / "videos/GIF").iterdir()) == before
        d.done(0)

        # The workflow export makes a GIF too.
        jobs, dest = media_jobs(root, [clip], temp / "export", "gif", 24, "motion", 1, 18)
        assert dest.name == "video.gif" and "minterpolate" not in " ".join(jobs[-1])
        for job in jobs:
            subprocess.run(job, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        assert QImageReader(str(dest)).imageCount() == 24  # 2 s at 12 FPS.

print("gif OK")
