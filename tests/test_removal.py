"""Check that deleting a model keeps what other models need. Uses tiny fake files."""

import app_path
import os

os.environ["KUMA_LANG"] = "ko"  # These checks look for the Korean text.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
import tempfile
from pathlib import Path
from unittest.mock import patch

import removal
import studio
from model_store import MODELS
from PySide6.QtWidgets import QApplication, QMessageBox

app = QApplication([])
app.setStyleSheet(studio.STYLE)


def put(*names):
    for name in names:
        for f in MODELS[name]["files"]:
            p = root / f["dest"]
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"x")


def erase(answer=QMessageBox.Yes, **what):
    with (
        patch.object(QMessageBox, "warning", return_value=answer) as ask,
        patch.object(QMessageBox, "information") as told,
    ):
        done = removal.erase(w.store, w, **what)
    return done, (ask.call_args or told.call_args)[0][2]


with tempfile.TemporaryDirectory() as temp:
    root = Path(temp).resolve()
    studio.APP = studio.OUT = studio.ROOT = root
    (root / "control").mkdir()
    (root / "control/strata.py").touch()
    put("Compact", "Balanced", "Heretic v3", "Anima", "Anima Turbo", "Krea 2")
    own = root / "mine"
    own.mkdir()
    packs, trunk = root / "data/packs", root / "data/models/qwen4-35b-a3b/prepared/IQ4"
    for folder in (packs / "shared/tokenizer", packs / "heretic", trunk):
        folder.mkdir(parents=True)
        (folder / "f.bin").write_bytes(b"x")
    for name, used in (
        ("compact", [packs / "shared/tokenizer"]),
        ("balanced", [packs / "shared/tokenizer"]),
        ("heretic", [packs / "heretic", trunk / "f.bin", own, root / "data/packs"]),
    ):
        text = json.dumps({"args": [str(x) for x in used]})
        (root / (name + ".json")).write_text(text, "utf8")

    def entry(letter, kind, path, **more):
        (own / path).write_bytes(b"x")
        return dict(id=letter * 32, kind=kind, path=str(own / path), name=path, **more)

    entries = [
        entry("a", "image", "noob.safetensors", turbo=False, anima=True, fast=False),
        entry("b", "image", "my-krea.safetensors", turbo=False, krea=True),
        entry("c", "gguf", "big-00001-of-00002.gguf", context=8192),
        entry("d", "image", "plain.safetensors", turbo=False),
    ]
    (own / "big-00002-of-00002.gguf").write_bytes(b"x")
    (own / "other.gguf").write_bytes(b"x")
    (root / "models.json").write_text(json.dumps(entries), "utf8")
    w = studio.Studio()
    ple = root / "Qwen4-35B-A3B-PLE-Q4.gguf"

    # No means no, and the question names the files.
    done, text = erase(QMessageBox.No, name="Compact")
    assert not done and (root / "Qwen4-35B-A3B-Compact.strata").exists()
    assert "Compact.strata" in text and "PLE" not in text and "남겨" in text

    # Compact leaves what Balanced uses; Heretic takes its converted copy along.
    assert erase(name="Compact")[0]
    assert not (root / "Qwen4-35B-A3B-Compact.strata").exists() and ple.exists()
    assert not (root / "compact.json").exists() and (packs / "shared").exists()
    assert w.model.findText("Compact") < 0 and w.model.findText("Balanced") >= 0
    assert w.model.currentData()  # Another one takes its place.
    assert erase(name="Heretic v3")[0]
    assert not trunk.exists() and not (packs / "heretic").exists()
    assert own.exists() and len(list(own.iterdir())) == 6
    assert erase(name="Balanced")[0]
    assert not ple.exists() and not (packs / "shared").exists() and packs.exists()

    # Shared parts stay for the other version and for models the user added.
    folder = root / "Image/anima"
    assert erase(name="Anima")[0] and erase(name="Anima Turbo")[0]
    assert len(list(folder.iterdir())) == 2
    assert erase(name="Krea 2")[0]
    assert len(list((root / "Image/krea2").iterdir())) == 2
    assert not w.catalog.krea_missing  # What is left belongs to the added model.

    # An added model goes with all its parts and leaves the list.
    assert erase(entry=entries[2])[0]
    left = sorted(p.name for p in own.iterdir())
    assert left == [
        "my-krea.safetensors",
        "noob.safetensors",
        "other.gguf",
        "plain.safetensors",
    ]
    saved = json.loads((root / "models.json").read_text("utf8"))
    assert [e["name"] for e in saved] == [
        "noob.safetensors",
        "my-krea.safetensors",
        "plain.safetensors",
    ]

    # Nothing is deleted while a request runs or the model is being fetched.
    w.busy = True
    done, text = erase(entry=entries[3])
    assert not done and "끝난 뒤" in text
    w.busy = False
    w.store.current = "Anima"
    done, text = erase(name="Anima")
    assert not done and "중지" in text
    w.store.current = ""

    # A file in use is reported and stays listed.
    with patch.object(removal.Path, "unlink", side_effect=PermissionError("in use")):
        done, text = erase(entry=entries[3])
    assert done and "지우지 못한" in text and "d" * 32 in w.catalog.items

    # The download window offers it too.
    put("SDXL Turbo")
    w.store.show()
    assert w.store.dialog.rows["SDXL Turbo"]["remove"].isVisible()
    assert not w.store.dialog.rows["Compact"]["remove"].isVisible()
    assert not w.store.dialog.rows["Strata"]["remove"].isVisible()
    w.close()
print("removal OK")
