"""Check that every interface text is translated and no Korean leaks through."""

import app_path
import ast
import json
import os
import re
import string
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

SOURCE = app_path.ROOT / "src"
HANGUL = re.compile("[가-힣]")


def fields(text):
    return sorted((n, spec) for _, n, spec, _ in string.Formatter().parse(text) if n)


def check_catalog():
    table = json.loads((SOURCE / "translations.json").read_text("utf8"))
    used = set()
    for path in [app_path.ROOT / "studio.py", *sorted(SOURCE.glob("*.py"))]:
        name = path.stem
        for node in ast.walk(ast.parse(path.read_text("utf8"))):
            if not isinstance(node, ast.Call) or getattr(node.func, "id", "") != "tr":
                continue
            first = node.args[0]
            if isinstance(first, ast.Constant):
                key = first.value.strip()
                assert key in table, (name, node.lineno, key)
                used.add(key)
                if len(node.args) > 1:
                    for code in ("en", "zh"):
                        assert fields(key) == fields(table[key][code]), key
    for key, words in table.items():
        assert words["en"].strip() and words["zh"].strip(), key
        assert not HANGUL.search(words["en"] + words["zh"]), words
    # Texts kept in saved chats are translated when shown.
    for key in ("완료", "오류", "거부", "중지", "중지한 답변입니다."):
        assert key in table


def check_window(code):
    import studio
    from history_ui import HistoryDialog
    from lang import CODE, tr
    from library import manage
    from mcp_ui import McpDialog, ServerForm
    from monitor import Performance
    from settings_ui import SettingsWindow, settings_window
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QWidget

    assert CODE == code
    app = QApplication([])
    app.setStyleSheet(studio.STYLE)

    def scan(root):
        for x in [root, *root.findChildren(QWidget)]:
            for attr in ("text", "toolTip", "placeholderText", "windowTitle", "title"):
                get = getattr(x, attr, None)
                try:
                    value = get() if get else ""
                except TypeError:
                    continue
                # The language list names each language in its own script.
                if isinstance(value, str) and value not in ("한국어", LABEL):
                    assert code == "ko" or not HANGUL.search(value), (attr, value)
            if hasattr(x, "itemText") and hasattr(x, "count"):
                for i in range(x.count()):
                    value = x.itemText(i)
                    assert (
                        code == "ko" or value == "한국어" or not HANGUL.search(value)
                    ), value

    from monitor import LANGUAGE_LABEL as LABEL

    with tempfile.TemporaryDirectory() as tmp:
        studio.APP = studio.OUT = studio.ROOT = Path(tmp)
        w = studio.Studio()
        w.show()
        scan(w)
        w.mode(1)
        app.processEvents()
        scan(w)
        for dialog in (McpDialog(w), ServerForm(w), HistoryDialog(w), Performance(w)):
            scan(dialog)
            if isinstance(dialog, Performance):
                dialog.close()
                dialog.worker.wait(3000)

        def close_modal():
            scan(app.activeModalWidget())
            app.activeModalWidget().reject()

        w.usageButton.click()
        scan(w.usageWindow)
        w.usageWindow.close()
        w.store.show()
        scan(w.store.dialog)
        w.store.dialog.close()
        for show in (manage, settings_window):
            QTimer.singleShot(200, close_modal)
            show(w)

        # Every page of the settings, and changes that save themselves.
        import monitor
        from PySide6.QtCore import QSettings

        config = QSettings(str(Path(tmp) / "prefs.ini"), QSettings.IniFormat)
        other = "en" if code != "en" else "zh"
        with patch.object(monitor, "prefs", return_value=config):
            d = SettingsWindow(w)
            d.show()
            for i in range(d.nav.count()):
                d.nav.setCurrentRow(i)
                app.processEvents()
                scan(d)
            assert not config.contains("language") and d.restart.isHidden()
            d.language.setCurrentIndex(d.language.findData(other))
            assert config.value("language") == other and not d.restart.isHidden()
            d.restart.click()
        assert w.restart and not d.isVisible() and not w.isVisible()
        assert tr("  새 대화").startswith("  ")
        assert (
            tr("{0}초마다", 5)
            == {"ko": "5초마다", "en": "Every 5 s", "zh": "每 5 秒"}[code]
        )
        w.close()


if len(sys.argv) > 1:
    check_window(sys.argv[1])
else:
    check_catalog()
    for code in ("ko", "en", "zh"):
        env = dict(os.environ, KUMA_LANG=code, QT_QPA_PLATFORM="offscreen")
        subprocess.run(
            [sys.executable, "-X", "utf8", __file__, code], env=env, check=True
        )
    print("languages OK")
