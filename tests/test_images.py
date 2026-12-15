"""Check the built-in image tool: permissions, limits and handing over the GPU."""

import app_path
import os
import tempfile

temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["KUMA_LANG"] = "ko"  # These checks look for the Korean text.
os.environ["KUMA_STRATA_ROOT"] = temp.name
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
import threading
from pathlib import Path
from unittest.mock import patch

import studio
from image_tools import ANY, LIMIT, ImageServer
from mcp_tools import ToolError
from mcp_ui import McpDialog
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

app = QApplication([])
root = Path(temp.name).resolve()
home, project = root / "app", root / "project"
for p in (home, project, root / "Image/krea2"):
    p.mkdir(parents=True)
studio.APP = home


def picture(path, width=640, height=480):
    img = QImage(width, height, QImage.Format_RGB32)
    img.fill(QColor("teal"))
    assert img.save(str(path), "PNG")


def refused(server, name, **arguments):
    try:
        server.call(name, arguments, threading.Event())
    except ToolError as e:
        return str(e)
    raise AssertionError(f"allowed {name} {arguments}")


runs = []


class Process:
    """Stands in for sd-cli and writes a picture where it was asked to."""

    returncode = 0
    pid = 0

    def __init__(self, args, **_):
        runs.append(args)
        out = next((a[12:] for a in args if a.startswith("output_path=")), None)
        picture(out or args[args.index("-o") + 1], 64, 64)

    def poll(self):
        return 0


