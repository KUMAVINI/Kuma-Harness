"""Finished parts of long workflows, kept to continue or redo them. Shown and removed in the settings."""

import shutil
import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QListWidget, QListWidgetItem, QMessageBox

from interface import btn, label
from lang import tr

FOLDERS = ("workflow-runs", "workflow-continuity")


def size_name(n):
    return f"{n / 1024**3:.1f} GB" if n >= 1024**3 else f"{n / 1024**2:.0f} MB" if n >= 1024**2 else f"{-(-n // 1024)} KB"


def find(out):
    """One row per workflow: id, bytes, last use, folders. Largest first."""
    rows = {}
    for name in FOLDERS:
        base = Path(out) / name
        if not base.is_dir() or base.is_symlink():
            continue
        for folder in base.iterdir():
            if folder.is_symlink() or folder.is_junction() or not folder.is_dir():
                continue
            row = rows.setdefault(folder.name, dict(id=folder.name, size=0, used=0, folders=[]))
            row["folders"].append(folder)
            for f in folder.rglob("*"):
                try:
                    if f.is_file() and not f.is_symlink():
                        at = f.stat()
                        row["size"] += at.st_size
                        row["used"] = max(row["used"], at.st_mtime)
                except OSError:
                    pass
    return sorted(rows.values(), key=lambda r: r["size"], reverse=True)


def remove(out, rows):
    """Delete the folders of these rows. Returns the names that could not go."""
    kept = []
    bases = [(Path(out) / name).resolve() for name in FOLDERS]
    for row in rows:
        for folder in row["folders"]:
            if folder.resolve().parent not in bases:  # Never anything outside.
                kept.append(folder.name)
                continue
            shutil.rmtree(folder, ignore_errors=True)
            if folder.exists():
                kept.append(folder.name)
    return kept


class Leftovers:
    """The card on the storage page of the settings."""

    def __init__(self, dialog, box):
        self.dialog, self.w = dialog, dialog.w
        self.rows = []
        box.addWidget(label(tr("워크플로 중간 파일"), "cardtitle"))
        hint = label(tr("멈춘 곳부터 이어 하거나 장면만 다시 만들 때 씁니다. 지워도 완성된 영상과 이미지는 남습니다."))
        hint.setWordWrap(True)
        box.addWidget(hint)
        self.list = QListWidget()
        self.list.setSelectionMode(QListWidget.NoSelection)
        self.list.setAccessibleName(tr("워크플로 중간 파일"))
        self.list.itemChanged.connect(self.show_total)
        box.addWidget(self.list)
        row = QHBoxLayout()
        self.total = label("")
        row.addWidget(self.total, 1)
        self.wipe = btn(tr("선택한 파일 지우기"), self.clear, "trash", "danger")
        row.addWidget(self.wipe)
        box.addLayout(row)
        self.scan()

    def scan(self):
        """Count off the interface thread; a long film has thousands of frames."""
        from mcp_ui import Job

        self.list.hide()
        self.wipe.hide()
        self.total.setText(tr("용량을 확인하는 중…"))
        self.job = Job(self.dialog)
        self.job.done.connect(self.fill)
        out = self.w.outputFolder
        self.job.run(lambda _: find(out))

    def fill(self, rows, error=""):
        self.rows = rows or []
        names = {f["id"]: f["name"] for f in self.w.workflows.items}
        self.list.blockSignals(True)
        self.list.clear()
        for row in self.rows:
            when = time.strftime("%Y.%m.%d", time.localtime(row["used"])) if row["used"] else "—"
            name = names.get(row["id"]) or tr("지운 워크플로")
            item = QListWidgetItem(f"{name}   ·   {size_name(row['size'])}   ·   {when}")
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self.list.setFixedHeight(min(170, 12 + 34 * len(self.rows)))
        self.list.setVisible(bool(self.rows))
        self.wipe.setVisible(bool(self.rows))
        self.show_total()
        if error:
            self.total.setText(error)

    def chosen(self):
        return [r for i, r in enumerate(self.rows) if self.list.item(i).checkState() == Qt.Checked]

    def show_total(self, *_):
        picked = self.chosen()
        self.wipe.setEnabled(bool(picked))
        self.total.setText(
            tr("{0} 선택", size_name(sum(r["size"] for r in picked))) if picked
            else tr("모두 {0}", size_name(sum(r["size"] for r in self.rows))) if self.rows
            else tr("남아 있는 중간 파일이 없습니다.")
        )

    def clear(self):
        picked = self.chosen()
        if not picked:
            return
        if self.w.busy or self.w.waiting or self.w.videos.process is not None:
            self.total.setText(tr("작업이 끝난 뒤 지울 수 있습니다."))
            return
        size = size_name(sum(r["size"] for r in picked))
        if (
            QMessageBox.question(
                self.dialog, tr("중간 파일 지우기"),
                tr("{0}개 워크플로의 중간 파일 {1}를 완전히 지웁니다. 되돌릴 수 없고, 다음에는 처음부터 다시 만듭니다. 지울까요?", len(picked), size),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return
        kept = remove(self.w.outputFolder, picked)
        self.scan()
        if kept:
            self.dialog.note.setText(tr("다른 프로그램에서 쓰고 있어 지우지 못한 파일이 있습니다."))
