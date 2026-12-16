"""Long novels chapter by chapter, and long steps that go on after a stop."""

import app_path
import os
import tempfile

temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["KUMA_LANG"] = "ko"
os.environ["KUMA_STRATA_ROOT"] = temp.name
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

root = Path(temp.name)
(root / "control").mkdir()
(root / "control/strata.py").write_text("")

import monitor
from PySide6.QtCore import QSettings
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

ini = QSettings(str(root / "prefs.ini"), QSettings.IniFormat)
patch.object(monitor, "prefs", lambda: ini).start()  # Never the real settings.

import long_video
import novel
import workflows
from model_store import H3
from workflows import clean, link, node, problem

app = QApplication([])

# Reading the outline: a title, then one line per chapter.
title, plan = novel.read_outline("<think>x</think>\n제목: 등대의 비밀\n1. 소녀가 섬에 온다.\n2. 등대지기를 만난다.\n3. 비밀을 안다.", 3)
assert title == "등대의 비밀" and plan == ["소녀가 섬에 온다.", "등대지기를 만난다.", "비밀을 안다."]
title, plan = novel.read_outline("Chapter 1: A girl arrives.\nChapter 2: She meets the keeper.", 2)
assert title == "" and plan == ["A girl arrives.", "She meets the keeper."]
title, plan = novel.read_outline("# The Light\n- A.\n- B.\n- C.\n- D.", 3)
assert title == "The Light" and plan == ["A.", "B.", "C."]

# Each chapter sees the plan and the end of the chapter before.
asked = novel.chapter_messages("T", ["a", "b", "c"], 1, 1500, "x" * 5000 + "END")
assert "chapter 2 of 3" in asked[0]["content"] and "do not end it here" in asked[0]["content"]
assert asked[1]["content"].count("x") == novel.CARRY - 3
assert "END" in asked[1]["content"] and "Now write chapter 2: b" in asked[1]["content"]
last = novel.chapter_messages("T", ["a", "b", "c"], 2, 800)
assert "last chapter" in last[0]["content"] and "chapter before" not in last[1]["content"]
assert novel.tokens_for(2500) == 8192 and novel.tokens_for(800) == 3400

# Writing: stopped after two chapters, the next run goes on from the third.
calls = []


class Stop(Exception):
    pass


def complete(messages, tokens, stage=""):
    calls.append(stage)
    if "줄거리" in stage:
        return "Lighthouse\nOne.\nTwo.\nThree.\nFour."
    at = len([c for c in calls if "장" in c and "줄거리" not in c])
    if at == 3 and stop:
        raise Stop
    return f"{at}장\n\nChapter text {at}."


w = SimpleNamespace(complete=complete, check=lambda: None)
book = root / "book"
stop = True
try:
    novel.write(w, "idea", 4, 800, "", book)
    raise AssertionError("did not stop")
except Stop:
    pass
assert sorted(x.name for x in book.iterdir()) == ["001.txt", "002.txt", "outline.json"]
calls.clear()
stop = False
text = novel.write(w, "idea", 4, 800, "", book)
assert calls == ["장편소설 · 3/4장", "장편소설 · 4/4장"], calls  # No new outline, no chapter twice.
assert text.startswith("Lighthouse\n\n1장") and text.count("Chapter text") == 4

# A saved workflow keeps the novel step and its settings.
ask, book_node = node("ask"), node("novel", chapters=5, length=2500, words="1인칭")
flow = dict(id="flow1", name="n", nodes=[ask, book_node], links=[link(ask, book_node, "text")])
kept = clean(flow)
assert kept["nodes"][1] == book_node
assert clean(dict(flow, nodes=[dict(book_node, chapters=500, length=7)]))["nodes"][0]["chapters"] == 12
assert clean(dict(flow, nodes=[node("write", count=60)]))["nodes"][0]["count"] == 60

# Running it: missing words are named first, and the result is one text file.
out = root / "out"
out.mkdir()
w = SimpleNamespace(
    model=SimpleNamespace(currentData=lambda: "chat"),
    store=SimpleNamespace(missing=lambda name: [], root=root),
    image_access=SimpleNamespace(entries=lambda: {}, out=out),
    check=lambda: None, cancel=threading.Event(), stepMark="",
)  # fmt: skip
assert problem(w, flow, "") == ("무엇을 쓸지 적으세요.", book_node["id"])
assert problem(w, flow, "등대 이야기") is None
news = []
w.bus = SimpleNamespace(event=SimpleNamespace(emit=lambda kind, s: news.append((kind, s))))
calls.clear()
stop = True
w.complete = complete
try:
    workflows.run(w, flow, "등대 이야기", translate=False)
    raise AssertionError("did not stop")
except Stop:
    pass
