"""Real Strata image test. Requires the chosen profile and a free local port 8080."""

import app_path
import os

os.environ["KUMA_LANG"] = "ko"  # These checks look for the Korean text.

import os, sys, tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import studio
from PySide6.QtCore import QMimeData, QTimer, QUrl
from PySide6.QtGui import QImage, QColor
from PySide6.QtWidgets import QApplication

app = QApplication([])
with tempfile.TemporaryDirectory() as tmp:
    studio.APP = studio.OUT = Path(tmp)
    w = studio.Studio()
    w.show()
    key = sys.argv[1] if len(sys.argv) > 1 else "Compact"
    w.model.setCurrentText(key)
    assert w.model.currentText() == key and w.input.supported()
    img = QImage(240, 180, QImage.Format_RGB32)
    img.fill(QColor("#1428ff"))
    file = Path(tmp) / "sample.png"
    assert img.save(str(file))
    urls = QMimeData()
    urls.setUrls([QUrl.fromLocalFile(str(file))])
    w.input.insertFromMimeData(urls)
    assert len(w.input.images) == 1
    w.input.remove(w.input.images, 0)
    assert not w.input.images
    app.clipboard().setImage(img)
    w.input.paste()
    assert len(w.input.images) == 1
    pair = len(sys.argv) > 2
    if pair:
        img.fill(QColor("#ff1111"))
        assert w.input.add(img)
    w.input.setPlainText(
        "Name the dominant colors of these two images in order. Only two English color names."
        if pair
        else "What is the dominant color in the picture? Answer only the English color name."
    )
    w.start()

    def poll():
        if w.busy:
            return
        print(key, w.status.text(), repr(w.reply[:100]), flush=True)
        ok = bool(
            (not pair or w.reply.lower().find("red") > w.reply.lower().find("blue"))
            and "blue" in w.reply.lower()
            and not w.input.images
            and w.saved.exists()
            and "data:image" not in w.saved.read_text("utf8")
        )
        if not ok:
            for log in studio.APP.glob("*.log"):
                print(log.read_text("utf8", errors="replace")[-500:])
        w.close()
        app.exit(0 if ok else 1)

    timer = QTimer()
    timer.timeout.connect(poll)
    timer.start(500)
    code = app.exec()
    app.clipboard().clear()
sys.exit(code)
