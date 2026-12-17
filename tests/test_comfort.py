"""Check that everyday actions do not discard or hide the user's work."""

import app_path
import os

os.environ["KUMA_LANG"] = "ko"  # These checks look for the Korean text.

import os
import tempfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import studio
from history_ui import write_json
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

app = QApplication([])
app.setStyle("Fusion")
app.setStyleSheet(studio.STYLE)
YES, NO = QMessageBox.Yes, QMessageBox.No


def open_project(w, folder):
    with patch.object(QFileDialog, "getExistingDirectory", return_value=str(folder)):
        w.choose()


with tempfile.TemporaryDirectory() as temp:
    root = Path(temp).resolve()
    studio.APP = studio.OUT = root
    for i in range(4):
        write_json(
            root / "chats" / f"{i}.json", [{"role": "user", "content": f"chat {i}"}]
        )
    w = studio.Studio()
    if not w.model.count():
        w.model.addItem("test", "test")
        w.model.setCurrentIndex(0)
    w.show()

    # A narrow window uses icons instead of cut labels and keeps the project button.
    w.resize(915, 635)
    QTest.qWait(100)
    for b, _ in w.headerButtons:
        assert b.width() >= b.sizeHint().width() and b.toolTip()
    area = w.sidepages.widget(0)
    bottom = w.project.mapTo(area, w.project.rect().bottomLeft()).y()
    assert bottom <= area.viewport().height(), bottom
    w.resize(1280, 860)
    QTest.qWait(100)
    assert all(b.text() == text for b, text in w.headerButtons)
    assert sum(b.isVisible() for b in w.quick) == 4
    assert w.recentScroll.verticalScrollBar().maximum() > 0

    # Without a project the rows stay together at the top, with the room below them.
    w.resize(1280, 1500)  # A tall window has the most room to spread them.
    QTest.qWait(100)

    def top(widget):
        return widget.mapTo(area.widget(), widget.rect().topLeft()).y()

    def low(widget):
        return top(widget) + widget.height()

    title = next(x for x in w.recentBox.findChildren(studio.QLabel) if x.text() == "대화 목록")
    project_title = next(x for x in area.widget().findChildren(studio.QLabel) if x.text() == "프로젝트")
    assert title.height() < title.sizeHint().height() + 10, title.height()  # Not stretched, its text in the middle.
    assert top(w.recentScroll) - top(title) < 50, (top(title), top(w.recentScroll))
    assert top(project_title) - low(w.recentScroll) < 40, (low(w.recentScroll), top(project_title))
    assert top(w.sideFiller) - low(w.project) < 20 and w.sideFiller.height() > 100
    w.resize(1280, 860)
    QTest.qWait(100)

    # The sidebar bin removes that conversation, and the next one takes its place.
    second = w.quick[1].target
    w.quick[1].parentWidget().findChild(studio.QPushButton, "bin").click()
    assert w.book.tags[second]["trash"] and (root / "chats" / f"{second}.json").exists()
    keys = [b.target for b in w.quick if b.isVisible()]
    assert len(keys) == 3 and second not in keys

    # A finished answer leaves the reader in place, or follows at the end.
    w.history = [
        {"role": "user", "content": "q"},
        {"role": "assistant", "content": "line\n\n" * 150},
    ]
    w.render_chat()
    QTest.qWait(200)
    bar = w.text.verticalScrollBar()
    assert bar.value() == bar.maximum() > 300
    for start in (100, None):
        w.input.setPlainText("more")
        with patch.object(studio.threading.Thread, "start"):
            w.start()
        QTest.qWait(100)
        assert bar.value() == bar.maximum()
        w.receive("token", "answer\n" * 40)
        QTest.qWait(50)
        if start is not None:
            bar.setValue(start)
        w.receive("done", "")
        QTest.qWait(200)
        assert bar.value() == (bar.maximum() if start is None else start)

    # Opening a project keeps the conversation and the draft.
    project = root / "demo"
    project.mkdir()
    for name in ("alpha.py", "beta.py", "gamma.py"):
        (project / name).write_text(name, "utf8")
    count = len(w.history)
    w.input.setPlainText("my draft")
    open_project(w, project)
    assert len(w.history) == count and w.input.toPlainText() == "my draft"

    # A selected file stays visible when the search does not match it.
    w.files.topLevelItem(0).setSelected(True)
    w.search.setText("beta")
    assert [w.files.topLevelItem(i).isHidden() for i in range(3)] == [
        False,
        False,
        True,
    ]

    # A shortened list says so.
    with patch.object(studio, "FILE_LIMIT", 2):
        open_project(w, project)
    assert w.files.topLevelItemCount() == 2 and "2개만" in w.status.text()
    open_project(w, project)
    assert w.files.topLevelItemCount() == 3 and "만" not in w.search.placeholderText()

    # An unapplied edit is not dropped without asking.
    w.patch = (project / "alpha.py", b"alpha.py", "new")
    with patch.object(QMessageBox, "question", return_value=NO):
        open_project(w, root)
        assert w.patch and w.folder == project
        assert not w.close() and w.patch

    # Looking at an image keeps the prompt; loading its settings is explicit.
    pic = QPixmap(20, 20)
    pic.fill(Qt.red)
    for n in (1, 2):
        pic.save(str(root / f"{n}.png"))
        (root / f"{n}.txt").write_text(
            f"prompt {n}\nSeed {n}\n['1024', '1024']\nAnime=True\nNegative=", "utf8"
        )
    w.artModel.clear()
    w.artModel.addItem("WAI Illustrious v17", {"turbo": False})
    w.mode(1)
    w.input.setPlainText("my picture")
    w.gallery.setCurrentRow(1)
    assert w.lastimg.name == "1.png" and w.input.toPlainText() == "my picture"
    assert w.seed.value() == -1
    w.load_settings()
    assert w.input.toPlainText() == "prompt 1" and w.seed.value() == 1

    # The bin removes one image with its settings and shows its neighbour.
    def to_bin(file):
        Path(file.fileName()).unlink()
        return True

    class Locked(studio.QFile):
        def moveToTrash(self):
            return False

    class Bin(studio.QFile):
        moveToTrash = to_bin

    def press_bin(row):
        line = w.gallery.itemWidget(w.gallery.item(row))
        line.findChild(studio.QPushButton, "bin").click()
        QTest.qWait(50)

    QTest.qWait(50)
    w.gallery.setCurrentRow(0)
    row = w.gallery.itemWidget(w.gallery.item(1))
    QTest.mouseClick(row, Qt.LeftButton, pos=row.rect().center())
    assert w.lastimg.name == "1.png"
    with patch.object(studio, "QFile", Locked):
        press_bin(1)
    assert (root / "1.png").exists() and "못했습니다" in w.status.text()
    with patch.object(studio, "QFile", Bin):
        press_bin(1)
        assert not (root / "1.png").exists() and not (root / "1.txt").exists()
        assert w.gallery.count() == 1 and w.lastimg.name == "2.png"
        assert w.input.toPlainText() == "prompt 1"
        w.delete_selected_image()
    assert not w.gallery.count() and w.lastimg is None and w.canvas.text()

    # Closing mid-answer asks first; unsent text is gone on the next start.
    w.mode(0)
    assert w.input.toPlainText() == "my draft"
    app.processEvents()
    assert w.go.isVisible() and w.abort.isHidden()
    send_position = w.go.mapTo(w, w.go.rect().topLeft())
    with patch.object(studio.threading.Thread, "start"):
        w.start()
    app.processEvents()
    # Sending stays possible while the answer is written, and stop sits next to it.
    assert w.go.isVisible() and w.go.isEnabled() and w.abort.isVisible()
    assert w.go.mapTo(w, w.go.rect().topLeft()) == send_position
    assert not w.input.toPlainText() and w.input.isEnabled()
    with patch.object(QMessageBox, "question", return_value=NO) as ask:
        assert not w.close() and w.busy and "답변" in ask.call_args[0][2]
    w.receive("error", "stopped")
    assert w.go.isVisible() and w.abort.isHidden()
    assert w.close()
    (root / "session-draft.json").write_text('{"chat": "old"}', "utf8")
    w = studio.Studio()
    assert not w.input.toPlainText() and w.history
    w.mode(1)
    assert not w.input.toPlainText()

    # Enter sends what is typed; Shift+Enter starts a new line.
    w.mode(0)
    w.show()
    w.composer.show()
    pressed = []
    w.go.clicked.disconnect()
    w.go.clicked.connect(lambda: pressed.append(w.input.toPlainText()))
    QTest.keyClicks(w.input, "one")
    QTest.keyClick(w.input, Qt.Key_Return, Qt.ShiftModifier)
    QTest.keyClicks(w.input, "two")
    assert w.input.toPlainText() == "one\ntwo" and not pressed
    QTest.keyClick(w.input, Qt.Key_Return)
    QTest.keyClick(w.input, Qt.Key_Enter)
    assert pressed == ["one\ntwo"] * 2 and w.input.toPlainText() == "one\ntwo"
    w.go.setEnabled(False)
    QTest.keyClick(w.input, Qt.Key_Return)
    assert len(pressed) == 2 and w.input.toPlainText() == "one\ntwo"
    w.input.clear()
    w.close()
    assert not (root / "session-draft.json").exists()
print("comfort OK")
