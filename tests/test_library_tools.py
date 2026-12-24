"""Library of results, chat guides, updates, error log and working files."""

import app_path
import json
import os
import struct
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["KUMA_LANG"] = "ko"
os.environ["KUMA_STRATA_ROOT"] = temp.name
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice, QSettings, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

app = QApplication([])
root = Path(temp.name)

import monitor
import studio
import updates
from crashlog import CrashLog
from leftovers import find, remove
from media_library import Compare, MediaLibrary, collect, matches, save_film_note

config = QSettings(str(root / "prefs.ini"), QSettings.IniFormat)
patch.object(monitor, "prefs", return_value=config).start()
studio.APP = root / "app"
studio.APP.mkdir()
out = studio.OUT


def until(ready):
    for _ in range(200):
        app.processEvents()
        if ready():
            return
        time.sleep(0.02)
    raise AssertionError("timed out")


# --- Versions.
assert updates.number("V1.2") == (1, 2) and updates.number("v1.3.0") == (1, 3) and updates.number("latest") == ()
with patch.object(updates, "VERSION", "1.9"):
    assert updates.newer("V1.10") and not updates.newer("v1.9") and not updates.newer("1.2") and not updates.newer("")

# --- The error log hides the user's folder and notices a run that did not end.
hooks = sys.excepthook, threading.excepthook
folder = root / "log"
folder.mkdir()
log = CrashLog(folder)
log.start("9")
assert not log.unclean and log.mark.exists()
try:
    raise ValueError(f"bad {Path.home() / 'x.txt'}")
except ValueError:
    with patch.object(sys, "stderr", None):
        for _ in range(9):
            sys.excepthook(*sys.exc_info())
assert log.text().count("ValueError: bad ~") == 3 and str(Path.home()) not in log.text()
again = CrashLog(folder)
again.start("9")
assert again.unclean and "did not close normally" in again.text()
again.end()
third = CrashLog(folder)
third.start("9")
assert not third.unclean
third.end()
import faulthandler

faulthandler.disable()
sys.excepthook, threading.excepthook = hooks
for x in (log, again, third):
    x.file.close()

# --- Working files: only the two folders of workflows can go.
for name, size in (("workflow-runs/aa/s1", 3000), ("workflow-continuity/aa/s2", 2000), ("workflow-runs/bb/s1", 100)):
    (out / name).mkdir(parents=True)
    (out / name / "scene.avi").write_bytes(b"x" * size)
rows = find(out)
assert [(r["id"], r["size"], len(r["folders"])) for r in rows] == [("aa", 5000, 2), ("bb", 100, 1)]
outside = root / "keep"
outside.mkdir()
assert remove(out, [dict(folders=[outside])]) == ["keep"] and outside.is_dir()

# --- Results.
def image(name, prompt, model, seed, color):
    path = out / name
    picture = QImage(64, 48, QImage.Format_RGB32)
    picture.fill(QColor(color))
    picture.save(str(path))
    path.with_suffix(".txt").write_text(f"{prompt}\nSeed {seed}\n['64', '48']\nAnime=False\nNegative=", "utf8")
    path.with_suffix(".model").write_text(model, "utf8")
    return path


a = image("20260101-000000-1.png", "red fox\nin snow", "Krea 2", 1, "red")
b = image("20260102-000000-2.png", "blue bird", "Turbo", 2, "blue")
os.utime(a, (time.time() - 40 * 86400,) * 2)
(out / "loose.png").write_bytes(b"x")  # Not made here.
(out / "Videos").mkdir()
film = out / "Videos/H3_20260103_000000_3.avi"
film.write_bytes(b"not a film")
save_film_note(film, prompt="waves at dawn", model="H3", seed=3, size="512 × 288")
rows = collect(out)
assert {r["key"] for r in rows} == {a.name, b.name, "Videos/" + film.name}
by = {r["path"].name: r for r in rows}
assert by[a.name]["prompt"] == "red fox\nin snow" and by[a.name]["size"] == "64 × 48" and by[a.name]["seed"] == "1"
assert by[film.name]["prompt"] == "waves at dawn" and by[film.name]["film"]
assert matches(by[a.name], "SNOW krea") and not matches(by[a.name], "snow turbo")
assert matches(by[film.name], kind="film") and not matches(by[a.name], kind="film")
# A video shows its middle picture, and a broken one shows none.
from media_library import film_picture


def chunk(kind, body):
    return kind + struct.pack("<I", len(body)) + body + b"\0" * (len(body) % 2)


