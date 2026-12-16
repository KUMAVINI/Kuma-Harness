"""The LoRA library window: list, notes, pictures, rename, delete, use."""

import app_path
import json
import os
import struct
import tempfile
from pathlib import Path
from unittest.mock import patch

temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["KUMA_LANG"] = "ko"
os.environ["KUMA_STRATA_ROOT"] = temp.name
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QFile, QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QColor, QDropEvent, QImage
from PySide6.QtWidgets import QApplication, QMessageBox

app = QApplication([])
import lora_library
import studio
from lora_library import Library, LoraLibrary, triggers

root = Path(temp.name)
studio.APP = root / "app"
studio.APP.mkdir()
outside = root / "downloads"
outside.mkdir()


def safetensors(path, names, meta=None):
    head = {n: {"dtype": "F16", "shape": [1], "data_offsets": [0, 2]} for n in names}
    if meta:
        head["__metadata__"] = meta
    data = json.dumps(head).encode()
    path.write_bytes(struct.pack("<Q", len(data)) + data + b"\0\0")
    return path


tags = json.dumps({"10_kuma": {"kuma style": 40, "red scarf": 12, "1girl": 30}})
sdxl = safetensors(
    outside / "kuma_style.safetensors",
    ["lora_unet_input_blocks_7_1_proj_in.lora_down.weight", "lora_te2_text_model.lora_up.weight"],
    {"ss_tag_frequency": tags},
)
anima = safetensors(
    outside / "anima_light.safetensors",
    ["diffusion_model.blocks.3.cross_attn.q_proj.lora_A.weight"],
    {"modelspec.trigger_phrase": "soft light, glow"},
)
junk = safetensors(outside / "not_lora.safetensors", ["model.diffusion_model.out.weight"])
shot = QImage(64, 64, QImage.Format_RGB32)
shot.fill(QColor("teal"))
shot.save(str(outside / "anima_light.preview.png"))

assert triggers({"ss_tag_frequency": tags}) == ["kuma style", "1girl", "red scarf"]
assert triggers({"modelspec.trigger_phrase": "a, b"}) == ["a", "b"]
assert triggers({"ss_tag_frequency": "{broken"}) == []

trashed = []


def to_trash(path):
    trashed.append(Path(path).name)
    if Path(path).is_dir():
        import shutil

        shutil.rmtree(path)
    else:
        Path(path).unlink()
    return True


