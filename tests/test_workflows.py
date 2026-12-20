"""Image workflows: the chart, saving, running the branches, and running from chat."""

import app_path
import os
import tempfile

temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["KUMA_LANG"] = "ko"  # These checks look for the Korean text.
os.environ["KUMA_STRATA_ROOT"] = temp.name
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import copy
import json
import time
from pathlib import Path
from unittest.mock import patch

import studio
import workflow_ui
from image_tools import UPSCALERS, image_request
from mcp_tools import ToolError
from model_store import H3
from PySide6.QtCore import QBuffer, QIODevice, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QMessageBox
from video import FRAMES, frame_image, index_video
from workflows import Workflows, by_id, clean, draws, inputs, join, link, node, problem, results

app = QApplication([])
root = Path(temp.name).resolve()
home = root / "app"
for p in (home, root / "Image/krea2", root / "Image/upscalers"):
    p.mkdir(parents=True)
studio.APP = home
for f in UPSCALERS.values():
    (root / "Image/upscalers" / f).touch()
runs, slow, fail, starts = [], [], [], []


def movie(out, size, frames, sound):
    """A small AVI like sd-cli's. Every frame has its own shade."""
    import struct

    def chunk(tag, data):
        return tag + struct.pack("<I", len(data)) + data + bytes(len(data) % 2)

    body = b""
    for i in range(frames):
        img, buf = QImage(*size, QImage.Format_RGB32), QBuffer()
        img.fill(QColor(i * 10, i * 10, i * 10))
        buf.open(QIODevice.WriteOnly)
        img.save(buf, "JPEG", 95)
        body += chunk(b"00dc", bytes(buf.data()))
    body += chunk(b"01wb", b"data") if sound else b""
    head = struct.pack("<14I", 41667, 0, 0, 272, frames, 0, 2, 0, *size, 0, 0, 0, 0)
    out.write_bytes(
        chunk(
            b"RIFF",
            b"AVI " + chunk(b"avih", head)
            + chunk(b"strh", b"vidsMJPG" + bytes(48)) + chunk(b"strf", bytes(40))
            + chunk(b"LIST", b"movi" + body) + chunk(b"idx1", b""),
        )
    )  # fmt: skip


class Process:
    """Stands in for sd-cli and writes a picture where it was asked to."""

    pid = 0

    def __init__(self, args, **_):
        runs.append(args)
        self.returncode = 1 if fail and len(runs) >= fail[0] else 0
        out = next((a[12:] for a in args if a.startswith("output_path=")), None)
        out = out or args[args.index("-o") + 1]
        if out.endswith(".avi"):
            size = [int(args[args.index(k) + 1]) for k in ("-W", "-H")]
            count = int(args[args.index("--video-frames") + 1])
            if "--init-img" in args:
                starts.append(QImage(args[args.index("--init-img") + 1]))
            if not self.returncode:
                movie(Path(out), size, count, "--audio-vae" in args)
            return
        img = QImage(64, 48, QImage.Format_RGB32)
        if "upscale" in args:
            old = QImage(args[args.index("-i") + 1])
            img = QImage(old.width() * 4, old.height() * 4, QImage.Format_RGB32)
        img.fill(QColor("teal"))
        if not self.returncode:
            assert img.save(out, "PNG")

    def poll(self):
        return None if slow else self.returncode


def wait(w):
    end = time.monotonic() + 15
    while w.busy or w.waiting:
        assert time.monotonic() < end, "did not finish"
        QTest.qWait(20)