told = [json.loads(x) for kind, x in news if kind == "flow"]
assert "멈춘 곳부터 이어서" in [x for x in told if x["state"] == "failed"][-1]["text"]  # The user is told a new run goes on.
runs = workflows.runs_folder(w.image_access, flow)
assert runs.is_dir()
stop = False
calls.clear()
made = workflows.run(w, flow, "등대 이야기", translate=False)
assert calls == ["장편소설 · 3/4장", "장편소설 · 4/4장"], calls
assert made[0].suffix == ".txt" and made[0].read_text("utf8").count("Chapter text") == 4
assert not runs.exists()  # Done: the parts are not kept.
assert any(json.loads(x)["text"] == "3/4장 쓰는 중" for kind, x in news if kind == "flow")

# A long video goes on from the first scene that is not done yet.
keep = root / "keep"
executed = []


def execute(w, args, cwd):
    folder = Path(next(a for a in args if a.endswith("scene.dgl"))).parent
    executed.append(folder.name)
    (folder / "scene.avi").write_bytes(b"avi")
    (folder / "scene.npy").write_bytes(b"npy")


joined = []
picture = QImage(8, 8, QImage.Format_RGB32)
video = SimpleNamespace(
    store=SimpleNamespace(root=root), videos=SimpleNamespace(folder=root / "videos"),
    check=lambda: None, free_gpu=lambda: None, stepMark="",
    bus=SimpleNamespace(event=SimpleNamespace(emit=lambda *a: None)),
)  # fmt: skip
with (
    patch("workflow_video.execute", execute),
    patch.object(long_video, "valid_video", lambda *a: True),
    patch.object(long_video, "frame_image", lambda *a: picture),
    patch.object(long_video, "join_videos", lambda made, dest, check: joined.append(made) or dest.write_bytes(b"j")),
):  # fmt: skip
    original = long_video.scene_args

    def failing(*a, **k):
        if k.get("folder") and k["folder"].name == "2" and not executed.count("2"):
            executed.append("x")
            raise Stop
        return original(*a, **k)

    with patch.object(long_video, "scene_args", failing):
        try:
            long_video.film(video, H3, ["a", "b", "c"], (512, 288), 56, 7, keep=keep)
            raise AssertionError("did not stop")
        except Stop:
            pass
    assert executed == ["0", "1", "x"] and (keep / "seed.txt").read_text() == "7"
    executed.clear()
    made = long_video.film(video, H3, ["a", "b", "c"], (512, 288), 56, 99, keep=keep)
    assert executed == ["2"], executed  # Scenes 1 and 2 were kept.
    assert [p.parent.name for p in joined[-1]] == ["0", "1", "2"]
    assert made.stem.endswith("_7")  # The first run's seed stays.
    again = long_video.film(video, H3, ["a", "b", "c"], (512, 288), 56, 99, keep=keep)
    assert again == made and executed == ["2"]  # Already joined.

# The page: the new templates, the length a long video will have, and the prompt box.
import studio
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel
from workflow_ui import open_workflows

studio.APP = root / "app"
studio.APP.mkdir()
page = studio.Studio()
open_workflows(page, "minute")
d = page.flowDialog
kinds = [n["type"] for n in d.flow["nodes"]]
assert kinds == ["ask", "write", "long_video", "export"], kinds
film_node = d.flow["nodes"][2]
d.canvas.scene().clearSelection()
d.canvas.boxes[film_node["id"]].setSelected(True)
d.show_fields()
shown = [x.text() for x in d.panel.findChildren(QLabel) if x.isVisibleTo(d.panel)]
assert "장면 14개 · 완성 길이 약 1:00" in shown, shown
assert any("이어서 만듭니다" in x for x in shown)
open_workflows(page, "novel")
assert [n["type"] for n in d.flow["nodes"]] == ["ask", "novel"]
assert "소설 아이디어" in d.prompt.placeholderText() and d.prompt.text() == ""
d.canvas.scene().clearSelection()
d.canvas.boxes[d.flow["nodes"][1]["id"]].setSelected(True)
d.show_fields()
shown = [x.text() for x in d.panel.findChildren(QLabel) if x.isVisibleTo(d.panel)]
assert "장 수" in shown and "한 장 길이" in shown
d.canvas.scene().clearSelection()
d.show_fields()
shown = [x.text() for x in d.panel.findChildren(QLabel) if x.isVisibleTo(d.panel)]
assert "1. 그릴 것\n2. 장편소설 · LLM" in shown, shown  # The order it runs in.
ran = []
with patch.object(d, "run", lambda: ran.append(d.prompt.text())):
    d.prompt.returnPressed.disconnect()
    d.prompt.returnPressed.connect(d.run)
    d.prompt.setFocus()
    QTest.keyClicks(d.prompt, "line one")
    QTest.keyClick(d.prompt, Qt.Key_Return, Qt.ShiftModifier)  # A new line, not a run.
    QTest.keyClicks(d.prompt, "line two")
    assert not ran
    QTest.keyClick(d.prompt, Qt.Key_Return)
assert ran == ["line one\nline two"], ran
assert d.prompt.height() > d.prompt.fontMetrics().lineSpacing() * 2  # Grew to two lines.
page.close()

print("novel OK")
