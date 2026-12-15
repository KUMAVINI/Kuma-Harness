"""Code review: what tools added, changed and deleted, shown and restored."""

import app_path
import os
import tempfile

temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["KUMA_LANG"] = "ko"  # These checks look for the Korean text.
os.environ["KUMA_STRATA_ROOT"] = temp.name
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import studio
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QPushButton
from review import Review, change, compare, sides, valid

# Comparing: kinds, numbers and counts.
old = "import os\n\ndef area(w, h):\n    return w * h\n\nprint(1)\nprint(2)\n"
new = "import os\n\ndef area(w, h, k=1):\n    return w * h * k\n\nprint(2)\nZZZZ\n"
rows, counts = compare(old, new)
assert counts == dict(added=1, changed=2, deleted=1), (counts, rows)
kinds = [r[0] for r in rows]
assert kinds == ["same", "same", "old", "new", "old", "new", "same", "del", "same", "add"]
assert rows[3][1:3] == [None, 3] and rows[-1] == ["add", None, 7, "ZZZZ"]
assert compare("a\r\nb", "a\nb") == ([], dict(added=0, changed=0, deleted=0))
long = [f"line {i}" for i in range(500)]
rows, counts = compare("\n".join(long), "\n".join(long[:250] + ["brand new"] + long[250:]))
assert counts["added"] == 1 and len(rows) == 9 and rows[0] == ["gap", None, None, 247]
assert [r[0] for r in rows].count("same") == 6 and rows[-1][3] == 247
start = time.monotonic()
compare("\n".join(f"a{i}" for i in range(9000)), "\n".join(f"b{i}" for i in range(9000)))
assert time.monotonic() - start < 10
assert valid([{"name": 1}]) == [] and valid("x") == [] and valid([3]) == []

script, seen = [], []


class Model(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200)
        self.end_headers()
        turn, end = script.pop(0), "stop"
        if isinstance(turn, str):
            delta = {"content": turn}
        else:
            f = {"name": turn[0], "arguments": json.dumps(turn[1])}
            delta, end = {"tool_calls": [{"index": 0, "id": "c", "function": f}]}, "tool_calls"
        choice = {"delta": delta, "finish_reason": end}
        self.wfile.write(b"data: " + json.dumps({"choices": [choice]}).encode())
        self.wfile.write(b"\ndata: [DONE]\n")


server = ThreadingHTTPServer(("127.0.0.1", 0), Model)
threading.Thread(target=server.serve_forever, daemon=True).start()
studio.BASE = f"http://127.0.0.1:{server.server_port}"
studio.models = lambda: "fake"
app = QApplication([])
app.setStyleSheet(studio.STYLE)
root = Path(temp.name).resolve()
studio.APP = root / "app"
studio.APP.mkdir()
project = root / "project"
project.mkdir()
code = project / "shape.py"
code.write_bytes(old.replace("\n", "\r\n").encode())

w = studio.Studio()
w.model.addItem("test", "test")
w.model.setCurrentText("test")
w.boot = lambda key, vision=False: None
w.show()
w.open_project(project)
w.files_access.policy.update(edit="allow", create="allow")
w.toolsBox.setChecked(True)


def ask(*turns):
    script[:] = turns
    w.input.setPlainText("go")
    w.start()
    end = time.monotonic() + 20
    while w.busy:
        assert time.monotonic() < end, "timed out"
        QTest.qWait(20)
    QTest.qWait(40)


def button(text):
    return [b for b in w.text.findChildren(QPushButton) if b.text() == text and b.isVisible()]


# Two edits of one file count as one change; a new file is all added.
ask(
    ("Files__edit_file", {"path": "shape.py", "old_text": "(w, h)", "new_text": "(w, h, k=1)"}),
    ("Files__edit_file", {"path": "shape.py", "old_text": "print(1)\n", "new_text": ""}),
    ("Files__create_file", {"path": "sub/new.py", "content": "a = 1\nb = 2\n"}),
    "done",
)
changes = w.history[-1]["changes"]
assert [c["created"] for c in changes] == [False, True]
assert [(c["added"], c["changed"], c["deleted"]) for c in changes] == [(0, 1, 1), (2, 0, 0)]
assert changes[1]["name"] == str(Path("sub/new.py"))
shown = " ".join(x.text() for x in w.text.findChildren(QLabel))
assert "바뀐 파일 2개" in shown and "추가 2줄" in shown and "삭제 1줄" in shown
assert json.loads(w.saved.read_text("utf8"))[-1]["changes"] == changes


def marked(view):
    """The rows as a reader sees them: kind and text."""
    return [(x[0], x[2]) for x in view.lines]


opened = []
with patch.object(studio.Review, "exec", lambda self: opened.append(self)):
    button("코드 검토")[0].click()
d = opened[0]
d.show()
assert d.files.count() == 2 and "shape.py" in d.title.text()
text = marked(d.view)
assert ("old", "def area(w, h):") in text and ("new", "def area(w, h, k=1):") in text
assert ("del", "print(1)") in text and "print(1)" in d.view.toPlainText()
assert len(d.view.places) == 2 and d.view.extraSelections()
d.view.go(1)
first = d.view.textCursor().blockNumber()
d.view.go(1)
assert d.view.textCursor().blockNumber() > first

