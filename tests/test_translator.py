"""The translation model can be chosen; auto keeps Compact first."""

import app_path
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
(root / "compact.json").write_text('{"args": []}')

import monitor
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

ini = QSettings(str(root / "prefs.ini"), QSettings.IniFormat)
patch.object(monitor, "prefs", lambda: ini).start()  # Never the real settings.

import studio

app = QApplication([])
studio.APP = root / "app"
studio.APP.mkdir()
w = studio.Studio()
w.model.addItem("Other", "other-id")
w.model.setCurrentIndex(w.model.findData("other-id"))
assert w.translator.count() >= 2 and w.translator.currentData() == ""
assert w.translator.itemText(0) == "번역 모델: 자동"
assert w.translator_key() == "compact"  # Auto: Compact before the chat model.

# Fill again with an extra model so it shows in both lists.
w.catalog.items["other-id"] = dict(kind="gguf", name="Other", id="other-id", path="x", context=8192)
w.catalog.fill(w)
i = w.translator.findData("other-id")
assert i > 0 and w.translator.itemText(i) == "번역 모델: Other"
w.translator.setCurrentIndex(i)
assert ini.value("translator") == "other-id"
w.model.setCurrentIndex(w.model.findData("compact"))
assert w.translator_key() == "other-id"  # The choice wins over the chat model.

# A refill keeps the choice; a new window reads it back.
w.catalog.fill(w)
assert w.translator.currentData() == "other-id"
w.translator.clear()
w.catalog.fill(w)
assert w.translator.currentData() == "other-id"

# A model that is gone falls back to auto.
del w.catalog.items["other-id"]
w.catalog.fill(w)
assert w.translator.currentIndex() == 0 and w.translator_key() == "compact"

# The switch hides the choice.
w.show()
w.translate.setChecked(False)
assert w.translator.isHidden()
w.translate.setChecked(True)
assert not w.translator.isHidden()
print("translator ok")
