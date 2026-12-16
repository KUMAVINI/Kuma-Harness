"""The LoRA library: see, name, describe and pick the LoRA files of Image/loras."""

import json
import os
import re
import shutil
import struct
from pathlib import Path

from PySide6.QtCore import QFile, QSize, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QLabel,
    QListView,
    QMenu,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from interface import Switch, btn, frame, label
from lang import tr

SHOT = 76  # Example pictures in the panel.
PICTURES = (".preview.png", ".png", ".jpg", ".jpeg", ".webp")  # Next to the file, Civitai style.
NOTES = "loras.json"
EXAMPLES = "examples"  # Image/loras/examples/<name>/: pictures of the style it gives.
SHOTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
BAD = re.compile(r'[<>:"/\\|?*]')  # Not in file names, nor in <lora:name:weight>.


def families():
    return {
        "sdxl": tr("SDXL · Illustrious"),
        "anima": "Anima",
        "krea": "Krea 2",
        "": tr("알 수 없음"),
    }


def header(path):
    """The tensor names and the metadata of a .safetensors file."""
    with open(path, "rb") as f:
        n = struct.unpack("<Q", f.read(8))[0]
        if not 2 <= n <= 32 * 1024 * 1024:
            raise ValueError("header")
        data = json.loads(f.read(n))
    meta = data.pop("__metadata__", None)
    return list(data), meta if isinstance(meta, dict) else {}


def triggers(meta, most=8):
    """Words the LoRA was trained with, most used first, from its metadata."""
    for key in ("modelspec.trigger_phrase", "ss_trigger_words", "trigger_words"):
        text = str(meta.get(key) or "").strip()
        if text:
            return [x.strip() for x in re.split(r"[,\n]", text) if x.strip()][:most]
    try:
        sets = json.loads(meta.get("ss_tag_frequency") or "{}")
    except ValueError:
        return []
    counts = {}
    for tags in sets.values() if isinstance(sets, dict) else ():
        for tag, n in (tags.items() if isinstance(tags, dict) else ()):
            tag = str(tag).strip()
            if tag and isinstance(n, (int, float)):
                counts[tag] = counts.get(tag, 0) + n
    return [t for t, _ in sorted(counts.items(), key=lambda x: -x[1])][:most]


def size_text(n):
    return f"{n / 1024**3:.2f} GB" if n >= 1024**3 else f"{n / 1024**2:.0f} MB"