with patch.object(studio, "models", lambda: ""), patch.object(QFile, "moveToTrash", staticmethod(to_trash)):
    w = studio.Studio()
    w.mode(1)
    e = w.extras
    d = LoraLibrary(w)
    assert d.list.isHidden() and not d.empty.isHidden() and not d.panel.isEnabled()

    # Adding: LoRAs come in, other files are named and left out.
    assert d.take([sdxl, anima, junk, outside / "photo.png"]) == 2
    assert "not_lora.safetensors" in d.count.text() and "photo.png" in d.count.text()
    assert sorted(p.name for p in e.loras.glob("*.safetensors")) == [anima.name, sdxl.name]
    rows = {d.list.item(i).data(Qt.UserRole)["name"]: d.list.item(i) for i in range(d.list.count())}
    assert set(rows) == {"anima_light", "kuma_style"}
    assert "Anima" in rows["anima_light"].text() and "SDXL" in rows["kuma_style"].text()
    assert (e.loras / "anima_light.preview.png").is_file()  # Its picture came along.
    assert not (e.loras / "kuma_style.preview.png").exists()

    # Dropping a file on the window adds it too.
    again = safetensors(outside / "second.safetensors", ["lora_te2_x.lora_up.weight"])
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(again))])
    drop = QDropEvent(QPointF(5, 5), Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier)
    d.dropEvent(drop)
    assert d.list.count() == 3 and d.list.currentItem().data(Qt.UserRole)["name"] == "second"

    # Words found in the file can be kept as the trigger words.
    pick = lambda name: d.list.setCurrentItem(
        next(d.list.item(i) for i in range(d.list.count()) if d.list.item(i).data(Qt.UserRole)["name"] == name)
    )
    pick("kuma_style")
    assert d.name.text() == "kuma_style" and "kuma style" in d.found.text()
    assert not d.takeFound.isHidden() and not d.trigger.text()
    d.use_found()
    assert d.trigger.text() == "kuma style, 1girl, red scarf"
    d.trigger.setText("kuma style, red scarf")
    d.weight.setValue(0.65)
    d.memo.setPlainText("from my own training")
    pick("anima_light")  # Moving on keeps what was typed, the memo too.
    notes = json.loads((e.loras / "loras.json").read_text("utf8"))
    assert notes["kuma_style"] == {"trigger": "kuma style, red scarf", "memo": "from my own training", "weight": 0.65}

    # Only what fits the chosen image model, and searching.
    assert not d.useButton.isEnabled() and "SDXL" not in d.warn.text() and "Anima" in d.warn.text()
    d.fits.setChecked(True)
    d.filter()
    shown = [d.list.item(i).data(Qt.UserRole)["name"] for i in range(d.list.count()) if not d.list.item(i).isHidden()]
    assert shown == ["kuma_style", "second"]
    d.fits.setChecked(False)
    d.search.setText("own training")
    shown = [d.list.item(i).data(Qt.UserRole)["name"] for i in range(d.list.count()) if not d.list.item(i).isHidden()]
    assert shown == ["kuma_style"] and d.count.text() == "3개 중 1개"
    d.search.clear()

    # A picture for it, from a file or the image in the studio.
    picture = outside / "look.png"
    img = QImage(800, 400, QImage.Format_RGB32)
    img.fill(QColor("orange"))
    img.save(str(picture))
    pick("kuma_style")
    with patch("lora_library.QFileDialog.getOpenFileName", return_value=(str(picture), "")):
        d.pick_picture()
    preview = e.loras / "kuma_style.preview.png"
    assert preview.is_file() and QImage(str(preview)).width() == 384
    w.lastimg = None
    w.preview = None
    d.picture_from_studio()
    assert "먼저 이미지를" in d.warn.text()

    # Pictures of its style: added, shown, large, taken out, dropped on the window.
    for side in Library(e.loras).sidecars(e.loras / "anima_light.safetensors"):
        side.unlink()  # So the list picture has to come from the examples.
    pick("anima_light")
    assert d.shots.isHidden() and not d.noShots.isHidden() and d.shotsTitle.text() == "그림체 예시"
    assert d.list.currentItem().data(Qt.UserRole)["name"] == "anima_light"
    shots = []
    for i, color in enumerate(("red", "lime", "blue")):
        img = QImage(2400 if i == 0 else 600, 900, QImage.Format_RGB32)
        img.fill(QColor(color))
        shots.append(outside / f"style{i}.png")
        img.save(str(shots[-1]))
    with patch("lora_library.QFileDialog.getOpenFileNames", return_value=([str(p) for p in shots[:2]], "")):
        d.add_shots()
    kept = d.library.examples(e.loras / "anima_light.safetensors")
    assert [p.name for p in kept] == ["001.jpg", "002.jpg"] and QImage(str(kept[0])).width() == 1600
    assert d.shots.count() == 2 and d.shotsTitle.text() == "그림체 예시 2장" and d.noShots.isHidden()
    assert d.info["name"] == "anima_light" and "2장" in d.count.text()
    # With no picture of its own, the list shows the first example.
    icon = d.list.currentItem().icon().pixmap(64).toImage()
    assert QColor(icon.pixelColor(32, 32)).red() > 200 and QColor(icon.pixelColor(32, 32)).green() < 60
    with patch("image_picker.pick_image", return_value=shots[2]), patch("image_picker.recent_images", return_value=[shots[2]]):
        d.shots_from_studio()
    assert d.shots.count() == 3
    drop = QMimeData()
    drop.setUrls([QUrl.fromLocalFile(str(shots[1]))])
    d.dropEvent(QDropEvent(QPointF(5, 5), Qt.CopyAction, drop, Qt.LeftButton, Qt.NoModifier))
    assert d.shots.count() == 4 and len(list(e.loras.glob("*.safetensors"))) == 3  # No new LoRA from a picture.
    from lora_library import ShotViewer

    view = ShotViewer(d, [Path(d.shots.item(i).data(Qt.UserRole)) for i in range(4)], 1)
    assert view.where.text() == "2 / 4" and not view.image.isNull()
    view.move_by(-1)
    view.move_by(-1)
    assert view.where.text() == "4 / 4"
    view.close()
    d.drop_shot(Path(d.shots.item(3).data(Qt.UserRole)))
    assert d.shots.count() == 3 and trashed == ["004.jpg"]
    trashed.clear()
    bad = outside / "bad.png"
    bad.write_bytes(b"not an image")
    d.keep_shots([bad])
    assert "열 수 없습니다" in d.warn.text() and d.shots.count() == 3
    # The image studio has a button for the library under the tags one.
    assert w.loraButton.text() == "LoRA 설정"
    with patch("lora_library.LoraLibrary.exec") as shown:
        w.loraButton.click()
    assert shown.called
    pick("kuma_style")
    assert d.shots.isHidden()

    # Renaming takes the picture, the notes and the studio's rows along.
    e.list_loras()
    e.loraRows[0][0].setCurrentIndex(e.loraRows[0][0].findData("kuma_style"))
    e.loraRows[0][1].setValue(1.1)
    d.name.setText("bad:name")
    d.rename()
    assert "쓸 수 없습니다" in d.warn.text() and d.name.text() == "kuma_style"
    d.name.setText("second")
    d.rename()
    assert "이미 있습니다" in d.warn.text()
    d.name.setText("kuma_v2")
    d.rename()
    assert (e.loras / "kuma_v2.safetensors").is_file() and (e.loras / "kuma_v2.preview.png").is_file()
    assert not preview.exists() and d.info["name"] == "kuma_v2" and d.info["trigger"] == "kuma style, red scarf"
    assert e.loraRows[0][0].currentData() == "kuma_v2" and e.loraRows[0][1].value() == 1.1

    # Using it: the first free row, its strength, its words added once.
    e.loraRows[0][0].setCurrentIndex(0)
    w.mode(0)
    w.input.setPlainText("chat text")
    w.mode(1)
    w.input.setPlainText("a girl on a bridge, red scarf")
    d.use()
    assert w.pages.currentIndex() == 1 and e.loraRows[0][0].currentData() == "kuma_v2"
    assert e.loraRows[0][1].value() == 0.65 and not e.body.isHidden()
    assert w.input.toPlainText() == "a girl on a bridge, red scarf, kuma style"
    assert "kuma_v2" in w.status.text()

    # Picking it by hand in a row starts at the kept strength.
    pick_box, weight = e.loraRows[0]
    pick_box.setCurrentIndex(0)
    weight.setValue(1.5)
    at = pick_box.findData("kuma_v2")
    pick_box.setCurrentIndex(at)
    pick_box.activated.emit(at)
    assert weight.value() == 0.65
    # Not twice: the same one picked in the next row is taken out again.
    at = e.loraRows[1][0].findData("kuma_v2")
    e.loraRows[1][0].setCurrentIndex(at)
    assert e.loraRows[1][0].currentData() == "" and e.loraRows[0][0].currentData() == "kuma_v2"

    # Deleting asks, then moves the file and its picture to the bin.
    d = LoraLibrary(w)
    pick("kuma_v2")
    with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
        d.remove()
    assert (e.loras / "kuma_v2.safetensors").exists()
    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
        d.remove()
    assert trashed == ["kuma_v2.safetensors", "kuma_v2.preview.png"]
    # Renaming and deleting take the examples along.
    d.reload("anima_light")
    d.name.setText("anima_v2")
    d.rename()
    assert len(d.library.examples(e.loras / "anima_v2.safetensors")) == 3
    assert not (e.loras / "examples/anima_light").exists()
    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
        d.remove()
    assert trashed[-2:] == ["anima_v2.safetensors", "anima_v2"] and not (e.loras / "examples/anima_v2").exists()
    assert "kuma_v2" not in json.loads((e.loras / "loras.json").read_text("utf8"))
    assert d.list.count() == 1 and e.loraRows[0][0].findData("kuma_v2") < 0
    w.close()

# Notes that were edited by hand don't break it.
(root / "Image/loras/loras.json").write_text('{"second": {"weight": 9, "trigger": 3}}', "utf8")
lib = Library(root / "Image/loras")
assert lib.note("second") == {"trigger": "3", "memo": "", "weight": 0.8}
(root / "Image/loras/loras.json").write_text("[1, 2]", "utf8")
assert Library(root / "Image/loras").note("second")["weight"] == 0.8
print("lora library OK")
