"""Context size: chosen in Settings, used at the next start. Searching big folders."""

import app_path
import json
import os
import tempfile

temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["KUMA_LANG"] = "ko"
os.environ["KUMA_STRATA_ROOT"] = temp.name
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
from unittest.mock import patch

root = Path(temp.name)
(root / "control").mkdir()
(root / "control/strata.py").write_text("")
args = ["--model", "m", "--max-ctx", "262144", "--kv-resident", "16384", "--kv", "int8"]
original = json.dumps(dict(args=args, args_written=args))
(root / "compact.json").write_text(original)

import file_tools
import studio
from library import Catalog
from memory import context_size
from PySide6.QtWidgets import QApplication
from settings_ui import SettingsWindow

app = QApplication([])
studio.APP = root / "app"
studio.APP.mkdir()
w = studio.Studio()
w.model.setCurrentIndex(w.model.findData("compact"))
assert w.badge.text() == "256K"


def started():
    command, _ = w.catalog.command("compact")
    return json.loads(Path(command[command.index("--profile") + 1]).read_text())["args"]


assert started() == args
d = SettingsWindow(w, "memory")
sizes = [d.context.itemData(i) for i in range(d.context.count())]
assert sizes == [8192, 16384, 32768, 65536, 131072, 262144] and not d.dirty()
d.context.setCurrentIndex(d.context.findData(16384))
assert d.dirty() and d.apply_changes() and not d.dirty()
assert w.badge.text() == "16K" and context_size(w.catalog, "compact") == 16384
now = started()
assert now[now.index("--max-ctx") + 1] == "16384" and "--kv-resident" not in now
assert now[-2:] == ["--kv", "int8"]
assert (root / "compact.json").read_text() == original  # The model's own file stays.
assert context_size(Catalog(studio.APP, root, studio.MODELS), "compact") == 16384
w.catalog.set_context("compact", 65536)
now = started()
assert now[now.index("--max-ctx") + 1] == "65536" and "--kv-resident" in now


# Heretic can go past its profile, only when chosen.
(root / "heretic.json").write_text(original)
w.catalog.scan()
w.catalog.fill(w)
w.model.setCurrentIndex(w.model.findData("heretic"))
assert w.badge.text() == "IQ4_XS \xb7 256K"
d = SettingsWindow(w, "memory")
assert d.context.currentData() == 262144
d.context.setCurrentIndex(d.context.findData(524288))
assert d.apply_changes() and w.badge.text() == "IQ4_XS \xb7 512K"
command, _ = w.catalog.command("heretic")
now = json.loads(Path(command[command.index("--profile") + 1]).read_text())["args"]
assert now[now.index("--max-ctx") + 1] == "524288" and "--kv-resident" in now
assert Catalog(studio.APP, root, studio.MODELS).contexts["heretic"] == 524288
w.catalog.contexts["compact"] = 524288
assert context_size(w.catalog, "compact") == 262144
w.catalog.contexts["compact"] = 65536

# A changed size restarts the model; the same size does not.
class Running:
    def poll(self):
        return None


runs, up = [], [False]


def popen(command, **k):
    runs.append(command)
    up[0] = True
    return Running()


def stop(server):
    up[0] = False


with (
    patch.object(studio.sp, "Popen", popen),
    patch.object(studio, "stop", stop),
    patch.object(studio, "models", lambda: "m" if up[0] else ""),
):
    w.boot("compact")
    w.boot("compact")
    assert len(runs) == 1
    w.catalog.set_context("compact", 8192)
    w.boot("compact")
    assert len(runs) == 2
w.server = None

# An added GGUF keeps its size with its entry.
w.catalog.items["a" * 32] = dict(
    id="a" * 32, kind="gguf", path=str(root / "compact.json"), name="Mine", context=8192
)
w.catalog.fill(w)
w.model.setCurrentText("Mine")
d = SettingsWindow(w, "memory")
assert d.context.currentData() == 8192
d.context.setCurrentIndex(d.context.findData(32768))
assert d.apply_changes() and w.badge.text() == "32K"
assert json.loads(w.catalog.path.read_text("utf8"))[0]["context"] == 32768
(studio.APP / "contexts.json").write_text('{"compact": "x", "b": [1]}')
assert Catalog(studio.APP, root, studio.MODELS).contexts == {}