with (
    patch.object(studio, "models", lambda: ""),
    patch.object(studio.sp, "Popen", Process),
):
    w = studio.Studio()
    images = w.image_access

    # Nothing is offered without a model, or until the user turns it on.
    assert not images.tools and not images.alive() and images not in w.hub.enabled()
    w.catalog.images = {
        "WAI Illustrious v17": "wai.safetensors",
        "SDXL Turbo": "turbo.safetensors",
        "Krea 2": str(root / "Image/krea2" / studio.KREA_FILES["model_path"]),
    }
    assert not images.alive() and "turned off" in refused(
        images, "generate_image", prompt="a cat"
    )
    d = McpDialog(w)
    d.items.setCurrentRow(1)
    d.draws.setChecked(True)
    assert not images.alive() and not images.path.exists()
    d.saveButton.click()
    assert images.alive() and images in w.hub.enabled() and images.confirm
    assert "사용 가능" in d.items.item(1).text()
    d.drawModel.setCurrentText("WAI Illustrious v17")
    d.drawModel.activated.emit(0)
    d.saveButton.click()
    again = ImageServer(home, studio.OUT, w.catalog, w.files_access, w.draw)
    assert again.spec["enabled"] and again.default() == "WAI Illustrious v17"
    d.drawModel.setCurrentText("Krea 2")
    d.drawModel.activated.emit(0)
    d.saveButton.click()
    d.reject()
    (home / "image-tools.json").write_text("broken", "utf8")
    again = ImageServer(home, studio.OUT, w.catalog, w.files_access, w.draw)
    assert not again.spec["enabled"] and again.confirm
    images.save()

    # Making: each model gets its own arguments, and a reply has a limit.
    text, shown, ok = images.call(
        "generate_image",
        {"prompt": "a lake", "shape": "landscape", "count": 2},
        threading.Event(),
    )
    assert ok and len(shown) == 2 and len(images.made) == 2
    assert "--diffusion-model" in runs[-1] and "1216" in runs[-1]
    first = images.made[0]
    assert first.with_suffix(".model").read_text("utf8") == "Krea 2"
    # The model in Settings is used, whatever the chat model asks for.
    fields = lambda: images.tools[0]["inputSchema"]["properties"]
    images.model = "WAI Illustrious v17"
    assert "model" not in fields() and "Krea" not in images.instructions
    images.call("generate_image", {"prompt": "x", "model": "Krea 2"}, threading.Event())
    assert runs[-1][2] == "wai.safetensors"
    images.start()
    images.left -= 2
    # Unless the user lets it choose.
    images.model = ANY
    assert len(fields()["model"]["enum"]) == 3 and images.default() == "Krea 2"
    images.call(
        "generate_image",
        {"prompt": "1girl, hat", "model": "WAI Illustrious v17", "negative": "blurry"},
        threading.Event(),
    )
    assert runs[-1][2] == "wai.safetensors" and "blurry" in runs[-1]
    images.call("generate_image", {"prompt": "x", "count": 9}, threading.Event())
    assert len(images.made) == 1 and images.left == 0
    assert str(LIMIT) in refused(images, "generate_image", prompt="one more")
    images.start()
    assert "model" in refused(images, "generate_image", prompt="x", model="nope")
    assert "shape" in refused(images, "generate_image", prompt="x", shape="huge")
    assert refused(images, "generate_image", prompt="  ")

    # Editing uses Krea 2, finished images and attachments, and nothing else.
    images.call(
        "edit_image",
        {"image": first.name, "instruction": "add snow"},
        threading.Event(),
    )
    assert "prompt=add snow" in runs[-1]
    assert not any(studio.APP.glob("tool-image.png"))
    picture(project / "private.png")
    for name in (str(project / "private.png"), "../project/private.png", "", "a.txt"):
        assert "not found" in refused(images, "edit_image", image=name, instruction="x")
    assert "attach" in refused(
        images, "edit_image", image="attached", instruction="add snow"
    )
    images.attached = ((project / "private.png").read_bytes(),)
    images.call(
        "edit_image",
        {"image": "attached", "instruction": "add snow"},
        threading.Event(),
    )

    # A tag-based model edits its own pictures by redrawing them.
    images.start()
    images.model = "WAI Illustrious v17"
    edit = next(t for t in images.tools if t["name"] == "edit_image")
    assert "prompt" in edit["inputSchema"]["properties"]
    request = {"image": first.name, "prompt": "a lake, snow", "change": "large"}
    assert images.preview(edit, request).startswith("WAI Illustrious v17")
    images.call("edit_image", request, threading.Event())
    assert runs[-1][2] == "wai.safetensors"
    assert runs[-1][runs[-1].index("--strength") + 1] == "0.92" and "-i" in runs[-1]
    note = json.loads(images.made[0].with_suffix(".edit").read_text("utf8"))
    assert note["strength"] == 0.92 and note["source"] == str(first)

    # A new color is put in place first, so a gentle redraw is enough.
    request = {"image": first.name, "prompt": "a red lake"}
    for wrong in ({"old_color": "blue"}, {"old_color": "blue", "new_color": "blue"}):
        try:
            images.call("edit_image", {**request, **wrong})
            raise SystemExit("half a color change was accepted")
        except ToolError as e:
            assert "old_color" in str(e)
    images.model = "SDXL Turbo"
    assert images.editor()["name"] == "Krea 2"
    images.model = ANY
    images.start()

    # Saving into the project follows the file permissions.
    names = lambda: [t["name"] for t in images.tools]
    assert "save_image" not in names()
    w.files_access.project = project
    item = next(t for t in images.tools if t["name"] == "save_image")
    assert images.asks(item)
    images.call("save_image", {"image": first.name, "path": "img/hero.png"})
    assert (project / "img/hero.png").read_bytes() == first.read_bytes()
    assert "exists" in refused(
        images, "save_image", image=first.name, path="img/hero.png"
    )
    assert "outside" in refused(images, "save_image", image=first.name, path="../a.png")
    assert ".png" in refused(images, "save_image", image=first.name, path="a.exe")
    w.files_access.policy["create"] = "off"
    assert "save_image" not in names()

    # A whole reply: ask, make, reload the chat model, and show the picture.
    boots, asked, turns = [], [], []

    def boot(key, vision=False):
        boots.append((key, vision))
        w.server, w.has_vision = None, vision

    def stream_reply(payload, editing):
        turns.append(json.loads(json.dumps(payload["messages"])))
        w.reply_open = False
        calls = studio.Calls()
        if len(turns) == 1:
            calls.add(
                [
                    {
                        "index": 0,
                        "id": "c1",
                        "function": {
                            "name": "Images__generate_image",
                            "arguments": json.dumps({"prompt": "a fox"}),
                        },
                    }
                ]
            )
        else:
            w.reply = "다 만들었습니다."
        return "", calls

    def emit(kind, text):
        if kind == "approve":
            asked.append(json.loads(text))
            w.decide("yes")
        events.append((kind, text))

    class Bus:
        class event:
            pass

    for enabled in (True, False):
        events, boots[:], asked[:], turns[:] = [], [], [], []
        images.spec["enabled"] = enabled
        bus, w.bus = w.bus, Bus()
        w.bus.event.emit = emit
        w.boot, w.stream_reply = boot, stream_reply
        w.pending = (None, None, False, "여우 그려줘", 0)
        w.useTools, w.notes, w.docs, w.pictures, w.steps = True, [], (), (), []
        w.files_access.project = project
        w.swapped = False
        w.work("compact", [], -1)
        w.bus = bus
        if enabled:
            assert asked[0]["title"] == "이미지를 만들까요?"
            assert "a fox" in asked[0]["text"] and "Krea 2" in asked[0]["text"]
            assert boots == [("compact", True)] * 2, boots
            assert events[-1][0] == "done", events[-1]
            assert "image_url" in str(turns[1])
            made = w.steps[0]["pictures"]
            assert len(made) == 1 and Path(made[0]).is_file()
            assert Path(made[0]).name in studio.made_before([{"steps": w.steps}])
            w.receive("picture", made[0])
            w.text.message(False, "ok", steps=w.steps)
            app.processEvents()
        else:
            # Turned off: the same request reaches nothing.
            assert not asked and not w.steps and not turns
            assert events[-1][0] == "error" and "이미지 생성·수정" in events[-1][1]

    # A history image is edited only through the matching tool in this turn.
    from image_tools import image_request, unverified_image_reply

    assert image_request("이미지 만들어줘", False) == "generate_image"
    assert image_request("이미지 만들지 마", False) is None
    assert unverified_image_reply("이미지를 수정했습니다.", [])
    assert not unverified_image_reply("이미지를 수정했습니다.", [{"pictures": made}])
    assert not unverified_image_reply("이미지 수정 방법을 알려드릴게요.", [])
    assert image_request("이미지 수정해줘", False) == "edit_image"
    assert image_request("머리색을 바꿔줘", True) == "edit_image"
    assert not image_request("이미지 수정 방법을 알려줘", True)
    assert not image_request("코드에서 이미지 변경 버튼을 바꿔줘", True)
    images.spec["enabled"] = True
    with patch.object(
        images,
        "draw",
        lambda entry, prompt, size, seed, neg, src, out, *rest: src.save(
            str(out), "PNG"
        ),
    ):
        images.start()
        assert "원본과 동일" in refused(
            images, "edit_image", image=first.name, instruction="add snow"
        )
    w.talk.messages = [
        {"role": "assistant", "content": "saved", "steps": [{"pictures": made}]}
    ]
    w.pending = (None, None, False, "이 이미지의 배경을 파란색으로 바꿔줘", 0)
    w.useTools = True
    w.bus = Bus()
    w.bus.event.emit = emit
    for mode in ("no_call", "wrong_tool", "decline", "missing", "ok"):
        events, asked, w.steps = [], [], []

        def answer(payload, editing):
            calls = studio.Calls()
            tool = payload["tool_choice"]["function"]["name"]
            assert tool == "Images__edit_image"
            if mode != "no_call":
                calls.add(
                    [
                        {
                            "function": {
                                "name": "Images__generate_image"
                                if mode == "wrong_tool"
                                else tool,
                                "arguments": json.dumps(
                                    {"instruction": "make the background blue"}
                                ),
                            }
                        }
                    ]
                )
            return "수정했습니다", calls

        w.stream_reply = answer

        def decide(kind, text):
            if kind == "approve":
                asked.append(json.loads(text))
                w.decide("no" if mode == "decline" else "yes")
            events.append((kind, text))

        w.bus.event.emit = decide
        with patch.object(
            images, "draw", (lambda *args: None) if mode == "missing" else w.draw
        ):
            w.work("compact", [], -1)
        if mode == "ok":
            assert events[-1][0] == "done" and w.steps[0]["name"] == "edit_image"
            assert Path(made[0]).name in asked[0]["text"]
            assert any(k == "picture" for k, v in events)
        else:
            assert events[-1][0] == "error", events
            assert not any(k in ("token", "picture") for k, v in events)
            if mode == "decline":
                assert len(asked) == 1 and w.steps[0]["state"] == "거부"
    w.bus = bus

    # Chat and Studio must both use the actual Noct model for edits.
    noct = dict(
        id="n", name="Krea Noct v4", kind="image", krea=True, path="noct.safetensors"
    )
    w.catalog.items["n"] = noct
    images.model = noct["name"]
    assert images.editor() == noct
    images.start()
    images.call(
        "edit_image",
        {"image": first.name, "instruction": "add clouds"},
        threading.Event(),
    )
    assert "model_path=noct.safetensors" in runs[-1]
    images.model=ANY

    # Stopping while an image is being made ends that program.
    class Slow(Process):
        def poll(self):
            return None

    images.spec["enabled"] = True
    images.start()
    stopped = []
    with (
        patch.object(studio.sp, "Popen", Slow),
        patch.object(studio, "stop", stopped.append),
    ):
        w.cancel.set()
        w.check = lambda: None
        waits = iter([False, True])

        class Cancel:
            def wait(self, _):
                return next(waits)

        def check():
            if stopped and isinstance(stopped[-1], Slow):
                raise InterruptedError

        w.check = check
        try:
            images.call("generate_image", {"prompt": "x"}, Cancel())
            raise SystemExit("not stopped")
        except InterruptedError:
            assert isinstance(stopped[-1], Slow)
print("images OK")
