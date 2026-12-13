"""Use synthetic data to verify old and new session handling."""

import app_path
import os

os.environ["KUMA_LANG"] = "ko"  # These checks look for the Korean text.

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tempfile
from pathlib import Path
from unittest.mock import patch
import studio
from history_ui import Chats, HistoryDialog, write_json
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox, QFileDialog

app = QApplication([])
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    studio.APP = studio.OUT = root
    messages = [
        {"role": "user", "content": "예전 대화"},
        {"role": "assistant", "content": "바다와 등대"},
    ]
    write_json(root / "chats" / "100.json", messages)
    write_json(root / "session.json", [{"role": "user", "content": "현재 대화"}])
    w = studio.Studio()
    w.show()
    w.input.setPlainText("아직 전송하지 않음")
    current = w.book.current
    w.switch_chat("100")
    assert w.history == messages
    w.switch_chat(current)
    assert w.input.toPlainText() == "아직 전송하지 않음"
    w.switch_chat("100")
    w.history.append({"role": "user", "content": "두 번째 질문"})
    w.save()
    w.reset()
    assert len(w.book.rows()) == 2
    dlg = HistoryDialog(w)
    dlg.search.setText("등대")
    dlg.refresh()
    assert dlg.items.count() == 1 and dlg.preview.extraSelections()
    dlg.pin_item()
    with patch.object(QInputDialog, "getText", return_value=("바닷가", True)):
        dlg.rename_item()
    dlg.search.clear()
    dlg.refresh()
    assert dlg.row()["title"] == "바닷가" and dlg.row()["pinned"]
    with patch.object(
        QFileDialog, "getSaveFileName", return_value=(str(root / "out.md"), "")
    ):
        dlg.export_item()
    assert "두 번째 질문" in (root / "out.md").read_text("utf8")
    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
        dlg.trash_item()
    assert dlg.items.count() == 1
    dlg.scope.setCurrentIndex(2)
    assert dlg.row()["id"] == "100"
    dlg.trash_item()
    assert dlg.items.count() == 0
    # Permanent deletion needs the trash and a confirmation.
    for key in ("7", "8", "9"):
        write_json(root / "chats" / f"{key}.json", messages)
    dlg.scope.setCurrentIndex(0)
    dlg.refresh()
    w.book.remove(["7"])
    assert (root / "chats" / "7.json").exists()
    dlg.items.clearSelection()
    for i in range(dlg.items.count()):
        item = dlg.items.item(i)
        item.setSelected(item.data(256) in ("7", "8", "9"))
    assert dlg.trash.text() == "삭제 (3)" and not dlg.open_btn.isEnabled()
    dlg.trash_item()
    dlg.scope.setCurrentIndex(2)
    assert dlg.items.count() == 3 and "3" in dlg.scope.itemText(2)
    with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
        dlg.wipe_items()
    assert dlg.items.count() == 3
    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
        dlg.wipe_items()
        assert dlg.items.count() == 2
        dlg.empty_trash()
    assert dlg.items.count() == 0
    assert not any((root / "chats" / f"{k}.json").exists() for k in "789")
    assert (root / "chats" / "100.json").exists()
    dlg.close()
    w.switch_chat("100")
    w.close()
    book = Chats(root / "session.json")
    assert book.load()[-1]["content"] == "두 번째 질문" and book.current == "100"
    assert len(book.rows()) == 2
    print("history OK")
