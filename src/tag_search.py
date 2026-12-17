"""Find tags in tag collections (JSON files as they are) and put them in the prompt.

A collection is {"title", "categories", "sections": [{"name", "category",
"rows": [{"tag", "desc", "desc2", "img"}]}]}. "tag" is the name people read,
"desc" the prompt that goes in, "desc2" a second prompt, "img" a data URL."""

import json
import os
import re
import shutil
from pathlib import Path

from urllib.parse import quote

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPoint, QSettings, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

import tagdex
import obsidian_tags
from interface import Combo, btn, label
from lang import tr

MOST = 300  # Results shown at once; scrolling down shows more.
BIG = 800  # Places with more tags than this get an A-Z / ㄱ-ㅎ index.
INITIALS = "ㄱㄱㄴㄷㄷㄹㅁㅂㅂㅅㅅㅇㅈㅈㅊㅋㅌㅍㅎ"  # Double consonants go with the plain one.
FAVORITES = "tagFavorites"


def initial(tag):
    """The index letter of a tag: A-Z, ㄱ-ㅎ, or # for the rest."""
    c = tag.strip()[:1].upper()
    if "A" <= c <= "Z":
        return c
    if "가" <= c <= "힣":
        return INITIALS[(ord(c) - 0xAC00) // 588]
    return "#"


def index_order(letter):
    return (letter == "#", not ("A" <= letter <= "Z"), letter)
ICON = 72
PICKED = 44  # Pictures in the picked panel.
_books = {}  # path -> (mtime, book), so opening again is instant.


def read_book(path):
    """One collection: its name and rows. Raises ValueError if it is not one."""
    path = Path(path)
    stamp = path.stat().st_mtime
    if path in _books and _books[path][0] == stamp:
        return _books[path][1]
    try:
        data = json.loads(path.read_text("utf-8-sig"))
    except (OSError, ValueError) as e:
        raise ValueError(tr("태그 파일을 읽지 못했습니다: {0}", path.name)) from e
    sections = data.get("sections") if isinstance(data, dict) else None
    if not isinstance(sections, list):
        raise ValueError(tr("태그 파일 형식이 아닙니다: {0}", path.name))
    rows, places = [], []
    for si, s in enumerate(sections):
        if not isinstance(s, dict) or not isinstance(s.get("rows"), list):
            continue
        name = str(s.get("name") or "")
        category = str(s.get("category") or tr("기타"))
        places.append((category, name))
        for ri, r in enumerate(s["rows"]):
            if not isinstance(r, dict) or not str(r.get("tag") or "").strip():
                continue
            row = dict(
                file=path,
                si=si,
                ri=ri,
                tag=str(r["tag"]).strip(),
                desc=str(r.get("desc") or "").strip(),
                desc2=str(r.get("desc2") or "").strip(),
                img=r.get("img") if isinstance(r.get("img"), str) else "",
                section=name,
                category=category,
                book=path.stem,
            )
            row["initial"] = initial(row["tag"])
            if r.get("literal") is True:  # The prompt goes in whole, commas and all.
                row["literal"] = True
            for k in ("heading", "note"):  # The note a row came from, if any.
                if isinstance(r.get(k), str) and r[k].strip():
                    row[k] = r[k].strip()
            extra = r.get("keywords")  # Optional search words, such as other names.
            row["words"] = " ".join(
                [row["tag"], row["desc"], row["desc2"], name, category]
                + ([extra] if isinstance(extra, str) else [])
                + [row.get("heading", ""), row.get("note", "")]
            ).lower().replace("_", " ")
            rows.append(row)
    named = [str(c) for c in data.get("categories") or [] if isinstance(c, str)]
    source = data.get("source") if isinstance(data.get("source"), str) else ""
    book = dict(name=path.stem, path=path, rows=rows, places=places, categories=named, source=source)
    _books[path] = (stamp, book)
    return book


# Changing collections. Everything else in the file stays as it was.


def load_raw(path):
    data = json.loads(Path(path).read_text("utf-8-sig"))
    if not isinstance(data, dict) or not isinstance(data.get("sections"), list):
        raise ValueError(tr("태그 파일 형식이 아닙니다: {0}", Path(path).name))
    return data


def save_raw(path, data):
    path = Path(path)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf8")
    os.replace(temp, path)
    _books.pop(path, None)


def new_book(folder, name):
    """An empty collection. Returns its path."""
    name = name.strip()
    if not name or re.search(r'[<>:"/\\|?*]', name) or name.startswith("."):
        raise ValueError(tr('이름에 < > : " / \\ | ? * 는 쓸 수 없습니다.'))
    path = Path(folder) / f"{name}.json"
    if path.exists():
        raise ValueError(tr("같은 이름의 태그 파일이 이미 있습니다."))
    Path(folder).mkdir(parents=True, exist_ok=True)
    save_raw(path, {"title": name, "categories": [], "sections": []})
    return path


def place(data, category, section):
    """The index of the section, made if it is new."""
    category = category.strip() or tr("기타")
    section = section.strip() or category
    if category not in data.setdefault("categories", []):
        data["categories"].append(category)
    for i, s in enumerate(data["sections"]):
        if isinstance(s, dict) and s.get("category") == category and s.get("name") == section:
            s.setdefault("rows", [])
            return i
    data["sections"].append({"name": section, "category": category, "rows": []})
    return len(data["sections"]) - 1


def find_raw(data, row):
    """The row as it is in the file, or an error if the file changed meanwhile."""
    try:
        raw = data["sections"][row["si"]]["rows"][row["ri"]]
        if str(raw.get("tag", "")).strip() == row["tag"]:
            return raw
    except (IndexError, KeyError, TypeError, AttributeError):
        pass
    raise ValueError(tr("태그 파일이 그사이 바뀌었습니다. 창을 다시 열어 주세요."))


def save_row(path, values, category, section, old=None):
    """Add a row, or change the one that was read before (old)."""
    data = load_raw(path)
    si = place(data, category, section)
    fields = {k: values.get(k, "") for k in ("tag", "desc", "desc2", "img")}
    if old is None:
        data["sections"][si]["rows"].append(dict(fields, isSplit=False))
    else:
        raw = find_raw(data, old)
        raw.update(fields)  # Keys it had of its own, like isSplit, stay.
        if old["si"] != si:
            data["sections"][old["si"]]["rows"].remove(raw)
            data["sections"][si]["rows"].append(raw)
    save_raw(path, data)


def delete_row(path, row):
    data = load_raw(path)
    raw = find_raw(data, row)
    data["sections"][row["si"]]["rows"].remove(raw)
    save_raw(path, data)


def image_data(source, most=256):
    """A small picture as a data URL, the way the collections keep them."""
    img = source if isinstance(source, QImage) else QImage(str(source))
    if img.isNull():
        raise ValueError(tr("이미지 파일을 열 수 없습니다."))
    if max(img.width(), img.height()) > most:
        img = img.scaled(most, most, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.WriteOnly)
    kind = "webp" if img.save(buf, "WEBP", 82) else None
    if kind is None:
        buf.close()
        data = QByteArray()
        buf = QBuffer(data)
        buf.open(QIODevice.WriteOnly)
        img.save(buf, "PNG")
        kind = "png"
    return f"data:image/{kind};base64," + bytes(data.toBase64()).decode()


def books(folder):
    """Every collection in the folder, and the problems with the others."""
    found, problems = [], []
    for p in sorted(Path(folder).glob("*.json")) if Path(folder).is_dir() else []:
        try:
            found.append(read_book(p))
        except (OSError, ValueError) as e:
            problems.append(str(e))
    obsidian_tags.extend(folder, found, problems, initial)
    tagdex.extend(folder, found, problems, initial)
    return found, problems


def find(rows, text, most=MOST):
    """Rows with every word of the text, the tag itself first."""
    words = text.lower().replace("_", " ").split()
    if not words:
        return rows[:most], len(rows)
    hits = [r for r in rows if all(w in r["words"] for w in words)]
    key = " ".join(words)
    hits.sort(key=lambda r: (not r["tag"].lower().replace("_", " ").startswith(key),))
    return hits[:most], len(hits)


def prompt_tags(text):
    return [t.strip() for t in text.split(",") if t.strip()]


def prompt_of(r, second=False):
    """What goes in the prompt: the row's prompt, or its name if it has none."""
    text = (r["desc2"] if second else r["desc"]).strip()
    if r.get("obsidian") or r.get("literal"):
        return text
    return text if re.search("[A-Za-z]", text) else r["tag"]


def holds(text_tags, prompt):
    """Whether every tag of the prompt is already in the text (lowered tags)."""
    parts = [t.lower() for t in prompt_tags(prompt)]
    return bool(parts) and all(t in text_tags for t in parts)


def take_out(text, prompt, keep=()):
    """Take the prompt's tags out of the text, but not those in keep."""
    kept = {t.lower() for t in keep}
    gone = {t.lower() for t in prompt_tags(prompt)} - kept
    return ", ".join(t for t in prompt_tags(text) if t.lower() not in gone)


def literal_span(text, prompt):
    # Avoid matching "art, sea" inside unrelated tags such as "cart, seal".
    stop = len(text)
    while (start := text.rfind(prompt, 0, stop)) >= 0:
        end = start + len(prompt)
        left, right = text[:start].rstrip(), text[end:].lstrip()
        if (not left or left.endswith(",")) and (not right or right.startswith(",") or prompt.endswith(",")):
            return left, right
        stop = start
    return None


def remove_prompt(text, prompt, keep, literal):
    if literal:
        span = literal_span(text, prompt)
        if not span:
            return text
        left, right = span
        left = left.removesuffix(",").rstrip()
        right = right.removeprefix(",").lstrip()
        return ", ".join(x for x in (left, right) if x)
    return take_out(text, prompt, keep)


def toggle(text, prompt):
    """Add the prompt's tags to a comma separated prompt, or take them out
    if they are all there. Tags already in it are not added twice."""
    tags = prompt_tags(text)
    have = {t.lower() for t in tags}
    parts = prompt_tags(prompt)
    if holds(have, prompt):
        gone = {t.lower() for t in parts}
        return ", ".join(t for t in tags if t.lower() not in gone), False
    seen, more = set(have), []
    for t in parts:
        if t.lower() not in seen:
            seen.add(t.lower())
            more.append(t)
    body = text.rstrip().rstrip(",").rstrip()
    return (body + ", " if body and more else body) + ", ".join(more), True


def picture(data, size=ICON):
    pix = QPixmap(size, size)
    pix.fill(QColor("#2a2f3a"))
    if isinstance(data, Path):
        from PySide6.QtGui import QImageReader
        reader = QImageReader(str(data))
        reader.setAutoTransform(True)
        bounds = reader.size()
        if bounds.isValid():
            reader.setScaledSize(bounds.scaled(size, size, Qt.KeepAspectRatio))
        img = reader.read()
        if not img.isNull():
            return QPixmap.fromImage(img.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        return pix
    m = re.match(r"data:image/[\w+.-]+;base64,", data or "")
    if m:
        img = QImage.fromData(QByteArray.fromBase64(data[m.end():].encode()))
        if not img.isNull():
            return QPixmap.fromImage(
                img.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            )
    return pix


class TagEditor(QDialog):
    """Add tags one after another, or change one, in a collection."""

    def __init__(self, parent, found, row=None, where=None):
        super().__init__(parent)
        self.found = {str(b["path"]): b for b in found}
        self.row = row
        self.img = row["img"] if row else ""
        self.saved = 0
        self.setWindowTitle(tr("태그 고치기") if row else tr("태그 추가"))
        self.setMinimumWidth(640)
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 14)
        v.setSpacing(10)
        form = QFormLayout()
        form.setSpacing(8)
        self.book = Combo()
        for b in found:
            self.book.addItem(b["name"], str(b["path"]))
        self.category = Combo()
        self.category.setEditable(True)
        self.section = Combo()
        self.section.setEditable(True)
        for box in (self.category, self.section):
            box.setInsertPolicy(QComboBox.NoInsert)
            box.lineEdit().setPlaceholderText(tr("새 이름을 써도 됩니다"))
        self.tag = QLineEdit()
        self.tag.setPlaceholderText(tr("예: 옅은 미소"))
        self.desc = QLineEdit()
        self.desc.setPlaceholderText(tr("예: light smile, closed mouth"))
        self.desc2 = QLineEdit()
        self.desc2.setPlaceholderText(tr("다른 버전 프롬프트 (없어도 됩니다)"))
        form.addRow(tr("태그 파일"), self.book)
        form.addRow(tr("카테고리"), self.category)
        form.addRow(tr("섹션"), self.section)
        form.addRow(tr("이름"), self.tag)
        form.addRow(tr("프롬프트"), self.desc)
        form.addRow(tr("프롬프트 2"), self.desc2)
        pics = QHBoxLayout()
        self.picture = label("")
        self.picture.setFixedSize(ICON, ICON)
        pics.addWidget(self.picture)
        pics.addWidget(btn(tr("그림 고르기"), self.pick_picture, "image", "soft"))
        self.fromStudio = btn(tr("스튜디오 이미지…"), self.picture_from_studio, kind="soft")
        self.fromStudio.setToolTip(tr("이미지 스튜디오에서 만든 이미지 중에서 고릅니다."))
        pics.addWidget(self.fromStudio)
        self.dropPicture = btn(tr("그림 빼기"), self.clear_picture, kind="soft")
        pics.addWidget(self.dropPicture)
        pics.addStretch()
        form.addRow(tr("예시 그림"), pics)
        v.addLayout(form)
        self.warn = label("", "notice")
        self.warn.setWordWrap(True)
        self.warn.hide()
        v.addWidget(self.warn)
        buttons = QHBoxLayout()
        self.note = label("")
        buttons.addWidget(self.note, 1)
        buttons.addWidget(btn(tr("닫기"), self.reject, kind="soft"))
        if row is None:
            self.again = btn(tr("저장하고 계속 추가"), lambda: self.save(True), "plus", "soft")
            buttons.addWidget(self.again)
        self.ok = btn(tr("저장"), self.save, kind="primary", color="#231914")
        buttons.addWidget(self.ok)
        v.addLayout(buttons)
        for x in self.findChildren(QPushButton):
            x.setAutoDefault(False)
        self.ok.setDefault(True)
        self.book.currentIndexChanged.connect(lambda _: self.fill_categories())
        self.category.currentTextChanged.connect(lambda _: self.fill_sections())

        where = dict(where or {})
        if row:
            where = dict(book=row["book"], category=row["category"], section=row["section"])
            self.book.setCurrentIndex(max(0, self.book.findData(str(row["file"]))))
            self.book.setEnabled(False)  # Moving between files: copy, then delete.
            self.tag.setText(row["tag"])
            self.desc.setText(row["desc"])
            self.desc2.setText(row["desc2"])
        elif where.get("book"):
            self.book.setCurrentIndex(max(0, self.book.findText(where["book"])))
        self.fill_categories()
        if where.get("category"):
            self.category.setCurrentText(where["category"])
        self.fill_sections()
        if where.get("section"):
            self.section.setCurrentText(where["section"])
        self.show_picture()
        self.tag.setFocus()

    def current(self):
        return self.found.get(self.book.currentData())

    def fill_categories(self):
        b = self.current()
        kept = self.category.currentText()
        names = list(b["categories"]) if b else []
        for c, _ in b["places"] if b else []:
            if c not in names:
                names.append(c)
        self.category.blockSignals(True)
        self.category.clear()
        self.category.addItems(names)
        self.category.setCurrentText(kept if kept in names else (names[0] if names else ""))
        self.category.blockSignals(False)
        self.fill_sections()

    def fill_sections(self):
        b = self.current()
        kept = self.section.currentText()
        category = self.category.currentText().strip()
        names = []
        for c, s in b["places"] if b else []:
            if c == category and s not in names:
                names.append(s)
        self.section.clear()
        self.section.addItems(names)
        self.section.setCurrentText(kept if kept in names else (names[0] if names else ""))

    def show_picture(self):
        self.picture.setPixmap(picture(self.img, ICON))
        self.dropPicture.setVisible(bool(self.img))

    def pick_picture(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("예시 그림"), "", tr("이미지 (*.png *.jpg *.jpeg *.webp *.bmp)")
        )
        if path:
            self.take_picture(path)

    def picture_from_studio(self):
        from image_picker import pick_image, recent_images

        w = self.parent().w
        if not recent_images(w):
            self.tell(tr("먼저 이미지를 만들거나 최근 이미지에서 고르세요."))
            return
        path = pick_image(self, w, tr("예시 그림으로 쓸 이미지"))
        if path:
            self.take_picture(path)

    def take_picture(self, source):
        try:
            self.img = image_data(source)
        except ValueError as e:
            self.tell(str(e))
            return
        self.show_picture()

    def clear_picture(self):
        self.img = ""
        self.show_picture()

    def tell(self, text):
        self.warn.setText(text)
        self.warn.setVisible(bool(text))

    def save(self, again=False):
        tag = self.tag.text().strip()
        if not self.current():
            self.tell(tr("먼저 '새 태그 파일'로 태그 파일을 만드세요."))
            return
        if not tag:
            self.tell(tr("이름을 입력하세요."))
            self.tag.setFocus()
            return
        if not self.category.currentText().strip():
            self.tell(tr("카테고리를 고르거나 새로 쓰세요."))
            self.category.setFocus()
            return
        path = Path(self.book.currentData())
        same = [
            r for r in self.current()["rows"]
            if r["tag"].lower() == tag.lower() and (self.row is None or r is not self.row)
            and r["category"] == self.category.currentText().strip()
        ]
        if same and self.row is None:
            self.tell(tr("이 카테고리에 같은 이름이 이미 있습니다."))
            return
        values = dict(
            tag=tag, desc=self.desc.text().strip(), desc2=self.desc2.text().strip(), img=self.img
        )
        try:
            save_row(path, values, self.category.currentText(), self.section.currentText(), self.row)
            self.found[str(path)] = read_book(path)
        except (OSError, ValueError) as e:
            self.tell(str(e))
            return
        self.saved += 1
        self.tell("")
        if not again:
            self.accept()
            return
        self.note.setText(tr("저장했습니다 · {0}", tag))
        for box in (self.tag, self.desc, self.desc2):
            box.clear()
        self.img = ""
        self.show_picture()
        self.fill_categories()
        self.tag.setFocus()


class TagSearch(QDialog):
    def __init__(self, w):
        super().__init__(w)
        self.w = w
        self.folder = w.extras.loras.parent / "tags"
        self.rows = []
        self.icons = {}
        self.setWindowTitle(tr("태그 찾기"))
        self.setAcceptDrops(True)
        room = w.screen().availableGeometry()
        self.resize(min(1000, room.width() - 60), min(680, room.height() - 80))
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 14)
        v.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(label(tr("태그 찾기"), "title"))
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("이름이나 프롬프트로 찾기 (예: 웃음, smile)"))
        self.search.setClearButtonEnabled(True)
        top.addWidget(self.search, 1)
        self.order = Combo()
        self.order.addItem(tr("파일 순서"), "file")
        self.order.addItem(tr("이름순"), "name")
        self.order.setToolTip(tr("보여 주는 순서"))
        self.order.currentIndexChanged.connect(lambda _: self.show_rows())
        top.addWidget(self.order)
        more = btn(tr("태그 파일"), lambda: None, "folder", "soft")
        menu = QMenu(more)
        menu.addAction(tr("새 태그 파일 만들기…"), self.create)
        menu.addAction(tr("JSON 태그 파일 가져오기…"), self.add)
        menu.addAction(tr("폴더 열기"), self.open_folder)
        menu.addAction(tr("태그 새로고침 · 옵시디언 및 로컬 DB"), lambda: self.reload(self.where()))
        more.setMenu(menu)
        top.addWidget(more)
        self.addTag = btn(tr("태그 추가"), self.add_tag, "plus", "soft")
        self.addTag.setToolTip(tr("고른 파일과 카테고리에 새 태그를 하나씩 넣습니다."))
        top.addWidget(self.addTag)
        v.addLayout(top)

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.tree.currentItemChanged.connect(lambda *_: self.show_rows())
        split.addWidget(self.tree)
        self.list = QListWidget()
        self.list.setIconSize(QSize(ICON, ICON))
        self.list.setSpacing(2)
        self.list.setWordWrap(True)
        self.list.setUniformItemSizes(False)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.itemClicked.connect(self.use)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.row_menu)
        self.list.verticalScrollBar().valueChanged.connect(lambda _: (self.load_icons(), self.more()))
        self.list.verticalScrollBar().rangeChanged.connect(lambda *_: self.load_icons())
        self.list.viewport().installEventFilter(self)
        split.addWidget(self.list)
        # What is picked, to see at a glance and take out again.
        side = QWidget()
        s = QVBoxLayout(side)
        s.setContentsMargins(6, 0, 0, 0)
        s.setSpacing(6)
        head = QHBoxLayout()
        self.pickedTitle = label("", "cardtitle")
        head.addWidget(self.pickedTitle, 1)
        self.clearPicked = btn(tr("모두 해제"), self.unpick_all, kind="tiny")
        head.addWidget(self.clearPicked)
        s.addLayout(head)
        self.pickedList = QListWidget()
        self.pickedList.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.pickedList.setSelectionMode(QListWidget.NoSelection)
        self.pickedList.setFocusPolicy(Qt.NoFocus)
        self.pickedList.viewport().installEventFilter(self)
        s.addWidget(self.pickedList, 1)
        self.pickedEmpty = label(tr("태그를 누르면 여기에 모입니다."))
        self.pickedEmpty.setWordWrap(True)
        s.addWidget(self.pickedEmpty)
        s.addStretch()
        split.addWidget(side)
        split.setSizes([230, 560, 230])
        self.picked = {}  # key -> name and prompt, in the order picked.
        self.hits, self.shown = [], 0
        self.favorites = set(QSettings("kuma-harness", "Desktop").value(FAVORITES, []) or [])
        v.addWidget(split, 1)
        self.empty = label(
            tr("아직 태그 파일이 없습니다. '태그 파일'에서 새로 만들거나 JSON 태그 모음을 가져오세요. 이 창에 끌어 놓아도 됩니다.")
        )
        self.empty.setWordWrap(True)
        v.addWidget(self.empty)
        bottom = QHBoxLayout()
        self.note = label("")
        self.note.setWordWrap(True)
        bottom.addWidget(self.note, 1)
        bottom.addWidget(label(tr("누르면 설명에 넣고, 다시 누르면 뺍니다. 오른쪽 클릭으로 즐겨찾기·고치기·삭제")))
        v.addLayout(bottom)
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        self.syncTimer = QTimer(self, singleShot=True, interval=250)
        self.syncTimer.timeout.connect(self.sync)
        w.input.textChanged.connect(lambda: self.isVisible() and self.syncTimer.start())
        self.timer = QTimer(self, singleShot=True, interval=180)
        self.timer.timeout.connect(self.show_rows)
        self.search.textChanged.connect(lambda _: self.timer.start())
        self.reload()
        self.show_picked()

    # Collections

    def reload(self, select=None):
        """Read the files again. select: a book name, or a tree place to keep."""
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            found, problems = books(self.folder)
        finally:
            QApplication.restoreOverrideCursor()
        self.icons.clear()
        self.found = [b for b in found if not b.get("readonly")]
        self.database = next((b for b in found if b.get("name") == tagdex.TAGS and b.get("readonly")), None)
        self.sources = {b["name"]: b.get("source", "") for b in found}
        self.rows = [r for b in found for r in b["rows"] if not r.get("duplicate")]
        self.tree.blockSignals(True)
        self.tree.clear()
        everything = QTreeWidgetItem([tr("전체 ({0})", len(self.rows))])
        everything.setData(0, Qt.UserRole, {})
        self.tree.addTopLevelItem(everything)
        pick = everything
        self.favorite_rows = [r for b in found for r in b["rows"] if self.fav_key(r) in self.favorites] if self.favorites else []
        loved = len(self.favorite_rows)
        if loved:
            star = QTreeWidgetItem([tr("★ 즐겨찾기 ({0})", loved)])
            star.setData(0, Qt.UserRole, dict(favorite=True))
            self.tree.addTopLevelItem(star)
            if select == dict(favorite=True):
                pick = star
        for b in found:
            top = QTreeWidgetItem([f"{b['name']} ({len(b['rows'])})"])
            top.setData(0, Qt.UserRole, dict(book=b["name"]))
            self.tree.addTopLevelItem(top)
            if select in (b["name"], dict(book=b["name"])):
                pick = top
            groups, letters = {}, {}
            for r in b["rows"]:
                groups.setdefault(r["category"], {}).setdefault(r["section"], 0)
                groups[r["category"]][r["section"]] += 1
                place = letters.setdefault((r["category"], r["section"]), {})
                place[r["initial"]] = place.get(r["initial"], 0) + 1

            def index(parent, where, counts):
                """A-Z / ㄱ-ㅎ under a place too big to scroll through."""
                nonlocal pick
                if sum(counts.values()) <= BIG or len(counts) < 2:
                    return
                for letter in sorted(counts, key=index_order):
                    x = QTreeWidgetItem([f"{letter} ({counts[letter]})"])
                    x.setData(0, Qt.UserRole, dict(where, initial=letter))
                    parent.addChild(x)
                    if select == x.data(0, Qt.UserRole):
                        pick = x

            for category, sections in groups.items():
                c = QTreeWidgetItem([f"{category} ({sum(sections.values())})"])
                c.setData(0, Qt.UserRole, dict(book=b["name"], category=category))
                top.addChild(c)
                if select == c.data(0, Qt.UserRole):
                    pick = c
                for name, n in sections.items():
                    if name and name != category:
                        s = QTreeWidgetItem([f"{name} ({n})"])
                        s.setData(
                            0, Qt.UserRole,
                            dict(book=b["name"], category=category, section=name),
                        )
                        c.addChild(s)
                        if select == s.data(0, Qt.UserRole):
                            pick = s
                        index(s, s.data(0, Qt.UserRole), letters[(category, name)])
                    elif len(sections) == 1:
                        index(c, c.data(0, Qt.UserRole), letters[(category, name)])
        self.tree.setCurrentItem(pick)
        parent = pick.parent()
        while parent:
            parent.setExpanded(True)
            parent = parent.parent()
        self.tree.blockSignals(False)
        has = bool(found)
        self.empty.setVisible(not has)
        self.tree.setVisible(has)
        self.list.setVisible(has)
        self.show_rows()
        if problems:
            self.note.setText(" · ".join(problems))

    def where(self):
        item = self.tree.currentItem()
        return dict(item.data(0, Qt.UserRole) or {}) if item else {}

    def create(self):
        name, ok = QInputDialog.getText(self, tr("새 태그 파일"), tr("파일 이름"))
        if not ok or not name.strip():
            return None
        try:
            path = new_book(self.folder, name)
        except (OSError, ValueError) as e:
            self.note.setText(str(e))
            return None
        self.reload(path.stem)
        self.note.setText(tr("만들었습니다. '태그 추가'로 태그를 넣으세요."))
        return path

    def add_tag(self):
        if not self.found and not self.create():
            return
        editor = TagEditor(self, self.found, where=self.where())
        editor.exec()
        if editor.saved:
            self.after_edit(tr("{0}개를 저장했습니다.", editor.saved))

    def row_menu(self, at):
        item = self.list.itemAt(at)
        if item is None:
            return
        menu = QMenu(self.list)
        r = item.data(Qt.UserRole)
        loved = self.fav_key(r) in self.favorites
        menu.addAction(tr("즐겨찾기에서 빼기") if loved else tr("즐겨찾기에 넣기"), lambda: self.love(r))
        if r.get("obsidian") or r.get("note"):
            menu.addAction(tr("원문과 이미지 보기"), lambda: self.preview_note(r))
            if r["desc"]:
                menu.addAction(tr("프롬프트 복사"), lambda: QApplication.clipboard().setText(r["desc"]))
        if r.get("obsidian"):
            menu.addAction(tr("원본 폴더 열기"), lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(r["file"].parent))))
        if "danbooru" in self.sources.get(r["book"], "").lower():
            menu.addAction(tr("단부루 위키 열기"), lambda: self.wiki(r))
        if item.data(Qt.UserRole)["desc2"]:
            menu.addAction(tr("프롬프트 2 넣기"), lambda: self.use(item, True))
        if not r.get("readonly"):
            menu.addAction(tr("고치기…"), lambda: self.edit_row(item))
            menu.addAction(tr("삭제"), lambda: self.delete(item))
        menu.exec(self.list.viewport().mapToGlobal(at))

    def preview_note(self, row):
        from PySide6.QtWidgets import QPlainTextEdit
        dialog = QDialog(self)
        dialog.setWindowTitle(row["tag"])
        layout = QVBoxLayout(dialog)
        if row["img"]:
            view = QLabel()
            view.setAlignment(Qt.AlignCenter)
            side = min(640, self.screen().availableGeometry().height() // 2)
            view.setPixmap(picture(row["img"], side))
            layout.addWidget(view)
        info = QPlainTextEdit()
        info.setReadOnly(True)
        note = row.get("original", row.get("note", ""))
        place = str(row["file"]) if row.get("obsidian") else ""
        info.setPlainText("\n\n".join(x for x in (row.get("heading", ""), note, place) if x))
        layout.addWidget(info)
        if row["desc"]:
            layout.addWidget(btn(tr("프롬프트 복사"), lambda: QApplication.clipboard().setText(row["desc"]), kind="soft"))
        dialog.resize(640, min(860, self.screen().availableGeometry().height()-100))
        dialog.exec()
        dialog.deleteLater()

    @staticmethod
    def fav_key(r):
        if r.get("obsidian"):
            import hashlib
            raw = str(r["img"] or r["file"]) + "\n" + r["original"]
            return r["book"] + "\t" + hashlib.sha256(raw.encode()).hexdigest()
        if r.get("readonly"):
            return f"{r['book']}\t{r['desc']}"
        return f"{r['book']}\t{r['tag']}"

    def love(self, r):
        """Put a tag in the favourites, or take it out again."""
        key = self.fav_key(r)
        if key in self.favorites:
            self.favorites.discard(key)
            text = tr("즐겨찾기에서 뺐습니다 · {0}", r["tag"])
        else:
            self.favorites.add(key)
            text = tr("즐겨찾기에 넣었습니다 · {0}", r["tag"])
        QSettings("kuma-harness", "Desktop").setValue(FAVORITES, sorted(self.favorites))
        bar = self.list.verticalScrollBar().value()
        self.reload(self.where())
        self.list.verticalScrollBar().setValue(bar)
        self.note.setText(text)

    def wiki(self, r):
        name = prompt_tags(prompt_of(r))[:1] or [r["tag"]]
        url = "https://danbooru.donmai.us/wiki_pages/" + quote(name[0].strip().replace(" ", "_"))
        QDesktopServices.openUrl(QUrl(url))

    def edit_row(self, item):
        editor = TagEditor(self, self.found, row=item.data(Qt.UserRole))
        if editor.exec() and editor.saved:
            self.after_edit(tr("저장했습니다 · {0}", editor.tag.text().strip()))

    def delete(self, item):
        r = item.data(Qt.UserRole)
        if (
            QMessageBox.question(
                self, tr("태그 찾기"), tr("'{0}' 태그를 {1}에서 지울까요?", r["tag"], r["book"]),
                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel,
            )
            != QMessageBox.Yes
        ):
            return
        try:
            delete_row(r["file"], r)
        except (OSError, ValueError) as e:
            self.note.setText(str(e))
            return
        self.after_edit(tr("지웠습니다 · {0}", r["tag"]))

    def after_edit(self, text):
        self.icons = {}  # Rows may have moved within the files.
        where = self.where()
        bar = self.list.verticalScrollBar().value()
        self.reload(where)
        self.list.verticalScrollBar().setValue(bar)
        self.note.setText(text)

    def add(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, tr("태그 파일 선택"), "", tr("태그 모음 (*.json)")
        )
        self.take([Path(p) for p in paths])

    def take(self, paths):
        """Copy collections in as they are. Returns how many were added."""
        added, last, problems = 0, None, []
        for path in paths:
            try:
                book = read_book(path)  # Only real collections come in.
                self.folder.mkdir(parents=True, exist_ok=True)
                target = self.folder / path.name
                if path.resolve() != target.resolve():
                    shutil.copyfile(path, target)
                added += 1
                last = book["name"]
            except (OSError, ValueError) as e:
                problems.append(str(e))
        self.reload(last)
        text = tr("{0}개를 추가했습니다.", added) if added else ""
        self.note.setText(" ".join([text] + problems).strip())
        return added

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.take(
            [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
        )
        event.acceptProposedAction()

    def open_folder(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder)))

    # Results

    def scope(self):
        item = self.tree.currentItem()
        where = item.data(0, Qt.UserRole) if item else {}
        where = dict(where or {})
        if where.pop("favorite", False):
            return self.favorite_rows
        if not where:
            return self.rows
        rows = self.database["rows"] if self.database and where.get("book") == tagdex.TAGS else self.rows
        return [r for r in rows if all(r.get(k) == v for k, v in where.items())]

    def show_rows(self):
        rows = self.scope()
        if self.order.currentData() == "name":
            rows = sorted(rows, key=lambda r: (index_order(r["initial"]), r["tag"].lower()))
        self.hits = find(rows, self.search.text(), most=len(rows))[0]
        self.shown = 0
        self.list.clear()
        self.more(force=True)

    def more(self, force=False):
        """The next page of results, once the list is scrolled near its end."""
        bar = self.list.verticalScrollBar()
        if self.shown >= len(self.hits) or not (force or bar.value() >= bar.maximum() - 4 * ICON):
            return
        used = {t.lower() for t in prompt_tags(self.w.input.toPlainText())}
        for r in self.hits[self.shown:self.shown + MOST]:
            item = QListWidgetItem(self.blank(), self.caption(r, holds(used, prompt_of(r)), self.fav_key(r) in self.favorites))
            item.setData(Qt.UserRole, r)
            tip = "\n".join(x for x in (r["tag"], r["desc"], r["desc2"]) if x)
            if r.get("obsidian") or r.get("note"):
                tip = (r.get("heading", "") + "\n" + r.get("original", r.get("note", ""))).strip()[:900]
            item.setToolTip(f"{tip}\n· {r['category']} / {r['section']}")
            item.setForeground(QColor("#ffb36b") if holds(used, prompt_of(r)) else QColor("#e8e9ed"))
            self.list.addItem(item)
        self.shown = min(len(self.hits), self.shown + MOST)
        total = len(self.hits)
        if total > self.shown:
            self.note.setText(tr("태그 {0}개 중 {1}개 · 내리면 더 보입니다", total, self.shown))
        else:
            self.note.setText(tr("태그 {0}개", total) if total else tr("찾은 태그가 없습니다."))
        QTimer.singleShot(0, self.load_icons)
        QTimer.singleShot(80, self.load_icons)  # Once the list has laid its rows out.

    @staticmethod
    def caption(r, used, loved=False):
        head = ("✓ " if used else "") + ("★ " if loved else "") + r["tag"]
        text = prompt_of(r)
        if text == r["tag"]:  # No prompt: show the description, if any.
            text = r["desc"] if r["desc"] != r["tag"] else ""
        if not text:
            return head
        if r.get("obsidian") or r.get("literal"):
            text = " ".join(text.split())
        return head + "\n" + (text if len(text) <= 90 else text[:88].rstrip(", ") + "…")

    def blank(self):
        if "blank" not in self.icons:
            self.icons["blank"] = QIcon(picture("", ICON))
        return self.icons["blank"]

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(80, self.load_icons)

    def eventFilter(self, watched, event):
        if watched is self.list.viewport() and event.type() == event.Type.Resize:
            QTimer.singleShot(0, self.load_icons)  # More rows may show now.
        picked = getattr(self, "pickedList", None)
        if picked is not None and watched is picked.viewport() and event.type() == event.Type.Resize:
            self.fit_picked()
        return False

    def on_screen(self):
        """Rows on screen and a few around them."""
        view = self.list.viewport().rect()
        count = self.list.count()
        first = -1
        for y in range(0, 80, 4):  # The top line may fall between two rows.
            first = self.list.indexAt(QPoint(view.width() // 2, y)).row()
            if first >= 0:
                break
        if first < 0:
            first = 0
        i = max(0, first - 3)
        while i < count:
            rect = self.list.visualItemRect(self.list.item(i))
            if i > first and rect.top() > view.bottom() + 2 * ICON:
                break
            yield i
            i += 1

    def load_icons(self):
        """Pictures only for the rows on screen: the files hold thousands."""
        for i in list(self.on_screen()):
            item = self.list.item(i)
            r = item.data(Qt.UserRole)
            if not r["img"]:
                continue
            # By place in the file: item data comes back as a new copy each time,
            # so id() of it is soon reused by another row.
            key = (str(r["file"]), r["si"], r["ri"])
            if key not in self.icons:
                self.icons[key] = QIcon(picture(r["img"]))
            item.setIcon(self.icons[key])

    def mark(self, used):
        for i in range(self.list.count()):
            item = self.list.item(i)
            r = item.data(Qt.UserRole)
            on = holds(used, prompt_of(r))
            item.setText(self.caption(r, on, self.fav_key(r) in self.favorites))
            item.setForeground(QColor("#ffb36b") if on else QColor("#e8e9ed"))

    @staticmethod
    def key(r, second=False):
        return (str(r["file"]), r["si"], r["ri"], second)

    def others(self, key):
        """Tags still wanted by the other picked rows."""
        return [t for k, x in self.picked.items() if k != key for t in prompt_tags(x["prompt"])]

    def use(self, item, second=False):
        """Put the row's prompt in, or take it out if it is all there."""
        r = item.data(Qt.UserRole)
        if (r.get("obsidian") or r.get("literal")) and not r["desc"]:
            self.preview_note(r)
            return
        w = self.w
        if w.pages.currentIndex() != 1:
            w.mode(1)
        key, prompt = self.key(r, second), prompt_of(r, second)
        text = w.input.toPlainText()
        used = {t.lower() for t in prompt_tags(text)}
        shared = {t.lower() for t in self.others(key)}
        covered = all(t.lower() in shared for t in prompt_tags(prompt))
        # Picked: out again. In the prompt by hand: out. Else, or only through
        # other picked rows: in, and kept in the panel.
        added = key not in self.picked and (not holds(used, prompt) or covered)
        literal = bool(r.get("obsidian") or r.get("literal")) and ("," in prompt or "\n" in prompt)
        if literal:
            added = key not in self.picked and literal_span(text, prompt) is None
        if added:
            if literal:
                body = text.rstrip()
                separator = (" " if body.endswith(",") else ", ") if body else ""
                text = body + separator + prompt
            else:
                text = toggle(text, prompt)[0] if not holds(used, prompt) else text
            name = r["tag"] + (" · 2" if second else "")
            self.picked[key] = dict(name=name, prompt=prompt, img=r["img"])
            if literal:
                self.picked[key]["literal"] = True
        else:
            self.picked.pop(key, None)
            text = remove_prompt(text, prompt, self.others(key), literal)
        self.set_prompt(text)
        w.status.setText(
            tr("태그를 넣었습니다 · {0}", r["tag"]) if added else tr("태그를 뺐습니다 · {0}", r["tag"])
        )

    def set_prompt(self, text):
        self.w.input.setPlainText(text)
        self.syncTimer.stop()
        self.sync()

    def unpick(self, key):
        x = self.picked.pop(key, None)
        if x is None:
            return
        if self.w.pages.currentIndex() != 1:
            self.w.mode(1)
        self.set_prompt(remove_prompt(self.w.input.toPlainText(), x["prompt"], self.others(key), x.get("literal")))
        self.w.status.setText(tr("태그를 뺐습니다 · {0}", x["name"]))

    def unpick_all(self):
        if not self.picked:
            return
        if self.w.pages.currentIndex() != 1:
            self.w.mode(1)
        text = self.w.input.toPlainText()
        for x in self.picked.values():
            text = remove_prompt(text, x["prompt"], (), x.get("literal"))
        self.picked.clear()
        self.set_prompt(text)
        self.w.status.setText(tr("고른 태그를 모두 뺐습니다."))

    def sync(self):
        """Follow the prompt: marks in the list, and the picked ones still in it."""
        used = {t.lower() for t in prompt_tags(self.w.input.toPlainText())}
        self.mark(used)
        for key in [k for k, x in self.picked.items() if not holds(used, x["prompt"])]:
            del self.picked[key]  # Taken out by hand.
        self.show_picked()

    def small(self, key, data):
        """The row's picture at the size of the picked panel."""
        if ("small", key) not in self.icons:
            self.icons[("small", key)] = picture(data, PICKED)
        return self.icons[("small", key)]

    def show_picked(self):
        self.pickedList.clear()
        for key, x in self.picked.items():
            item = QListWidgetItem()
            item.setToolTip(x["prompt"])
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(4, 3, 3, 3)
            h.setSpacing(8)
            row.setMinimumHeight(PICKED + 6)
            pic = QLabel()
            pic.setFixedSize(PICKED, PICKED)
            pic.setPixmap(self.small(key, x.get("img", "")))
            h.addWidget(pic)
            name = label(x["name"], "")
            name.setObjectName("pickedName")
            name.setProperty("full", x["name"])
            name.setToolTip(x["prompt"])
            name.setMinimumWidth(1)
            h.addWidget(name, 1)
            drop = btn("×", lambda k=key: QTimer.singleShot(0, self, lambda: self.unpick(k)), kind="tiny")
            drop.setFixedSize(26, 26)
            drop.setStyleSheet("QPushButton{padding:0;font-size:15px}")
            drop.setToolTip(tr("빼기"))
            drop.setAccessibleName(tr("빼기 · {0}", x["name"]))
            h.addWidget(drop)
            item.setSizeHint(row.sizeHint())
            self.pickedList.addItem(item)
            self.pickedList.setItemWidget(item, row)
        self.fit_picked()
        n = len(self.picked)
        self.pickedTitle.setText(tr("선택한 태그 {0}개", n) if n else tr("선택한 태그"))
        self.clearPicked.setEnabled(bool(n))
        self.pickedList.setVisible(bool(n))
        self.pickedEmpty.setVisible(not n)


    def fit_picked(self):
        """Rows as wide as the panel, long names cut with ..., so × stays in view."""
        width = self.pickedList.viewport().width()
        for i in range(self.pickedList.count()):
            item = self.pickedList.item(i)
            row = self.pickedList.itemWidget(item)
            if row is None:
                continue
            item.setSizeHint(QSize(width, PICKED + 6))
            name = row.findChild(QLabel, "pickedName")
            room = width - PICKED - 26 - 4 - 3 - 2 * 8
            name.setText(
                name.fontMetrics().elidedText(name.property("full"), Qt.ElideRight, max(room, 10))
            )


def open_tags(w):
    """One window, kept open beside the studio."""
    dlg = getattr(w, "tagSearch", None)
    if dlg is None:
        dlg = w.tagSearch = TagSearch(w)
    else:
        dlg.show_rows()  # The prompt may have changed meanwhile.
        dlg.sync()
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()
    dlg.search.setFocus()
    return dlg
