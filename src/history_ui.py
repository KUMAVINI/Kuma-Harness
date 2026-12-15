"""Manage local conversations. Existing session and archive arrays are kept readable."""

import hashlib
import json
import time
import uuid
from pathlib import Path
from lang import tr
from PySide6.QtCore import Qt, QTimer, QSize
from PySide6.QtGui import (
    QShortcut,
    QTextBlockFormat,
    QTextCursor,
    QTextDocument,
    QColor,
    QFont,
    QTextCharFormat,
)
from PySide6.QtWidgets import *
from interface import Combo, btn, frame, label, polish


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
    return " ".join(first.split())[:72] or tr("제목 없는 대화")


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
            self.problem = tr("기록 색인을 읽지 못했습니다.")
        self.tags = self.meta.setdefault("tags", {})
        self.current = None
        self.skipped = 0

    def load(self):
        try:
            messages = read_json(self.session, [])
            if not valid(messages):
                raise ValueError
        except (OSError, ValueError):
            self.problem = tr("현재 대화를 읽지 못했습니다. 저장 전 원본을 백업합니다.")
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

    def keep(self, key, messages):
        """Save a conversation that is not the open one. Returns its key."""
        key = key or uuid.uuid4().hex
        write_json(self.folder / (key + ".json"), messages)
        return key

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

    def remove(self, keys):
        """Permanently delete conversations that are already in the trash."""
        try:
            for key in keys:
                if key == self.current or not self.tags.get(key, {}).get("trash"):
                    continue
                (self.folder / (Path(key).name + ".json")).unlink(missing_ok=True)
                self.tags.pop(key, None)
                self.cache.pop(key, None)
                self.drafts.pop(key, None)
        finally:
            write_json(self.index, self.meta)

    def read(self, key):
        data = read_json(self.folder / (key + ".json"), [])
        if not valid(data) or not data:
            raise ValueError(tr("기록을 열 수 없습니다."))
        return data


def rename_chat(parent, store, row):
    name, ok = QInputDialog.getText(
        parent, tr("제목 변경"), tr("대화 제목"), text=row["title"]
    )
    if ok and name.strip():
        store.update(row["id"], title=name.strip()[:100])


class ChatRow(QStyledItemDelegate):
    """Draw a title with a quieter date line below it."""

    def paint(self, painter, option, index):
        o = QStyleOptionViewItem(option)
        self.initStyleOption(o, index)
        title = o.text
        o.text = ""
        o.widget.style().drawControl(QStyle.CE_ItemViewItem, o, painter, o.widget)
        selected = bool(o.state & QStyle.State_Selected)
        area = o.rect.adjusted(13, 9, -12, -9)
        painter.save()
        font = QFont(o.font)
        font.setPixelSize(15)
        font.setWeight(QFont.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor("#ffd9b0" if selected else "#eceef4"))
        painter.drawText(
            area,
            Qt.AlignTop | Qt.AlignLeft,
            painter.fontMetrics().elidedText(title, Qt.ElideRight, area.width()),
        )
        font.setPixelSize(13)
        font.setWeight(QFont.Normal)
        painter.setFont(font)
        painter.setPen(QColor("#d3bda8" if selected else "#a9b0c0"))
        painter.drawText(
            area, Qt.AlignBottom | Qt.AlignLeft, index.data(Qt.UserRole + 1) or ""
        )
        painter.restore()


class Preview(QTextBrowser):
    """Read-only conversation text. Never loads linked files or images."""

    def __init__(self):
        super().__init__()
        self.setOpenLinks(False)
        self.document().setDocumentMargin(6)

    def loadResource(self, kind, url):
        return None

    def show_messages(self, messages):
        self.clear()
        cursor = QTextCursor(self.document())
        for i, m in enumerate(messages):
            user = m["role"] == "user"
            if i:
                cursor.insertBlock(QTextBlockFormat(), QTextCharFormat())
            heading = cursor.position()
            name = QTextCharFormat()
            name.setForeground(QColor("#9ecbff" if user else "#ffd3a7"))
            name.setFontWeight(QFont.Bold)
            speaker = tr("나") if user else str(m.get("display", "Qwen4"))
            if user:
                cursor.insertText(speaker, name)
                cursor.insertBlock(QTextBlockFormat(), QTextCharFormat())
                cursor.insertText(m["content"])
            else:
                # The first inserted block loses its Markdown format, so let the
                # speaker line take that place and fill in the name afterwards.
                cursor.insertMarkdown(
                    "x\n\n" + m["content"],
                    QTextDocument.MarkdownFeature.MarkdownDialectGitHub
                    | QTextDocument.MarkdownFeature.MarkdownNoHTML,
                )
                cursor.setPosition(heading)
                cursor.movePosition(QTextCursor.NextCharacter, QTextCursor.KeepAnchor)
                cursor.insertText(speaker, name)
            polish(self.document(), heading)
            who = QTextBlockFormat()
            who.setTopMargin(20 if i else 0)
            who.setBottomMargin(6)
            cursor.setPosition(heading)
            cursor.mergeBlockFormat(who)
            cursor.movePosition(QTextCursor.End)
        self.moveCursor(QTextCursor.Start)


