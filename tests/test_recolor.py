"""Check that swapping a color leaves the rest of a picture alone."""

import app_path

from PySide6.QtGui import QColor, QImage
from recolor import COLORS, recolor

img = QImage(40, 10, QImage.Format_RGB32)
shades = [QColor(40, 80, 200), QColor(20, 40, 90), QColor(150, 90, 40), QColor("white")]
for x in range(40):
    for y in range(10):
        img.setPixelColor(x, y, shades[x // 10])

new, share = recolor(img, "blue", "red")
bright, dark, wood, white = (new.pixelColor(x, 5) for x in (5, 15, 25, 35))
assert 0.45 < share <= 0.5
assert bright.red() > 150 and bright.blue() < 80 and bright.value() > dark.value()
assert wood == shades[2] and white == shades[3]
assert img.pixelColor(5, 5) == shades[0]  # The original is not touched.
pale = recolor(img, "blue", "white")[0].pixelColor(5, 5)
assert pale.value() > 180 and pale.saturation() < 30
blue = recolor(img, "white", "blue")[0].pixelColor(35, 5)
assert blue.blue() > blue.red() + 60
assert recolor(img, "green", "red")[1] == 0
for old in COLORS:
    for other in COLORS:
        recolor(img, old, other)
print("recolor OK")