with (
    patch.object(studio, "models", lambda: ""),
    patch.object(studio.sp, "Popen", Process),
    patch("image_extras.sp.Popen", Process),
    patch.object(studio, "stop", lambda p: slow.clear()),
):
    w = studio.Studio()
    w.catalog.images = {
        "WAI Illustrious v17": "wai.safetensors",
        "Krea 2": "krea.gguf",
    }
    own = dict(id="e" * 32, kind="image", name="Other Krea", path="o.st", krea=True)
    w.catalog.items[own["id"]] = own | {"turbo": False}
    w.catalog.fill(w)
    w.translated = []
    w.translate_prompt = lambda text, entry, editing: (
        w.translated.append((text, entry["name"], editing)) or f"EN{len(w.translated)}"
    )

    # It opens with a small chart that is not saved yet.
    workflow_ui.open_workflows(w)
    d = w.flowDialog
    c = d.canvas
    QTest.qWait(50)
    kinds = lambda: [n["type"] for n in d.flow["nodes"]]
    of = lambda kind: next(n for n in d.flow["nodes"] if n["type"] == kind)
    assert kinds() == ["ask", "make", "enlarge"] and len(d.flow["links"]) == 2
    assert d.pick.count() == 0 and not d.remove.isEnabled()

    # The quick add buttons never widen the page: those that do not fit stay in the menu.
    quick = d.rowAdders
    assert d.minimumSizeHint().width() < 700
    d.resize(1600, d.height())
    d.fit_adders()
    assert all(not b.isHidden() for b in quick)
    d.resize(700, d.height())
    d.fit_adders()
    shown = [not b.isHidden() for b in quick]
    assert not all(shown) and shown == sorted(shown, reverse=True), shown
    assert len(d.menu.actions()) == len(d.adders)
    d.resize(1600, d.height())
    d.fit_adders()
    assert not w.workflows.path.exists()
    d.run()
    assert d.note.text() == "무엇을 그릴지 적으세요." and not runs
    assert c.boxes[of("make")["id"]].state == "wrong"

    def spot(n, port):
        box = c.boxes[n["id"]]
        at = box.pos() + (box.port(port) if port else QPointF(95, 12))
        return c.mapFromScene(at)

    def drag(a, b):
        view = c.viewport()
        QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, a)
        QTest.mouseMove(view, b)
        QTest.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, b)

    # A line pulled from a dot to another box joins them; the picture can branch.
    make, ask, big = of("make"), of("ask"), of("enlarge")
    d.add("edit", QPointF(500, 330))
    edit = of("edit")
    assert edit["model"] == "Krea 2" and d.editors() == ["WAI Illustrious v17", "Krea 2"]
    assert not inputs(d.flow, edit, "image")
    c.fit()
    drag(spot(make, "out"), spot(edit, "image"))
    assert inputs(d.flow, edit, "image") == [make] == inputs(d.flow, big, "image")

    # Pulling a line off and dropping it on a box moves it.
    drag(spot(big, "image"), spot(edit, None))
    assert not inputs(d.flow, big, "image")
    drag(spot(edit, "out"), spot(big, None))
    assert inputs(d.flow, big, "image") == [edit]
    d.undo()
    d.undo()
    assert inputs(d.flow, of("enlarge"), "image") == [of("make")]
    make, ask, big, edit = of("make"), of("ask"), of("enlarge"), of("edit")

    # Circles and words into a picture input are refused.
    assert not join(d.flow, edit["id"], edit["id"], "image")
    assert not join(d.flow, ask["id"], big["id"], "image")
    flow = copy.deepcopy(d.flow)
    flow["nodes"].append(more := node("edit", model="Krea 2", words="x"))
    assert join(flow, edit["id"], more["id"], "image")
    assert not join(flow, more["id"], edit["id"], "image")

    # Letting go on an empty spot offers the boxes that fit there.
    offered = []

    class Menu(workflow_ui.QMenu):
        def exec(self, *_):
            offered[:] = [a.text() for a in self.actions()]
            next(a for a in self.actions() if a.text() == "확대").trigger()

    with patch.object(workflow_ui, "QMenu", Menu):
        drag(spot(edit, "out"), c.viewport().rect().bottomRight() - QPoint(20, 20))
    assert offered == ["수정", "확대", "영상", "장편 영상"] and kinds().count("enlarge") == 2
    new = d.flow["nodes"][-1]
    assert inputs(d.flow, new, "image") == [edit]

    # Deleting a box takes its lines along, and can be undone.
    count = len(d.flow["links"])
    c.setFocus()
    c.scene().clearSelection()
    c.boxes[new["id"]].setSelected(True)
    QTest.keyClick(c, Qt.Key_Delete)
    assert len(d.flow["links"]) == count - 1 and kinds().count("enlarge") == 1
    QTest.keyClick(c, Qt.Key_Z, Qt.ControlModifier)
    assert len(d.flow["links"]) == count and kinds().count("enlarge") == 2

    # Moving a box is remembered; settings show for the selected one.
    make, edit = of("make"), of("edit")
    x = make["x"]
    c.fit()
    start = spot(make, None)
    drag(start, start + QPoint(0, -30))
    assert of("make")["y"] < 0 and of("make")["x"] == x
    assert d.panel.findChildren(QComboBox)
    make.update(model="WAI Illustrious v17", shape="portrait", hires=1.5)
    edit["words"] = "배경을 밤으로"
    d.flow["nodes"][-1]["factor"] = 4
    d.rename("밤 여우")
    # It is a page of the main window; going elsewhere and back keeps the changes.
    assert w.pages.currentWidget() is d and w.nav[3].isChecked()
    assert w.sidepages.currentWidget() is d.sidebar and w.composer.isHidden()
    unsaved = copy.deepcopy(d.flow)
    w.mode(1)
    assert not w.nav[3].isChecked() and not w.composer.isHidden()
    workflow_ui.open_workflows(w)
    assert d.flow == unsaved and d.dirty() and w.pages.currentWidget() is d

    # One click saves and runs every branch; each box uses what is joined to it.
    d.prompt.setText("여우")
    d.run()
    wait(w)
    assert w.translated == [
        ("여우", "WAI Illustrious v17", False),
        ("배경을 밤으로", "Krea 2", True),
    ]
    drawn = [r for r in runs if "upscale" not in r]
    large = [r for r in runs if "upscale" in r]
    assert len(drawn) == len(large) == 2
    first = Path(drawn[0][drawn[0].index("-o") + 1])
    second = next(a[12:] for a in drawn[1] if a.startswith("output_path="))
    assert "EN1" in drawn[0][drawn[0].index("-p") + 1] and "--hires" in drawn[0]
    assert drawn[0][drawn[0].index("-W") + 1] == "832" and "prompt=EN2" in drawn[1]
    assert {r[r.index("-i") + 1] for r in large} == {str(first), str(Path(second))}
    assert first.with_suffix(".model").read_text("utf8") == "WAI Illustrious v17"
    assert w.pages.currentWidget() is d and "모두 마쳤습니다" in d.note.text() and not d.running
    states = [b.state for b in c.boxes.values() if b.n["type"] != "ask"]
    assert states == ["done"] * 4 and c.boxes[make["id"]].picture
    assert w.stepMark == "" and w.lastimg.is_file()
    # Each box shows its last result again after a restart, while the file is there.
    kept = json.loads((home / "workflow-previews.json").read_text("utf8"))
    assert Path(kept[make["id"]]) == first and kept[make["id"]] in d.previews().values()
    again = workflow_ui.Box(c, make)
    again.show_saved()
    assert again.picture and again.state == "" and Path(again.file) == first
    opened = workflow_ui.Box(c, node("open", path=str(first)))
    opened.show_saved()
    assert opened.picture  # An opened picture shows before anything runs.
    gone = workflow_ui.Box(c, node("open", path=str(first.with_name("none.png"))))
    gone.show_saved()
    assert gone.picture is None

    # It is there after a restart; broken entries are set aside, not erased.
    assert Workflows(home).items == w.workflows.items
    assert Workflows(home).items[0]["prompt"] == "여우"
    # Side and bottom prompts share one project-local value. Text autosave
    # must not commit a pending chart change, or resurrect cleared text.
    side = workflow_ui.AskBox(d.prompt)
    side.setPlainText("첫 장면\n  둘째 장면 ")
    assert d.dirty() and d.saveButton.isEnabled()
    d.rename("unsaved title")
    edit_box = d.words(of("edit"), "")
    edit_box.setPlainText("첫 줄\n둘째 줄")
    QTest.qWait(850)
    stored = Workflows(home).items[0]
    assert stored["name"] == "밤 여우" and d.dirty()
    assert stored["prompt"] == "첫 장면\n  둘째 장면 "
    assert by_id(stored)[of("edit")["id"]]["words"] == "첫 줄\n둘째 줄"
    d.rename("밤 여우")
    edit_box.setPlainText("배경을 밤으로")
    d.prompt.setText("")
    assert d.flush_text() and "prompt" not in Workflows(home).items[0]
    d.prompt.setText("여우")
    assert d.flush_text() and not d.dirty()
    saved = w.workflows.path.read_text("utf8")
    w.workflows.path.write_text(saved.rstrip()[:-1] + ', {"name": 5}]', "utf8")
    again = Workflows(home)
    assert len(again.items) == 1 and again.unreadable
    again.save(again.items)
    assert len(list(home.glob("workflows-*.bak"))) == 1
    a, b = node("edit"), node("edit")
    odd = dict(nodes=[a, b, {"type": "x"}], links=[link(a, b, "image"), link(b, a, "image"), 3])
    assert len(clean(odd)["links"]) == 1 and len(clean(odd)["nodes"]) == 2

    # The first version was a plain list of steps.
    old = clean(
        dict(
            name="옛것",
            steps=[
                dict(type="make", model="Krea 2", shape="square", hires=0, words=""),
                dict(type="edit", model="Krea 2", change="medium", words="night"),
                dict(type="enlarge", factor=2),
            ],
        )
    )
    assert [n["type"] for n in draws(old)] == ["make", "edit", "enlarge"]
    assert not problem(w, old, "fox") and len(results(old)) == 1

    # "Fit view" shows every box, however wide the chart is.
    far = c.boxes[of("enlarge")["id"]]
    back = far.pos()
    far.setPos(2600, 0)
    c.fit(0.1)
    seen = c.mapToScene(c.viewport().rect()).boundingRect()
    assert all(seen.contains(b.sceneBoundingRect()) for b in c.boxes.values())
    far.setPos(back)
    c.fit()

    # Switching before the debounce fires must flush to the old project only.
    d.prompt.setText("바로 전환")
    assert d.textTimer.isActive()
    d.create_flow()
    assert Workflows(home).items[0]["prompt"] == "바로 전환"
    assert not d.textTimer.isActive() and d.prompt.text() == ""
    d.choose(0)
    assert d.prompt.text() == "바로 전환"
    d.prompt.setText("여우")
    # Names stay unique. A chart can start from a picture.
    d.create_flow()
    assert d.prompt.text() == ""
    d.rename("밤 여우")
    assert not d.save() and "같은 이름" in d.note.text()
    d.rename("시작")
    begin, big = node("open"), node("enlarge", 250)
    d.flow.update(nodes=[begin, big], links=[link(begin, big, "image")])
    d.redraw()
    assert not d.prompt.isEnabled()
    assert d.save() and d.pick.count() == 2
    runs.clear()
    w.lastimg = first
    d.run()
    wait(w)
    assert len(runs) == 1 and runs[0][runs[0].index("-i") + 1] == str(first)

    # A file of the user's is copied first, so nothing is written beside it.
    mine = root / "mine"
    mine.mkdir()
    img = QImage(20, 20, QImage.Format_RGB32)
    img.fill(QColor("red"))
    img.save(str(mine / "a.png"))
    d.set_file(d.flow["nodes"][0], str(mine / "a.png"))
    d.run()
    wait(w)
    assert [p.name for p in mine.iterdir()] == ["a.png"]
    d.set_file(d.flow["nodes"][0], "")
    assert d.save()

    # A failed step keeps what was made before it, and the chart shows where.
    d.pick.setCurrentIndex(0)
    d.choose(0)
    assert d.flow["name"] == "밤 여우" and d.prompt.text() == "여우"
    runs.clear()
    fail[:] = [2]
    before = len(list(studio.OUT.glob("*.png")))
    d.run()
    wait(w)
    assert len(list(studio.OUT.glob("*.png"))) == before + 1 and len(runs) == 2
    assert not w.logButton.isHidden() and not d.running and d.note.text()
    assert [b.state for b in c.boxes.values()].count("wrong") == 1
    fail.clear()

    # It waits its turn, and stopping ends the step that runs.
    runs.clear()
    slow.append(1)
    flow = w.workflows.find("밤 여우")
    w.submit_flow(flow, "fox", (None, None))
    w.submit_flow(flow, "owl", (None, None))
    assert len(w.waiting) == 1 and "owl" in w.waiting[0]["shown"]
    while not runs or not d.running:
        QTest.qWait(20)
    assert not d.halt.isHidden() and d.go.isHidden()
    w.drop(w.waiting[0])
    d.halt.click()
    wait(w)
    assert len(runs) == 1 and "중지" in w.status.text()
    assert d.note.text() == "중지했습니다." and not d.go.isHidden()

    # Chat: only saved ones that can run, with the same limit as other images.
    images = w.image_access
    images.spec["enabled"] = True
    images.start()
    w.cancel.clear()
    # Off until the user turns it on in Tools and permissions, apart from single images.
    assert images.workflows == "off"
    assert "run_workflow" not in [t["name"] for t in images.tools]
    images.workflows = "ask"
    item = next(t for t in images.tools if t["name"] == "run_workflow")
    images.confirm = False  # Single images without asking does not let workflows run unasked.
    assert images.asks(item)
    images.workflows = "allow"
    assert not images.asks(item)
    images.workflows, images.confirm = "ask", True
    images.save()
    from image_tools import ImageServer
    reloaded = ImageServer(images.path.parent, images.out, images.catalog, images.files, images.draw)
    assert reloaded.workflows == "ask"
    assert item["inputSchema"]["properties"]["workflow"]["enum"] == ["밤 여우", "시작"]
    assert "시작: enlarge (needs image)" in item["description"]
    request = {"workflow": "밤 여우", "prompt": "a fox"}
    shown = images.preview(item, request)
    assert "만들기" in shown and "확대" in shown and "a fox" in shown
    assert images.asks(item)
    runs.clear()
    w.swapped = False
    text, pictures, ok = images.call("run_workflow", request, w.cancel)
    assert ok and len(runs) == 4 and len(pictures) == 2 and images.left == 2
    assert len(images.made) == 2 and w.swapped
    for wrong in ({"workflow": "nope"}, {"workflow": "시작"}, {"workflow": "밤 여우"}):
        try:
            images.call("run_workflow", wrong, w.cancel)
            raise SystemExit(f"accepted {wrong}")
        except ToolError:
            pass
    images.call("run_workflow", {"workflow": "시작", "image": first.name}, w.cancel)
    (root / "Image/upscalers" / UPSCALERS["photo"]).unlink()
    assert "run_workflow" not in [t["name"] for t in images.tools]
    assert image_request("내 워크플로로 여우 그려줘", False) == "run_workflow"
    assert image_request("워크플로 방법 알려줘", False) is None

    # Video: words -> video -> one of its frames -> the next video.
    (root / "Image/upscalers" / UPSCALERS["photo"]).touch()
    d.create_flow()
    d.rename("이어지는 영상")
    ask, one = node("ask"), node("video", 250, audio=False, size="640x360")
    still, two = node("frame", 500, at="number", number=5), node("video", 750, words="달린다")
    d.flow.update(
        nodes=[ask, one, still, two],
        links=[link(ask, one, "text"), link(one, still, "video"), link(still, two, "image")],
    )
    d.redraw(still["id"])
    assert not join(d.flow, one["id"], two["id"], "image")  # A video is no picture.
    assert clean(copy.deepcopy(d.flow)) == d.flow
    assert clean(dict(nodes=[node("video", frames=23)]))["nodes"][0]["frames"] == 22
    assert all((n - 5) % 17 == 0 for n in FRAMES)
    d.prompt.setText("여우")
    with patch.object(w.store, "missing", return_value=[1]):
        d.run()
        assert "영상 모델이 없습니다" in d.note.text()
    runs.clear()
    with patch.object(w.store, "missing", return_value=[]):
        translated = len(w.translated)
        d.run()
        wait(w)
        assert "모두 마쳤습니다" in d.note.text(), d.note.text()
        assert len(runs) == 2 and len(w.translated) == translated
        assert runs[0][runs[0].index("-p") + 1] == "여우"
        assert runs[1][runs[1].index("-p") + 1] == "달린다"
        clips = sorted((studio.OUT / "Videos").glob("*.avi"), key=lambda p: p.stat().st_mtime_ns)
        assert len(clips) == 2 and not [p for p in clips[0].parent.iterdir() if p.is_dir()]
        assert index_video(clips[0])[0] == (640, 360)  # Cut from 640 × 384.
        shade = lambda img: img.pixelColor(50, 50).red()
        assert abs(shade(starts[0]) - 40) < 6  # The fifth frame went on.
        assert (starts[0].width(), starts[0].height()) == (512, 288)
        assert abs(shade(frame_image(clips[0], "last")) - 210) < 6
        assert c.boxes[two["id"]].picture and w.output_path == clips[1]
        assert w.videos.result == clips[1]
        assert "이어지는 영상" not in images.flows()  # Not from chat.
        fail[:] = [1]
        runs.clear()
        d.run()
        wait(w)
        assert "영상을 저장하지 못했습니다" in d.note.text() and w.errorLog.name == "video.log"
        fail.clear()
    c.scene().clearSelection()
    c.boxes[still["id"]].setSelected(True)
    from PySide6.QtWidgets import QSpinBox

    d.panel.findChildren(QSpinBox)[-1].setValue(9)
    assert by_id(d.flow)[still["id"]]["number"] == 9 and d.dirty()
    assert d.save()
    # Scenes written by hand: a field each, added and taken out, saved as typed.
    from PySide6.QtWidgets import QPlainTextEdit, QPushButton

    d.add("scene_text")
    hand = d.flow["nodes"][-1]
    c.scene().clearSelection()
    c.boxes[hand["id"]].setSelected(True)
    d.show_fields()

    def fields():
        return [x for x in d.panel.findChildren(QPlainTextEdit)
                if x.accessibleName().startswith("장면 ") and x.isVisibleTo(d.panel)]  # fmt: skip

    assert [x.accessibleName() for x in fields()] == ["장면 1", "장면 2", "장면 3"]
    fields()[0].setPlainText("여우가 깬다.")
    fields()[2].setPlainText("여우가 달린다.")
    next(b for b in d.panel.findChildren(QPushButton) if b.text() == "장면 추가").click()
    QApplication.processEvents()
    assert len(fields()) == 4 and hand["parts"] == ["여우가 깬다.", "", "여우가 달린다.", ""]
    next(b for b in d.panel.findChildren(QPushButton) if b.accessibleName() == "장면 2 지우기").click()
    QApplication.processEvents()
    assert hand["parts"] == ["여우가 깬다.", "여우가 달린다.", ""] and len(fields()) == 3
    assert c.boxes[hand["id"]].lines() == ["장면 2개", "여우가 깬다.", "여우가 달린다."]
    film = node("long_video")
    d.flow["nodes"].append(film)
    d.flow["links"].append(link(hand, film, "text"))
    assert workflow_ui.film_length(d.flow, film)[0] == 2
    assert d.save()
    assert by_id(w.workflows.items[d.pick.currentIndex()])[hand["id"]]["parts"] == hand["parts"]
    # A video to go on from, chosen in the long video's own settings.
    d.redraw()
    film = by_id(d.flow)[film["id"]]  # Saving keeps a copy.
    c.scene().clearSelection()
    c.boxes[film["id"]].setSelected(True)
    d.show_fields()
    QApplication.processEvents()
    from PySide6.QtWidgets import QLabel

    left = [x.text() for x in d.panel.findChildren(QLabel) if x.isVisibleTo(d.panel) and x.text() in ("장면 1", "장면 2")]
    assert not left, left  # Nothing of the scene box is left on the panel.
    assert any(b.text() == "이어 만들 영상 고르기" for b in d.panel.findChildren(QPushButton))
    picture = node("open", path=str(first))
    d.flow["nodes"].append(picture)
    d.flow["links"].append(link(picture, film, "image"))
    before, other = home / "before.avi", home / "other.avi"
    movie(before, (320, 192), 3, True)
    movie(other, (320, 192), 2, True)
    d.pick_prior(film, str(before))
    clips_in = inputs(d.flow, film, "video")
    assert [x["type"] for x in clips_in] == ["clip"] and clips_in[0]["path"] == str(before)
    assert not inputs(d.flow, film, "image") and film["size"] == "320x192"
    assert c.boxes[clips_in[0]["id"]].picture  # It shows the video it opens.
    d.pick_prior(film, str(other))
    assert len(inputs(d.flow, film, "video")) == 1 and inputs(d.flow, film, "video")[0]["path"].endswith("other.avi")
    assert c.boxes[clips_in[0]["id"]].picture  # The new file shows at once.
    assert any(b.text() == "이어 만들 영상 바꾸기" for b in d.panel.findChildren(QPushButton) if b.isVisibleTo(d.panel))
    d.pick_prior(film, str(home / "missing.avi"))
    assert "읽지 못했습니다" in d.note.text()
    assert d.save()
    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
        d.delete()
    d.pick.setCurrentIndex(0)
    d.choose(0)

    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
        d.delete()
    assert len(w.workflows.items) == 1 and d.pick.count() == 1
    assert d.savedList.count() == 1 and d.savedList.currentRow() == d.pick.currentIndex()
    w.close()
print("workflows OK")
