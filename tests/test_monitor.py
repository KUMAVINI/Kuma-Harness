import app_path
import os

os.environ["KUMA_LANG"] = "ko"  # These checks look for the Korean text.
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import studio
from studio import QApplication, Studio, STYLE, QTimer
from usage_ui import open_usage
from monitor import drive_number
from PySide6.QtCore import QEventLoop

app = QApplication([])
app.setStyle("Fusion")
app.setStyleSheet(STYLE)
tmp = tempfile.TemporaryDirectory()
studio.APP = studio.OUT = Path(tmp.name)
w = Studio()
w.show()
w.usageButton.click()
window = w.usageWindow
assert window.tabs.currentIndex() == 0 and w.metrics.timer.isActive()
window.tabs.setCurrentIndex(window.PERFORMANCE)
assert w.metrics.isVisible() and w.metrics.timer.isActive()
panel = w.metrics
events = []
loop = QEventLoop()


def got(s):
    events.append(s)
    if len(events) >= 2:
        loop.quit()


panel.worker.ready.connect(got)
panel.worker.error.connect(print)
QTimer.singleShot(12000, loop.quit)
loop.exec()
assert len(events) >= 2
load, ram, swap, g, drives = events[-1]
print(
    "CPU",
    load,
    "RAM",
    ram.percent,
    "GPU",
    g,
    "drives",
    [(x[0], drive_number(x[0]), x[2:]) for x in drives],
)
assert 0 <= load <= 100 and panel.table.rowCount() == len(drives)
assert all(x[2] is None or x[2] >= 0 for x in drives)
window.tabs.setCurrentIndex(window.OVERVIEW)
assert window.live.isVisible() and panel.timer.isActive()
assert window.live.readings[0][0].text() == panel.meters[0].number.text()
assert window.live.readings[0][1].values is panel.meters[0].graph.values
assert all(letter in window.live.drives.text() for letter, *_ in drives)
assert "GiB" in window.live.readings[2][2].text()
window.resize(850, 620)
app.processEvents()
assert window.trend.geometry().bottom() < window.table.geometry().top()
assert window.table.geometry().bottom() < window.live.geometry().top()
assert window.live.geometry().bottom() < window.usagePage.height()
window.live.pause.click()
assert not panel.timer.isActive()
window.tabs.setCurrentIndex(0)
window.tabs.setCurrentIndex(window.PERFORMANCE)
assert not panel.timer.isActive()
panel.pause.click()
assert panel.timer.isActive()
window.tabs.setCurrentIndex(window.MODELS)
assert not panel.timer.isActive()
open_usage(w, performance=True)
assert (
    window is w.usageWindow
    and window.tabs.currentIndex() == window.PERFORMANCE
    and panel.timer.isActive()
)
window.close()
assert not panel.timer.isActive()
w.close()
tmp.cleanup()
