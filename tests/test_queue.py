"""Check that messages wait their turn and the window stays usable meanwhile."""

import app_path
import os

os.environ["KUMA_LANG"] = "ko"  # These checks look for the Korean text.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import studio
from history_ui import HistoryDialog
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton

requests = []
gate = threading.Semaphore(0)  # Each release lets one reply finish.
broken = set()


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        asked = body["messages"][-1]["content"]
        requests.append(body)
        if asked in broken:
            self.send_response(500)
            self.end_headers()
            self.wfile.write(b"{}")
            return
        self.send_response(200)
        self.end_headers()
        try:
            self.token("re:" + asked)
            end = time.monotonic() + 15
            while not gate.acquire(timeout=0.05):
                assert time.monotonic() < end
                self.token(".")
            self.token("!", "stop")
            self.wfile.write(b"data: [DONE]\n")
        except OSError:
            pass

    def token(self, text, finish=None):
        choice = {"delta": {"content": text}, "finish_reason": finish}
        self.wfile.write(b"data: " + json.dumps({"choices": [choice]}).encode() + b"\n")
        self.wfile.flush()


def until(check):
    end = time.monotonic() + 15
    while not check():
        assert time.monotonic() < end, "timed out"
        QTest.qWait(20)


def send(text):
    w.input.setPlainText(text)
    w.go.click()


def rows():
    QTest.qWait(20)  # New rows appear with the next event.
    return [b for b in w.waitBox.findChildren(QPushButton) if b.isVisible()]


server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=server.serve_forever, daemon=True).start()
studio.BASE = f"http://127.0.0.1:{server.server_port}"
studio.models = lambda: "fake"
app = QApplication([])
app.setStyleSheet(studio.STYLE)

