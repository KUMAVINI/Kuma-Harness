"""Long videos: scene scripts, joining clips, and the write and long video steps."""

import app_path
import os
import json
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


def test_wan_long():
    from scene_guides import durations
    from video import valid_video
    name = "Test Wan"
    spec = dict(family="wan22-i2v", files=[dict(dest=x) for x in ("high", "low", "text", "vae")])
    w = SimpleNamespace(store=SimpleNamespace(root=root), videos=SimpleNamespace(folder=root / "wan"),
                        stepMark="", check=lambda: None, free_gpu=lambda: None,
                        bus=SimpleNamespace(event=SimpleNamespace(emit=lambda *args: None)))
    keep = root / "wan-parts"
    still = QImage(64, 32, QImage.Format_RGB32)
    still.fill(QColor("blue"))
    assert still.save(str(root / "blue.png"))
    guides = {"slots": {"1": {"path": str(root / "blue.png")}, "3": {"path": str(root / "blue.png")}}}
    calls = []

    def render(worker, cmd, folder):
        calls.append(Path(cmd[cmd.index("--init-img") + 1]).name)
        movie(Path(cmd[cmd.index("-o") + 1]), 9, 32, False)

    with patch.dict(long_video.MODELS, {name: spec}), patch("workflow_video.execute", render):
        # Scene 1 hands over 2 frames before its soft end; scene 3 is a cut and keeps all.
        assert durations(dict(model=name, frames=9, guides=guides), 3) == [0.292, 0.333, 0.375]
        def run(**kw):
            return long_video.film(w, name, ["one", "two", "three"], (64, 32), 9, 42,
                                   keep=keep, guides=guides, **kw)
        made = run()
        assert valid_video(made, (64, 32), 24, False)
        # What the workflow shows: 3 continuing scenes, plus what the cut keeps.
        assert long_video.total_frames(9, 3, name) == 9 + 2 * (9 - 1 - 2) == 24 - 3
        assert calls == ["guide.png", "last.png", "guide.png"]
        # The next scene starts from frame 7 of 9 (shade 38), not the raw last one (40).
        handoff = QImage(str(keep / "0" / "last.png")).pixelColor(3, 3).red()
        assert abs(handoff - 38) <= 2, handoff
        # Joined: scene 1 frames 1-7, then scene 2 without its repeated first frame.
        assert abs(frame_image(made, 7).pixelColor(3, 3).red() - 38) <= 2
        assert abs(frame_image(made, 8).pixelColor(3, 3).red() - 33) <= 2
        (keep / "film.txt").unlink()
        assert valid_video(run(), (64, 32), 24, False)
        assert len(calls) == 3
        # A scene kept from before the sharper handoff ended on its real last frame.
        (keep / "0" / "handoff.txt").unlink()
        (keep / "film.txt").unlink()
        assert valid_video(run(), (64, 32), 26, False)
        assert len(calls) == 3
        assert valid_video(run(redo=2, only_scene=True), (64, 32), 26, False)
        assert calls[3:] == ["last.png"]


test_wan_long()


def test_join_drops_last():
    a, b = movie(root / "drop-a.avi", 5, 40, False), movie(root / "drop-b.avi", 5, 90, False)
    joined = join_videos([a, b], root / "drop.avi", skip_first={1}, drop_last={0: 2})
    size, pictures, _ = index_video(joined)
    assert len(pictures) == 3 + 4
    assert abs(frame_image(joined, 3).pixelColor(1, 1).red() - 42) <= 2
    assert abs(frame_image(joined, 4).pixelColor(1, 1).red() - 91) <= 2


test_join_drops_last()