# Per-model CUDA and KV options persist and trigger one restart on change.
(root / "llama").mkdir(exist_ok=True)
(root / "llama/llama-server.exe").touch()
cuda = root / "llama-cuda"
cuda.mkdir()
for file in ("llama-server.exe", "ggml-cuda.dll", "cublas64_13.dll",
             "cublasLt64_13.dll", "cudart64_13.dll"):
    (cuda / file).touch()
key = "a" * 32
d = SettingsWindow(w, "memory")
assert d.backend.currentData() == "vulkan" and d.kv_cache.currentData() == "f16"
with (
    patch.object(studio.sp, "Popen", popen),
    patch.object(studio, "stop", stop),
    patch.object(studio, "models", lambda: "m" if up[0] else ""),
):
    w.boot(key)
    before = len(runs)
    d.backend.setCurrentIndex(d.backend.findData("cuda"))
    for cache in ("f8_e4m3", "q8_0", "q4_0", "f16"):
        d.kv_cache.setCurrentIndex(d.kv_cache.findData(cache))
        assert d.dirty() and d.apply_changes() and not d.dirty()
        w.boot(key)
        w.boot(key)
        before += 1
        cmd, cwd = Catalog(studio.APP, root, studio.MODELS).command(key)
        assert len(runs) == before and runs[-1] == cmd and cwd == cuda
        if cache == "f16":
            assert "-ctk" not in cmd and "-ctv" not in cmd
        else:
            assert all(cmd[cmd.index(arg)+1] == cache for arg in ("-ctk", "-ctv"))
w.server = None

# The memory page sets any model's size, engine and cache; the chat keeps its model.
w.model.setCurrentIndex(w.model.findData("compact"))
d = SettingsWindow(w, "memory")
assert d.memModel.currentData() == "compact" and d.ggufCard.isHidden() and not d.strataCard.isHidden()
d.memModel.setCurrentIndex(d.memModel.findData(key))
assert not d.ggufCard.isHidden() and d.strataCard.isHidden() and not d.dirty()
assert d.context.currentData() == 32768 and d.kv_cache.currentData() == "f16"
d.context.setCurrentIndex(d.context.findData(16384))
d.kv_cache.setCurrentIndex(d.kv_cache.findData("q8_0"))
d.memModel.setCurrentIndex(d.memModel.findData("compact"))
assert d.context.currentData() == 8192 and d.context.findData(4096) < 0  # Its own sizes.
d.context.setCurrentIndex(d.context.findData(32768))
assert d.dirty() and d.apply_changes() and not d.dirty()
assert w.model.currentData() == "compact" and w.badge.text() == "32K"
assert context_size(w.catalog, key) == 16384 and context_size(w.catalog, "compact") == 32768
assert json.loads(w.catalog.path.read_text("utf8"))[0]["kv_cache"] == "q8_0"
d = SettingsWindow(w, "memory")
d.memModel.setCurrentIndex(d.memModel.findData(key))
assert d.context.currentData() == 16384 and d.kv_cache.currentData() == "q8_0" and not d.dirty()
w.model.setCurrentIndex(w.model.findData(key))

# Text LoRA selection is per model, saved explicitly and reloaded at next boot.
import struct

def test_header(arch):
    def field(k, v):
        return struct.pack("<Q",len(k)) + k + struct.pack("<IQ",8,len(v)) + v
    return b"GGUF" + struct.pack("<IQQ",3,2,2) + field(b"general.architecture",arch) + field(b"adapter.type",b"lora")

model = root / "gemma-4-26b-a4b-it-heretic.q4_k_m.gguf"
model.write_bytes(test_header(b"gemma4"))
w.catalog.items[key]["path"] = str(model)
# LoRAs in a folder named *LoRA* are listed when they fit the model; others are not.
folder = root / "StoryLoRA"
folder.mkdir()
for name in ("a","b","c"):
    (folder / f"story-{name}.gguf").write_bytes(test_header(b"gemma4"))
