"""Every image and video made here in one window: search, filter, favorites and comparing two."""

import json
import re
import struct
import time
from pathlib import Path

from PySide6.QtCore import QFile, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
)

from history_ui import read_json, write_json
from image_picker import thumb
from interface import Combo, btn, frame, icon, label
from lang import tr

SIZE = 148
FILMS = {".avi", ".mp4", ".webm"}
SIDE = (".txt", ".model", ".edit", ".more")
DAY = 86400


def film_note(path):
    """Where the description of a video is kept."""
    return Path(path).with_suffix(".json")


def save_film_note(path, **facts):
    """Best effort: a video without its description is still a video."""
    try:
        write_json(film_note(path), facts)
    except OSError:
        pass


def about_image(path):
    prompt, meta = path.with_suffix(".txt").read_text("utf8", "replace").rsplit("\nSeed ", 1)
    lines = meta.split("\n")
    size = " × ".join(re.findall(r"\d+", lines[1])) if len(lines) > 1 else ""
    name = path.with_suffix(".model")
    model = name.read_text("utf8", "replace").strip() if name.is_file() else ""
    return dict(prompt=prompt.strip(), seed=lines[0].strip(), size=size, model=model)


def about_film(path):
    facts = dict(prompt="", seed="", size="", model="")
    try:
        found = json.loads(film_note(path).read_text("utf8"))
        facts.update({k: str(found[k]) for k in facts if k in found})
    except (OSError, ValueError, TypeError):
        pass
    if not facts["model"]:
        parts = path.stem.split("_")
        facts["model"] = parts[0] if len(parts) >= 3 else ""
    return facts


def collect(out):
    """Everything made, newest first. Files without a description are listed too."""
    out, rows = Path(out), []
    pictures = [p for p in out.glob("*.png") if p.with_suffix(".txt").is_file()]
    films = [
        p for pattern in ("Videos/*", "Videos/Exports/*/*") for p in out.glob(pattern) if p.suffix.lower() in FILMS
    ]
    for path in [*pictures, *films]:
        try:
            if path.is_symlink() or not path.is_file():
                continue
            film = path.suffix.lower() in FILMS
            try:
                facts = about_film(path) if film else about_image(path)
            except ValueError:
                facts = dict(prompt="", seed="", size="", model="")
            rows.append(dict(facts, path=path, film=film, time=path.stat().st_mtime, key=path.relative_to(out).as_posix()))
        except OSError:
            continue
    return sorted(rows, key=lambda r: r["time"], reverse=True)


def matches(row, words="", kind="", model="", days=0, loved=None, now=None):
    text = f"{row['prompt']} {row['path'].name} {row['model']} {row['seed']}".casefold()
    return (
        all(x in text for x in words.casefold().split())
        and (not kind or row["film"] == (kind == "film"))
        and (not model or row["model"] == model)
        and (not days or row["time"] >= (now or time.time()) - days * DAY)
        and (loved is None or row["key"] in loved)
    )


