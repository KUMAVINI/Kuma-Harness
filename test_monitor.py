import os

os.environ["KUMA_LANG"] = "ko"  # These checks look for the Korean text.
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from studio import QApplication, Studio, STYLE, QTimer, Qt
from monitor import drive_number, Sampler, interval
from PySide6.QtCore import QEventLoop

app = QApplication([])
app.setStyle("Fusion")
app.setStyleSheet(STYLE)
w = Studio()
w.show()
w.analysisButton.click()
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
panel.pause.click()
assert not panel.timer.isActive()
panel.close()
assert not panel.timer.isActive()
w.close()