class HistoryDialog(QDialog):
    def __init__(self, w):
        super().__init__(w)
        self.owner = w
        self.store = w.book
        self.setWindowTitle(tr("kuma-harness · 대화 기록"))
        self.resize(1000, 660)
        self.setMinimumSize(790, 490)
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 18, 22, 20)
        v.setSpacing(14)
        top = QHBoxLayout()
        top.addWidget(label(tr("대화 기록"), "title"))
        self.count = label("")
        top.addWidget(self.count)
        top.addStretch()
        self.scope = Combo()
        self.scope.addItems([tr("모든 대화"), tr("고정한 대화"), tr("휴지통")])
        top.addWidget(self.scope)
        self.sort = Combo()
        self.sort.addItems([tr("최근 수정순"), tr("오래된 순"), tr("제목순")])
        top.addWidget(self.sort)
        v.addLayout(top)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText(
            tr("제목, 질문, 답변 또는 모델 검색    ·    Ctrl + F")
        )
        v.addWidget(self.search)
        split = QSplitter(Qt.Horizontal)
        v.addWidget(split, 1)
        self.items = QListWidget()
        self.items.setObjectName("conversations")
        self.items.setItemDelegate(ChatRow(self.items))
        self.items.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.items.setContextMenuPolicy(Qt.CustomContextMenu)
        self.items.customContextMenuRequested.connect(self.menu)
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
        self.preview = Preview()
        self.preview.setStyleSheet(
            "border:0; background:#191b21; border-radius:9px;padding:10px;font-size:15px;selection-background-color:#815733;"
        )
        r.addWidget(self.preview, 1)
        actions = QHBoxLayout()
        r.addLayout(actions)
        self.pin = btn(tr("고정"), self.pin_item, "star")
        self.rename = btn(tr("이름 변경"), self.rename_item)
        self.export = btn(tr("내보내기"), self.export_item)
        self.trash = btn(tr("삭제"), self.trash_item, kind="danger")
        self.restore = btn(tr("복원"), self.trash_item, "undo")
        self.wipe = btn(tr("영구 삭제"), self.wipe_items, kind="danger")
        self.actions = [
            self.pin,
            self.rename,
            self.export,
            self.trash,
            self.restore,
            self.wipe,
        ]
        for button in self.actions:
            actions.addWidget(button)
        bottom = QHBoxLayout()
        v.addLayout(bottom)
        self.tip = label("")
        bottom.addWidget(self.tip, 1)
        self.empty = btn(tr("휴지통 비우기"), self.empty_trash, kind="danger")
        bottom.addWidget(self.empty)
        bottom.addWidget(btn(tr("닫기"), self.reject))
        self.open_btn = btn(tr("이어가기"), self.accept, kind="primary")
        bottom.addWidget(self.open_btn)
        self.open_btn.setDefault(True)
        for button in self.findChildren(QPushButton):
            if button != self.open_btn:
                button.setAutoDefault(False)
        self.items.currentItemChanged.connect(self.select)
        self.items.itemSelectionChanged.connect(self.update_actions)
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
        QShortcut(
            "Delete",
            self.items,
            activated=self.delete_key,
            context=Qt.WidgetShortcut,
        )
        self.refresh(self.store.current)
        self.search.setFocus()

    def enter_search(self):
        self.delay.stop()
        self.refresh()
        self.accept()

    def row(self):
        item = self.items.currentItem()
        return self.visible_rows.get(item.data(Qt.UserRole)) if item else None

    def picked(self):
        rows = [
            self.visible_rows.get(item.data(Qt.UserRole))
            for item in self.items.selectedItems()
        ]
        return [x for x in rows if x]

    def update_actions(self):
        """Offer only what applies to the selected conversations."""
        rows = self.picked()
        trashed = self.scope.currentIndex() == 2
        count = f" ({len(rows)})" if len(rows) > 1 else ""
        self.trash.setText(tr("삭제") + count)
        self.restore.setText(tr("복원") + count)
        self.wipe.setText(tr("영구 삭제") + count)
        for b in (self.pin, self.rename, self.export):
            b.setVisible(not trashed)
            b.setEnabled(len(rows) == 1)
        for b in (self.trash, self.restore, self.wipe):
            b.setEnabled(bool(rows))
            b.setVisible(trashed == (b is not self.trash))
        self.empty.setVisible(trashed)
        self.open_btn.setVisible(not trashed)
        self.open_btn.setEnabled(len(rows) == 1 and not trashed)

    def menu(self, pos):
        if not self.items.itemAt(pos):
            return
        menu = QMenu(self)
        for b in self.actions:
            if not b.isHidden():
                action = menu.addAction(b.text())
                action.setEnabled(b.isEnabled())
                action.triggered.connect(b.click)
        menu.exec(self.items.viewport().mapToGlobal(pos))
        menu.deleteLater()

    def delete_key(self):
        if self.scope.currentIndex() == 2:
            self.wipe_items()
        else:
            self.trash_item()

    def refresh(self, prefer=None):
        previous = self.row() if hasattr(self, "visible_rows") else None
        prefer = prefer or (previous and previous["id"])
        q = self.search.text().strip().casefold()
        mode = self.scope.currentIndex()
        everything = self.store.rows()
        waiting = sum(x["trash"] for x in everything)
        self.scope.setItemText(
            2, tr("휴지통 ({0})", waiting) if waiting else tr("휴지통")
        )
        self.empty.setEnabled(bool(waiting))
        rows = [
            x
            for x in everything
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
            it = QListWidgetItem(title)
            it.setData(
                Qt.UserRole + 1,
                date + (tr("   ·   현재 대화") if key == self.store.current else ""),
            )
            it.setToolTip(row["title"])
            it.setData(Qt.UserRole, key)
            it.setSizeHint(QSize(200, 66))
            self.items.addItem(it)
            if key == prefer:
                current = i
        if rows:
            self.items.setCurrentRow(current)
        self.items.blockSignals(False)
        self.count.setText(tr("{0}개", len(rows)))
        self.tip.setText(
            tr("읽을 수 없는 기록 {0}개 제외", self.store.skipped)
            if self.store.skipped
            else tr("영구 삭제한 대화는 되돌릴 수 없습니다.")
            if mode == 2
            else tr(
                "더블클릭 열기  ·  F2 이름 변경  ·  Delete 삭제  ·  Ctrl/Shift로 여러 개 선택"
            )
        )
        self.select()

    def select(self):
        row = self.row()
        self.preview.clear()
        self.preview.setExtraSelections([])
        self.update_actions()
        if not row:
            self.heading.setText(
                tr("검색 결과가 없습니다")
                if self.search.text()
                else tr("휴지통이 비어 있습니다")
                if self.scope.currentIndex() == 2
                else tr("저장된 대화가 없습니다")
            )
            self.details.setText(
                tr("검색어 또는 필터를 바꿔 보세요.")
                if self.scope.currentIndex() or self.search.text()
                else tr("첫 답변을 받으면 여기에 표시됩니다.")
            )
            return
        self.pin.setText(tr("고정 해제") if row["pinned"] else tr("고정"))
        self.heading.setText(row["title"])
        self.details.setText(
            tr("{0}   ·   메시지 {1}개   ·   ", row["model"], row["count"])
            + time.strftime("%Y.%m.%d %H:%M", time.localtime(row["stamp"] / 1e9))
        )
        try:
            messages = self.store.read(row["id"])
        except (ValueError, OSError) as e:
            self.preview.setPlainText(str(e))
            self.open_btn.setEnabled(False)
            return
        self.preview.show_messages(messages)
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
                self.preview.ensureCursorVisible()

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
        rename_chat(self, self.store, x)
        self.refresh()

    def trash_item(self):
        """Move selected conversations to the trash, or restore them."""
        rows = self.picked()
        moved, working = 0, False
        try:
            for x in rows:
                if self.owner.at_work(x["id"]):
                    working = True
                    continue
                if (
                    not x["trash"]
                    and self.store.current == x["id"]
                    and self.owner.reset() is False
                ):
                    continue
                self.store.update(x["id"], trash=not x["trash"])
                moved += 1
        except OSError as e:
            QMessageBox.warning(self, tr("기록 저장 실패"), str(e))
        self.refresh()
        if working:
            self.tip.setText(tr("작업이 끝난 뒤 대화를 지울 수 있습니다."))
        elif moved:
            self.tip.setText(
                tr("대화 {0}개를 복원했습니다.", moved)
                if rows[0]["trash"]
                else tr(
                    "대화 {0}개를 휴지통으로 옮겼습니다. 휴지통에서 복원할 수 있습니다.",
                    moved,
                )
            )

    def wipe_items(self):
        self.wipe_rows([x for x in self.picked() if x["trash"]])

    def empty_trash(self):
        self.wipe_rows([x for x in self.store.rows() if x["trash"]])

    def wipe_rows(self, rows):
        if not rows:
            return
        what = (
            f"'{rows[0]['title']}'" if len(rows) == 1 else tr("대화 {0}개", len(rows))
        )
        if (
            QMessageBox.question(
                self,
                tr("영구 삭제"),
                tr("{0}을(를) 영구 삭제할까요?\n되돌릴 수 없습니다.", what),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return
        try:
            self.store.remove([x["id"] for x in rows])
        except OSError as e:
            QMessageBox.warning(self, tr("삭제 실패"), str(e))
        self.refresh()

    def export_item(self):
        x = self.row()
        if not x:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, tr("대화 내보내기"), "conversation.md", "Markdown (*.md)"
        )
        if not path:
            return
        try:
            out = ["# " + x["title"]]
            for m in self.store.read(x["id"]):
                out.extend(
                    [
                        "## "
                        + (
                            tr("나")
                            if m["role"] == "user"
                            else m.get("display", "Qwen4")
                        ),
                        m["content"],
                    ]
                )
            Path(path).write_text("\n\n".join(out) + "\n", "utf8")
            self.tip.setText(tr("Markdown 저장 완료"))
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, tr("저장 실패"), str(e))