with tempfile.TemporaryDirectory() as temp:
    root = Path(temp).resolve()
    studio.APP = studio.OUT = root
    models = [
        dict(id=x * 32, kind="gguf", path="x.gguf", name=x, context=8192) for x in "ab"
    ]
    (root / "models.json").write_text(json.dumps(models), "utf8")
    w = studio.Studio()
    w.boot = lambda key, vision=False: booted.append(key)
    w.release = lambda: None
    booted = []
    w.show()
    w.model.setCurrentText("a")

    # Messages sent during a reply wait, with the model chosen for each.
    send("one")
    assert w.quick[0].isVisible() and w.quick[0].isChecked() and w.quick[0].toolTip() == "one"
    until(lambda: "re:one" in w.reply)
    assert not w.input.toPlainText() and w.input.isEnabled()
    send("two")
    w.model.setCurrentText("b")
    send("three")
    assert [j["prompt"] for j in w.waiting] == ["two", "three"] and len(rows()) == 2
    assert len(requests) == 1 and w.waitBox.isVisible()

    # One can be taken back, into the empty input.
    rows()[1].click()
    assert w.input.toPlainText() == "three" and len(w.waiting) == 1
    w.go.click()
    assert len(w.waiting) == 2 and not w.input.toPlainText()
    w.input.setPlainText("draft")
    gate.release()
    until(lambda: "re:two" in w.reply)
    assert w.input.toPlainText() == "draft" and w.history[1]["content"][-1] == "!"
    assert len(w.history) == 2 and [m["role"] for m in requests[1]["messages"]] == [
        "system",
        "user",
        "assistant",
        "user",
    ]
    gate.release()
    until(lambda: "re:three" in w.reply)
    assert booted == ["a" * 32, "a" * 32, "b" * 32] and w.waitBox.isHidden()
    gate.release()
    until(lambda: not w.busy)
    assert [m["display"] for m in w.history if "display" in m] == ["a", "a", "b"]
    first = w.book.current

    # Other chats and the image page can be opened; the reply keeps its place.
    send("long")
    until(lambda: "re:long" in w.reply)
    w.input.setPlainText("draft")
    w.mode(1)
    assert w.pages.currentIndex() == 1
    w.mode(0)
    w.reset()
    assert w.busy and not w.history and not w.text.isVisible()
    assert w.quick[0].isVisible() and w.quick[0].text().startswith("●")
    # A new chat can ask too, be left, and be found again before its turn.
    send("second chat")
    second = w.talk
    assert w.quick[0].target is second and w.quick[0].isChecked()
    next(b for b in w.quick if getattr(b.target, "key", None) == first).click()
    assert w.book.current == first and w.text.live.toPlainText().startswith("re:long")
    assert w.input.toPlainText() == "draft"
    assert any(b.target is second for b in w.quick if b.isVisible())
    w.input.clear()
    gate.release()
    until(lambda: "re:second chat" in w.reply)
    assert w.history[-1]["content"].startswith("re:long") and len(w.history) == 8
    gate.release()
    until(lambda: not w.busy)
    assert len(w.history) == 8 and second.key and second.key != first
    saved = json.loads((root / "chats" / f"{second.key}.json").read_text("utf8"))
    assert [m["content"][:14] for m in saved] == ["second chat", "re:second chat"]
    session = json.loads((root / "session.json").read_text("utf8"))
    assert session == w.history and w.book.current == first

    # Stopping ends only the running one. A failure holds the rest.
    send("stop me")
    until(lambda: "re:stop me" in w.reply)
    broken.add("bad")
    send("bad")
    send("after")
    w.interrupt()
    until(lambda: not w.busy)
    assert w.history[-1]["note"].startswith("중지")
    until(lambda: w.held)
    assert w.input.toPlainText() == "bad" and [j["prompt"] for j in w.waiting] == [
        "after"
    ]
    broken.clear()
    count = len(requests)
    QTest.qWait(100)
    assert len(requests) == count and not w.busy
    next(b for b in rows() if b.text() == "이어서 처리").click()
    until(lambda: "re:after" in w.reply)

    # A permission question survives looking at another chat.
    w.receive("approve", json.dumps({"title": "묻기", "text": "x"}))
    w.reset()
    assert not w.text.isVisible()
    w.input.clear()
    w.switch_chat(first)
    allow = [b for b in w.text.findChildren(QPushButton) if b.text() == "거부"]
    allow[-1].click()
    assert w.decision == "no" and w.asking is None
    gate.release()
    until(lambda: not w.busy)

    # A first turn has a live row even before there is a file. Deleting it
    # cancels its follow-ups but the waiting request in another chat still runs.
    w.reset()
    with patch.object(studio.threading.Thread, "start"):
        send("discard this")
        live = w.talk
        w.receive("token", "partial")
        send("discard follow-up")
        w.reset()
        send("other chat")
        other = w.talk
        w.switch_chat(live)
        assert w.quick[0].target is live and w.quick[0].isChecked()
        w.quick[0].parentWidget().findChild(QPushButton, "bin").click()
        assert w.cancel.is_set() and not w.history and w.book.current is None
        assert not w.input.toPlainText() and not w.text.isVisible()
        assert [j["talk"] for j in w.waiting] == [other]
        assert w.book.tags[live.key]["trash"]
        assert [m["content"] for m in w.book.read(live.key)] == [
            "discard this", "partial", "discard follow-up"
        ]
        assert live not in w.engaged() and w.quick[0].target is other
        w.book.remove([live.key])
        w.receive("token", "late")
        w.receive("error", "stopped")
        assert w.running["talk"] is other and not w.held
        assert not (root / "chats" / (live.key + ".json")).exists()
        w.switch_chat(other)
        w.receive("token", "other reply")
        w.receive("done", "")
        assert [m["content"] for m in w.history] == ["other chat", "other reply"]
        # Removing a queued chat leaves the running reply alone.
        send("continue here")
        w.reset()
        send("only queued")
        queued = w.talk
        w.delete_recent(w.quick[0])
        assert queued.discarded and not w.waiting and not w.cancel.is_set()
        assert w.running["talk"] is other
        # The history dialog follows the same rule for a saved live chat.
        dialog = HistoryDialog(w)
        dialog.search.setText("other chat")
        dialog.refresh()
        assert dialog.row()["id"] == other.key
        dialog.trash_item()
        dialog.close()
        assert w.book.tags[other.key]["trash"] and w.cancel.is_set()
        w.receive("done", "")
        assert not w.busy and not w.history and not w.waiting
        w.switch_chat(first)

    # Delete a streaming chat from the actual sidebar while the socket is open.
    w.reset()
    send("streaming delete")
    until(lambda: "re:streaming delete" in w.reply)
    deleted = w.talk
    w.quick[0].parentWidget().findChild(QPushButton, "bin").click()
    until(lambda: not w.busy)
    assert not w.history and w.book.current is None and not w.waiting
    assert w.book.tags[deleted.key]["trash"] and not w.input.toPlainText()
    assert not json.loads((root / "session.json").read_text("utf8"))
    assert all(b.target != deleted.key for b in w.quick)
    w.switch_chat(first)

    # An edit waits for its review, so it is not queued.
    project = root / "demo"
    project.mkdir()
    (project / "a.py").write_text("x = 1\n", "utf8")
    w.open_project(project)
    w.files.topLevelItem(0).setSelected(True)
    w.pick()
    send("explain")
    until(lambda: "re:explain" in w.reply)
    send("again")
    (project / "a.py").write_text("x = 2\n", "utf8")
    w.edit.setChecked(True)
    send("change it")
    assert w.input.toPlainText() == "change it" and "수정안" in w.status.text()
    w.edit.setChecked(False)
    w.input.clear()
    gate.release()
    until(lambda: w.reply.startswith("re:again"))
    assert "x = 2" in requests[-1]["messages"][-1]["content"]  # Read again.

    # Closing says what would be lost and starts nothing new.
    send("never")
    count = len(requests)
    with patch.object(QMessageBox, "question", return_value=QMessageBox.No) as ask:
        assert not w.close()
    assert "1개" in ask.call_args[0][2]
    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
        w.close()
        until(lambda: not w.isVisible())
    assert len(requests) == count
print("queue OK")