def test_colour_held_to_reference():
    from continuity import match_color
    ref = QImage(64, 32, QImage.Format_RGB32)
    ref.fill(QColor(100, 100, 100))
    assert ref.save(str(root / "palette.png"))
    before, after = movie(root / "hold-a.avi", 30, 100, False), movie(root / "hold-b.avi", 30, 125, False)
    seam = match_color(before, after)
    held = match_color(before, after, root / "palette.png")
    late = frame_image(after, 30)
    # The seam alone leaves later frames as they were; the reference pulls them back.
    assert seam(late, 29).pixelColor(1, 1).red() == late.pixelColor(1, 1).red()
    assert held(late, 29).pixelColor(1, 1).red() < late.pixelColor(1, 1).red()
    # At the seam both still meet the scene before.
    first = frame_image(after, "first")
    end = frame_image(before, "last").pixelColor(1, 1).red()
    assert abs(held(first, 0).pixelColor(1, 1).red() - end) <= 2
    # Never more than a small nudge: the scene may have its own light.
    far = movie(root / "hold-c.avi", 30, 200, False)
    pulled = match_color(far, far, root / "palette.png")(frame_image(far, 30), 29)
    assert frame_image(far, 30).pixelColor(1, 1).red() - pulled.pixelColor(1, 1).red() <= 8


test_colour_held_to_reference()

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
    # The first picture is held as frame one while the rest is made.
    assert ("media = [picture[:, :, 0]]" in text and "denoise_mask = mask" in text) == (name == "b")
    assert "keyframe_indices" not in text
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
broken = clean(dict(flow, nodes=[dict(writer, task="poem", count=workflows.SCENES_MAX + 1)], links=[]))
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
w.write_text = lambda *a: calls.append(a) or "1. The fox wakes.\n2. The fox runs.\n3. The fox rests."
w.check = lambda: None
w.cancel = threading.Event()
w.stepMark = ""
w.bus = SimpleNamespace(event=SimpleNamespace(emit=lambda kind, s: news.append((kind, s))))


def fake_film(w, model, scenes, size, frames, seed, first, tell, keep):
    assert keep.parent == workflows.runs_folder(w.image_access, flow)  # Kept for a new run.
    calls.append((model, scenes, size, frames, first))
    tell(len(scenes) - 1, len(scenes))
    return root / "long.avi"


with patch.object(long_video, "film", fake_film):
    flow = dict(flow, id="f", nodes=[ask, writer, dict(film, words="watercolor", consistent=False)], links=flow["links"][:2])
    made = workflows.run(w, flow, "a fox's day", translate=False)
assert calls[0] == ("scenes", "a fox's day", 3, 4, "")
assert calls[1] == (EROS, ["The fox wakes. watercolor", "The fox runs. watercolor", "The fox rests. watercolor"], (512, 288), 124, None)
assert made == [root / "long.avi"]
told = [x for kind, x in news if kind == "flow"]
assert any('"text": "1. The fox wakes.' in x for x in told)  # The editor shows what was written.
assert any("3/3" in x for x in told)
saved = next((root / "out").glob("*.txt"))
assert saved.read_text("utf8").startswith("1. The fox wakes.")

# Scenes written by hand: one field a scene, in order, the empty ones left out.
hand = node("scene_text", parts=["The fox wakes.\nIt yawns.", "  ", "The fox runs."])
assert workflows.scene_lines(hand) == "The fox wakes. It yawns.\nThe fox runs."
assert clean(dict(name="h", nodes=[hand], links=[]))["nodes"][0]["parts"] == hand["parts"]
odd = clean(dict(name="h", nodes=[dict(hand, parts=[1, "x" * 5000] + ["a"] * 200)], links=[]))["nodes"][0]["parts"]
assert odd[0] == "x" * workflows.PART_MAX and len(odd) == workflows.SCENES_MAX
assert clean(dict(name="h", nodes=[dict(hand, parts="no")], links=[]))["nodes"][0]["parts"] == ["", "", ""]
assert node("scene_text") not in workflows.draws(dict(nodes=[node("scene_text")], links=[]))

# Going on from a video: the film starts at its last frame and is joined after it.
clip = node("clip", path=str(movie(root / "before.avi", 4, 40)))
going = dict(film, size="64x32", consistent=False, words="")
cont = dict(id="cont", name="c", nodes=[hand, clip, going],
            links=[link(hand, going, "text"), link(clip, going, "video")])  # fmt: skip
