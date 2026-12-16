"""Long videos: scene scripts, joining clips, and the write and long video steps."""

import app_path
import os
import struct
import subprocess
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["KUMA_LANG"] = "ko"
os.environ["KUMA_STRATA_ROOT"] = temp.name
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QColor, QGuiApplication, QImage

import long_video
import workflows
import writing
from model_store import EROS, H3
from video import frame_image, index_video, join_videos
from workflows import clean, link, node, problem

app = QGuiApplication([])
root = Path(temp.name)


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


# How much each scene adds, as the script works it out.
assert long_video.carried(56) == 22 and long_video.carried(124) == 22
assert long_video.carried(39) == 5  # Half a short scene at most.
assert long_video.new_frames(90, True) == 90 and long_video.new_frames(90, False) == 68
assert long_video.total_frames(90, 3) == 90 + 68 * 2

# Scenes are lines. Numbers and bullets a writer adds are dropped.
written = "1. A fox wakes up.\n\n- The fox walks to the river.\nScene 3: It drinks.\n장면 4) 해가 진다."
assert long_video.scenes_in([written]) == [
    "A fox wakes up.", "The fox walks to the river.", "It drinks.", "해가 진다."
]  # fmt: skip
reply = "<think>plan</think>\nThe fox wakes up in the den.\nok\nThe fox walks to the river bank."
assert writing.answer("scenes", reply, 5) == (
    "The fox wakes up in the den.\nThe fox walks to the river bank."
)
assert writing.answer("scenes", "\n".join(f"Shot {i} of the fox here." for i in range(9)), 3).count("\n") == 2
assert writing.answer("prompt", "<think>x</think> A fox. ") == "A fox."
assert "exactly 4 lines" in writing.messages("scenes", "story", 4, 3)[0]["content"]

# Three kinds of scene script, each with the right inputs filled in.
for name, extra in (("a", {}), ("b", dict(first_frame=root / "f.png")), ("c", dict(previous=root / "p.npy", first_frame=root / "f.png"))):  # fmt: skip
    folder = root / name
    folder.mkdir()
    args = long_video.scene_args(
        root, EROS, "a fox", (512, 288), 90, 5, folder / "o.avi", folder / "o.npy", folder=folder, **extra
    )  # fmt: skip
    text = (folder / "scene.dgl").read_text("utf8")
    assert args[args.index("--dgl-input") + 1] == "prompt=a fox"
    assert "frames = 90" in text and "steps = 8" in text and "seed = 5" in text
    assert ("tensor::load(previous_path)" in text) == (name == "c")
    assert ("keyframe_indices" in text) == (name == "b")
    assert ("media = [seen]" in text) == (name == "c")  # A later scene looks at the last frame.
    assert "connectors_path" in text and 'params_backend = "cpu"' not in text
engine = Path(r"F:\Strata\Image\sd-cli.exe")
if engine.is_file():  # The engine checks the scripts without loading models.
    for name in "abc":
        done = subprocess.run(
            [str(engine), "-M", "dgl", "--script", str(root / name / "scene.dgl"),
             "--dgl-input", "prompt=x", "--check"],
            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )  # fmt: skip
        assert done.returncode == 0, done.stdout[-400:]

# Joined clips keep every frame in order, and the counts in the header add up.
one, two = movie(root / "1.avi", 5, 10), movie(root / "2.avi", 3, 100)
joined = join_videos([one, two], root / "joined.avi")
size, pictures, sound = index_video(joined)
assert size == (64, 32) and len(pictures) == 8 and sound
shades = [frame_image(joined, i).pixelColor(3, 3).red() for i in range(1, 9)]
assert shades[:5] == sorted(shades[:5]) and shades[5] > 90 and shades[4] < 30
head = joined.read_bytes()[:4096]
lengths = [struct.unpack_from("<I", head, i + 8 + 32)[0] for i in range(len(head)) if head[i : i + 4] == b"strh"]
assert lengths == [8, 80]
assert struct.unpack_from("<I", head, 4)[0] + 8 == joined.stat().st_size
try:
    join_videos([one, movie(root / "3.avi", 2, 50, sound=False)], root / "bad.avi")
    raise AssertionError("joined clips with and without sound")
except ValueError:
    pass

# A saved workflow keeps the new steps and their settings.
ask, writer, film = node("ask"), node("write", count=3), node("long_video", model=EROS, frames=124)
export = node("export")
flow = dict(
    name="story", nodes=[ask, writer, film, export],
    links=[link(ask, writer, "text"), link(writer, film, "text"), link(film, export, "video")],
)  # fmt: skip
kept = clean(flow)
assert [n["type"] for n in kept["nodes"]] == ["ask", "write", "long_video", "export"]
assert kept["nodes"][1]["count"] == 3 and kept["nodes"][2]["frames"] == 124
assert len(kept["links"]) == 3
broken = clean(dict(flow, nodes=[dict(writer, task="poem", count=99)], links=[]))
assert broken["nodes"][0]["task"] == "scenes" and broken["nodes"][0]["count"] == 6
assert workflows.scene_seconds(flow, writer) == 4  # (124 - 22) / 24

# What is missing is named before anything runs.
missing = []
w = SimpleNamespace(
    model=SimpleNamespace(currentData=lambda: "chat"),
    store=SimpleNamespace(missing=lambda name: missing, root=root),
    image_access=SimpleNamespace(entries=lambda: {}, out=root / "out"),
)
(root / "out").mkdir()
assert problem(w, flow, "") == ("무엇을 쓸지 적으세요.", writer["id"])
assert problem(w, flow, "a fox's day", source=False) is None
w.model.currentData = lambda: None
assert problem(w, flow, "a fox's day")[1] == writer["id"]
w.model.currentData = lambda: "chat"
missing.append({"dest": "x"})
assert problem(w, flow, "a fox's day")[1] == film["id"]
missing.clear()
lone = dict(name="x", nodes=[film], links=[])
assert problem(w, lone, "")[1] == film["id"]  # No scenes joined to it.

# Running: the model writes first, then the scenes are made in that order.
calls, news = [], []
w.write_text = lambda *a: calls.append(a) or "1. The fox wakes.\n2. The fox runs."
w.check = lambda: None
w.cancel = threading.Event()
w.stepMark = ""
w.bus = SimpleNamespace(event=SimpleNamespace(emit=lambda kind, s: news.append((kind, s))))


def fake_film(w, model, scenes, size, frames, seed, first, tell, keep):
    assert keep.parent == workflows.runs_folder(w.image_access, flow)  # Kept for a new run.
    calls.append((model, scenes, size, frames, first))
    tell(1, len(scenes))
    return root / "long.avi"


with patch.object(long_video, "film", fake_film):
    flow = dict(flow, id="f", nodes=[ask, writer, dict(film, words="watercolor")], links=flow["links"][:2])
    made = workflows.run(w, flow, "a fox's day", translate=False)
assert calls[0] == ("scenes", "a fox's day", 3, 4, "")
assert calls[1] == (EROS, ["The fox wakes. watercolor", "The fox runs. watercolor"], (512, 288), 124, None)
assert made == [root / "long.avi"]
told = [x for kind, x in news if kind == "flow"]
assert any('"text": "1. The fox wakes.' in x for x in told)  # The editor shows what was written.
assert any("2/2" in x for x in told)
saved = next((root / "out").glob("*.txt"))
assert saved.read_text("utf8").startswith("1. The fox wakes.")

print("long video OK")
