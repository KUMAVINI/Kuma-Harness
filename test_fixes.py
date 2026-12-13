"""Check recovery, stop/resume and image editing against a fake local server."""
import os

os.environ["KUMA_LANG"] = "ko"  # These checks look for the Korean text.

import json
import os
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import studio
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

mode = "ok"
left = threading.Event()
requests = []


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        requests.append(
            json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        )
        if mode == "full":
            self.send_response(400)
            self.end_headers()
            self.wfile.write(
                b'{"error":{"message":"request exceeds the available context size"}}'
            )
            return
        self.send_response(200)
        self.end_headers()
        self.token("partial ")
        if mode == "drop":
            return
        if mode == "slow":
            try:
                for _ in range(200):
                    time.sleep(0.05)
                    self.token("more ")
            except OSError:
                left.set()
            return
        self.token("end", "length" if mode == "cut" else "stop")
        self.wfile.write(b"data: [DONE]\n")

    def token(self, text, finish=None):
        choice = {"delta": {"content": text}, "finish_reason": finish}
        self.wfile.write(b"data: " + json.dumps({"choices": [choice]}).encode() + b"\n")
        self.wfile.flush()


server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=server.serve_forever, daemon=True).start()
studio.BASE = f"http://127.0.0.1:{server.server_port}"
studio.models = lambda: "fake"
app = QApplication([])
app.setStyleSheet(studio.STYLE)


def finish(w):
    end = time.monotonic() + 15
    while w.busy:
        assert time.monotonic() < end, "request did not finish"
        QTest.qWait(20)


def ask(w, text):
    w.input.setPlainText(text)
    w.start()
    finish(w)


with tempfile.TemporaryDirectory() as temp:
    root = Path(temp).resolve()
    studio.APP = studio.OUT = root

    # A damaged model list is kept aside and the app still opens.
    good = dict(id="a" * 32, kind="gguf", path="x.gguf", name="good", context=8192)
    (root / "models.json").write_text("[{broken", "utf8")
    w = studio.Studio()
    assert "손상" in w.status.text()
    assert next(root.glob("models-*.bak")).read_text("utf8") == "[{broken"
    w.close()
    (root / "models.json").write_text(json.dumps([good, {"id": 3}]), "utf8")
    w = studio.Studio()
    assert list(w.catalog.items) == ["a" * 32] and "일부" in w.status.text()
    w.close()
    w = studio.Studio()
    assert not w.catalog.problem
    w.show()
    w.model.setCurrentText("good")

    # Pretend the model is loaded, and record whether it gets ended.
    ended = []
    w.boot = lambda key, vision=False: None
    w.release = lambda: ended.append(1)

    # Starter cards keep typed text and refuse to send without code.
    w.input.setPlainText("typed")
    with patch.object(QFileDialog, "getExistingDirectory", return_value=""):
        w.quick_start(w.starters[0])
        w.quick_start(w.starters[1])
    assert w.input.toPlainText() == w.starters[1] + "\n\ntyped"
    w.input.setPlainText(w.starters[0])
    w.start()
    assert not w.busy and not requests and "파일" in w.status.text()

    # A cut answer is labelled and can be continued without losing a new draft.
    mode = "cut"
    ask(w, "long")
    assert "잘렸습니다" in w.status.text() and w.history[-1]["note"]
    mode = "ok"
    w.input.setPlainText("next draft")
    w.resume()
    finish(w)
    assert w.input.toPlainText() == "next draft" and "note" not in w.history[-1]
    assert set(requests[-1]["messages"][1]) == {"role", "content"}

    # Stopping keeps the partial answer and the loaded model.
    mode = "slow"
    w.input.setPlainText("stop me")
    w.start()
    while "more" not in w.reply:
        QTest.qWait(20)
    w.interrupt()
    finish(w)
    assert w.history[-1]["content"].startswith("partial more") and not ended
    assert w.history[-1]["note"].startswith("중지") and "유지" in w.status.text()
    assert left.wait(5), "server was not told to stop"
    assert json.loads((root / "session.json").read_text("utf8")) == w.history

    # Errors say what to do, and the question stays.
    (root / "model.log").write_text("log", "utf8")
    mode = "full"
    ask(w, "too big")
    assert "컨텍스트" in w.status.text() and w.logButton.isVisible()
    assert w.input.toPlainText() == "too big"
    mode = "drop"
    ask(w, "dropped")
    assert "끊겼" in w.status.text() and w.history[-1]["note"].startswith("오류")

    # Korean CP949 files are readable, and an edit keeps their encoding.
    mode = "ok"
    old = "# 한글 주석\r\n".encode("cp949")
    (root / "demo").mkdir()
    f = root / "demo" / "kr.py"
    f.write_bytes(old)
    with (
        patch.object(QFileDialog, "getExistingDirectory", return_value=str(f.parent)),
        patch.object(QMessageBox, "question", return_value=QMessageBox.Yes),
    ):
        w.choose()
    w.files.setCurrentItem(w.files.topLevelItem(0))
    ask(w, "explain")
    assert "한글 주석" in requests[-1]["messages"][-1]["content"]
    with (
        patch.object(studio.QDialog, "exec", return_value=1),
        patch.object(QMessageBox, "warning") as warning,
    ):
        w.patch = (f, old, "# 새 주석\n")
        w.diff()
        assert f.read_bytes() == "# 새 주석\r\n".encode("cp949")
        w.patch = (f, f.read_bytes(), "# 😀\n")
        w.diff()
        assert "😀" in warning.call_args[0][2]
    assert f.read_bytes() == "# 새 주석\r\n".encode("cp949")

    # Image editing: SDXL only, ratio kept, exact-size source, restorable.
    w.artModel.clear()
    w.artModel.addItem("Turbo", {"turbo": True, "name": "Turbo", "path": "t"})
    w.artModel.addItem("WAI", {"turbo": False, "name": "WAI", "path": "wai"})
    photo = QImage(900, 600, QImage.Format_RGB32)
    photo.fill(Qt.red)
    photo.save(str(root / "photo.jpg"))
    w.mode(1)
    w.artModel.setCurrentText("Turbo")
    assert w.editBox.isHidden() and not w.set_base(photo)
    w.artModel.setCurrentText("WAI")
    w.input.add(photo)
    assert w.baseSource == "" and w.set_base(root / "photo.jpg")
    width, height = w.dimensions()
    assert abs(width / height - 1.5) < 0.1 and width % 64 == height % 64 == 0
    assert "수정" in w.go.text()
    w.strength.setValue(40)
    runs = []

    class FakeImage:
        returncode = 0

        def __init__(self, args, **k):
            runs.append(args)
            if "-i" in args:
                img = QImage(args[args.index("-i") + 1])
                assert (img.width(), img.height()) == (width, height)
            photo.save(args[args.index("-o") + 1])

        def poll(self):
            return 0

    with (
        patch.object(studio, "models", return_value=""),
        patch.object(studio.sp, "Popen", FakeImage),
    ):
        ask(w, "1girl, blue hair")
        assert w.lastimg and w.lastimg.with_suffix(".edit").is_file(), w.status.text()
        assert runs[-1][runs[-1].index("--strength") + 1] == "0.4"
        assert not (root / "init-image.png").exists()
        w.clear_base()
        w.strength.setValue(80)
        w.reuse(w.gallery.item(0))
        assert w.baseSource.endswith("photo.jpg") and w.strength.value() == 40
        assert w.dimensions() == (width, height)
        w.clear_base()
        ask(w, "1girl")
        assert "-i" not in runs[-1] and "생성" in w.go.text()
    w.close()
print("fixes OK")
