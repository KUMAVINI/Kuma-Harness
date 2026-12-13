"""Manage local conversations. Existing session and archive arrays are kept readable."""

import hashlib
import json
import time
import uuid
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, QSize
from PySide6.QtGui import QShortcut, QTextCursor, QColor, QTextCharFormat
from PySide6.QtWidgets import *
from interface import btn, frame, label


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False), "utf8")
    tmp.replace(path)


def read_json(path, fallback):
    if not path.is_file():
        return fallback
    return json.loads(path.read_text("utf-8-sig"))


def fingerprint(messages):
    return hashlib.sha256(
        json.dumps(messages, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def summary(messages):
    first = next((m["content"] for m in messages if m["role"] == "user"), "")
    return " ".join(first.split())[:72] or "제목 없는 대화"


def valid(messages):
    return isinstance(messages, list) and all(
        isinstance(m, dict)
        and m.get("role") in ("user", "assistant")
        and isinstance(m.get("content"), str)
        for m in messages
    )


class Chats:
    def __init__(self, session):
        self.session = session
        self.folder = session.parent / "chats"
        self.index = session.parent / "chat-index.json"
        self.cache = {}
        self.drafts = {}
        self.problem = ""
        try:
            self.meta = read_json(self.index, {})
            if not isinstance(self.meta, dict):
                raise ValueError
        except (OSError, ValueError):
            self.meta = {}
            self.problem = "기록 색인을 읽지 못했습니다."
        self.tags = self.meta.setdefault("tags", {})
        self.current = None
        self.skipped = 0

    def load(self):
        try:
            messages = read_json(self.session, [])
            if not valid(messages):
                raise ValueError
        except (OSError, ValueError):
            self.problem = "현재 대화를 읽지 못했습니다. 저장 전 원본을 백업합니다."
            self.keep_old = True
            return []
        if messages:
            known = self.meta.get("active", "")
            if (
                known
                and Path(known).name == known
                and self.meta.get("digest") == fingerprint(messages)
            ):
                self.current = known
            else:
                self.current = uuid.uuid4().hex
        return messages

    def commit(self, messages, opened=None):
        if getattr(self, "keep_old", False):
            import shutil

            shutil.copyfile(
                self.session, self.session.with_name(f"session-{time.time_ns()}.bak")
            )
            self.keep_old = False
        if messages:
            key = opened or self.current or uuid.uuid4().hex
            target = self.folder / (key + ".json")
            if not opened or not target.exists():
                write_json(target, messages)
        else:
            key = None
        write_json(self.session, messages)
        self.current = key
        self.meta.update(active=key, digest=fingerprint(messages))
        write_json(self.index, self.meta)

    def legacy(self, messages):
        if (
            messages
            and self.current
            and not (self.folder / (self.current + ".json")).exists()
        ):
            self.commit(messages)

    def rows(self):
        self.skipped = 0
        rows = []
        for p in self.folder.glob("*.json"):
            if p.is_symlink():
                continue
            try:
                stamp = p.stat().st_mtime_ns
                if self.cache.get(p.stem, (None,))[0] != stamp:
                    msgs = read_json(p, [])
                    if not valid(msgs) or not msgs:
                        raise ValueError
                    text = "\n".join(m["content"] for m in msgs)
                    self.cache[p.stem] = (
                        stamp,
                        summary(msgs),
                        text.casefold(),
                        len(msgs),
                        str(msgs[-1].get("display", "Qwen4")),
                    )
                _, default, body, count, model = self.cache[p.stem]
                tag = self.tags.get(p.stem, {})
                rows.append(
                    dict(
                        id=p.stem,
                        path=p,
                        title=tag.get("title", default),
                        pinned=tag.get("pinned", False),
                        trash=tag.get("trash", False),
                        stamp=stamp,
                        body=body,
                        count=count,
                        model=model,
                    )
                )
            except (OSError, ValueError, TypeError):
                self.skipped += 1
        return sorted(rows, key=lambda x: (x["pinned"], x["stamp"]), reverse=True)

    def update(self, key, **values):
        self.tags.setdefault(key, {}).update(values)
        write_json(self.index, self.meta)

    def read(self, key):
        data = read_json(self.folder / (key + ".json"), [])
        if not valid(data) or not data:
            raise ValueError("기록을 열 수 없습니다.")
        return data


class HistoryDialog(QDialog):
    def __init__(self, w):
        super().__init__(w)
        self.owner = w
        self.store = w.book
        self.setWindowTitle("kuma-harness · 대화 기록")
        self.resize(1000, 660)
        self.setMinimumSize(790, 490)
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 18, 22, 20)
        v.setSpacing(14)
        top = QHBoxLayout()
        top.addWidget(label("대화 기록", "title"))
        self.count = label("")
        top.addWidget(self.count)
        top.addStretch()
        self.scope = QComboBox()
        self.scope.addItems(["모든 대화", "고정한 대화", "휴지통"])
        top.addWidget(self.scope)
        self.sort = QComboBox()
        self.sort.addItems(["최근 수정순", "오래된 순", "제목순"])
        top.addWidget(self.sort)
        v.addLayout(top)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText(
            "제목, 질문, 답변 또는 모델 검색    ·    Ctrl + F"
        )
        v.addWidget(self.search)
        split = QSplitter(Qt.Horizontal)
        v.addWidget(split, 1)
        self.items = QListWidget()
        self.items.setObjectName("conversations")
        self.items.setSpacing(3)
        self.items.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.items.setMinimumWidth(255)
        split.addWidget(self.items)
        pane, r = frame("settings", 16, 10)
        split.addWidget(pane)
        split.setSizes([330, 590])
        split.setChildrenCollapsible(False)
        self.heading = label("", "title")
        self.heading.setWordWrap(True)
        r.addWidget(self.heading)
        self.details = label("")
        r.addWidget(self.details)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setStyleSheet(
            "border:0; background:#191b21; border-radius:9px;padding:10px;selection-background-color:#815733;"
        )
        r.addWidget(self.preview, 1)
        actions = QHBoxLayout()
        r.addLayout(actions)
        self.pin = btn("고정", self.pin_item, "star")
        self.rename = btn("이름 변경", self.rename_item)
        self.export = btn("내보내기", self.export_item)
        self.trash = btn("휴지통", self.trash_item)
        for button in [self.pin, self.rename, self.export, self.trash]:
            actions.addWidget(button)
        bottom = QHBoxLayout()
        v.addLayout(bottom)
        self.tip = label("")
        bottom.addWidget(self.tip, 1)
        bottom.addWidget(btn("닫기", self.reject))
        self.open_btn = btn("이어가기", self.accept, kind="primary")
        bottom.addWidget(self.open_btn)
        self.open_btn.setDefault(True)
        for button in self.findChildren(QPushButton):
            if button != self.open_btn:
                button.setAutoDefault(False)
        self.items.currentItemChanged.connect(self.select)
        self.items.itemDoubleClicked.connect(lambda *_: self.accept())
        self.scope.currentIndexChanged.connect(lambda: self.refresh())
        self.sort.currentIndexChanged.connect(lambda: self.refresh())
        self.delay = QTimer(self)
        self.delay.setSingleShot(True)
        self.delay.setInterval(120)
        self.delay.timeout.connect(lambda: self.refresh())
        self.search.textChanged.connect(lambda: self.delay.start())
        self.search.returnPressed.connect(self.enter_search)
        QShortcut("Ctrl+F", self, activated=self.search.setFocus)
        QShortcut("F2", self, activated=self.rename_item)
        self.refresh(self.store.current)
        self.search.setFocus()

    def enter_search(self):
        self.delay.stop()
        self.refresh()
        self.accept()

    def row(self):
        item = self.items.currentItem()
        return self.visible_rows.get(item.data(Qt.UserRole)) if item else None

    def refresh(self, prefer=None):
        previous = self.row() if hasattr(self, "visible_rows") else None
        prefer = prefer or (previous and previous["id"])
        q = self.search.text().strip().casefold()
        mode = self.scope.currentIndex()
        rows = [
            x
            for x in self.store.rows()
            if x["trash"] == (mode == 2)
            and (mode != 1 or x["pinned"])
            and (
                not q
                or q in x["body"]
                or q in x["title"].casefold()
                or q in x["model"].casefold()
            )
        ]
        if self.sort.currentIndex() == 1:
            rows.sort(key=lambda x: (not x["pinned"], x["stamp"]))
        if self.sort.currentIndex() == 2:
            rows.sort(key=lambda x: (not x["pinned"], x["title"].casefold()))
        self.visible_rows = {x["id"]: x for x in rows}
        self.items.blockSignals(True)
        self.items.clear()
        current = 0
        for i, row in enumerate(rows):
            key = row["id"]
            date = time.strftime("%Y.%m.%d  %H:%M", time.localtime(row["stamp"] / 1e9))
            title = ("★  " if row["pinned"] else "") + row["title"]
            it = QListWidgetItem(
                title
                + "\n"
                + date
                + ("    ·   현재" if key == self.store.current else "")
            )
            it.setToolTip(row["title"])
            it.setData(Qt.UserRole, key)
            it.setSizeHint(QSize(200, 64))
            self.items.addItem(it)
            if key == prefer:
                current = i
        if rows:
            self.items.setCurrentRow(current)
        self.items.blockSignals(False)
        self.count.setText(f"{len(rows)}개")
        self.tip.setText(
            f"읽을 수 없는 기록 {self.store.skipped}개 제외"
            if self.store.skipped
            else "더블클릭으로 열기   ·   F2 이름 변경"
        )
        self.select()

    def select(self):
        row = self.row()
        self.preview.clear()
        self.preview.setExtraSelections([])
        self.open_btn.setEnabled(bool(row and not row["trash"]))
        for b in [self.pin, self.rename, self.export, self.trash]:
            b.setEnabled(bool(row))
        if not row:
            self.heading.setText(
                "검색 결과가 없습니다"
                if self.search.text()
                else "저장된 대화가 없습니다"
            )
            self.details.setText(
                "검색어 또는 필터를 바꿔 보세요."
                if self.scope.currentIndex() or self.search.text()
                else "첫 답변을 받으면 여기에 표시됩니다."
            )
            return
        self.pin.setText("고정 해제" if row["pinned"] else "고정")
        self.trash.setText("복원" if row["trash"] else "휴지통")
        self.heading.setText(row["title"])
        self.details.setText(
            f"{row['model']}   ·   메시지 {row['count']}개   ·   "
            + time.strftime("%Y.%m.%d %H:%M", time.localtime(row["stamp"] / 1e9))
        )
        try:
            messages = self.store.read(row["id"])
        except (ValueError, OSError) as e:
            self.preview.setPlainText(str(e))
            self.open_btn.setEnabled(False)
            return
        text = "\n\n".join(
            ("나" if m["role"] == "user" else m.get("display", "Qwen4"))
            + "\n"
            + m["content"]
            for m in messages
        )
        self.preview.setPlainText(text)
        q = self.search.text().strip()
        if q:
            mark = []
            cursor = QTextCursor(self.preview.document())
            while len(mark) < 200:
                cursor = self.preview.document().find(q, cursor)
                if cursor.isNull():
                    break
                hit = QTextEdit.ExtraSelection()
                hit.cursor = cursor
                hit.format.setBackground(QColor("#825126"))
                mark.append(hit)
            self.preview.setExtraSelections(mark)
            if mark:
                self.preview.setTextCursor(mark[0].cursor)
                self.preview.centerCursor()

    def accept(self):
        if self.delay.isActive():
            self.delay.stop()
            self.refresh()
        row = self.row()
        if row and not row["trash"] and self.open_btn.isEnabled():
            super().accept()

    def pin_item(self):
        x = self.row()
        if x:
            self.store.update(x["id"], pinned=not x["pinned"])
            self.refresh()

    def rename_item(self):
        x = self.row()
        if not x:
            return
        name, ok = QInputDialog.getText(self, "제목 변경", "대화 제목", text=x["title"])
        if ok and name.strip():
            self.store.update(x["id"], title=name.strip()[:100])
            self.refresh()

    def trash_item(self):
        x = self.row()
        if not x:
            return
        if not x["trash"]:
            if (
                QMessageBox.question(
                    self,
                    "휴지통으로 이동",
                    "이 대화를 휴지통으로 옮길까요? 나중에 복원할 수 있습니다.",
                )
                != QMessageBox.Yes
            ):
                return
            if self.store.current == x["id"] and self.owner.reset() is False:
                return
        self.store.update(x["id"], trash=not x["trash"])
        self.refresh()

    def export_item(self):
        x = self.row()
        if not x:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "대화 내보내기", "conversation.md", "Markdown (*.md)"
        )
        if not path:
            return
        try:
            out = ["# " + x["title"]]
            for m in self.store.read(x["id"]):
                out.extend(
                    [
                        "## "
                        + ("나" if m["role"] == "user" else m.get("display", "Qwen4")),
                        m["content"],
                    ]
                )
            Path(path).write_text("\n\n".join(out) + "\n", "utf8")
            self.tip.setText("Markdown 저장 완료")
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "저장 실패", str(e))
