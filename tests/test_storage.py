"""Choosing where results are saved, in the settings."""

import app_path
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["KUMA_LANG"] = "ko"
os.environ["KUMA_STRATA_ROOT"] = temp.name
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

app = QApplication([])
import storage

root = Path(temp.name)

# With nothing chosen it is Outputs, as before.
assert storage.configured(root) == ""
assert storage.output_folder(root) == root / "Outputs" and (root / "Outputs").is_dir()
assert not storage.usable("relative/folder")
assert storage.space(root / "not" / "made")[1] > 0

# A chosen folder is used from the next start; a lost one falls back.
other = root / "elsewhere"
storage.save(root, other)
assert storage.configured(root) == str(other) and storage.output_folder(root) == other
(root / storage.NAME).write_text("{broken", "utf8")
assert storage.configured(root) == "" and storage.output_folder(root) == root / "Outputs"
(root / "a-file").write_text("", "utf8")
storage.save(root, root / "a-file" / "inside")  # Can't be made.
assert storage.output_folder(root) == root / "Outputs"
storage.save(root, "")

import studio
from settings_ui import SettingsWindow

studio.APP = root / "app"
studio.APP.mkdir()
with patch.object(studio, "models", lambda: ""):
    w = studio.Studio()
    assert w.outputFolder == root / "Outputs"
    d = SettingsWindow(w, "storage")
    assert d.stack.currentWidget() is d.storagePage
    shown = d.outputText.text().replace("\u200b", "")  # Break points let long paths wrap.
    assert str(root / "Outputs") in shown and "기본" in d.outputText.text()
    assert d.outputText.toolTip() == str(root / "Outputs")
    assert d.outputDefault.isHidden() and d.outputNote.isHidden() and d.storageRestart.isHidden()
    assert not d.saveButton.isEnabled()

    # A folder that can't be written to is refused.
    with patch.object(storage, "usable", return_value=False), patch(
        "settings_ui.QFileDialog.getExistingDirectory", return_value=str(other)
    ):
        d.pick_output()
    assert d.outputPath == "" and "저장할 수 없습니다" in d.note.text()

    # Choosing is a change to save; saving offers a restart.
    with patch("settings_ui.QFileDialog.getExistingDirectory", return_value=str(other)):
        d.pick_output()
    assert d.outputPath == str(other) and d.saveButton.isEnabled()
    assert "'저장'을 누른 뒤" in d.outputNote.text() and d.storageRestart.isHidden()
    assert not d.outputDefault.isHidden()
    assert d.apply_changes()
    assert storage.configured(root) == str(other)
    assert "앱을 다시 시작하면" in d.outputNote.text() and not d.storageRestart.isHidden()
    assert w.outputFolder == root / "Outputs"  # Not before the restart.

    # Back to the default, and the default chosen by hand is the default.
    d.default_output()
    assert d.outputPath == "" and d.saveButton.isEnabled()
    with patch("settings_ui.QFileDialog.getExistingDirectory", return_value=str(root / "Outputs")):
        d.pick_output()
    assert d.outputPath == ""
    assert d.apply_changes() and storage.configured(root) == ""
    assert d.outputNote.isHidden() and d.storageRestart.isHidden()
    d.reject()
    w.close()
print("storage OK")