picture, buffer = QImage(64, 32, QImage.Format_RGB32), QBuffer()
picture.fill(QColor("green"))
buffer.open(QIODevice.WriteOnly)
picture.save(buffer, "JPEG")
real = root / "real.avi"
real.write_bytes(
    chunk(
        b"RIFF",
        b"AVI "
        + chunk(b"LIST", b"hdrl" + chunk(b"avih", struct.pack("<14I", 41667, 0, 0, 0, 1, 0, 1, 0, 64, 32, 0, 0, 0, 0)))
        + chunk(b"LIST", b"movi" + chunk(b"00dc", bytes(buffer.data())))
        + chunk(b"idx1", b""),
    )
)
shown = film_picture(real)
assert (shown.width(), shown.height()) == (148, 74) and shown.toImage().pixelColor(40, 40).green() > 100
assert film_picture(film).isNull()
assert not matches(by[a.name], days=30) and matches(by[b.name], days=7)

with patch.object(studio, "models", lambda: ""):
    w = studio.Studio()
    w.show()
    d = MediaLibrary(w)
    d.show()
    until(lambda: len(d.rows) == 3)
    assert d.list.count() == 3 and d.model.count() == 4
    d.search.setText("fox")
    until(lambda: d.list.count() == 1)
    d.list.item(0).setSelected(True)
    assert d.prompt.toPlainText() == "red fox\nin snow" and not d.reuse.isHidden() and d.compare.isHidden()
    d.love.click()
    assert json.loads((studio.APP / "favorites.json").read_text("utf8")) == [a.name]
    d.search.clear()
    until(lambda: d.list.count() == 3)
    d.onlyLoved.click()
    assert d.list.count() == 1 and d.list.item(0).text().startswith("★")
    d.onlyLoved.click()
    d.kind.setCurrentIndex(d.kind.findData("image"))
    d.list.selectAll()
    assert len(d.picked()) == 2 and not d.compare.isHidden() and d.reuse.isHidden()
    both = Compare(d, d.picked())
    both.show()
    app.processEvents()
    both.close()

    # Deleting asks first, and takes the notes along.
    d.list.clearSelection()
    next(d.list.item(i) for i in range(2) if d.list.item(i).data(Qt.UserRole)["key"] == a.name).setSelected(True)
    with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
        d.delete()
    assert a.is_file()

    def bin_it(self):
        Path(self.fileName()).unlink()
        return True

    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes), patch("media_library.QFile.moveToTrash", bin_it):
        d.delete()
    assert not a.exists() and not a.with_suffix(".txt").exists() and b.is_file() and len(d.rows) == 2
    assert json.loads((studio.APP / "favorites.json").read_text("utf8")) == []
    d.close()

    # Both buttons open the results, not the LoRA window beside them.
    with patch("media_library.MediaLibrary.exec", return_value=0), patch("media_library.MediaLibrary.show"):
        for button in (w.libraryButton, w.videos.libraryButton):
            with patch("media_library.MediaLibrary.__init__", side_effect=RuntimeError("results")) as made:
                try:
                    button.click()
                except RuntimeError:
                    pass
                assert made.called

    # A guide belongs to one chat and is kept with it, also before its first answer.
    w.guides.save([dict(id="g1", name="코딩", text="Show full code."), dict(id="g2", name="글", text="")])
    w.choose_guide("g1")
    assert w.guideButton.text() == "코딩" and w.guide_key(w.talk) == "g1"
    w.history = [dict(role="user", content="hi"), dict(role="assistant", content="yo")]
    w.save()
    first = w.talk.key
    assert w.book.tags[first]["guide"] == "g1"
    w.reset()
    assert w.guide_key(w.talk) == "" and w.guideButton.text() == "지침"
    assert w.switch_chat(first) and w.guideButton.text() == "코딩"
    menu = w.guideButton.menu_for_chat()
    assert [x.text() for x in menu.actions() if x.isChecked()] == ["코딩"]
    from guides import GuideDialog

    g = GuideDialog(w)
    g.add()
    g.name.setText("번역")
    g.name.textEdited.emit("번역")
    g.text.setPlainText("Translate only.")
    g.keep()
    assert [x["name"] for x in studio.Guides(studio.APP).items] == ["코딩", "글", "번역"]

    from settings_ui import SettingsWindow

    s = SettingsWindow(w, "general")
    # The update notice and the working files on their pages.
    s.updates.setChecked(False)
    assert s.dirty() and s.apply_changes() and not updates.enabled()
    with patch.object(updates, "latest", return_value="V99.1"):
        s.check_update()
        until(lambda: not w.updateButton.isHidden())
    assert "99.1" in w.updateButton.text() and "99.1" in s.updateNote.text()
    until(lambda: len(s.leftovers.rows) == 2)
    assert not s.leftovers.wipe.isEnabled()
    s.leftovers.list.item(0).setCheckState(Qt.Checked)
    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
        w.busy = True
        s.leftovers.clear()
        assert (out / "workflow-runs/aa").is_dir()  # Not while something runs.
        w.busy = False
        s.leftovers.clear()
    until(lambda: len(s.leftovers.rows) == 1)
    assert not (out / "workflow-runs/aa").exists() and (out / "workflow-runs/bb").is_dir()
    s.discard()
    w.close()
print("library, guides, updates, log OK")
