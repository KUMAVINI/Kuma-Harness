"""Exercise local metrics and switches with isolated, synthetic events."""

import app_path
import json
import os
import sqlite3
import tempfile
import time
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import Qt, QSettings
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import studio
import monitor
from usage_ui import UsageLog

app = QApplication([])
app.setStyleSheet(studio.STYLE)
with tempfile.TemporaryDirectory() as tmp:
    studio.APP = studio.OUT = Path(tmp)
    settings = QSettings(str(Path(tmp) / "test.ini"), QSettings.IniFormat)
    monitor.prefs = lambda: settings
    settings.setValue("tools", True)
    w = studio.Studio()
    assert w.toolsBox.isChecked() and not w.hub.enabled()
    from settings_ui import SettingsWindow
    d = SettingsWindow(w, "files")
    assert d.chatTools.isChecked() and d.chatTools.isEnabled()
    d.reject()
    project = Path(tmp) / "project"
    project.mkdir()
    policy = w.files_access.policy.copy()
    w.open_project(str(project))
    assert w.files_access in w.hub.enabled() and w.toolsBox.isChecked()
    w.close_project()
    assert not w.files_access.alive() and w.toolsBox.isChecked()
    assert w.files_access.policy == policy
    w.toolsBox.click()
    assert not settings.value("tools", type=bool)
    w.setAttribute(Qt.WA_DontShowOnScreen)
    w.resize(915, 635)
    w.show()
    w.usageButton.click()
    d = w.usageWindow
    assert not w.usage.path.exists() and not d.table.rowCount()
    d.hide()
    from mcp_tools import new_spec

    w.hub.add(new_spec("local", "never"))
    QTest.keyClick(w.toolsBox, Qt.Key_Space)
    assert w.toolsBox.isChecked() and settings.value("tools", type=bool)
    QTest.mouseClick(w.edit, Qt.LeftButton)
    assert w.edit.isChecked() and not w.toolsBox.isChecked()
    w.toolsBox.click()
    assert w.toolsBox.isChecked() and not w.edit.isChecked()
    w.toolsBox.click()
    assert not w.toolsBox.isChecked()
    w.usage_model = "Compact"
    w.useTools = False

    def packet(data):
        return b"data: " + json.dumps(data).encode() + b"\n"

    @contextmanager
    def post(payload, timeout):
        assert payload["stream_options"]["include_usage"]
        yield [
            packet({"choices": [{"delta": {"content": "hidden reply"}}]}),
            packet(
                {
                    "choices": [],
                    "usage": {
                        "prompt_tokens": 90,
                        "completion_tokens": 20,
                        "prompt_tokens_details": {"cached_tokens": 24},
                    },
                    "timings": {"predicted_ms": 1000, "predicted_per_second": 20},
                }
            ),
            b"data: [DONE]\n",
        ]

    w.post = post
    w.stream_reply({"messages": ["hidden prompt"]}, False)
    log = w.usage
    log.language(
        "Compact",
        "translate",
        time.monotonic() - 4,
        {"prompt_tokens": 40, "completion_tokens": 30},
        {"predicted_ms": 3000, "predicted_per_second": 10},
    )
    log.image("Krea 2", time.monotonic() - 20, False)
    log.language("Other", "chat", time.monotonic(), None, None)
    models, rows, total = UsageLog(studio.APP).summary(7)
    assert total["speed"] == 12.5 and total["metered"] == 2 and total["calls"] == 4
    assert total["inp"] == 130 and total["out"] == 50 and total["cached"] == 24
    assert total["pictures"] == 1 and total["first"] is not None
    assert b"hidden" not in log.path.read_bytes()
    w.catalog.scan = lambda: None
    w.catalog.base = {"Compact": "compact"}
    w.catalog.images = {"Krea 2": "krea"}
    w.catalog.items = {}
    assert log.summary(7, installed={"Compact", "Krea 2"})[2]["calls"] == 3
    w.usageButton.click()
    app.processEvents()
    assert d.table.rowCount() == 2 and d.model.findData("Other") == -1
    assert d.values[3].text() == "12.5 t/s"
    assert d.bars.points[0] == ("Compact", 2)
    assert total["tokens"] == 180
    for i in range(d.metricBox.count()):
        d.metricBox.setCurrentIndex(i)
        d.grab()
        if d.metricBox.currentData() == "speed":
            assert d.bars.points == [("Compact", 12.5)]
    d.metricBox.setCurrentIndex(0)
    d.model.setCurrentIndex(d.model.findData("Compact"))
    assert d.table.rowCount() == 1
    d.group.setCurrentIndex(1)
    assert d.table.rowCount() == 2
    d.group.setCurrentIndex(2)
    assert d.table.rowCount() == 1
    with sqlite3.connect(log.path) as db:
        db.execute(
            "UPDATE calls SET day=? WHERE kind='translate'",
            ((date.today() - timedelta(days=7)).isoformat(),),
        )
    db.close()
    assert log.summary(7)[2]["calls"] == 3
    assert log.summary(30)[2]["calls"] == 4
    d.period.setCurrentIndex(2)
    assert len(d.trend.points) == 2 and d.bars.isHidden()
    with sqlite3.connect(log.path) as db:
        db.execute(
            "UPDATE calls SET day=? WHERE kind='translate'",
            ((date.today() - timedelta(days=1)).isoformat(),),
        )
    db.close()
    d.refresh()
    d.grab()
    assert len(d.trend.hits) == 2
    w.catalog.base.clear()
    d.refresh()
    assert d.model.currentData() is None and d.model.findData("Compact") == -1
    assert d.table.rowCount() == 1
    w.catalog.images.clear()
    d.refresh()
    assert not d.table.rowCount() and d.model.count() == 1
    d.close()
    w.close()
print("usage OK")