assert clean(cont)["links"] == cont["links"]
assert problem(w, cont, "") is None
seen_first = []


def continued(w, model, scenes, size, frames, seed, first, tell, keep):
    seen_first.append((scenes, first.pixelColor(3, 3).red()))
    return movie(root / "after.avi", 3, 150)


with patch.object(long_video, "film", continued):
    made = workflows.run(w, cont, "", translate=False)
assert seen_first[0][0] == ["The fox wakes. It yawns.", "The fox runs."]
assert abs(seen_first[0][1] - 43) <= 4  # The last frame of the video before.
size, pictures, sound = index_video(made[0])
assert made[0].name == "after-continued.avi" and len(pictures) == 7 and sound
assert frame_image(made[0], 4).pixelColor(3, 3).red() < 60 and frame_image(made[0], 5).pixelColor(3, 3).red() > 140
# What cannot be joined is named before anything runs.
wrong_size = dict(cont, nodes=[hand, clip, dict(going, size="512x288")])
assert "64×32" in problem(w, wrong_size, "")[0]
quiet = dict(clip, path=str(movie(root / "quiet.avi", 2, 40, sound=False)))
assert "소리" in problem(w, dict(cont, nodes=[hand, quiet, going]), "")[0]
assert problem(w, dict(cont, nodes=[hand, dict(clip, path=""), going]))[1] == clip["id"]
start = node("open", path=str(root / "f.png"))
both = dict(cont, nodes=[hand, clip, start, going], links=cont["links"] + [link(start, going, "image")])
assert problem(w, both, "") == ("시작 이미지와 이어 만들 영상 중 하나만 이어 주세요.", going["id"])

# A short script must never silently reduce a requested 28-clip film to 23.
short_flow = dict(flow, id="short", nodes=[ask, dict(writer, count=28), flow["nodes"][-1]])
def fox_lines(count):
    return "\n".join(f"The fox takes step {i}." for i in range(count))

with patch.object(long_video, "film", return_value=root / "complete.avi") as renderer:
    with patch.object(w, "write_text", side_effect=[fox_lines(23), fox_lines(28)]) as write:
        workflows.run(w, short_flow, "fox", translate=False)
        assert write.call_count == 2 and len(renderer.call_args.args[2]) == 28
    renderer.reset_mock()
    with patch.object(w, "write_text", return_value=fox_lines(23)):
        try:
            workflows.run(w, short_flow, "another fox", translate=False)
        except ValueError as exc:
            assert "28" in str(exc) and "23" in str(exc)
        else:
            raise AssertionError("short draft reached rendering")
        renderer.assert_not_called()

# A locked workflow uses one appearance description, compares retries and
# keeps the matching latent as well as the selected video.

locked = dict(film, consistent=True, retries=1, redo=0, color_match=True, steps=13,
              size="64x32", frames=56, seed=7, words="Ink illustration.")
graph = dict(flow, id="locked", nodes=[ask, writer, locked])
assert clean(graph)["nodes"][-1]["consistent"]
assert clean(graph)["nodes"][-1]["retries"] == 1
assert clean(graph)["nodes"][-1]["steps"] == 13
assert clean(dict(graph, nodes=[dict(locked, steps=201)]))["nodes"][0]["steps"] == 0
assert long_video.default_steps(H3) == 20 and long_video.default_steps(EROS) == 8
w.videos = SimpleNamespace(folder=root / "render")
w.free_gpu = lambda: None
written_tasks, generated = [], []


def describe(task, *args):
    written_tasks.append(task)
    if task == "free":
        return "Small fox with two white ears."
    return "The fox opens its eyes.\nThe fox turns around.\nThe fox sits down."


