"""The three LoRA rows of the image settings: no hidden LoRA, none twice."""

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

from PySide6.QtWidgets import QApplication

app = QApplication([])
import studio
from lora_library import Library

root = Path(temp.name)
studio.APP = root / "app"
studio.APP.mkdir()
loras = root / "Image/loras"
loras.mkdir(parents=True)


def safetensors(path, names):
    head = json.dumps({n: {"dtype": "F16", "shape": [1], "data_offsets": [0, 2]} for n in names}).encode()
    path.write_bytes(struct.pack("<Q", len(head)) + head + b"\0\0")


for name in ("aa", "bb", "cc"):
    safetensors(loras / f"{name}.safetensors", ["lora_unet_input_blocks_7_1_proj_in.lora_down.weight"])
safetensors(loras / "anima_only.safetensors", ["blocks.0.cross_attn.q_proj.lora_down.weight"])
Library(loras).set_note("cc", weight=0.6)

with patch.object(studio, "models", lambda: ""):
    w = studio.Studio()
    w.artModel.addItem("WAI", dict(turbo=False, name="WAI", path="WAI"))
    w.artModel.addItem("Anima", dict(anima=True, name="Anima", path="Anima"))
    w.artModel.setCurrentIndex(w.artModel.findText("WAI"))
    w.mode(1)
    e = w.extras
    e.list_loras()
    (p1, w1), (p2, w2), (p3, w3) = e.loraRows
    used = lambda: e.snapshot(w.artModel.currentData())["loras"]

    def choose(pick, name):
        """As a person does: pick from the list."""
        at = pick.findData(name)
        pick.setCurrentIndex(at)
        pick.activated.emit(at)  # The row clicked, even if the rows moved since.

    choose(p1, "aa")
    choose(p2, "bb")
    w2.setValue(0.5)
    assert used() == [["aa", 0.8], ["bb", 0.5]] and not p3.isHidden()

    # Emptying the first row moves the second up, with its strength, still shown.
    choose(p1, "")
    assert used() == [["bb", 0.5]] and p1.currentData() == "bb" and w1.value() == 0.5
    assert not p2.isHidden() and p2.currentData() == "" and p3.isHidden()

    # The same LoRA in two rows goes in once.
    choose(p2, "cc")
    assert w2.value() == 0.6  # Its strength from the library.
    choose(p2, "bb")
    assert used() == [["bb", 0.5]] and p2.currentData() == "" and p3.isHidden()

    # A model that can't take the first one: the rest close up.
    choose(p2, "cc")
    safetensors(loras / "bb.safetensors", ["blocks.0.cross_attn.q_proj.lora_down.weight"])  # Now an Anima LoRA.
    e.list_loras()
    assert used() == [["cc", 0.6]] and not p2.isHidden() and p3.isHidden()

    # Settings saved with an image, twice the same name, load as one.
    image = studio.OUT / "x.png"
    image.with_suffix(".more").write_text(json.dumps({"loras": [["aa", 0.3], ["aa", 0.9], ["cc", 1.1]]}), "utf8")
    assert e.restore(image) == ""
    assert used() == [["aa", 0.3], ["cc", 1.1]] and p3.isHidden() is False
    w.close()
print("lora rows OK")
