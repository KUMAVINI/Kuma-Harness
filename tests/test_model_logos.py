"""Publisher logos on the model cards: who made each model, the letter stand-in,
and a saved logo used without going online."""

import app_path
import os
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path

from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

import model_logos
from model_logos import Logos, maker
from model_store import MODELS, H3

app = QApplication([])

assert maker("Compact", MODELS["Compact"]) == "hf:Qwen"  # Not the repackager.
assert maker("SDXL Turbo", MODELS["SDXL Turbo"]) == "hf:stabilityai"
assert maker(H3, MODELS[H3]) == "hf:MiniMaxAI"
assert maker("Strata", MODELS["Strata"]) == "gh:Niko1221"
assert maker("x", {"page": "https://civitai.com/models/1"}) == ""
assert all(maker(name, info) for name, info in MODELS.items())  # Every card has a maker.

with tempfile.TemporaryDirectory() as temp:
    logos = Logos(Path(temp))
    assert not logos.online  # Tests never go online.
    logos.request("hf:Qwen")
    assert not logos.asked
    letter = logos.picture("hf:Qwen", "Qwen").toImage()
    assert letter.width() == model_logos.SIZE
    red = QImage(64, 64, QImage.Format_RGB32)
    red.fill(QColor("#ff0000"))
    red.save(str(logos.file("hf:Qwen")), "PNG")
    saved = logos.picture("hf:Qwen", "Qwen").toImage()
    middle = saved.pixelColor(20, 20)
    assert (middle.red(), middle.green()) == (255, 0)  # The saved logo, not the letter.
    assert logos.picture("", "Anima").toImage().pixelColor(20, 20) != middle

print("model logos OK")