# A wide window shows both versions side by side, line by line, scrolled together.
d.resize(1600, 500)
QTest.qWait(40)
left, right = [x[2] for x in d.view.lines], [x[2] for x in d.after.lines]
assert d.wide and d.after.isVisible() and len(left) == len(right)
at = next(i for i, x in enumerate(left) if "def area(w, h):" in x)
assert "def area(w, h, k=1):" in right[at] and "print(1)" not in d.after.toPlainText()
assert ("del", "print(1)") in marked(d.view) and d.view.textCursor().blockNumber() > at
d.files.setCurrentRow(1)
assert not d.wide and d.after.isHidden()  # A new file has no earlier version.
d.files.setCurrentRow(0)
assert d.wide
d.resize(1000, 500)
QTest.qWait(40)
assert not d.wide and ("new", "def area(w, h, k=1):") in marked(d.view)
assert d.view.width() > d.width() - d.files.width() - 60  # No empty half beside it.
many = change(code, "\n".join(f"line {i}" for i in range(300)).encode(),
              "\n".join(f"LINE {i}" if i % 3 else f"line {i}" for i in range(300)).encode())
e = Review(w, [many], studio.OUT)
e.resize(1600, 500)
e.show()
QTest.qWait(40)
assert e.wide and e.view.verticalScrollBar().maximum() > 100
e.after.verticalScrollBar().setValue(60)
assert e.view.verticalScrollBar().value() == 60
for _ in range(20):
    e.go(1)
assert e.view.verticalScrollBar().value() == e.after.verticalScrollBar().value() > 0
e.reject()
# Long lines wrap instead of being cut off, and both sides stay level.
wrapped = change(code, b"a = 1\nb = 2\n", ("a = '" + "long words " * 60 + "'\nb = 2\n").encode())
e = Review(w, [wrapped], studio.OUT)
e.resize(1300, 500)
e.show()
QTest.qWait(60)
for width in (1300, 1700):
    e.resize(width, 500)
    QTest.qWait(60)
    assert e.wide and e.view.heights() == e.after.heights() and max(e.after.heights()) > 3
    assert not e.after.horizontalScrollBar().maximum()
e.reject()
x, y = ["del", 1, None, "a"], ["add", None, 1, "b"]
assert sides([x, y, y]) == [(x, y), (None, y)]

# Only an untouched result can be restored, and only after asking.
after = code.read_bytes()
assert d.back.isEnabled()
code.write_bytes(b"mine")
d.refresh()
assert not d.back.isEnabled() and "또 바뀌었" in d.state.text()
code.write_bytes(after)
d.refresh()
with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
    d.back.click()
assert code.read_bytes() == after
with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
    d.back.click()
assert code.read_bytes() == old.replace("\n", "\r\n").encode()
assert "되돌린" in d.state.text() and not d.back.isEnabled()
d.files.setCurrentRow(1)
assert d.back.isHidden() and "a = 1" in d.view.toPlainText()
# A chat file can't point the restore at something other than the app's backup.
forged = dict(changes[0], backup=str(project / "sub/new.py"))
code.write_bytes(after)
assert Review(w, [forged], studio.OUT).back.isHidden()
d.reject()

# An answer that changes nothing shows no card, and the record is not sent on.
ask("nothing to do")
assert "changes" not in w.history[-1] and len(button("코드 검토")) == 1
assert "changes" not in json.dumps(seen[-1]["messages"])

# In a large window the changes stand beside the chat, file under file.
assert w.side.isHidden()
w.resize(1700, 900)
QTest.qWait(60)
assert w.side.isVisible() and len(w.side.sections) == 2 and w.split.sizes()[1] > 400
name, view, back = w.side.sections[0]
assert "shape.py" in name.text() and ("new", "def area(w, h, k=1):") in marked(view)
assert view.verticalScrollBar().maximum() == 0  # All of it is laid out.
name.click()
assert view.isHidden() and "▸" in name.text()
name.click()
assert back.isEnabled() and not w.side.sections[1][2].isVisible()
with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
    back.click()
assert code.read_bytes() == old.replace("\n", "\r\n").encode() and not back.isEnabled()
code.write_bytes(after)
w.close_side()
assert w.side.isHidden()
w.resize(1690, 900)
QTest.qWait(40)
assert w.side.isHidden()  # It stays closed until asked for.
button("코드 검토")[0].click()
assert w.side.isVisible()
w.mode(1)
assert w.side.isHidden()
w.mode(0)
assert w.side.isVisible()
w.resize(1280, 860)
QTest.qWait(40)
assert w.side.isHidden()

# Edits show up while the answer is still running.
w.resize(1700, 900)
QTest.qWait(40)
w.files_access.changes = {project / "live.py": (None, b"x = 1\n", "")}
with patch.object(w, "answering_here", lambda: True):
    w.watch_changes()
    assert len(w.side.sections) == 1 and "x = 1" in w.side.sections[0][1].toPlainText()
w.files_access.changes = {}
w.arrange_side()
assert len(w.side.sections) == 2
w.resize(1280, 860)
QTest.qWait(40)

# A proposal is shown the same way, and kept with the answer once applied.
w.patch = (code, after, "print(3)\n")
with patch.object(studio.Review, "exec", lambda self: opened.append(self) or True):
    w.diff()
assert opened[-1].ok.text() == "원본 백업 후 적용" and code.read_bytes() == b"print(3)\r\n"
QTest.qWait(60)
assert w.history[-1]["changes"][0]["deleted"]
assert len(button("코드 검토")) == 2
w.close()
print("review OK")
