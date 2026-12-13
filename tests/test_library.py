"""Integration test for a local GGUF or SDXL file; runs real inference."""

import app_path
import os

os.environ["KUMA_LANG"] = "ko"  # These checks look for the Korean text.

import sys, os, tempfile
from pathlib import Path
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
import studio
from library import Catalog, inspect_model

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
app = QApplication([])
file = Path(sys.argv[1]).resolve()
entry = inspect_model(file, studio.ROOT)
with tempfile.TemporaryDirectory() as tmp:
    studio.APP = studio.OUT = Path(tmp)
    c = Catalog(studio.APP, studio.ROOT, {})
    c.items[entry["id"]] = entry
    c.save()
    w = studio.Studio()
    assert entry["id"] in w.catalog.items
    image = entry["kind"] == "image"
    w.mode(int(image))
    (w.artModel if image else w.model).setCurrentText(entry["name"])
    w.input.setPlainText(
        "blue origami whale in a starry sky" if image else "Say hello in five words."
    )
    w.start()

    def tick():
        if w.busy:
            return
        ok = bool(w.lastimg and w.lastimg.exists()) if image else bool(w.reply)
        print(w.status.text(), ascii(w.reply[:150]), flush=True)
        if not ok:
            for path in studio.APP.glob("*.log"):
                print(path.read_text("utf8", errors="replace")[-850:])
        w.close()
        app.exit(0 if ok else 1)

    timer = QTimer()
    timer.timeout.connect(tick)
    timer.start(500)
    ret = app.exec()
sys.exit(ret)
