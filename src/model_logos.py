"""Publisher logos for the model list. Each is fetched once and kept on disk;
until then, or if there is none, the card shows the first letter instead."""

import hashlib
import json
import os
import threading
import urllib.error
import urllib.request

from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPixmap

SIZE = 40
LIMIT = 2_000_000  # Bytes. A logo is far smaller.
# Who made the model, where the page names only who packed it.
MAKERS = {
    "Strata": "gh:Niko1221",
    "Qwen2.5 0.5B": "hf:Qwen",
    "Compact": "hf:Qwen",
    "Balanced": "hf:Qwen",
    "Qwen4 Vision": "hf:Qwen",
    "Heretic v3": "hf:Qwen",
    "WAI Illustrious v17": "hf:OnomaAIResearch",
    "Krea 2": "hf:krea",
    "WAI-ANIMA": "hf:circlestone-labs",
    "Real-ESRGAN": "gh:xinntao",
    "10Eros Max v1.0 · Hybrid INT8 HQ": "hf:MiniMaxAI",
}


def maker(name, info):
    """'hf:org' or 'gh:user' for the model's logo, or ''."""
    if name in MAKERS:
        return MAKERS[name]
    page = info.get("page", "")
    if page.startswith("https://github.com/"):
        return "gh:" + page.split("/")[3]
    if "://" not in page and "/" in page:
        return "hf:" + page.split("/")[0]
    return ""


def read(url):
    request = urllib.request.Request(url, headers={"User-Agent": "kuma-harness"})
    with urllib.request.urlopen(request, timeout=15) as r:
        return r.read(LIMIT)


def address(key):
    """Where the picture for a maker is, or '' if it has none of its own."""
    kind, who = key.split(":", 1)
    if kind == "gh":
        return f"https://github.com/{who}.png?size=96"
    for path in ("organizations", "users"):
        try:
            url = json.loads(read(f"https://huggingface.co/api/{path}/{who}/avatar"))["avatarUrl"]
        except urllib.error.HTTPError as e:
            if e.code == 404:
                continue
            raise
        # A relative or SVG address is the site's stand-in picture.
        return url if url.startswith("https://") and not url.endswith(".svg") else ""
    return ""


def letter(name, size=SIZE):
    """A rounded square with the first letter, in a colour of its own."""
    hue = int(hashlib.md5(name.encode()).hexdigest()[:4], 16) % 360
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor.fromHsl(hue, 70, 70))
    p.drawRoundedRect(QRectF(0, 0, size, size), 10, 10)
    font = p.font()
    font.setPixelSize(size // 2)
    font.setBold(True)
    p.setFont(font)
    p.setPen(QColor.fromHsl(hue, 120, 215))
    p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, name[:1].upper())
    p.end()
    return pix


def rounded(image, size=SIZE):
    """The logo on a white rounded square, so dark logos still show."""
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, size, size), 10, 10)
    p.setClipPath(path)
    p.fillRect(QRectF(0, 0, size, size), QColor("#ffffff"))
    scaled = image.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    p.drawImage((size - scaled.width()) // 2, (size - scaled.height()) // 2, scaled)
    p.end()
    return pix


class Logos(QObject):
    """Fetches logos in the background and keeps them in a folder."""

    ready = Signal(str)

    def __init__(self, folder):
        super().__init__()
        self.folder = folder
        self.asked = set()
        # Tests run without a screen and must not go online.
        self.online = os.environ.get("QT_QPA_PLATFORM") != "offscreen"

    def file(self, key):
        return self.folder / (key.replace(":", "-").replace("/", "_") + ".png")

    def picture(self, key, name):
        """The logo if it is here, else the letter."""
        image = QImage(str(self.file(key))) if key else QImage()
        return letter(name) if image.isNull() else rounded(image)

    def request(self, key):
        missing = not self.file(key).is_file() and not self.file(key).with_suffix(".none").is_file()
        if key and missing and self.online and key not in self.asked:
            self.asked.add(key)
            threading.Thread(target=self.fetch, args=(key,), daemon=True).start()

    def fetch(self, key):
        try:
            url = address(key)
            self.folder.mkdir(parents=True, exist_ok=True)
            image = QImage.fromData(read(url)) if url else QImage()
            if image.isNull():
                self.file(key).with_suffix(".none").write_text("", "utf8")  # Do not ask again.
                return
            image = image.scaled(96, 96, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            if image.save(str(self.file(key)), "PNG"):
                self.ready.emit(key)
        except (OSError, ValueError, KeyError):
            pass  # Offline: the letter stays, and the next opening tries again.
