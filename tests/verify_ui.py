import app_path
import os

os.environ["KUMA_LANG"] = "ko"  # These checks look for the Korean text.
from studio import *
import tempfile

app = QApplication([])
w = Studio()
with tempfile.TemporaryDirectory() as d:
    w.folder = Path(d)
    f = w.folder / "hello.py"
    f.write_bytes(b"print(1)\r\n")
    w.pending = (f, f.read_bytes(), True, "test", False)
    w.saved = w.folder / "chat.json"
    w.started = time.monotonic()
    w.reply = chr(96) * 3 + "python\nprint(2)\n" + chr(96) * 3
    w.receive("done", "")
    assert w.patch
    QTimer.singleShot(100, lambda: app.activeModalWidget().accept())
    w.diff()
    assert f.read_bytes() == b"print(2)\r\n"
    b = max(OUT.glob("*-hello.py.bak"), key=lambda p: p.stat().st_mtime)
    if b.read_bytes() == b"print(1)\r\n":
        b.unlink()
    print("diff backup apply OK")
w.close()
