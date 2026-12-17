"""Check the advanced image options without running the image engine."""

import app_path
import os
import tempfile

temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["KUMA_LANG"] = "ko"  # These checks look for the Korean text.
os.environ["KUMA_STRATA_ROOT"] = temp.name
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
import time
from pathlib import Path
from unittest.mock import patch

import studio
from image_extras import UPSCALERS, MaskCanvas, black_and_white, painted
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

app = QApplication([])
root = Path(temp.name).resolve()
studio.APP = root / "app"
studio.APP.mkdir()
runs = []


def lora(name, key):
    head = json.dumps({key: dict(dtype="U8", shape=[1], data_offsets=[0, 1])}).encode()
    path = root / name
    path.write_bytes(len(head).to_bytes(8, "little") + head + b"0")
    return path


def blank(width, height):
    img = QImage(width, height, QImage.Format_RGB32)
    img.fill(QColor("teal"))
    return img


class Engine:
    returncode = 0

    def __init__(self, args, **_):
        runs.append(args)
        out = Path(args[args.index("-o") + 1])
        if "upscale" in args:
            img = QImage(args[args.index("-i") + 1])
            blank(img.width() * 4, img.height() * 4).save(str(out))
        elif "-b" in args:
            for i in range(int(args[args.index("-b") + 1])):
                blank(64, 48).save(str(out.with_name(f"{out.stem}_{i}.png")))
        else:
            blank(64, 48).save(str(out))
        if "--mask" in args:
            mask = QImage(args[args.index("--mask") + 1])
            width = int(args[args.index("-W") + 1])
            assert mask.width() == width
            assert mask.pixelColor(width // 2, mask.height() // 2).value() > 250
            assert mask.pixelColor(2, 2).value() < 5

    def poll(self):
        return 0


def ask(w, text):
    w.input.setPlainText(text)
    w.start()
    end = time.time() + 20
    while w.busy and time.time() < end:
        app.processEvents()
        time.sleep(0.01)
    assert not w.busy, "the window did not finish"


def shown(w, path):
    items = [w.gallery.item(i) for i in range(w.gallery.count())]
    return next(x for x in items if Path(x.data(Qt.UserRole)) == path)


with (
    patch.object(studio, "models", lambda: ""),
    patch.object(studio.sp, "Popen", Engine),
):
    w = studio.Studio()
    x = w.extras
    w.translate.setChecked(False)
    w.mode(1)
    for name, extra in (("WAI", {}), ("Krea 2", {"krea": True})):
        w.artModel.addItem(name, dict(turbo=False, name=name, path=name, **extra))
    w.artModel.setCurrentText("WAI")

    # Untouched options leave the command line as it was.
    ask(w, "a lake")
    assert not {"-b", "--hires", "--mask", "--lora-model-dir"} & set(runs[-1])
    assert runs[-1][runs[-1].index("--steps") + 1] == "24"
    assert not w.lastimg.with_suffix(".more").exists()
    first = w.lastimg

    # LoRAs are sorted by the model they fit, and other files are refused.
    assert not x.take_lora(lora("vae.safetensors", "decoder.conv.weight"))
    assert x.take_lora(lora("pixel.safetensors", "lora_unet_input_blocks_7_1.lora_up"))
    assert x.take_lora(lora("soft.safetensors", "transformer.text_fusion.0.lora_A"))
    pick, weight = x.loraRows[0]
    assert pick.currentData() == "pixel" and pick.findData("soft") < 0
    weight.setValue(0.5)

    x.steps.setValue(30)
    x.cfg.setValue(6)
    x.sampler.setCurrentIndex(x.sampler.findData("dpm++2m"))
    x.scheduler.setCurrentIndex(x.scheduler.findData("karras"))
    x.hires.setCurrentIndex(x.hires.findData(1.5))
    x.count.setValue(2)
    x.upscalers.mkdir(parents=True)
    for f in UPSCALERS.values():
        (x.upscalers / f).touch()
    x.upscale.setCurrentIndex(x.upscale.findData(2))
    before = len(runs)
    ask(w, "a lake")
    args = runs[before]
    for option, value in (
        ("--steps", "30"), ("--cfg-scale", "6.0"), ("--sampling-method", "dpm++2m"),
        ("--scheduler", "karras"), ("--hires-scale", "1.5"), ("-b", "2"),
    ):  # fmt: skip
        assert args[args.index(option) + 1] == value and args.count(option) == 1
    assert "<lora:pixel:0.5>" in args[args.index("-p") + 1]
    assert len(runs) == before + 3 and UPSCALERS["anime"] in str(runs[-1])
    assert w.lastimg.stem.endswith("-x2") and QImage(str(w.lastimg)).width() == 128
    original = w.lastimg.with_name(w.lastimg.name.replace("-x2", ""))
    assert original.is_file() and "lora" not in original.with_suffix(".txt").read_text()
    assert w.gallery.count() == 5
    # The recent list marks the new image, so its settings are the ones loaded.
    assert Path(w.gallery.currentItem().data(Qt.UserRole)) == w.lastimg

    # The saved options come back with the image, and are cleared without them.
    x.steps.setValue(0)
    pick.setCurrentIndex(0)
    w.reuse(shown(w, w.lastimg))
    assert x.steps.value() == 30 and pick.currentData() == "pixel"
    assert x.hires.currentData() == 1.5 and x.count.value() == 1
    w.reuse(shown(w, first))
    assert not x.steps.value() and not pick.currentData()

    # A painted area is redrawn with SDXL; Krea edits take no extra options.
    assert x.maskBox.isHidden() and w.set_base(blank(640, 640))
    assert not x.maskBox.isHidden()
    canvas = MaskCanvas(w.base)
    assert not painted(canvas.mask)
    p = QPainter(canvas.mask)
    p.fillRect(200, 200, 240, 240, Qt.red)
    p.end()
    assert painted(canvas.mask)
    assert black_and_white(canvas.mask, 512, 768).width() == 512
    x.mask = canvas.mask
    ask(w, "a tree")
    assert "--mask" in runs[-1] and "-i" in runs[-1]
    assert not (studio.APP / "mask-image.png").exists()
    w.artModel.setCurrentText("Krea 2")
    assert x.maskBox.isHidden() and x.loraBox.isHidden()
    args = ["sd", "-M", "dgl"]
    assert x.apply(args, x.snapshot(w.imageEntry), ["64", "64"], None) == args
    w.clear_base()
    assert x.mask is None and not x.loraBox.isHidden()
    assert pick.findData("soft") > 0 and pick.findData("pixel") < 0

    # Enlarging the shown image keeps the original.
    w.lastimg = original
    x.enlarge_shown()
    end = time.time() + 20
    while w.busy and time.time() < end:
        app.processEvents()
    assert w.lastimg.stem.endswith("-x2") and original.is_file()

    def wait():
        end = time.time() + 20
        while w.busy and time.time() < end:
            app.processEvents()
        assert not w.busy

    # The upscale button: 4 times, a chosen model, and images from the PC.
    w.image_actions()
    assert not w.upscaleImage.isHidden()
    menu = x.upscale_menu(w.upscaleImage)
    menu.hide()
    texts = [a.text() for a in menu.actions()]
    assert texts[:3] == ["보이는 이미지 2배로", "보이는 이미지 4배로", "PC의 이미지 키우기"]
    kinds = next(a.menu() for a in menu.actions() if a.text() == "확대 모델")
    assert [a.isChecked() for a in kinds.actions()] == [True, False, False, False]
    assert kinds.actions()[3].text() == "NVIDIA PiD 1.5 · CUDA"
    kinds.actions()[1].trigger()
    assert x.upscaleKind == "photo"
    w.lastimg = original
    x.enlarge_shown(4)
    wait()
    assert w.lastimg.stem.endswith("-x4") and QImage(str(w.lastimg)).width() == 64 * 4
    assert UPSCALERS["photo"] in str(runs[-1])  # Chosen, not by the model.
    x.upscaleKind = ""

    outside = root / "pc"
    outside.mkdir()
    photo = outside / "cat.jpg"
    blank(40, 30).save(str(photo))
    for _ in range(2):
        with patch("image_extras.QFileDialog.getOpenFileName", return_value=(str(photo), "")):
            x.enlarge_picked(2)
        wait()
        assert w.lastimg.parent == studio.OUT and QImage(str(w.lastimg)).width() == 80
        assert UPSCALERS["photo"] in str(runs[-1])
    assert w.lastimg.name == "cat-x2-1.png" and (studio.OUT / "cat-x2.png").is_file()
    assert sorted(p.name for p in outside.iterdir()) == ["cat.jpg"]  # Nothing left by it.
    assert shown(w, w.lastimg)  # In the recent images.
    with patch("image_extras.QFileDialog.getOpenFileName", return_value=("", "")):
        x.enlarge_picked(2)
    assert not w.busy
    w.closing = True
    w.close()
print("extras OK")
