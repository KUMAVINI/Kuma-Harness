"""Swap one color of a picture for another before a model redraws it.

Redrawing keeps the colors of the original until it is strong enough to lose the
picture as well. With the new color already in place, a gentle redraw is enough.
"""

import colorsys

from PySide6.QtGui import QImage

HUES = {
    "red": 0,
    "orange": 28,
    "yellow": 52,
    "green": 120,
    "teal": 180,
    "blue": 215,
    "purple": 275,
    "pink": 330,
}
# Colors without a hue of their own: saturation and brightness.
PLAIN = {"white": (0.04, 0.95), "gray": (0.04, 0.55), "black": (0.06, 0.14)}
COLORS = [*HUES, "brown", *PLAIN]


def ramp(x, low, high):
    """0 at low, 1 at high."""
    return min(1, max(0, (x - low) / (high - low)))


def matches(name, h, s, v):
    """How much a pixel belongs to a named color, 0 to 1."""
    if name == "white":
        return ramp(v, 0.6, 0.8) * ramp(-s, -0.3, -0.15)
    if name == "black":
        return ramp(-v, -0.35, -0.2)
    if name == "gray":
        return ramp(-s, -0.25, -0.12) * ramp(v, 0.15, 0.3) * ramp(-v, -0.9, -0.75)
    if name == "brown":
        near = ramp(-abs(h * 360 - 25), -32, -20)
        return near * ramp(s, 0.2, 0.35) * ramp(-v, -0.8, -0.6)
    gap = abs(h * 360 - HUES[name])
    gap = min(gap, 360 - gap)
    return ramp(-gap, -48, -32) * ramp(s, 0.1, 0.25) * ramp(v, 0.06, 0.15)


def target(old, new, h, s, v):
    """The new color, with the light and shade of the old pixel."""
    if new in PLAIN:
        base, level = PLAIN[new]
        # A white thing is bright even where the old color was deep.
        return h, base, {"white": 0.45 + 0.55 * v, "gray": 0.65 * v}.get(new, 0.3 * v)
    if old == "black":
        v = min(1, 0.15 + 2.2 * v)
    if old in PLAIN:
        s = 0.75
        v *= 1 if old == "black" else 0.85
    if new == "brown":
        return 25 / 360, min(1, max(s, 0.55)), 0.6 * v
    return HUES[new] / 360, min(1, max(s, 0.55)), v


def recolor(img, old, new):
    """Returns the new picture and the share of it that changed."""
    img = img.convertToFormat(QImage.Format_RGB32)
    changed, seen = 0.0, {}
    pixels = memoryview(img.bits()).cast("B").cast("I")
    for i, p in enumerate(pixels):
        found = seen.get(p)
        if found is None:
            r, g, b = (p >> 16 & 255) / 255, (p >> 8 & 255) / 255, (p & 255) / 255
            h, s, v = colorsys.rgb_to_hsv(r, g, b)
            share = matches(old, h, s, v)
            out = p
            if share:
                r2, g2, b2 = colorsys.hsv_to_rgb(*target(old, new, h, s, v))
                r, g, b = (
                    round(255 * (a + (c - a) * share))
                    for a, c in ((r, r2), (g, g2), (b, b2))
                )
                out = 0xFF000000 | r << 16 | g << 8 | b
            found = seen[p] = out, share
        if found[1]:
            pixels[i] = found[0]
            changed += found[1]
    return img, changed / max(1, img.width() * img.height())