def render(worker, command, folder):
    script = Path(command[command.index("--script") + 1])
    trial = script.parent
    retry = trial.name.startswith("retry-")
    index = int(trial.parent.name if retry else trial.name)
    generated.append((index, retry))
    assert f"    steps = {locked['steps']}\n" in script.read_text("utf8")
    assert "Small fox with two white ears." in command[command.index("--dgl-input") + 1]
    if index:
        assert "anchor_path" in script.read_text("utf8")
        assert 'make_rng("cuda", seed = 7)' in script.read_text("utf8")
    # A severe cut on scene 2 gets better on retry. Scene 3 gets worse.
    shade = [(10, 10), (180, 75), (160, 200)][index][int(retry)]
    movie(trial / "scene.avi", 34 if index else 56, shade)
    (trial / "scene.npy").write_bytes(bytes([shade]))


w.write_text = describe
with patch("workflow_video.execute", render):
    first_result = workflows.run(w, graph, "fox", translate=False)[0]
    assert written_tasks == ["free", "scenes"]
    assert generated == [(0, False), (1, False), (1, True), (2, False), (2, True)], generated
    checkpoint = next((root / "out" / "workflow-continuity").rglob("film.txt")).parent
    for index, expected in [(1, 75), (2, 160)]:
        part = checkpoint / str(index)
        assert (part / "scene.npy").read_bytes() == bytes([expected])
        assert abs(frame_image(part / "scene.avi", "first").pixelColor(0, 0).red() - expected) < 3
        assert json.loads((part / "quality.json").read_text("utf8"))["selected"] == (index == 1)
    assert len(index_video(first_result)[1]) == 124 and index_video(first_result)[2]
    assert abs(frame_image(first_result, 57).pixelColor(0, 0).red() - 65) < 3
    generated.clear()
    assert workflows.run(w, graph, "fox", translate=False)[0] == first_result
    assert not generated
    locked["redo"] = 3
    second_result = workflows.run(w, graph, "fox", translate=False)[0]
    assert generated == [(2, False), (2, True)]
    assert first_result != second_result and first_result.is_file()
    assert written_tasks == ["free", "scenes"]
    # Every scene made but stopped before joining: a redo still makes the scenes again.
    generated.clear()
    (checkpoint / "film.txt").unlink()
    assert workflows.run(w, graph, "fox", translate=False)[0] != second_result
    assert generated == [(2, False), (2, True)], generated
    if engine.is_file():
        checked = subprocess.run(
            [str(engine), "-M", "dgl", "--script", str(checkpoint / "2/scene.dgl"),
             "--dgl-input", "prompt=x", "--check"],
            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        assert checked.returncode == 0, checked.stdout[-500:]
    generated.clear()
    locked.update(steps=17, redo=0)
    assert workflows.run(w, graph, "fox", translate=False)[0] != second_result
    assert generated[0] == (0, False)
print("continuity OK")


# The same three-clip review can be used with and without live frame correction.
import storyboard

# Catch accidental replay across the boundary between two batches.
previous = {"id": 8, "action": "The fox opens the door.", "end": "Door open."}
def repeat_reply(messages, *args, **kwargs):
    body = json.loads(messages[1]["content"])
    if "flagged_ids" in body:
        assert body["flagged_ids"] == [9]
        return json.dumps([dict(id=9, action="The fox enters.", end="Inside.")])
    return json.dumps([dict(previous, id=9)])

with patch.object(w, "complete", repeat_reply, create=True):
    fixed = storyboard.request(w, storyboard.DRAFT, {"previous": [previous]}, [9], "test")
    assert fixed[0]["action"] == "The fox enters."

# Common slips around a correct answer still read; a reply that cannot be read is kept.
two = [dict(id=1, action="The fox sits.", end="Seated."), dict(id=2, action="The fox naps.", end="Asleep.")]
plain = json.dumps(two)
for reply in (
    "Here are the clips:\n```json\n" + plain + "\n```\nDone.",
    "<think>[draft]</think>" + plain,
    plain.replace("}]", "},]").replace('"Seated."}', '"Seated.",}'),
    json.dumps({"clips": [dict(two[1], id="2"), dict(two[0], id="clip 1"), dict(id=3, action="x", end="y")]}),
    "Note [1] first. " + plain,
    json.dumps([{k: v for k, v in r.items() if k != "id"} for r in two]),
):
    assert storyboard.decode(reply, [1, 2], "end") == two, reply
for reply in ("[]", plain[:-30], json.dumps(two[:1]), json.dumps([dict(two[0], action=""), two[1]]),
              json.dumps([two[0], {"action": "No id.", "end": "?"}])):
    try:
        storyboard.decode(reply, [1, 2], "end")
    except ValueError:
        pass
    else:
        raise AssertionError(reply)
kept = Path(tempfile.mkdtemp()) / "failed-draft-0.txt"
with patch.object(w, "complete", lambda *a, **k: "not json", create=True):
    try:
        storyboard.request(w, storyboard.DRAFT, {}, [1, 2], "test", failed=kept)
    except ValueError as error:
        assert "1~2" in str(error)
    else:
        raise AssertionError("unreadable reply accepted")
assert kept.read_text("utf8") == "not json"

checks, observed, released = [], [], []
w.free_gpu = lambda: released.append(True)
w.model.currentData = lambda: "chat"
w.catalog = SimpleNamespace(base={"local":"chat"}, items={})


def complete(messages, tokens, stage, images=()):
    payload = json.loads(messages[-1]["content"])
    assert w.writerKey == "chat" and w.writerHeat == 0.3
    if images:
        assert len(images) == 1
        shade = QImage.fromData(images[0]).pixelColor(0, 0).red()
        observed.append(shade)
        if payload["id"] == 3:
            assert "adjusted motion 2" in payload["previous_prompt"]
        return json.dumps([dict(id=payload["id"], start=f"observed {shade}", action=f"adjusted motion {payload['id']}")])
    checks.append(payload)
    if len(checks) == 1:
        return "[]"  # Retry a malformed or truncated answer before starting the GPU.
    return json.dumps([dict(id=c["id"], action=f"step {c['id']}", end=f"position {c['id']}") for c in payload["clips"]])


w.complete = complete
locked.update(story_mode="enhanced")
assert clean(graph)["nodes"][-1]["story_mode"] == "enhanced"
assert clean(dict(graph,nodes=[dict(locked, story_mode="unknown")]))["nodes"][0]["story_mode"] == "normal"
with patch("workflow_video.execute", render):
    enhanced = workflows.run(w, graph, "fox", translate=False)[0]
    assert len(checks)==2 and not observed
    assert [x["seconds"] for x in checks[-1]["clips"]] == [2.333, 1.417, 1.417]
    review_root = root / "out/workflow-continuity"
    path=next(p.parent for p in review_root.rglob("film.txt") if p.read_text("utf8")==str(enhanced))
    assert "position 1 Continue: step 2" in (path/"1/prompt.txt").read_text("utf8")
    locked.update(story_mode="precise")
    assert problem(w,graph,"fox") is None
    w.catalog.base.clear()
    assert "Vision" in problem(w,graph,"fox")[0]
    w.catalog.base["local"]="chat"
    released.clear()
    precise=workflows.run(w,graph,"fox",translate=False)[0]
    assert precise!=enhanced and len(checks)==2 and len(released)==3
    assert len(observed)==2 and abs(observed[0]-65)<3 and abs(observed[1]-108)<3, observed
    assert w.writerKey is None and w.writerHeat is None
    assert workflows.run(w,graph,"fox",translate=False)[0]==precise and len(observed)==2
    locked["redo"]=3
    workflows.run(w,graph,"fox",translate=False)
    assert len(observed)==3 and len(checks)==2

checks.clear()
lines=[f"clip {i}" for i in range(28)]
reviewed=storyboard.review(w,"chat",root/"plan",lines,[3]+[2.125]*27,"fox")
assert len(reviewed)==28 and checks[-1]["previous"][-1]["end"]=="position 24"
assert storyboard.planned(reviewed)[8]=="Starting position: position 8 Continue: step 9"
assert len(checks)==5
print("story modes OK")


# The writing step owns the outline, batches and reviews. A direct film
# connection must consume the exact state without requesting another review.
events = []
film_prompts = []


def script_reply(messages, tokens, stage, images=()):
    system = messages[0]["content"]
    body = json.loads(messages[1]["content"])
    if system == storyboard.OUTLINE:
        events.append("outline")
        assert body["clips"] == 28
        assert body["following_seconds"] == 2.125
        assert "Locked camera" in body["direction"]
        assert "Slow progression" in body["direction"]
        return "A fox carries a book across a room and leaves it on a desk."
    if images:
        events.append("vision")
        assert "Locked camera" in body["direction"]
        return json.dumps([dict(id=body["id"],start="carrying a book", action="walking")])
    draft = system == storyboard.DRAFT
    clips = body["clips"]
    first_id = clips[0]["id"]
    assert w.writerHeat == (writer["heat"] if draft else 0.3)
    if first_id > 1:
        assert body["previous"][-1]["end"] == f"holding book {first_id-1}"
    if not draft:
        assert "planned_end" in clips[0]
    events.append(("draft" if draft else "review", len(clips)))
    return json.dumps([dict(id=x["id"],action=f"move {x['id']}",end=f"holding book {x['id']}") for x in clips])


def capture(w, model, scenes, size, frames, seed, first, tell, keep, **kwargs):
    film_prompts.append(scenes)
    if kwargs.get("adjust"):
        png = root / "last-test.png"
        png.write_bytes(b"mock frame")
        assert "carrying a book" in kwargs["adjust"](1,png,scenes[0])
    return root / "fake.avi"


writer.update(count=28, script_mode="enhanced", pace="slow", camera="fixed", reviews=1)
locked.update(story_mode="enhanced",frames=73,redo=0)
w.complete=script_reply
with patch("long_video.film",capture):
    workflows.run(w,graph,"fox",translate=False)
    assert events==["outline"]+[("draft",8)]*3+[("draft",4)]+[("review",8)]*3+[("review",4)],events
    assert len(film_prompts[-1])==28 and "holding book 8 Continue: move 9" in film_prompts[-1][8]
    events.clear()
    workflows.run(w,graph,"fox",translate=False)
    assert not events
    writer["reviews"]=3
    workflows.run(w,graph,"fox",translate=False)
    assert len(events)==8 and all(event[0]=="review" for event in events)
    writer.update(script_mode="precise",reviews=0)
    locked["story_mode"]="precise"
    events.clear()
    workflows.run(w,graph,"fox",translate=False)
    assert events==["outline"]+[("draft",4)]*7+["vision"],events
    stored=clean(graph)["nodes"][1]
    assert (stored["script_mode"],stored["pace"],stored["camera"],stored["reviews"])==("precise","slow","fixed",0)
    bad=clean(dict(graph,nodes=[dict(writer,reviews=5,pace="wrong",camera=[])],links=[]))["nodes"][0]
    assert bad["reviews"]==1 and bad["pace"]=="normal" and bad["camera"]=="natural"
print("script continuity OK")


# Interrupt the second draft batch and resume without rewriting the opening.
events.clear()
def interrupted(messages, *args, **kwargs):
    if messages[0]["content"] == storyboard.DRAFT:
        if json.loads(messages[1]["content"])["clips"][0]["id"] == 5:
            raise InterruptedError
    return script_reply(messages, *args, **kwargs)


w.complete = interrupted
with patch("long_video.film",capture):
    try:
        workflows.run(w,graph,"another fox",translate=False)
    except InterruptedError:
        pass
    else:
        raise AssertionError("expected an interrupted draft")
    assert events == ["outline", ("draft",4)]
    w.complete = script_reply
    workflows.run(w,graph,"another fox",translate=False)
    assert events == ["outline"] + [("draft",4)]*7 + ["vision"], events
print("writer resume OK")

