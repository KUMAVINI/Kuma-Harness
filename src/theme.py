"""Colour themes. The app is drawn in the Kuma colours; a theme maps each of them to its own.

Neutral greys move to the theme's base hue, the warm accent moves to the theme's accent,
and status colours (green, red, purple, blue) stay as they are. A light theme turns the
lightness around. The default theme changes nothing.
"""

import colorsys
import os
import re

from lang import tr

DEFAULT = "kuma"
# name, description, light, base hue, base tint, accent hue, accent saturation, accent lift
SPECS = {
    "kuma": (tr("쿠마"), tr("기본 · 어두운 바탕과 따뜻한 주황"), False, None, 1, None, 1, 0),
    "noir": (tr("모노크롬 누아르"), tr("어두운 테마 · 순수한 흑백 미니멀"), False, 0, 0, 0, 0, 0.75),
    "paper": (tr("모노크롬 페이퍼"), tr("밝은 테마 · 흑백 종이 질감"), True, 0, 0, 0, 0, 0),
    "emerald": (tr("딥 에메랄드"), tr("어두운 테마 · 클래식 에메랄드 그린"), False, 165, 1.1, 157, 0.75, 0),
    "ocean": (tr("미드나잇 오션"), tr("어두운 테마 · 인디고와 하늘색"), False, 222, 1.7, 199, 0.95, 0),
    "aurora": (tr("네뷸라 오로라"), tr("어두운 테마 · 짙은 보라와 오로라 퍼플"), False, 262, 1.7, 258, 0.9, 0),
}
# The bear in the logo keeps its own colours.
KEEP = {"#ffb36d", "#342238", "#ffe5bb"}
HEX = re.compile(r"#([0-9a-fA-F]{8}|[0-9a-fA-F]{6})\b")


def chosen():
    """The saved theme, read once when the app starts."""
    from PySide6.QtCore import QSettings

    name = os.environ.get("KUMA_THEME") or QSettings("kuma-harness", "Desktop").value("theme", DEFAULT)
    return name if name in SPECS else DEFAULT


CURRENT = DEFAULT  # The theme the running app was drawn with.


def recolor(color, name=None):
    """The theme's colour for one #rrggbb or #aarrggbb colour of the Kuma theme."""
    name = CURRENT if name is None else name
    spec = SPECS.get(name, SPECS[DEFAULT])
    if name == DEFAULT or not isinstance(color, str) or color.lower() in KEEP:
        return color
    match = HEX.fullmatch(color.strip())
    if not match:
        return color
    digits = match.group(1)
    alpha, digits = (digits[:2], digits[2:]) if len(digits) == 8 else ("", digits)
    r, g, b = (int(digits[i:i + 2], 16) / 255 for i in (0, 2, 4))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    _, _, light, base, tint, accent, strength, lift = spec
    degrees = h * 360
    if 12 <= degrees <= 50 and s >= 0.12 and accent is not None:
        h, s = accent / 360, s * strength
        if lift and l > 0.5:
            l += (1 - l) * lift
    elif s < 0.3 or (s < 0.45 and l < 0.3):
        if base is not None:
            h = base / 360
        s = min(1.0, s * tint)
    if light:
        l = 1 - l
        if l > 0.8:
            l = min(0.99, 0.8 + (l - 0.8) * 1.6)
    r, g, b = colorsys.hls_to_rgb(h, l, s)
    return "#" + alpha + "".join(f"{round(v * 255):02x}" for v in (r, g, b))


def css(text, name=None):
    """Every colour in a style sheet or an SVG, in the theme's colours."""
    name = CURRENT if name is None else name
    if name == DEFAULT or not isinstance(text, str):
        return text
    return HEX.sub(lambda m: recolor(m.group(0), name), text)


def swatches(name):
    """Background, panel and accent colours, for the theme picker."""
    return [recolor(c, name) for c in ("#121419", "#22252e", "#ffb473")]


def install(name=None):
    """Draw the app in a theme from now on. Call before the first window is made."""
    global CURRENT
    CURRENT = chosen() if name is None else name
    if CURRENT == DEFAULT:
        return
    import sys
    from PySide6 import QtGui
    from PySide6.QtWidgets import QWidget

    plain = QtGui.QColor

    class Color(plain):
        def __init__(self, *args):
            if len(args) == 1 and isinstance(args[0], str):
                args = (recolor(args[0]),)
            elif len(args) == 1 and isinstance(args[0], plain):
                # Copying a colour: PySide takes this subclass for a QVariant otherwise.
                super().__init__()
                self.setRgba64(args[0].rgba64())
                return
            super().__init__(*args)

    QtGui.QColor = Color
    for module in list(sys.modules.values()):
        if getattr(module, "QColor", None) is plain:
            module.QColor = Color
    sheet = QWidget.setStyleSheet
    QWidget.setStyleSheet = lambda self, text: sheet(self, css(text))
