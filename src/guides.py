"""Saved instructions, such as one for coding and one for writing, picked per chat."""

import uuid

from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from history_ui import read_json, write_json
from interface import btn, frame, label
from lang import tr

MOST = 4000  # Characters, as for the instructions of every chat.
NAME = 40


def valid(item):
    return (
        isinstance(item, dict)
        and all(isinstance(item.get(k), str) for k in ("id", "name", "text"))
        and bool(item["id"] and item["name"].strip())
    )


class Guides:
    def __init__(self, app):
        self.path = app / "guides.json"
        try:
            found = read_json(self.path, [])
            self.items = [x for x in found if valid(x)] if isinstance(found, list) else []
        except (OSError, ValueError):
            self.items = []

    def find(self, key):
        return next((x for x in self.items if x["id"] == key), None)

    def save(self, items):
        write_json(self.path, items)
        self.items = items


class GuideButton(QPushButton):
    """Shows and changes which instructions the chat on screen uses."""

    def __init__(self, w):
        super().__init__()
        from interface import icon

        self.w = w
        self.setObjectName("soft")
        self.setMinimumHeight(36)
        self.setMaximumWidth(170)
        self.setIcon(icon("tag"))
        self.clicked.connect(self.open)

    def refresh(self):
        item = self.w.guides.find(self.w.guide_key(self.w.talk))
        name = item["name"] if item else tr("지침")
        self.setText(name if len(name) < 13 else name[:12] + "…")
        self.setToolTip(
            tr("이 대화의 지침: {0}", item["name"]) if item
            else tr("이 대화에만 쓸 지침을 고릅니다. 설정의 답변 지침에 더해집니다.")
        )
        self.setAccessibleName(self.toolTip())

    def menu_for_chat(self):
        menu = QMenu(self)
        group = QActionGroup(menu)
        now = self.w.guide_key(self.w.talk)
        for key, name in [("", tr("추가 지침 없음")), *((x["id"], x["name"]) for x in self.w.guides.items)]:
            act = menu.addAction(name.replace("&", "&&"), lambda key=key: self.w.choose_guide(key))
            act.setCheckable(True)
            act.setChecked(key == now or (not key and not self.w.guides.find(now)))
            group.addAction(act)
        menu.addSeparator()
        menu.addAction(tr("지침 관리…"), self.manage)
        return menu

    def open(self):
        menu = self.menu_for_chat()
        menu.exec(self.mapToGlobal(self.rect().topLeft()) - menu.rect().topLeft() - menu_offset(menu))
        menu.deleteLater()

    def manage(self):
        dialog = GuideDialog(self.w)
        dialog.exec()
        dialog.deleteLater()
        self.refresh()


def menu_offset(menu):
    """The button is at the bottom of the window, so its menu opens upwards."""
    from PySide6.QtCore import QPoint

    return QPoint(0, menu.sizeHint().height())


class GuideDialog(QDialog):
    def __init__(self, w):
        super().__init__(w)
        self.w = w
        self.items = [dict(x) for x in w.guides.items]
        self.setWindowTitle(tr("대화 지침"))
        self.resize(760, 500)
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 18, 20, 16)
        v.setSpacing(12)
        v.addWidget(label(tr("대화 지침"), "title"))
        note = label(tr("코딩용, 글쓰기용처럼 저장해 두고 대화마다 골라 씁니다. 다음 답변부터 적용됩니다."))
        note.setWordWrap(True)
        v.addWidget(note)
        row = QHBoxLayout()
        row.setSpacing(14)
        v.addLayout(row, 1)
        left, side = frame("", 0, 8)
        left.setFixedWidth(210)
        self.list = QListWidget()
        self.list.setAccessibleName(tr("대화 지침"))
        side.addWidget(self.list, 1)
        side.addWidget(btn(tr("새 지침"), self.add, "plus", "soft"))
        row.addWidget(left)
        self.pane, right = frame("settings", 16, 9)
        row.addWidget(self.pane, 1)
        right.addWidget(label(tr("이름"), "cardtitle"))
        self.name = QLineEdit()
        self.name.setMaxLength(NAME)
        self.name.setPlaceholderText(tr("예시  코딩"))
        self.name.setAccessibleName(tr("이름"))
        right.addWidget(self.name)
        right.addWidget(label(tr("지침 내용"), "cardtitle"))
        self.text = QPlainTextEdit()
        self.text.setObjectName("negative")
        self.text.setPlaceholderText(tr("예시  코드는 전체를 보여 주고, 바꾼 이유를 한 줄로 적어 줘."))
        self.text.setAccessibleName(tr("지침 내용"))
        right.addWidget(self.text, 1)
        self.remove = btn(tr("이 지침 삭제"), self.drop, "trash", "danger")
        right.addWidget(self.remove)
        foot = QHBoxLayout()
        self.note = label("", "notice")
        foot.addWidget(self.note, 1)
        foot.addWidget(btn(tr("취소"), self.reject, kind="soft"))
        foot.addWidget(btn(tr("저장"), self.keep, "save", "primary", "#231914"))
        v.addLayout(foot)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        for item in self.items:
            self.list.addItem(QListWidgetItem(item["name"]))
        self.list.currentRowChanged.connect(self.show_item)
        self.name.textEdited.connect(self.changed)
        self.text.textChanged.connect(self.changed)
        self.filling = False
        now = w.guide_key(w.talk)
        self.list.setCurrentRow(next((i for i, x in enumerate(self.items) if x["id"] == now), 0))
        self.show_item(self.list.currentRow())

    def show_item(self, row):
        self.filling = True
        item = self.items[row] if 0 <= row < len(self.items) else None
        self.pane.setEnabled(item is not None)
        self.name.setText(item["name"] if item else "")
        self.text.setPlainText(item["text"] if item else "")
        self.filling = False

    def changed(self):
        row = self.list.currentRow()
        if self.filling or not 0 <= row < len(self.items):
            return
        self.items[row].update(name=self.name.text(), text=self.text.toPlainText())
        self.list.item(row).setText(self.name.text() or tr("이름 없음"))

    def add(self):
        self.items.append(dict(id=uuid.uuid4().hex, name=tr("새 지침"), text=""))
        self.list.addItem(tr("새 지침"))
        self.list.setCurrentRow(len(self.items) - 1)
        self.name.setFocus()
        self.name.selectAll()

    def drop(self):
        row = self.list.currentRow()
        if 0 <= row < len(self.items):
            del self.items[row]
            self.list.takeItem(row)
            self.show_item(self.list.currentRow())

    def keep(self):
        for row, item in enumerate(self.items):
            item["name"], item["text"] = item["name"].strip(), item["text"].strip()
            if not item["name"] or len(item["text"]) > MOST:
                self.list.setCurrentRow(row)
                self.note.setText(
                    tr("이름을 입력하세요.") if not item["name"] else tr("지침은 {0}자까지 쓸 수 있습니다.", MOST)
                )
                return
        try:
            self.w.guides.save(self.items)
        except OSError as e:
            QMessageBox.warning(self, tr("저장 실패"), str(e))
            return
        self.accept()

    def reject(self):
        if self.items != self.w.guides.items and (
            QMessageBox.question(self, tr("대화 지침"), tr("저장하지 않은 변경 사항이 있습니다. 버리고 닫을까요?"))
            != QMessageBox.Yes
        ):
            return
        super().reject()
