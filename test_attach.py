"""Check attaching files by button, drop and paste, and what reaches the model."""

import os

os.environ["KUMA_LANG"] = "ko"  # These checks look for the Korean text.

import json
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import studio
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

requests = []


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        size = int(self.headers["Content-Length"])
        requests.append(json.loads(self.rfile.read(size)))
        self.send_response(200)
        self.end_headers()
        choice = {"delta": {"content": "answer"}, "finish_reason": "stop"}
        self.wfile.write(b"data: " + json.dumps({"choices": [choice]}).encode())
        self.wfile.write(b"\ndata: [DONE]\n")


def drop(target, *paths):
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    buttons = (Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier)
    enter = QDragEnterEvent(QPoint(5, 5), *buttons)
    QApplication.sendEvent(target, enter)
    assert enter.isAccepted() and w.composer.property("drop") == "true"
    QApplication.sendEvent(target, QDropEvent(QPointF(5, 5), *buttons))
    assert w.composer.property("drop") == "false"


def ask(text):
    w.input.setPlainText(text)
    w.start()
    end = time.monotonic() + 15
    while w.busy:
        assert time.monotonic() < end, "request did not finish"
        QTest.qWait(20)
    return requests[-1]["messages"][-1]["content"]


def names():
    return [p.name for p, _ in w.input.docs]


server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=server.serve_forever, daemon=True).start()
studio.BASE = f"http://127.0.0.1:{server.server_port}"
studio.models = lambda: "fake"
app = QApplication([])
app.setStyleSheet(studio.STYLE)

with tempfile.TemporaryDirectory() as temp:
    root = Path(temp).resolve()
    studio.APP = studio.OUT = root
    entry = dict(id="a" * 32, kind="gguf", path="x.gguf", name="good", context=8192)
    (root / "models.json").write_text(json.dumps([entry]), "utf8")
    loose = root / "loose"
    loose.mkdir()
    (loose / "memo.csv").write_bytes("이름,값".encode("cp949"))
    (loose / "app.py").write_text("print(1)\n", "utf8")
    (loose / "paper.pdf").write_bytes(b"%PDF-1.7 text")
    (loose / "data.bin").write_bytes(b"\0\1")
    (loose / "big.log").write_text("x" * 400_001, "utf8")
    photo = QImage(64, 48, QImage.Format_RGB32)
    photo.fill(Qt.red)
    photo.save(str(loose / "photo.png"))

    w = studio.Studio()
    w.boot = lambda key, vision=False: None
    w.show()
    w.model.setCurrentText("good")
    assert w.input.attach.isVisible() and not w.attachment.isVisible()

    # Text files work with any model; anything left out is named in plain view.
    drop(
        w.input.viewport(), loose / "memo.csv", loose / "paper.pdf", loose / "data.bin"
    )
    assert names() == ["memo.csv"] and w.input.strip.isVisible()
    notice = w.input.notice.text()
    assert w.input.notice.isVisible()
    assert "paper.pdf" in notice and "data.bin" in notice and "memo.csv" not in notice
    drop(w.input.viewport(), loose / "photo.png", loose / "big.log")
    notice = w.input.notice.text()
    assert "photo.png" in notice and "Vision" in notice and "400KB" in notice
    assert not w.input.images and names() == ["memo.csv"]

    # Dropping anywhere on the window works too, and repeats are not doubled.
    drop(w, loose / "app.py")
    drop(w, loose / "app.py")
    assert names() == ["memo.csv", "app.py"] and not w.input.notice.isVisible()
    with patch.object(
        QFileDialog, "getOpenFileNames", return_value=([str(loose / "memo.csv")], "")
    ):
        w.input.attach.click()
    assert sorted(names()) == ["app.py", "memo.csv"]

    # The text is sent, shown by name in the chat, and kept for the next question.
    sent = ask("what is this?")
    assert "이름,값" in sent and "print(1)" in sent
    assert "memo.csv" in w.history[0]["content"]
    assert "print(1)" not in w.history[0]["content"]
    assert "print(1)" in ask("and now?")
    w.input.remove(w.input.docs, names().index("memo.csv"))
    assert "이름,값" not in ask("again")
    assert "파일" in ask("") and names() == ["app.py"]

    # Edit opens the folder as the project after asking.
    with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
        w.edit_attached(loose / "app.py")
    assert not w.folder
    w.edit.setChecked(True)
    w.input.setPlainText("change it")
    w.start()
    assert not w.busy and "수정을 누르세요" in w.status.text()
    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
        w.edit_attached(loose / "app.py")
    assert w.folder == loose and w.file == loose / "app.py" and w.edit.isChecked()
    assert not names() and w.attachment.isVisible()

    # Project files are selected instead of being attached twice; × clears them.
    (loose / "two.py").write_text("print(2)\n", "utf8")
    w.open_project(loose)
    drop(w, loose / "app.py", loose / "two.py")
    assert len(w.selected()) == 2 and not names()
    w.attachment.click()
    assert not w.selected() and not w.attachment.isVisible()

    # A folder opens as the project. A new chat drops attachments.
    (root / "other").mkdir()
    drop(w, root / "other")
    assert w.folder == root / "other"
    drop(w, loose / "app.py")
    with patch.object(QMessageBox, "question") as question:
        w.reset()
    assert not names() and not w.input.tray.isVisible() and not question.called

    # Image Studio: the same button and drops, for pictures only.
    w.artModel.clear()
    w.artModel.addItem("Turbo", {"turbo": True, "name": "Turbo", "path": "t"})
    w.artModel.addItem("WAI", {"turbo": False, "name": "WAI", "path": "w"})
    krea = {"turbo": False, "krea": True, "name": "Krea 2 Edit", "path": "k"}
    w.artModel.addItem("Krea 2 Edit", krea)
    w.artModel.setCurrentText("Turbo")
    w.mode(1)
    assert w.input.attach.isVisible() and w.editBox.isVisible()
    drop(w, loose / "app.py")
    assert w.base is None and "이미지만" in w.input.notice.text()
    drop(w.negative.viewport().window(), loose / "photo.png")
    assert w.base is not None and w.artModel.currentText() == "Krea 2 Edit"
    assert not w.input.tray.isVisible() and w.baseDetail.isVisible()
    assert "Krea 2 Edit" in w.status.text()

    # Nothing is attached while a task runs.
    w.mode(0)
    w.busy = True
    w.input.add_paths([loose / "app.py"])
    assert not names() and "끝난 뒤" in w.input.notice.text()
    w.busy = False
    w.close()
print("attach OK")
