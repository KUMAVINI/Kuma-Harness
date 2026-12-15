"""Check how Anima models are found and run, without the image engine."""

import app_path  # noqa: F401
import json
import os
import tempfile

temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["KUMA_LANG"] = "ko"
os.environ["KUMA_STRATA_ROOT"] = temp.name
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

import library
import model_store
import studio
from image_extras import lora_family
from PySide6.QtWidgets import QApplication

app = QApplication([])
root = Path(temp.name).resolve()
studio.APP = root / "app"
folder = root / "Image/anima"
for d in (studio.APP, folder):
    d.mkdir(parents=True)


def tensors(name, key):
    head = json.dumps({key: dict(dtype="U8", shape=[1], data_offsets=[0, 1])}).encode()
    path = root / name
    path.write_bytes(len(head).to_bytes(8, "little") + head + b"0")
    return path


def value(args, option):
    return args[args.index(option) + 1]


# The download list and the model list agree on names and files.
for name, file in library.ANIMA.items():
    files = {Path(f["dest"]).name for f in model_store.MODELS[name]["files"]}
    assert files == {file, *library.ANIMA_SHARED.values()}, name

# A user's own file needs the shared files first.
own = tensors(
    "myAnimaTurbo.safetensors", "net.llm_adapter.blocks.0.cross_attn.q_proj.weight"
)
(root / "Image/sd-cli.exe").touch()
try:
    library.inspect_model(own, root)
    raise SystemExit("missing files were not noticed")
except ValueError as e:
    assert "Anima" in str(e)
for file in (*library.ANIMA_SHARED.values(), *library.ANIMA.values()):
    (folder / file).touch()
entry = library.inspect_model(own, root)
assert entry["anima"] and entry["fast"] and not entry["turbo"]
assert library.Catalog.usable(entry)
assert (
    lora_family(
        tensors(
            "a.safetensors", "lora_unet_blocks_0_cross_attn_q_proj.lora_down.weight"
        )
    )
    == "anima"
)

w = studio.Studio()
w.mode(1)
assert {w.artModel.itemText(i) for i in range(w.artModel.count())} == set(library.ANIMA)
size = ["1024", "1024"]
w.artModel.setCurrentText("Anima")
assert not w.negative.isHidden() and w.extras.cfg.isEnabled()
assert studio.size_step(w.artModel.currentData()) == 16
args = studio.anima_args(w.artModel.currentData(), "a fox", size, 1, "o.png", "blurry")
assert value(args, "-p") == "masterpiece, best quality, safe, a fox"
assert value(args, "-n") == "blurry" and value(args, "--steps") == "30"
args = studio.anima_args(
    w.artModel.currentData(), "best quality, safe, a fox", size, 1, "o.png"
)
assert value(args, "-p") == "best quality, safe, a fox"
w.artModel.setCurrentText("Anima Turbo")
assert w.negative.isHidden() and not w.extras.cfg.isEnabled()
args = studio.anima_args(w.artModel.currentData(), "a fox", size, 1, "o.png", "blurry")
assert value(args, "--cfg-scale") == "1" and "-n" not in args
assert studio.Studio.edits(w.artModel.currentData())
w.close()
print("anima OK")