def film_picture(path):
    from video import index_video
    from video_ui import read_frame

    if path.suffix.lower() != ".avi":
        return QPixmap()
    try:
        _, places, _ = index_video(path)
        found = read_frame(path, places[len(places) // 2])
        return found.scaled(SIZE, SIZE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    except (OSError, ValueError, IndexError, struct.error):
        return QPixmap()


class Fitted(QLabel):
    """A picture as large as the space allows."""

    def __init__(self, picture):
        super().__init__()
        self.picture = picture
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(120, 120)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self.picture.isNull():
            ratio = self.devicePixelRatioF()
            shown = self.picture.scaled(self.size() * ratio, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            shown.setDevicePixelRatio(ratio)
            self.setPixmap(shown)


class Compare(QDialog):
    """Two images next to each other, with what differs in how they were made."""

    def __init__(self, parent, rows):
        super().__init__(parent)
        self.setWindowTitle(tr("이미지 비교"))
        room = parent.screen().availableGeometry()
        self.resize(min(1180, room.width() - 60), min(760, room.height() - 80))
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        sides = QHBoxLayout()
        sides.setSpacing(12)
        v.addLayout(sides, 1)
        names = (("model", tr("모델")), ("seed", tr("시드")), ("size", tr("크기")))
        for row in rows:
            box, inner = frame("settings", 12, 8)
            inner.addWidget(Fitted(QPixmap(str(row["path"]))), 1)
            for key, name in names:
                same = rows[0][key] == rows[1][key]
                inner.addWidget(label(f"{name}  ·  {row[key] or '—'}", "muted" if same else "notice"))
            text = QPlainTextEdit(row["prompt"])
            text.setReadOnly(True)
            text.setObjectName("negative")
            text.setFixedHeight(96)
            text.setAccessibleName(tr("설명"))
            inner.addWidget(text)
            sides.addWidget(box, 1)
        foot = QHBoxLayout()
        foot.addWidget(label(tr("다른 항목은 주황색으로 표시합니다.")), 1)
        foot.addWidget(btn(tr("닫기"), self.accept, kind="soft"))
        v.addLayout(foot)


class MediaLibrary(QDialog):
    def __init__(self, w, kind=""):
        super().__init__(w)
        self.w = w
        self.store = Path(w.saved).with_name("favorites.json")
        try:
            found = read_json(self.store, [])
            self.loved = {x for x in found if isinstance(x, str)} if isinstance(found, list) else set()
        except (OSError, ValueError):
            self.loved = set()
        self.rows, self.shown = [], []
        self.setWindowTitle(tr("보관함"))
        room = w.screen().availableGeometry()
        self.resize(min(1120, room.width() - 60), min(740, room.height() - 80))
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 16, 20, 16)
        v.setSpacing(12)
        head = QHBoxLayout()
        head.addWidget(label(tr("보관함"), "title"))
        self.count = label("")
        head.addWidget(self.count)
        head.addStretch()
        v.addLayout(head)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText(tr("설명, 모델, 시드, 파일 이름 검색    ·    Ctrl + F"))
        self.search.setAccessibleName(tr("보관함 검색"))
        bar.addWidget(self.search, 1)
        self.kind = self.choice((tr("이미지와 영상"), ""), (tr("이미지"), "image"), (tr("영상"), "film"))
        self.kind.setCurrentIndex(self.kind.findData(kind))
        self.model = self.choice((tr("모든 모델"), ""))
        self.days = self.choice((tr("전체 기간"), 0), (tr("오늘"), 1), (tr("최근 7일"), 7), (tr("최근 30일"), 30))
        for box, name in ((self.kind, tr("종류")), (self.model, tr("모델")), (self.days, tr("기간"))):
            box.setAccessibleName(name)
            box.setToolTip(name)
            bar.addWidget(box)
        self.onlyLoved = btn(tr("즐겨찾기"), self.refill, "star", "soft")
        self.onlyLoved.setCheckable(True)
        self.onlyLoved.setStyleSheet("QPushButton:checked{background:#392d26;color:#ffc28b}")
        bar.addWidget(self.onlyLoved)
        v.addLayout(bar)
        body = QHBoxLayout()
        body.setSpacing(14)
        v.addLayout(body, 1)
        self.list = QListWidget()
        self.list.setViewMode(QListView.IconMode)
        self.list.setResizeMode(QListView.Adjust)
        self.list.setMovement(QListView.Static)
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.setIconSize(QSize(SIZE, SIZE))
        self.list.setGridSize(QSize(SIZE + 20, SIZE + 38))
        self.list.setUniformItemSizes(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setAccessibleName(tr("보관함"))
        body.addWidget(self.list, 1)
        self.pane, side = frame("settings", 14, 9)
        self.pane.setFixedWidth(290)
        body.addWidget(self.pane)
        self.name = label("", "cardtitle")
        self.name.setWordWrap(True)
        side.addWidget(self.name)
        self.facts = label("")
        self.facts.setWordWrap(True)
        self.facts.setTextInteractionFlags(Qt.TextSelectableByMouse)
        side.addWidget(self.facts)
        self.prompt = QPlainTextEdit()
        self.prompt.setReadOnly(True)
        self.prompt.setObjectName("negative")
        self.prompt.setAccessibleName(tr("설명"))
        side.addWidget(self.prompt, 1)
        self.love = btn("", self.toggle_love, "star", "soft")
        self.copy = btn(tr("설명 복사"), self.copy_prompt, "copy", "soft")
        self.reuse = btn(tr("이 설정으로 만들기"), self.use, "undo", "soft")
        self.openButton = btn(tr("열기"), self.open_files, "arrow", "soft")
        self.compare = btn(tr("두 이미지 비교"), self.open_compare, "panel", "soft")
        self.folder = btn(tr("폴더 열기"), self.open_folder, "folder", "soft")
        self.trash = btn(tr("휴지통으로 이동"), self.delete, "trash", "danger")
        self.actions = (self.love, self.copy, self.reuse, self.openButton, self.compare, self.folder, self.trash)
        for button in self.actions:
            side.addWidget(button)
        foot = QHBoxLayout()
        self.tip = label(tr("Ctrl 또는 Shift로 여러 개를 고릅니다. 이미지 두 장을 고르면 비교할 수 있습니다."))
        foot.addWidget(self.tip, 1)
        foot.addWidget(btn(tr("닫기"), self.reject, kind="soft"))
        v.addLayout(foot)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.search.setFocus)
        QShortcut(QKeySequence("Delete"), self.list, activated=self.delete, context=Qt.WidgetShortcut)
        self.wait = QTimer(self)
        self.wait.setSingleShot(True)
        self.wait.setInterval(180)
        self.wait.timeout.connect(self.refill)
        self.painter = QTimer(self)  # A few pictures at a time keeps scrolling smooth.
        self.painter.timeout.connect(self.draw_some)
        self.search.textChanged.connect(lambda _: self.wait.start())
        for box in (self.kind, self.model, self.days):
            box.currentIndexChanged.connect(self.refill)
        self.list.itemSelectionChanged.connect(self.describe)
        self.list.itemDoubleClicked.connect(lambda _: self.open_files())
        self.list.verticalScrollBar().valueChanged.connect(lambda _: self.painter.start(0))
        self.load()

    def choice(self, *rows):
        box = Combo()
        for name, value in rows:
            box.addItem(name, value)
        box.setMinimumWidth(max(box.fontMetrics().horizontalAdvance(name) for name, _ in rows) + 76)
        return box

    # What is shown

    def load(self):
        from mcp_ui import Job

        self.count.setText(tr("불러오는 중…"))
        self.describe()
        out = self.w.outputFolder
        self.job = Job(self)
        self.job.done.connect(lambda rows, error: self.fill(rows or []))
        self.job.run(lambda _: collect(out))

    def fill(self, rows):
        self.rows = rows
        now = self.model.currentData()
        self.model.blockSignals(True)
        self.model.clear()
        self.model.addItem(tr("모든 모델"), "")
        for name in sorted({r["model"] for r in rows if r["model"]}, key=str.casefold):
            self.model.addItem(name, name)
        self.model.setCurrentIndex(max(0, self.model.findData(now)))
        self.model.blockSignals(False)
        self.refill()

    def refill(self, *_):
        kept = {r["key"] for r in self.picked()}
        self.shown = [
            r for r in self.rows
            if matches(r, self.search.text(), self.kind.currentData(), self.model.currentData(),
                       self.days.currentData(), self.loved if self.onlyLoved.isChecked() else None)
        ]  # fmt: skip
        self.list.blockSignals(True)
        self.list.clear()
        blank = QPixmap(SIZE, SIZE)
        blank.fill(Qt.transparent)
        self.blank = QIcon(blank)
        for row in self.shown:
            item = QListWidgetItem(self.blank, self.caption(row))
            item.setData(Qt.UserRole, row)
            item.setTextAlignment(Qt.AlignHCenter | Qt.AlignTop)
            item.setToolTip(row["prompt"][:400] or row["path"].name)
            self.list.addItem(item)
            item.setSelected(row["key"] in kept)
        self.list.blockSignals(False)
        self.count.setText(
            tr("결과 {0}개", len(self.shown)) if len(self.shown) == len(self.rows)
            else tr("결과 {0}개 중 {1}개", len(self.rows), len(self.shown))
        )
        self.describe()
        self.painter.start(0)

    def caption(self, row):
        mark = "★ " if row["key"] in self.loved else ""
        return mark + ("▶ " if row["film"] else "") + time.strftime("%y.%m.%d  %H:%M", time.localtime(row["time"]))

    def draw_some(self):
        """Pictures for what is on screen now, a few per turn."""
        area = self.list.viewport().rect().adjusted(0, -SIZE, 0, SIZE)
        drawn = 0
        for i in range(self.list.count()):
            item = self.list.item(i)
            place = self.list.visualItemRect(item)
            if place.top() > area.bottom():
                break
            if item.data(Qt.UserRole + 1) or not place.intersects(area):
                continue
            row = item.data(Qt.UserRole)
            picture = film_picture(row["path"]) if row["film"] else thumb(row["path"], SIZE)
            shown = QIcon(picture) if not picture.isNull() else icon("video" if row["film"] else "image", size=48)
            if not picture.isNull():
                shown.addPixmap(picture, QIcon.Selected)  # Keep its own colours when chosen.
            item.setIcon(shown)
            item.setData(Qt.UserRole + 1, True)
            drawn += 1
            if drawn == 4:
                return
        self.painter.stop()

    def picked(self):
        return [x.data(Qt.UserRole) for x in self.list.selectedItems()]

    def describe(self):
        rows = self.picked()
        one = rows[0] if len(rows) == 1 else None
        self.name.setText(
            one["path"].name if one
            else tr("{0}개 선택", len(rows)) if rows
            else tr("왼쪽에서 고르세요") if self.shown or not self.rows
            else tr("조건에 맞는 결과가 없습니다")
        )
        facts = [one["model"], one["size"], one["seed"] and tr("시드 {0}", one["seed"])] if one else []
        self.facts.setText("\n".join(x for x in facts if x))
        self.facts.setVisible(any(facts))
        self.prompt.setPlainText(one["prompt"] if one else "")
        self.prompt.setPlaceholderText(tr("저장된 설명이 없습니다.") if one else "")
        self.love.setText(tr("즐겨찾기 해제") if rows and all(r["key"] in self.loved for r in rows) else tr("즐겨찾기에 넣기"))
        self.love.setVisible(bool(rows))
        self.copy.setVisible(bool(one and one["prompt"]))
        self.reuse.setVisible(bool(one and not one["film"]))
        self.openButton.setVisible(one is not None)
        self.compare.setVisible(len(rows) == 2 and not any(r["film"] for r in rows))
        self.folder.setVisible(one is not None)
        self.trash.setVisible(bool(rows))

    # What can be done

    def toggle_love(self):
        keys = {r["key"] for r in self.picked()}
        loved = self.loved - keys if keys <= self.loved else self.loved | keys
        try:
            write_json(self.store, sorted(loved))
        except OSError as e:
            QMessageBox.warning(self, tr("저장 실패"), str(e))
            return
        self.loved = loved
        if self.onlyLoved.isChecked():
            self.refill()
            return
        for item in self.list.selectedItems():
            item.setText(self.caption(item.data(Qt.UserRole)))
        self.describe()

    def copy_prompt(self):
        QApplication.clipboard().setText(self.prompt.toPlainText())
        self.tip.setText(tr("설명을 복사했습니다."))

    def use(self):
        """Fill the image studio with how this image was made."""
        row = self.picked()[0]
        item = QListWidgetItem()
        item.setData(Qt.UserRole, str(row["path"]))
        self.accept()
        self.w.mode(1)
        self.w.reuse(item)

    def open_files(self):
        rows = self.picked()
        if len(rows) == 1:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(rows[0]["path"])))

    def open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.picked()[0]["path"].parent)))

    def open_compare(self):
        rows = self.picked()
        if len(rows) == 2:
            dialog = Compare(self, rows)
            dialog.exec()
            dialog.deleteLater()

    def delete(self):
        rows = self.picked()
        if not rows:
            return
        if (
            QMessageBox.question(
                self, tr("휴지통으로 이동"),
                tr("{0}개를 Windows 휴지통으로 옮길까요?", len(rows)),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return
        gone = {r["key"] for r in rows if self.throw(r)}
        self.rows = [r for r in self.rows if r["key"] not in gone]
        if self.loved & gone:
            self.loved -= gone
            try:
                write_json(self.store, sorted(self.loved))
            except OSError:
                pass
        self.refill()
        self.tip.setText(
            tr("{0}개를 휴지통으로 옮겼습니다.", len(gone)) if len(gone) == len(rows)
            else tr("{0}개는 옮기지 못했습니다. 다른 프로그램에서 열려 있는지 확인하세요.", len(rows) - len(gone))
        )

    def throw(self, row):
        path, w = row["path"], self.w
        if row["film"]:
            return bool(w.videos.delete_clip(path))
        if not QFile(str(path)).moveToTrash() and path.exists():
            return False
        for suffix in SIDE:
            if path.with_suffix(suffix).exists():
                QFile(str(path.with_suffix(suffix))).moveToTrash()
        if path in (w.lastimg, w.preview):
            w.lastimg = w.preview = None
            w.canvas.clear()
            w.canvas.setText(tr("이미지 미리보기"))
        w.refresh_gallery()
        w.image_actions()
        return True


def open_library(w, kind=""):
    dialog = MediaLibrary(w, kind)
    dialog.exec()
    dialog.deleteLater()