class Library:
    """The files and the notes kept about them. No window needed."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.notes = {}
        try:
            data = json.loads((self.folder / NOTES).read_text("utf8"))
            self.notes = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            pass

    def files(self):
        return sorted(self.folder.glob("*.safetensors"), key=lambda p: p.stem.lower()) if self.folder.is_dir() else []

    def note(self, name):
        x = self.notes.get(name)
        x = x if isinstance(x, dict) else {}
        weight = x.get("weight", 0.8)
        return dict(
            trigger=str(x.get("trigger", "")),
            memo=str(x.get("memo", "")),
            weight=weight if isinstance(weight, (int, float)) and -2 <= weight <= 2 else 0.8,
        )

    def set_note(self, name, **values):
        self.notes[name] = {**self.note(name), **values}
        self.save()

    def save(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / NOTES
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.notes, ensure_ascii=False, indent=1), "utf8")
        os.replace(temp, path)

    def picture(self, path):
        for end in PICTURES:
            p = path.with_name(path.stem + end)
            if p.is_file():
                return p
        shots = self.examples(path)
        return shots[0] if shots else None

    def example_folder(self, path):
        return self.folder / EXAMPLES / Path(path).stem

    def examples(self, path):
        folder = self.example_folder(path)
        if not folder.is_dir():
            return []
        return sorted(f for f in folder.iterdir() if f.suffix.lower() in SHOTS and f.is_file())

    def add_examples(self, path, images, most=1600):
        """Keep copies of pictures made with the LoRA. Returns the new files."""
        folder = self.example_folder(path)
        made = []
        for image in images:
            img = image if isinstance(image, QImage) else QImage(str(image))
            if img.isNull():
                raise ValueError(tr("이미지 파일을 열 수 없습니다: {0}", Path(str(image)).name))
            if max(img.width(), img.height()) > most:
                img = img.scaled(most, most, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            folder.mkdir(parents=True, exist_ok=True)
            n = len(self.examples(path)) + 1
            target = folder / f"{n:03d}.jpg"
            while target.exists():
                n += 1
                target = folder / f"{n:03d}.jpg"
            if not img.convertToFormat(QImage.Format_RGB32).save(str(target), "JPG", 92):
                raise OSError(tr("이미지를 저장하지 못했습니다."))
            made.append(target)
        return made

    def remove_example(self, shot):
        if not QFile.moveToTrash(str(shot)) and Path(shot).exists():
            raise OSError(tr("파일을 지우지 못했습니다. 다른 프로그램에서 쓰고 있는지 확인하세요."))

    def sidecars(self, path):
        return [p for p in (path.with_name(path.stem + end) for end in PICTURES) if p.is_file()]

    def describe(self, path):
        """What the window shows about one file."""
        from image_extras import lora_family

        try:
            _, meta = header(path)
        except (OSError, ValueError, struct.error):
            meta = {}
        note = self.note(path.stem)
        return dict(
            path=path,
            name=path.stem,
            family=lora_family(path),
            size=path.stat().st_size,
            found=triggers(meta),
            trigger=note["trigger"],
            memo=note["memo"],
            weight=note["weight"],
            usable=not BAD.search(path.stem),
        )

    def rename(self, path, name):
        """Rename the file and what goes with it. Returns the new path."""
        name = name.strip()
        if not name or BAD.search(name) or name.startswith("."):
            raise ValueError(tr('이름에 < > : " / \\ | ? * 는 쓸 수 없습니다.'))
        target = path.with_name(name + path.suffix)
        if target.exists() and target.resolve() != path.resolve():
            raise ValueError(tr("같은 이름의 LoRA가 이미 있습니다."))
        shots = self.example_folder(path)
        if shots.is_dir() and self.example_folder(target).exists():
            raise ValueError(tr("같은 이름의 LoRA가 이미 있습니다."))
        for side in self.sidecars(path):
            side.rename(side.with_name(name + side.name[len(path.stem):]))
        path.rename(target)
        if shots.is_dir():
            shots.rename(self.example_folder(target))
        if path.stem in self.notes:
            self.notes[name] = self.notes.pop(path.stem)
            self.save()
        return target

    def remove(self, path):
        """To the recycle bin, with its pictures."""
        shots = self.example_folder(path)
        for p in [path, *self.sidecars(path), *([shots] if shots.is_dir() else [])]:
            if not QFile.moveToTrash(str(p)) and p.exists():
                raise OSError(tr("파일을 지우지 못했습니다. 다른 프로그램에서 쓰고 있는지 확인하세요."))
        if self.notes.pop(path.stem, None) is not None:
            self.save()

    def set_picture(self, path, image):
        """Keep a small copy of an image as the LoRA's picture."""
        img = QImage(str(image)) if not isinstance(image, QImage) else image
        if img.isNull():
            raise ValueError(tr("이미지 파일을 열 수 없습니다."))
        img = img.scaled(384, 384, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        for old in self.sidecars(path):
            old.unlink()
        target = path.with_name(path.stem + ".preview.png")
        if not img.save(str(target), "PNG"):
            raise OSError(tr("이미지를 저장하지 못했습니다."))
        return target


def thumb(picture, size=64):
    pix = QPixmap(size, size)
    pix.fill(QColor("#2a2f3a"))
    paint = QPainter(pix)
    if picture:
        img = QImage(str(picture))
        if not img.isNull():
            img = img.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            paint.drawImage(0, 0, img, (img.width() - size) // 2, (img.height() - size) // 2, size, size)
    else:
        paint.setPen(QColor("#8a91a2"))
        paint.drawText(pix.rect(), Qt.AlignCenter, "LoRA")
    paint.end()
    return pix


class LoraLibrary(QDialog):
    def __init__(self, w):
        super().__init__(w)
        self.w = w
        self.extras = w.extras
        self.library = Library(self.extras.loras)
        self.info = None  # What is shown on the right.
        self.setWindowTitle(tr("LoRA 저장소"))
        self.setAcceptDrops(True)
        room = w.screen().availableGeometry()
        self.resize(min(1000, room.width() - 60), min(760, room.height() - 80))
        outer = QHBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 16)
        outer.setSpacing(14)

        left = QVBoxLayout()
        left.setSpacing(8)
        top = QHBoxLayout()
        top.addWidget(label(tr("LoRA 저장소"), "title"), 1)
        top.addWidget(btn(tr("LoRA 추가"), self.add, "plus", "soft"))
        top.addWidget(btn(tr("폴더 열기"), self.open_folder, "folder", "soft"))
        left.addLayout(top)
        find = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("이름, 트리거 단어, 메모로 찾기"))
        self.search.textChanged.connect(self.filter)
        find.addWidget(self.search, 1)
        self.fits = Switch(tr("지금 모델용만"))
        self.fits.setToolTip(tr("이미지 스튜디오에서 고른 모델에 쓸 수 있는 LoRA만 보여 줍니다."))
        self.fits.clicked.connect(self.filter)
        find.addWidget(self.fits)
        left.addLayout(find)
        self.list = QListWidget()
        self.list.setIconSize(QSize(64, 64))
        self.list.setSpacing(2)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.ElideRight)
        self.list.currentItemChanged.connect(lambda item, _: self.show_item(item))
        self.list.itemDoubleClicked.connect(lambda _: self.use())
        left.addWidget(self.list, 1)
        self.empty = label(
            tr("아직 LoRA가 없습니다. 'LoRA 추가'를 누르거나 .safetensors 파일을 이 창에 끌어 놓으세요.")
        )
        self.empty.setWordWrap(True)
        left.addWidget(self.empty)
        self.count = label("")
        left.addWidget(self.count)
        outer.addLayout(left, 3)

        self.panel, r = frame("settings", 14, 8)
        self.panel.setFixedWidth(370)
        head = QHBoxLayout()
        self.picture = QPushButton()
        self.picture.setFixedSize(96, 96)
        self.picture.setIconSize(QSize(96, 96))
        self.picture.setToolTip(tr("눌러서 미리보기 이미지를 고릅니다."))
        self.picture.clicked.connect(self.pick_picture)
        head.addWidget(self.picture)
        words = QVBoxLayout()
        self.name = QLineEdit()
        self.name.setAccessibleName(tr("이름"))
        self.name.setToolTip(tr("Enter를 누르면 이름을 바꿉니다."))
        self.name.returnPressed.connect(self.rename)
        words.addWidget(self.name)
        self.kind = label("")
        self.kind.setWordWrap(True)
        words.addWidget(self.kind)
        self.fromImage = btn(tr("스튜디오 이미지를 미리보기로…"), self.picture_from_studio, kind="tiny")
        self.fromImage.setToolTip(tr("이미지 스튜디오에서 만든 이미지 중에서 고릅니다."))
        words.addWidget(self.fromImage)
        head.addLayout(words, 1)
        r.addLayout(head)
        r.addWidget(label(tr("트리거 단어")))
        self.trigger = QLineEdit()
        self.trigger.setPlaceholderText(tr("예: kuma style, red scarf"))
        self.trigger.editingFinished.connect(self.keep)
        r.addWidget(self.trigger)
        self.found = label("")
        self.found.setWordWrap(True)
        r.addWidget(self.found)
        self.takeFound = btn(tr("찾은 단어 쓰기"), self.use_found, kind="tiny")
        r.addWidget(self.takeFound, 0, Qt.AlignLeft)
        row = QHBoxLayout()
        row.addWidget(label(tr("기본 강도")), 1)
        self.weight = QDoubleSpinBox()
        self.weight.setRange(-2, 2)
        self.weight.setSingleStep(0.1)
        self.weight.setDecimals(2)
        self.weight.setFixedWidth(80)
        self.weight.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.weight.editingFinished.connect(self.keep)
        row.addWidget(self.weight)
        r.addLayout(row)
        r.addWidget(label(tr("메모")))
        self.memo = QPlainTextEdit()
        self.memo.setObjectName("negative")
        self.memo.setTabChangesFocus(True)
        self.memo.setPlaceholderText(tr("어디서 받았는지, 잘 맞는 설정 등"))
        self.memo.setFixedHeight(64)
        r.addWidget(self.memo)
        # Pictures of what the LoRA draws, to see its style.
        shots = QHBoxLayout()
        self.shotsTitle = label(tr("그림체 예시"))
        shots.addStretch()
        self.addShot = btn(tr("이미지 추가…"), self.add_shots, kind="tiny")
        self.addShot.setToolTip(tr("이 LoRA로 그린 이미지를 예시로 넣습니다. 이미지를 창에 끌어 놓아도 됩니다."))
        shots.addWidget(self.addShot)
        self.shotFromStudio = btn(tr("스튜디오 이미지…"), self.shots_from_studio, kind="tiny")
        self.shotFromStudio.setToolTip(tr("이미지 스튜디오에서 만든 이미지 중에서 고릅니다."))
        shots.addWidget(self.shotFromStudio)
        r.addWidget(self.shotsTitle)
        r.addLayout(shots)
        self.shots = QListWidget()
        self.shots.setViewMode(QListView.IconMode)
        self.shots.setMovement(QListView.Static)
        self.shots.setResizeMode(QListView.Adjust)
        self.shots.setIconSize(QSize(SHOT, SHOT))
        self.shots.setGridSize(QSize(SHOT + 8, SHOT + 8))
        self.shots.setUniformItemSizes(True)
        self.shots.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.shots.setMinimumHeight(SHOT + 14)
        self.shots.setToolTip(tr("두 번 누르면 크게 봅니다. 오른쪽 클릭으로 미리보기로 쓰거나 뺍니다."))
        self.shots.itemDoubleClicked.connect(lambda item: self.view_shot(item.data(Qt.UserRole)))
        self.shots.setContextMenuPolicy(Qt.CustomContextMenu)
        self.shots.customContextMenuRequested.connect(self.shot_menu)
        r.addWidget(self.shots, 1)
        self.noShots = label(tr("아직 예시가 없습니다. 이 LoRA로 그린 이미지를 넣어 두면 그림체를 바로 알 수 있습니다."))
        self.noShots.setWordWrap(True)
        r.addWidget(self.noShots)
        self.warn = label("", "notice")
        self.warn.setWordWrap(True)
        r.addWidget(self.warn)
        self.useButton = btn(tr("이미지에 쓰기"), self.use, "image", "primary", "#231914")
        self.useButton.setToolTip(tr("이미지 스튜디오 고급 설정의 LoRA 칸에 넣고, 트리거 단어를 설명에 붙입니다."))
        r.addWidget(self.useButton)
        tools = QHBoxLayout()
        tools.addWidget(btn(tr("이름 바꾸기"), self.rename, kind="soft"), 1)
        tools.addWidget(btn(tr("삭제"), self.remove, "trash", "danger"), 1)
        r.addLayout(tools)
        outer.addWidget(self.panel)
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        self.reload()

    # The list

    def reload(self, select=None):
        keep = select or (self.info["name"] if self.info else None)
        self.list.blockSignals(True)
        self.list.clear()
        names = families()
        for path in self.library.files():
            try:
                x = self.library.describe(path)
            except OSError:
                continue
            item = QListWidgetItem(QIcon(thumb(self.library.picture(path))), "")
            kind = names.get(x["family"], tr("LoRA가 아님")) if x["family"] is not None else tr("LoRA가 아님")
            words = x["trigger"] or ", ".join(x["found"][:3])
            item.setText(f"{x['name']}\n{kind}  ·  {size_text(x['size'])}" + (f"\n{words}" if words else ""))
            item.setData(Qt.UserRole, x)
            item.setToolTip(str(path))
            self.list.addItem(item)
        self.list.blockSignals(False)
        self.filter()
        rows = [self.list.item(i) for i in range(self.list.count())]
        pick = next((i for i in rows if i.data(Qt.UserRole)["name"] == keep and not i.isHidden()), None)
        pick = pick or next((i for i in rows if not i.isHidden()), None)
        self.list.setCurrentItem(pick)
        self.show_item(pick)

    def wanted(self):
        family = self.extras.family()
        return "sdxl" if family == "turbo" else family

    def filter(self):
        text = self.search.text().strip().lower()
        shown = 0
        for i in range(self.list.count()):
            item = self.list.item(i)
            x = item.data(Qt.UserRole)
            words = " ".join([x["name"], x["trigger"], x["memo"], *x["found"]]).lower()
            hide = (text and text not in words) or (
                self.fits.isChecked() and x["family"] not in (self.wanted(), "")
            )
            item.setHidden(bool(hide))
            shown += not hide
        total = self.list.count()
        self.empty.setVisible(not total)
        self.list.setVisible(bool(total))
        self.count.setText(tr("{0}개 중 {1}개", total, shown) if total and shown != total else (tr("LoRA {0}개", total) if total else ""))
        current = self.list.currentItem()
        if current is not None and current.isHidden():
            self.list.setCurrentItem(next((self.list.item(i) for i in range(total) if not self.list.item(i).isHidden()), None))

    def show_item(self, item):
        if self.info:
            self.keep()  # The memo has no signal of its own.
        self.info = item.data(Qt.UserRole) if item else None
        self.panel.setEnabled(bool(self.info))
        x = self.info
        if not x:
            for box in (self.name, self.trigger):
                box.clear()
            self.memo.clear()
            self.kind.clear()
            self.found.clear()
            self.warn.clear()
            self.takeFound.hide()
            self.picture.setIcon(QIcon(thumb(None, 96)))
            self.show_shots()
            return
        self.name.setText(x["name"])
        self.trigger.setText(x["trigger"])
        self.memo.setPlainText(x["memo"])
        self.weight.setValue(x["weight"])
        self.picture.setIcon(QIcon(thumb(self.library.picture(x["path"]), 96)))
        self.show_shots()
        names = families()
        self.kind.setText(
            tr("{0}용 · {1}", names.get(x["family"], ""), size_text(x["size"]))
            if x["family"] is not None
            else tr("LoRA 파일이 아닙니다.")
        )
        self.found.setText(tr("파일에 적힌 단어: {0}", ", ".join(x["found"])) if x["found"] else "")
        self.found.setVisible(bool(x["found"]))
        self.takeFound.setVisible(bool(x["found"]) and not x["trigger"])
        fits = x["family"] in (self.wanted(), "")
        problem = ""
        if not x["usable"]:
            problem = tr('이름에 < > : " 같은 기호가 있어 쓸 수 없습니다. 이름을 바꿔 주세요.')
        elif x["family"] is None:
            problem = tr("LoRA 파일이 아닙니다.")
        elif not fits:
            problem = tr("지금 고른 이미지 모델에는 쓸 수 없습니다. {0} 모델을 고르세요.", names[x["family"]])
        elif self.extras.instructing():
            problem = tr("Krea 2로 이미지를 수정할 때는 LoRA를 쓰지 않습니다.")
        self.warn.setText(problem)
        self.warn.setVisible(bool(problem))
        self.useButton.setEnabled(not problem)

    # Changes

    def keep(self):
        x = self.info
        if not x or not x["path"].exists():
            return
        values = dict(
            trigger=self.trigger.text().strip(),
            memo=self.memo.toPlainText().strip(),
            weight=round(self.weight.value(), 2),
        )
        if all(x[k] == v for k, v in values.items()):
            return
        try:
            self.library.set_note(x["name"], **values)
        except OSError as e:
            self.warn.setText(str(e))
            self.warn.show()
            return
        x.update(values)
        for i in range(self.list.count()):  # The list may have moved on already.
            item = self.list.item(i)
            if item.data(Qt.UserRole)["name"] == x["name"]:
                item.setData(Qt.UserRole, x)

    def use_found(self):
        if self.info:
            self.trigger.setText(", ".join(self.info["found"]))
            self.keep()
            self.takeFound.hide()

    def add(self):
        paths, _ = QFileDialog.getOpenFileNames(self, tr("LoRA 파일 선택"), "", "LoRA (*.safetensors)")
        self.take([Path(p) for p in paths])

    def take(self, paths):
        """Bring files in. Says what was left out."""
        added, wrong, last = 0, [], None
        for path in paths:
            if path.suffix.lower() != ".safetensors" or not self.extras.take_lora(path):
                wrong.append(path.name)
                continue
            added += 1
            last = path.stem
            target = self.extras.loras / path.name
            if not self.library.picture(target):  # A picture downloaded with it comes along.
                for side in Library(path.parent).sidecars(path)[:1]:
                    try:
                        shutil.copyfile(side, target.with_name(target.stem + side.name[len(path.stem):]))
                    except OSError:
                        pass
        self.reload(last)
        text = tr("{0}개를 추가했습니다.", added) if added else ""
        if wrong:
            text += (" " if text else "") + tr("LoRA가 아니어서 뺀 파일: {0}", ", ".join(wrong))
        self.count.setText(text or self.count.text())
        return added

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
        pictures = [p for p in paths if p.suffix.lower() in SHOTS]
        if pictures and self.info:  # Pictures go to the LoRA on the right.
            self.keep_shots(pictures)
        rest = [p for p in paths if p not in pictures]
        if rest or not pictures:
            self.take(rest)
        event.acceptProposedAction()

    # Pictures of its style

    def show_shots(self):
        self.shots.clear()
        found = self.library.examples(self.info["path"]) if self.info else []
        for shot in found:
            item = QListWidgetItem(QIcon(thumb(shot, SHOT)), "")
            item.setData(Qt.UserRole, str(shot))
            item.setToolTip(shot.name)
            self.shots.addItem(item)
        self.shotsTitle.setText(tr("그림체 예시 {0}장", len(found)) if found else tr("그림체 예시"))
        self.shots.setVisible(bool(found))
        self.noShots.setVisible(bool(self.info) and not found)

    def keep_shots(self, images):
        if not self.info or not images:
            return
        try:
            made, problem = self.library.add_examples(self.info["path"], images), ""
        except (OSError, ValueError) as e:
            made, problem = [], str(e)
        name = self.info["name"]
        self.reload(name)  # The list picture may now come from them.
        if problem:  # After the reload, which shows its own warnings.
            self.warn.setText(problem)
            self.warn.show()
        if made:
            self.count.setText(tr("그림체 예시를 {0}장 넣었습니다 · {1}", len(made), name))

    def add_shots(self):
        if not self.info:
            return
        paths, _ = QFileDialog.getOpenFileNames(
            self, tr("그림체 예시"), "", tr("이미지 (*.png *.jpg *.jpeg *.webp *.bmp)")
        )
        self.keep_shots([Path(p) for p in paths])

    def shots_from_studio(self):
        from image_picker import pick_image, recent_images

        if not self.info:
            return
        if not recent_images(self.w):
            self.warn.setText(tr("먼저 이미지를 만들거나 최근 이미지에서 고르세요."))
            self.warn.show()
            return
        path = pick_image(self, self.w, tr("그림체 예시로 넣을 이미지"))
        if path:
            self.keep_shots([path])

    def shot_menu(self, point):
        item = self.shots.itemAt(point)
        if item is None:
            return
        shot = Path(item.data(Qt.UserRole))
        menu = QMenu(self)
        menu.addAction(tr("크게 보기"), lambda: self.view_shot(shot))
        menu.addAction(tr("미리보기로 쓰기"), lambda: self.set_picture(shot))
        menu.addAction(tr("예시에서 빼기"), lambda: self.drop_shot(shot))
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(self.shots.viewport().mapToGlobal(point))

    def drop_shot(self, shot):
        try:
            self.library.remove_example(shot)
        except OSError as e:
            self.warn.setText(str(e))
            self.warn.show()
            return
        self.reload(self.info["name"])

    def view_shot(self, shot):
        shots = [Path(self.shots.item(i).data(Qt.UserRole)) for i in range(self.shots.count())]
        ShotViewer(self, shots, shots.index(Path(shot)) if Path(shot) in shots else 0).exec()

    def rename(self):
        x = self.info
        if not x or self.name.text().strip() == x["name"]:
            return
        old = x["name"]
        self.keep()
        try:
            target = self.library.rename(x["path"], self.name.text())
        except (OSError, ValueError) as e:
            self.warn.setText(str(e))
            self.warn.show()
            self.name.setText(old)
            return
        # Rows in the image studio that used it follow the new name.
        used = [(p, w, w.value()) for p, w in self.extras.loraRows if p.currentData() == old]
        self.extras.list_loras()
        for pick, weight, value in used:
            pick.setCurrentIndex(max(0, pick.findData(target.stem)))
            weight.setValue(value)
        self.extras.show_loras()
        self.info = None
        self.reload(target.stem)

    def remove(self):
        x = self.info
        if not x:
            return
        answer = QMessageBox.question(
            self,
            tr("LoRA 저장소"),
            tr("'{0}'을(를) 휴지통으로 옮길까요?", x["name"]),
            QMessageBox.Yes | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        if answer != QMessageBox.Yes:
            return
        try:
            self.library.remove(x["path"])
        except OSError as e:
            self.warn.setText(str(e))
            self.warn.show()
            return
        self.info = None
        self.extras.list_loras()
        self.reload()
        self.count.setText(tr("휴지통으로 옮겼습니다 · {0}", x["name"]))

    def pick_picture(self):
        if not self.info:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, tr("미리보기 이미지"), "", tr("이미지 (*.png *.jpg *.jpeg *.webp *.bmp)")
        )
        if path:
            self.set_picture(path)

    def picture_from_studio(self):
        from image_picker import pick_image, recent_images

        if not self.info:
            return
        if not recent_images(self.w):
            self.warn.setText(tr("먼저 이미지를 만들거나 최근 이미지에서 고르세요."))
            self.warn.show()
            return
        path = pick_image(self, self.w, tr("미리보기로 쓸 이미지"))
        if path:
            self.set_picture(path)

    def set_picture(self, image):
        try:
            self.library.set_picture(self.info["path"], image)
        except (OSError, ValueError) as e:
            self.warn.setText(str(e))
            self.warn.show()
            return
        self.reload(self.info["name"])

    def open_folder(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        self.extras.loras.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.extras.loras)))

    def use(self):
        """Put it in the first free LoRA row, at its strength, and add its words."""
        x = self.info
        if not x or not self.useButton.isEnabled():
            return
        self.keep()
        e = self.extras
        e.list_loras()
        rows = e.loraRows
        row = next((r for r in rows if r[0].currentData() == x["name"]), None)
        row = row or next((r for r in rows if not r[0].currentData()), None)
        if row is None:
            self.warn.setText(tr("LoRA는 {0}개까지 쓸 수 있습니다. 고급 설정에서 하나를 빼 주세요.", len(rows)))
            self.warn.show()
            return
        if self.w.pages.currentIndex() != 1:
            self.w.mode(1)  # Before the words: the page brings its own text.
        pick, weight = row
        pick.setCurrentIndex(pick.findData(x["name"]))
        weight.setValue(x["weight"])
        e.show_loras()
        if e.body.isHidden():
            e.fold()
        text = self.w.input.toPlainText()
        words = [t.strip() for t in x["trigger"].split(",") if t.strip()]
        new = [t for t in words if t.lower() not in text.lower()]
        if new:
            self.w.input.setPlainText((text.rstrip().rstrip(",") + ", " if text.strip() else "") + ", ".join(new))
        self.w.status.setText(tr("LoRA를 넣었습니다 · {0} · 강도 {1}", x["name"], f"{x['weight']:g}"))
        self.accept()