(folder / "other-model.gguf").write_bytes(test_header(b"llama"))
(folder / "broken.gguf").write_bytes(b"nope")
d = SettingsWindow(w, "lora")
# One page and one model to pick for the size, engine, cache and LoRA.
assert d.keys == ["general", "replies", "model", "tools", "storage", "web", "system"]
assert d.stack.currentWidget() is d.modelPage and not d.loraBox.isHidden()
d.memModel.setCurrentIndex(d.memModel.findData("compact"))
assert d.loraBox.isHidden() and not d.dirty()  # Only GGUF models take one.
d.memModel.setCurrentIndex(d.memModel.findData(key))
assert not d.loraBox.isHidden() and not d.dirty()
assert d.loraFile.count() == 4 and not d.dirty()
d.loraFile.setCurrentIndex(1)
assert d.dirty() and "--lora" not in w.catalog.command(key)[0]
assert d.apply_changes()
d = SettingsWindow(w, "lora")
assert d.loraFile.currentIndex() == 1 and not d.dirty()
with (
    patch.object(studio.sp, "Popen", popen),
    patch.object(studio, "stop", stop),
    patch.object(studio, "models", lambda: "m" if up[0] else ""),
):
    up[0] = False
    w.boot(key)
    assert runs[-1][runs[-1].index("--lora")+1] == d.loraFile.currentData()
    before = len(runs)
    d.loraStrength.setValue(0.75)
    assert d.apply_changes()
    w.boot(key)
    w.boot(key)
    assert len(runs) == before + 1
    value = runs[-1][runs[-1].index("--lora-scaled")+1]
    rel, strength = value.split(":")
    assert (cuda/rel).resolve() == Path(d.loraFile.currentData()) and strength == "0.75"
    assert Catalog(studio.APP, root, studio.MODELS).command(key)[0] == runs[-1]
    # An image request enables the matching projector and retains the selected LoRA.
    assert not w.input.supported()
    projector = root / "gemma-4-26B-A4B-it-heretic-mmproj.f16.gguf"
    projector.write_bytes(test_header(b"clip"))
    assert w.input.supported()
    w.boot(key, vision=True)
    assert runs[-1][runs[-1].index("--mmproj")+1] == str(projector)
    assert "--no-mmproj" not in runs[-1] and "--lora-scaled" in runs[-1]
    w.boot(key, vision=True)
    assert len(runs) == before + 2
    w.boot(key)
    assert "--no-mmproj" in runs[-1] and "--mmproj" not in runs[-1]
    assert len(runs) == before + 3
    projector.write_bytes(b"bad")
    assert not w.input.supported()
    try:
        w.catalog.command(key, vision=True)
    except ValueError:
        pass
    else:
        raise AssertionError("invalid projector accepted")
    invalid = root / "wrong.gguf"
    invalid.write_bytes(test_header(b"llama"))
    with patch("settings_ui.QFileDialog.getOpenFileName",return_value=(str(invalid),"")):
        d.browse_lora()
    assert not d.apply_changes() and w.catalog.command(key)[0] == runs[-1]
    d.loraFile.setCurrentIndex(0)
    assert d.apply_changes()
    w.boot(key)
    assert not any(arg.startswith("--lora") for arg in runs[-1])
w.server = None

# A search goes through every file, and says so when it could not.
big = root / "big"
big.mkdir()
for i in range(5200):
    (big / f"f{i:05}.txt").write_text("plain")
(big / "zz_last.txt").write_text("the Needle")
(big / "secrets.json").write_text("needle")
files = w.files_access
files.project = big.resolve()
assert files.search_text({"query": "needle"}, None) == "zz_last.txt:1: the Needle"
assert files.search_text({"query": "absent"}, None) == "No matches in 5,201 files."
with patch.object(file_tools, "SEARCH_TIME", -1):
    assert "rest was not searched" in files.search_text({"query": "needle"}, None)
long = big / "long.txt"
long.write_text("line\n" * 700_000)
assert "of 700000" in files.read_file({"path": "long.txt", "start_line": 600_000}, None)
w.close()
print("context OK")
