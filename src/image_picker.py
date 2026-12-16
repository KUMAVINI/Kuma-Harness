"""Choose one of the images made in the studio, seen as pictures."""

import time
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QImageReader, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QListView,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from interface import btn, label
from lang import tr

SIZE = 132
MOST = 60


def recent_images(w, most=MOST):
    """Images of the studio, newest first, as the recent list keeps them."""
    folder = getattr(w, "outputFolder", None)
    if not folder or not Path(folder).is_dir():
        return []
    found = [
        f for f in sorted(Path(folder).glob("*.png"), key=lambda f: f.stat().st_mtime, reverse=True)
        if f.with_suffix(".txt").exists() and not f.is_symlink()
    ]
    return found[:most]


def thumb(path, size=SIZE):
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    full = reader.size()
    if full.isValid():
        reader.setScaledSize(full.scaled(size, size, Qt.KeepAspectRatio))
    img = reader.read()
    return QPixmap.fromImage(img) if not img.isNull() else QPixmap()


class ImagePicker(QDialog):
    def __init__(self, parent, w, title, images):
        super().__init__(parent)
        self.chosen = None
        self.setWindowTitle(title)
        room = parent.screen().availableGeometry()
        self.resize(min(820, room.width() - 60), min(600, room.height() - 80))
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 14)
        v.setSpacing(10)
        v.addWidget(label(title, "title"))
        v.addWidget(label(tr("최근 만든 이미지입니다. 두 번 누르면 바로 씁니다.")))
        self.list = QListWidget()
        self.list.setViewMode(QListView.IconMode)
        self.list.setResizeMode(QListView.Adjust)
        self.list.setMovement(QListView.Static)
        self.list.setIconSize(QSize(SIZE, SIZE))
        self.list.setGridSize(QSize(SIZE + 20, SIZE + 34))
        self.list.setSpacing(4)
        self.list.setUniformItemSizes(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        current = str(w.lastimg or w.preview or "")
        for path in images:
            item = QListWidgetItem(
                QIcon(thumb(path)),
                time.strftime("%m.%d  %H:%M", time.localtime(path.stat().st_mtime)),
            )
            item.setData(Qt.UserRole, str(path))
            item.setToolTip(path.name)
            item.setTextAlignment(Qt.AlignHCenter | Qt.AlignTop)
            self.list.addItem(item)
            if str(path) == current:
                self.list.setCurrentItem(item)
        if self.list.currentItem() is None and self.list.count():
            self.list.setCurrentRow(0)
        self.list.itemDoubleClicked.connect(lambda item: self.take(item.data(Qt.UserRole)))
        self.list.currentItemChanged.connect(lambda *_: self.ok.setEnabled(self.list.currentItem() is not None))
        v.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addWidget(btn(tr("다른 파일…"), self.from_file, "folder", "soft"))
        row.addStretch()
        row.addWidget(btn(tr("취소"), self.reject, kind="soft"))
        self.ok = btn(tr("이 이미지 쓰기"), self.use, kind="primary", color="#231914")
        self.ok.setEnabled(self.list.currentItem() is not None)
        row.addWidget(self.ok)
        v.addLayout(row)
        for x in self.findChildren(QPushButton):
            x.setAutoDefault(False)
        self.ok.setDefault(True)

    def take(self, path):
        self.chosen = Path(path)
        self.accept()

    def use(self):
        item = self.list.currentItem()
        if item is not None:
            self.take(item.data(Qt.UserRole))

    def from_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("이미지 열기"), "", tr("이미지 (*.png *.jpg *.jpeg *.webp *.bmp)")
        )
        if path:
            self.take(path)


def pick_image(parent, w, title):
    """The image the user chose, or None. None at once if there are none."""
    images = recent_images(w)
    if not images:
        return None
    dlg = ImagePicker(parent, w, title, images)
    dlg.exec()
    chosen = dlg.chosen
    dlg.deleteLater()
    return chosen