class ShotViewer(QDialog):
    """One example at a time, as large as the screen allows. Arrow keys move."""

    def __init__(self, parent, shots, at=0):
        super().__init__(parent)
        self.shots, self.at = shots, at
        room = parent.screen().availableGeometry()
        self.resize(int(room.width() * 0.7), int(room.height() * 0.8))
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 12, 12, 10)
        self.view = QLabel()
        self.view.setAlignment(Qt.AlignCenter)
        self.view.setMinimumSize(200, 200)
        v.addWidget(self.view, 1)
        row = QHBoxLayout()
        self.back = btn("‹", lambda: self.move_by(-1), kind="soft")
        self.next = btn("›", lambda: self.move_by(1), kind="soft")
        self.where = label("")
        row.addWidget(self.back)
        row.addWidget(self.where, 1, Qt.AlignCenter)
        row.addWidget(self.next)
        row.addWidget(btn(tr("파일 열기"), lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.shots[self.at]))), kind="soft"))
        row.addWidget(btn(tr("닫기"), self.accept, kind="soft"))
        v.addLayout(row)
        self.show_one()

    def move_by(self, step):
        self.at = (self.at + step) % len(self.shots)
        self.show_one()

    def show_one(self):
        shot = self.shots[self.at]
        self.image = QPixmap(str(shot))
        self.setWindowTitle(f"{self.parent().info['name'] if self.parent().info else ''} · {shot.name}")
        self.where.setText(f"{self.at + 1} / {len(self.shots)}")
        self.back.setEnabled(len(self.shots) > 1)
        self.next.setEnabled(len(self.shots) > 1)
        self.fit()

    def fit(self):
        if not self.image.isNull():
            size = self.view.size()
            self.view.setPixmap(self.image.scaled(size, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Left, Qt.Key_Right):
            self.move_by(-1 if event.key() == Qt.Key_Left else 1)
        else:
            super().keyPressEvent(event)


def open_library(w):
    LoraLibrary(w).exec()
