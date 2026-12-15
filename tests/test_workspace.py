"""Exercise workspace interactions without loading any models or personal data."""

import app_path
import os

os.environ["KUMA_LANG"] = "ko"  # These checks look for the Korean text.

import os
import tempfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import studio
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication, QFileDialog, QDialog

app = QApplication([])
app.setStyleSheet(studio.STYLE)
with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    studio.APP = studio.OUT = root
    w = studio.Studio()
    if not w.model.count():
        w.model.addItem("test", "test")
        w.model.setCurrentIndex(0)
    if not w.artModel.count():
        w.artModel.addItem("WAI Illustrious v17", {"turbo": False})
    w.show()
    project = root / "demo"
    project.mkdir()
    for f in ("first", "second"):
        (project / (f + ".py")).write_text(f, "utf8")
    with patch.object(QFileDialog, "getExistingDirectory", return_value=str(project)):
        w.choose()
    w.files.setCurrentItem(w.files.topLevelItem(1))
    w.files.topLevelItem(0).setSelected(True)
    assert len(w.selected()) == 2 and w.file.name == "second.py"
    w.search.setText("second")
    assert len(w.selected()) == 2
    w.input.setPlainText("compare")
    with patch.object(studio.threading.Thread, "start"):
        w.start()
    assert w.notes == [("first.py", "first")]
    w.receive("token", "hello")
    w.receive("token", " world")
    assert w.text.live.toPlainText() == "hello world"
    w.receive("done", "")
    w.reset()
    assert not w.history and list((root / "chats").glob("*.json"))
    QTimer.singleShot(50, lambda: app.activeModalWidget().accept())
    w.restore_chat()
    assert w.history[-1]["content"] == "hello world"
    f = project / "first.py"
    w.patch = (f, b"first", "modified")
    QTimer.singleShot(50, lambda: app.activeModalWidget().accept())
    w.diff()
    assert f.read_bytes() == b"modified"
    f.write_bytes(b"other")
    w.undo_edit()
    assert f.read_bytes() == b"other"
    f.write_bytes(b"modified")
    w.undo_edit()
    assert f.read_bytes() == b"first"
    pic = QPixmap(20, 20)
    pic.fill(Qt.red)
    pic.save(str(root / "demo.png"))
    (root / "demo.txt").write_text(
        "test prompt\nSeed 128\n['832', '1216']\nAnime=True\nNegative=abc", "utf8"
    )
    w.mode(1)
    w.reuse(w.gallery.item(0))
    assert w.input.toPlainText() == "test prompt" and w.negative.toPlainText() == "abc"
    assert w.sizebox.currentText() == "832 × 1216" and w.seed.value() == 128
    assert w.sizebox.count() == 21
    w.sizebox.setCurrentText("1920x1080")
    w.flip_size()
    assert w.dimensions() == (1080, 1920)
    w.sizebox.setCurrentText("1001x768")
    try:
        w.dimensions()
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid width accepted")
    w.close()
print("workspace OK")
