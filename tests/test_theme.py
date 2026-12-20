"""Colour themes: the colour mapping, the picker in the settings, and drawing the app in a theme."""

import app_path
import colorsys
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

os.environ["KUMA_LANG"] = "ko"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.pop("KUMA_THEME", None)

import theme


def light(color):
    c = color.lstrip("#")[-6:]
    return colorsys.rgb_to_hls(*(int(c[i:i + 2], 16) / 255 for i in (0, 2, 4)))[1]


def hue(color):
    c = color.lstrip("#")[-6:]
    return colorsys.rgb_to_hls(*(int(c[i:i + 2], 16) / 255 for i in (0, 2, 4)))[0] * 360


BACK, TEXT, ACCENT, GREEN, LOGO = "#17191f", "#f0f1f5", "#ffb473", "#72d9b5", "#ffb36d"
SHEET = "QWidget {background:#17191f;color:#f0f1f5} #primary {background:#ffb473}"

# The default theme changes nothing, so the app looks as it always has.
assert theme.CURRENT == theme.DEFAULT == "kuma"
for color in (BACK, TEXT, ACCENT, GREEN, "#80ffb473"):
    assert theme.recolor(color) == color and theme.recolor(color, "kuma") == color
assert theme.css(SHEET) == SHEET

for name, spec in theme.SPECS.items():
    title, about, bright = spec[:3]
    assert title and about and len(theme.swatches(name)) == 3
    back, text, accent = (theme.recolor(c, name) for c in (BACK, TEXT, ACCENT))
    if bright:  # A light theme: dark text on a light page.
        assert light(back) > 0.85 and light(text) < 0.2, (name, back, text)
    else:  # Dark themes stay dark with light text.
        assert light(back) < 0.2 and light(text) > 0.8, (name, back, text)
    assert theme.recolor(LOGO, name) == LOGO  # The bear keeps its colours.
    assert theme.recolor("#80ffb473", name).startswith("#80")  # Alpha stays.
    assert theme.recolor("red", name) == "red" and theme.recolor(None, name) is None
    if name not in ("kuma", "noir", "paper"):
        assert abs(hue(accent) - spec[5]) < 2, (name, accent)
        assert theme.recolor(GREEN, name) == GREEN  # Status colours stay.
    assert theme.css(SHEET, name) == SHEET.replace(BACK, back).replace(TEXT, text).replace(ACCENT, accent)
# Monochrome has no colour at all.
for name in ("noir", "paper"):
    for color in (BACK, ACCENT):
        r, g, b = (theme.recolor(color, name)[i:i + 2] for i in (1, 3, 5))
        assert r == g == b, (name, color)

# The picker in the settings saves the theme and offers a restart.
import monitor
import studio
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

app = QApplication([])
app.setStyle("Fusion")
app.setStyleSheet(studio.STYLE)
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp).resolve()
    studio.APP = studio.OUT = root
    config = QSettings(str(root / "prefs.ini"), QSettings.IniFormat)
    with patch.object(monitor, "prefs", return_value=config):
        w = studio.Studio()
        from settings_ui import SettingsWindow

        d = SettingsWindow(w, "general")
        cards = d.theme.cards
        assert list(cards) == list(theme.SPECS) and len(cards) == 6 and d.theme.value() == "kuma"
        assert sum(c.isChecked() for c in cards.values()) == 1
        cards["ocean"].click()
        assert d.theme.value() == "ocean" and not cards["kuma"].isChecked()
        assert d.dirty() and not config.contains("theme")  # Nothing is saved before Save.
        assert d.apply_changes()
        assert config.value("theme") == "ocean" and not d.restart.isHidden()
        cards["kuma"].click()
        assert d.apply_changes() and config.value("theme") == "kuma" and d.restart.isHidden()
        d.close()
        # An unknown saved name falls back to the default.
        config.setValue("theme", "nope")
        d = SettingsWindow(w, "general")
        assert d.theme.value() == "kuma"
        d.close()
        w.close()

# Drawing in a theme: colours from strings, style sheets and icons follow it; numbers do not.
from PySide6.QtGui import QColor as Before

os.environ["KUMA_THEME"] = "paper"
assert theme.chosen() == "paper"
os.environ["KUMA_THEME"] = "nope"
assert theme.chosen() == "kuma"
theme.install("paper")
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QWidget
import interface

assert theme.CURRENT == "paper" and QColor is not Before and interface.QColor is QColor
assert QColor(BACK).name() == theme.recolor(BACK, "paper")
assert QColor(255, 0, 0).name() == "#ff0000" and QColor(LOGO).name() == LOGO
box = QWidget()
box.setStyleSheet("background:#17191f")
assert box.styleSheet() == "background:" + theme.recolor(BACK, "paper")
assert not interface.icon("plus").isNull()
# Copying a colour keeps it, with its alpha; the start cards copy theirs to paint.
copied = QColor(QColor("#40ff0000"))
assert copied.name() == "#ff0000" and copied.alpha() == 0x40
from types import SimpleNamespace
from PySide6.QtWidgets import QVBoxLayout
import studio_home

home = QWidget()
studio_home.landing(SimpleNamespace(project=SimpleNamespace(click=lambda: None), mode=lambda i: None),
                    QVBoxLayout(home))
home.resize(1000, 260)
for card in home.findChildren(studio_home.StartCard):
    card.resize(318, 118)
    shot = card.grab().toImage()
    edge = shot.pixelColor(card.width() // 2, 1)  # The card's border line is drawn.
    assert edge.alpha() > 0, card.title
print("theme OK")
