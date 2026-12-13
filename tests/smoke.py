import app_path
import os

os.environ["KUMA_LANG"] = "ko"  # These checks look for the Korean text.
from studio import *

app = QApplication([])
app.setStyleSheet(STYLE)
w = Studio()
w.saved = APP / "smoke-session.json"
w.history = []
w.show()


def cycle():
    if w.busy:
        return
    print(w.status.text(), flush=True)
    if mode in ("image", "anime"):
        if not w.lastimg or QPixmap(str(w.lastimg)).isNull():
            w.close()
            app.exit(1)
            return
        print(w.lastimg, flush=True)
    else:
        if not w.reply:
            w.close()
            app.exit(1)
            return
        print(w.reply[:150].encode("unicode_escape"), flush=True)
    w.close()
    app.quit()


mode = sys.argv[1]
if mode in ("image", "anime"):
    w.mode(1)
    w.artModel.setCurrentIndex(int(mode == "image"))
    w.input.setPlainText(
        "a small blue ceramic teapot on a wooden table, studio photography"
    )
else:
    w.model.setCurrentText(mode)
    w.input.setPlainText("Return just the number 12345. No explanation.")
w.start()
timer = QTimer()
timer.timeout.connect(cycle)
timer.start(1000)
sys.exit(app.exec())
