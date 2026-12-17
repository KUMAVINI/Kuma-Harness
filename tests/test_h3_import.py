"""Import a non-turbo reference model through the general local file picker."""
import app_path
import json
import os
import struct
import tempfile
from pathlib import Path
from unittest.mock import patch

temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
root = Path(temp.name).resolve()
os.environ["KUMA_STRATA_ROOT"] = str(root)
os.environ["KUMA_LANG"] = "ko"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import studio
import model_store as store
from library import inspect_model, library_panel
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QInputDialog, QMessageBox
from video import arguments
from video_local import modify
from workflows import VIDEO_MODELS

app = QApplication([])
studio.APP = studio.OUT = root
model = root / "not-an-image.safetensors"
keys = [f"blocks.{i}.attn.qkv_proj.weight" for i in range(50)]
keys += ["audio_patch_proj.weight", "video_patch_proj.weight",
         "final_layer.video_out.weight", "final_layer.audio_out.weight"]
head = {k: dict(dtype="I8", shape=[1], data_offsets=[i,i+1]) for i,k in enumerate(keys)}
head["__metadata__"] = {"modelspec.architecture":"minimax_h3", "modelspec.title":"h3_ref2va_v5xs"}
blob = json.dumps(head).encode()
header = struct.pack("<Q",len(blob)) + blob
model.write_bytes(header + bytes(len(keys)))
info = inspect_model(model, root)
assert info["kind"] == "video" and info["ref2va"] and not info["turbo"]
assert not store.h3_file(model)
name = "Test H3 Ref2VA"
with patch.object(store, "VIDEO_LIST", root / "video-models.json"), patch.dict(store.MODELS):
    w = studio.Studio()
    dlg = QDialog()
    panel, reload_items, add = library_panel(w, dlg)
    before = dict(w.catalog.items)
    with patch.object(QFileDialog,"getOpenFileName",return_value=(str(model),"")), \
         patch.object(QInputDialog,"getText",return_value=(name,True)), \
         patch.object(QMessageBox,"warning",side_effect=AssertionError), \
         patch.object(QMessageBox,"information") as notice:
        add()
        assert w.videos.model.currentText() == name and w.artModel.findText(name) < 0
        assert w.catalog.items == before and name in VIDEO_MODELS
        add()
        assert notice.call_count == 1
    del store.MODELS[name]
    store.load_videos()
    assert store.supports_ref2va(name) and not store.is_turbo(name)
    args = arguments(root,name,"test",(512,288),56,1,root/"unused.avi")
    assert args[args.index("--diffusion-model")+1] == str(model)
    ref = root / "ref.png"
    ref.touch()
    args = modify(args,root,name,{"ref-image":[str(ref)]},root,(512,288))
    assert "--ref-image" in args
    w.close()
model.write_bytes(header)
try:
    inspect_model(model,root)
except ValueError as exc:
    assert "파일 크기" in str(exc)
else:
    raise AssertionError("truncated H3 file accepted")
print("H3 import OK")
