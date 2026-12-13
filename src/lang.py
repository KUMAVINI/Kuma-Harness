"""Interface language. Korean is the source text; translations.json holds the rest."""

import json
import os
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QLocale, QSettings, QTranslator

LANGUAGES = {"ko": "한국어", "en": "English", "zh": "简体中文"}
FONTS = {
    "ko": '"Malgun Gothic"',
    "en": '"Segoe UI","Malgun Gothic","Microsoft YaHei UI"',
    "zh": '"Microsoft YaHei UI","Malgun Gothic"',
}


def chosen():
    """Return the saved language, or the closest match to Windows."""
    name = os.environ.get("KUMA_LANG") or QSettings("kuma-harness", "Desktop").value(
        "language", ""
    )
    if name not in LANGUAGES:
        name = QLocale.system().name()[:2]
    return name if name in LANGUAGES else "en"


# Fixed for the life of the process; a change applies after a restart.
CODE = chosen()
TABLE = json.loads((Path(__file__).parent / "translations.json").read_text("utf8"))


def tr(text, *values):
    """Translate Korean text, keeping outer spaces, then fill in {0}, {1}..."""
    core = text.strip()
    if CODE != "ko" and core in TABLE:
        text = text.replace(core, TABLE[core][CODE])
    return text.format(*values) if values else text


def translate_dialogs(app):
    """Translate Qt's own buttons such as Yes and No."""
    if CODE == "en":
        return
    words = QTranslator(app)
    folder = QLibraryInfo.path(QLibraryInfo.TranslationsPath)
    if words.load("qtbase_" + {"zh": "zh_CN"}.get(CODE, CODE), folder):
        app.installTranslator(words)
