"""Choosing a studio image from a list of pictures."""

import app_path
import os
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["KUMA_LANG"] = "ko"
os.environ["KUMA_STRATA_ROOT"] = temp.name
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

app = QApplication([])
import studio
import image_picker
from image_picker import ImagePicker, pick_image, recent_images

root = Path(temp.name)
studio.APP = root / "app"
studio.APP.mkdir()


def made(name, color, prompt="x", age=0):
    img = QImage(320, 200, QImage.Format_RGB32)
    img.fill(QColor(color))
    path = studio.OUT / name
    img.save(str(path))
    if prompt is not None:
        path.with_suffix(".txt").write_text(prompt, "utf8")
    stamp = time.time() - age
    os.utime(path, (stamp, stamp))
    return path


with patch.object(studio, "models", lambda: ""):
    w = studio.Studio()
    assert recent_images(w) == [] and pick_image(w, w, "t") is None  # Nothing to show.
    old = made("old.png", "red", age=100)
    mid = made("mid.png", "lime", age=50)
    new = made("new.png", "blue", age=0)
    made("loose.png", "white", prompt=None)  # Not made in the studio.
    assert recent_images(w) == [new, mid, old]

    # The list shows them newest first, with the one on screen already chosen.
    w.lastimg = mid
    d = ImagePicker(w, w, "첫 이미지로 쓸 이미지", recent_images(w))
    assert d.list.count() == 3 and d.list.currentItem().data(Qt.UserRole) == str(mid)
    icon = d.list.item(0).icon().pixmap(image_picker.SIZE).toImage()
    assert icon.width() == image_picker.SIZE and icon.pixelColor(icon.width() // 2, icon.height() // 2) == QColor("blue")
    d.list.setCurrentRow(2)
    d.use()
    assert d.chosen == old and d.result() == d.DialogCode.Accepted
    d = ImagePicker(w, w, "t", recent_images(w))
    d.list.itemDoubleClicked.emit(d.list.item(0))
    assert d.chosen == new
    d = ImagePicker(w, w, "t", recent_images(w))
    with patch("image_picker.QFileDialog.getOpenFileName", return_value=(str(root / "x.jpg"), "")):
        d.from_file()
    assert d.chosen == root / "x.jpg"
    d = ImagePicker(w, w, "t", recent_images(w))
    d.reject()
    assert d.chosen is None

    # The video studio's button opens it and takes the chosen image.
    v = w.videos
    v.refresh()
    assert not v.current.isHidden() or not v.isVisible()
    with patch("image_picker.pick_image", return_value=old) as asked, patch.object(v, "attach") as attach:
        v.choose_studio_image()
    assert asked.called and attach.call_args.args == (str(old),)
    with patch("image_picker.pick_image", return_value=None), patch.object(v, "attach") as attach:
        v.choose_studio_image()
    assert not attach.called  # Cancelled.

    # The tag editor and the LoRA library choose their pictures the same way.
    import tag_search
    from tag_search import TagEditor

    folder = root / "Image/tags"
    tags = tag_search.TagSearch(w)
    tag_search.new_book(folder, "mine")
    tags.reload("mine")
    ed = TagEditor(tags, tags.found, where={"book": "mine"})
    with patch("image_picker.pick_image", return_value=mid):
        ed.picture_from_studio()
    assert ed.img.startswith("data:image/")

    import lora_library

    lib = lora_library.LoraLibrary(w)
    lib.info = dict(path=root / "Image/loras/a.safetensors", name="a")
    with patch("image_picker.pick_image", return_value=new), patch.object(lib, "set_picture") as chosen:
        lib.picture_from_studio()
    assert chosen.call_args.args == (new,)
    w.close()
print("image picker OK")
