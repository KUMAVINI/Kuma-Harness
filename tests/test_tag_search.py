"""Tag search: tag collections are read as they are and fill the prompt."""

import app_path
import json
import os
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["KUMA_LANG"] = "ko"
os.environ["KUMA_STRATA_ROOT"] = temp.name
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QColor, QDropEvent, QImage
from PySide6.QtWidgets import QApplication, QDialog

app = QApplication([])
import studio
import tag_search
from tag_search import find, open_tags, prompt_of, read_book, toggle

root = Path(temp.name)
studio.APP = root / "app"
studio.APP.mkdir()
outside = root / "downloads"
outside.mkdir()


def webp(color):
    img = QImage(40, 30, QImage.Format_RGB32)
    img.fill(QColor(color))
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "WEBP")
    return "data:image/webp;base64," + bytes(data.toBase64()).decode()


def row(tag, desc, img=""):
    return dict(tag=tag, desc=desc, desc2=None, isSplit=False, img=img)


faces = {
    "title": "1",
    "categories": ["표정", "배경"],
    "presetsInitialized": True,
    "sections": [
        {"name": "웃음", "category": "표정", "preset": True, "rows": [
            row("smile", "미소", webp("orange")), row("grin", "활짝 웃음"),
            row("light_smile", "옅은 미소"),
        ]},
        {"name": "배경", "category": "배경", "rows": [
            row("night sky", "밤하늘", webp("navy")), {"tag": "", "desc": "빈 태그"}, "junk",
        ]},
    ],
}
people = {"title": "캐릭터", "categories": ["캐릭터"], "sections": [
    {"name": "캐릭터", "category": "캐릭터", "rows": [row("hatsune miku", "하츠네 미쿠")]},
]}
a = outside / "1. 태그 모음.json"
a.write_text(json.dumps(faces, ensure_ascii=False), "utf-8-sig")  # A BOM is fine.
b = outside / "2. 캐릭터.json"
b.write_text(json.dumps(people, ensure_ascii=False), "utf8")
bad = outside / "notes.json"
bad.write_text('{"hello": 1}', "utf8")

# Reading and finding, without a window.
book = read_book(a)
assert book["name"] == "1. 태그 모음" and [r["tag"] for r in book["rows"]] == [
    "smile", "grin", "light_smile", "night sky"
]
hits, total = find(book["rows"], "미소")
assert [r["tag"] for r in hits] == ["smile", "light_smile"] and total == 2
assert [r["tag"] for r in find(book["rows"], "light smile")[0]] == ["light_smile"]
assert [r["tag"] for r in find(book["rows"], "smile")[0]][0] == "smile"  # The tag first.
assert find(book["rows"], "표정 활짝")[0][0]["tag"] == "grin"  # Section words count.
assert find(book["rows"], "", most=2)[1] == 4 and len(find(book["rows"], "", most=2)[0]) == 2
# Extra search words are found but never go into the prompt.
extra = outside / "extra.json"
extra.write_text(json.dumps({"sections": [{"name": "품질", "category": "구도", "rows": [
    dict(row("고해상도", "highres"), keywords="고화질, 큰 이미지"), dict(row("흑백", "monochrome"), keywords=7),
]}]}, ensure_ascii=False), "utf8")
found = read_book(extra)["rows"]
assert [r["tag"] for r in find(found, "고화질")[0]] == ["고해상도"] and prompt_of(found[0]) == "highres"
assert len(found) == 2 and not find(found, "7")[0]  # A keywords value that is not text is left out.
extra.unlink()
assert toggle("", "smile") == ("smile", True)
assert toggle("1girl, ", "smile") == ("1girl, smile", True)
assert toggle("1girl, Smile, sky", "smile") == ("1girl, sky", False)
# A prompt of several tags goes in whole, without doubles, and comes out whole.
assert toggle("1girl, smile", "smile, open mouth") == ("1girl, smile, open mouth", True)
assert toggle("1girl, smile, open mouth", "Smile, open mouth") == ("1girl", False)
assert toggle("smile", "smile") == ("", False)
named = dict(tag="웃는 얼굴", desc="smile, open mouth", desc2="grin, teeth")
assert prompt_of(named) == "smile, open mouth" and prompt_of(named, True) == "grin, teeth"
assert prompt_of(dict(tag="smile", desc="미소", desc2="")) == "smile"  # No prompt: the name.
try:
    read_book(bad)
    raise AssertionError("not a collection")
except ValueError as e:
    assert "notes.json" in str(e)

with patch.object(studio, "models", lambda: ""):
    w = studio.Studio()
    w.mode(1)
    assert not w.tagsButton.isHidden()
    d = open_tags(w)
    assert d.isVisible() and not d.empty.isHidden() and d.list.isHidden()

    # Collections come in as they are; other files are named.
    assert d.take([a, bad]) == 1 and "notes.json" in d.note.text()
    folder = root / "Image/tags"
    assert (folder / a.name).read_bytes() == a.read_bytes()
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(b))])
    d.dropEvent(QDropEvent(QPointF(4, 4), Qt.CopyAction, data, Qt.LeftButton, Qt.NoModifier))
    assert sorted(p.name for p in folder.iterdir()) == sorted([a.name, b.name])
    assert d.tree.topLevelItemCount() == 3 and d.tree.topLevelItem(0).text(0) == "전체 (5)"

    # Narrowing by a category, then searching inside it.
    top = next(d.tree.topLevelItem(i) for i in range(3) if d.tree.topLevelItem(i).text(0).startswith("1."))
    face = top.child(0)
    assert face.text(0) == "표정 (3)" and face.child(0).text(0) == "웃음 (3)"
    d.tree.setCurrentItem(face)
    assert d.list.count() == 3
    d.search.setText("활짝")
    end = time.time() + 3
    while d.list.count() != 1 and time.time() < end:
        app.processEvents()
    assert d.list.item(0).data(Qt.UserRole)["tag"] == "grin"
    d.search.clear()
    d.show_rows()
    d.load_icons()
    smile = d.list.item(0)
    assert not smile.icon().isNull() and smile.text() == "smile\n미소"

    # Clicking puts the tag in the prompt, clicking again takes it out.
    w.input.setPlainText("1girl, park")
    d.use(smile)
    assert w.input.toPlainText() == "1girl, park, smile" and smile.text().startswith("✓ ")
    assert "smile" in w.status.text()
    d.use(d.list.item(2))
    assert w.input.toPlainText() == "1girl, park, smile, light_smile"
    d.use(smile)
    assert w.input.toPlainText() == "1girl, park, light_smile" and not smile.text().startswith("✓")

    # From another page it goes to the image studio first, not the chat.
    w.mode(0)
    w.input.setPlainText("a chat message")
    d.use(smile)
    assert w.pages.currentIndex() == 1 and w.input.toPlainText().endswith("light_smile, smile")
    w.mode(0)
    assert w.input.toPlainText() == "a chat message"

    # Each row shows its own picture, also after other lists were shown.
    def colors():
        d.load_icons()
        found = {}
        for i in range(d.list.count()):
            item = d.list.item(i)
            img = item.icon().pixmap(tag_search.ICON).toImage()
            c = img.pixelColor(img.width() // 2, img.height() // 2)
            found[item.data(Qt.UserRole)["tag"]] = (
                "orange" if c.red() > 230 and 150 < c.green() < 180 and c.blue() < 30
                else "navy" if c.red() < 20 and c.green() < 20 and c.blue() > 110
                else "blank" if c.name() == "#2a2f3a"
                else c.name()
            )
        return found

    for where in (face, top, d.tree.topLevelItem(0), face, d.tree.topLevelItem(0)):
        d.tree.setCurrentItem(where)
        seen = colors()
        assert seen.get("smile", "orange") == "orange", seen
        assert seen.get("night sky", "navy") == "navy", seen
        assert all(seen[k] == "blank" for k in seen if k not in ("smile", "night sky")), seen

    # The same window comes back, with the marks of the prompt as it is now.
    w.mode(1)
    w.input.setPlainText("night sky")
    assert open_tags(w) is d
    d.tree.setCurrentItem(d.tree.topLevelItem(0))
    marked = [d.list.item(i).data(Qt.UserRole)["tag"] for i in range(d.list.count()) if d.list.item(i).text().startswith("✓")]
    assert marked == ["night sky"]

    # Making a collection of one's own and adding tags one by one.
    from tag_search import TagEditor
    from PySide6.QtWidgets import QInputDialog, QMessageBox

    with patch.object(QInputDialog, "getText", return_value=("a:b", True)):
        assert d.create() is None and "쓸 수 없습니다" in d.note.text()
    with patch.object(QInputDialog, "getText", return_value=("내 태그", True)):
        mine = d.create()
    assert json.loads(mine.read_text("utf8")) == {"title": "내 태그", "categories": [], "sections": []}
    assert d.where() == {"book": "내 태그"}
    ed = TagEditor(d, d.found, where=d.where())
    assert ed.book.currentText() == "내 태그" and ed.category.count() == 0
    ed.save()
    assert "이름을 입력" in ed.warn.text()
    ed.tag.setText("윙크")
    ed.save()
    assert "카테고리" in ed.warn.text()
    ed.category.setCurrentText("표정")
    ed.section.setCurrentText("눈")
    ed.desc.setText("wink, one eye closed")
    shot = outside / "wink.png"
    QImage(600, 300, QImage.Format_RGB32).save(str(shot))
    ed.take_picture(shot)
    ed.save(again=True)
    assert ed.saved == 1 and not ed.tag.text() and not ed.img and ed.category.currentText() == "표정"
    assert ed.section.currentText() == "눈" and "윙크" in ed.note.text()
    ed.tag.setText("윙크")
    ed.save(again=True)
    assert "이미 있습니다" in ed.warn.text() and ed.saved == 1
    ed.tag.setText("썩소")
    ed.section.setCurrentText("")  # No section: the category's own.
    ed.save()
    assert ed.result() == QDialog.Accepted and ed.saved == 2
    d.after_edit("x")
    data = json.loads(mine.read_text("utf8"))
    assert data["categories"] == ["표정"]
    first = data["sections"][0]["rows"][0]
    assert data["sections"][0]["name"] == "눈" and data["sections"][1]["name"] == "표정"
    assert first["tag"] == "윙크" and first["desc"] == "wink, one eye closed" and first["isSplit"] is False
    assert first["img"].startswith("data:image/") and not tag_search.picture(first["img"]).isNull()
    assert QImage.fromData(QByteArray.fromBase64(first["img"].split(",", 1)[1].encode())).width() == 256
    assert data["sections"][1]["rows"][0]["tag"] == "썩소"
    assert d.where() == {"book": "내 태그"} and d.list.count() == 2

    # The prompt of a row goes in, not its Korean name.
    wink = next(d.list.item(i) for i in range(d.list.count()) if d.list.item(i).data(Qt.UserRole)["tag"] == "윙크")
    assert wink.text() == "윙크\nwink, one eye closed"
    w.input.setPlainText("1girl, one eye closed")
    d.use(wink)
    assert w.input.toPlainText() == "1girl, one eye closed, wink" and wink.text().startswith("✓ 윙크")
    d.use(wink)
    assert w.input.toPlainText() == "1girl" and not wink.text().startswith("✓")

    # The tree place given to the editor: a section picked there is filled in.
    top = next(d.tree.topLevelItem(i) for i in range(d.tree.topLevelItemCount()) if d.tree.topLevelItem(i).text(0).startswith("1."))
    d.tree.setCurrentItem(top.child(0).child(0))
    ed = TagEditor(d, d.found, where=d.where())
    assert (ed.book.currentText(), ed.category.currentText(), ed.section.currentText()) == ("1. 태그 모음", "표정", "웃음")

    # Changing a tag of a collection keeps what the file had of its own.
    copy = root / "Image/tags" / a.name
    grin = next(d.list.item(i) for i in range(d.list.count()) if d.list.item(i).data(Qt.UserRole)["tag"] == "grin")
    ed = TagEditor(d, d.found, row=grin.data(Qt.UserRole))
    assert ed.tag.text() == "grin" and not ed.book.isEnabled() and ed.section.currentText() == "웃음"
    ed.desc.setText("크게 웃음")
    ed.category.setCurrentText("새 표정")
    ed.save()
    data = json.loads(copy.read_text("utf8"))
    assert data["presetsInitialized"] is True and data["sections"][0]["preset"] is True
    assert [r["tag"] for r in data["sections"][0]["rows"]] == ["smile", "light_smile"]
    moved = data["sections"][-1]
    assert moved["category"] == "새 표정" and moved["rows"][0]["desc"] == "크게 웃음"
    assert moved["rows"][0]["isSplit"] is False and "새 표정" in data["categories"]

    # Deleting asks first; a file changed meanwhile is not touched.
    d.reload({})
    smile = next(d.list.item(i) for i in range(d.list.count()) if d.list.item(i).data(Qt.UserRole)["tag"] == "smile")
    with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
        d.delete(smile)
    assert "smile" in copy.read_text("utf8")
    stale = smile.data(Qt.UserRole)
    data = json.loads(copy.read_text("utf8"))
    data["sections"][0]["rows"].insert(0, {"tag": "new", "desc": ""})
    copy.write_text(json.dumps(data, ensure_ascii=False), "utf8")
    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
        d.delete(smile)
    assert "바뀌었습니다" in d.note.text()
    d.reload({})
    smile = next(d.list.item(i) for i in range(d.list.count()) if d.list.item(i).data(Qt.UserRole)["tag"] == "smile")
    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
        d.delete(smile)
    tags = [r["tag"] for s in json.loads(copy.read_text("utf8"))["sections"] for r in s["rows"] if isinstance(r, dict)]
    assert "smile" not in tags and "new" in tags and "light_smile" in tags
    assert not list((root / "Image/tags").glob("*.tmp"))

    # Many rows with pictures in a row, as in real collections: each keeps its own.
    hues = ["red", "lime", "blue", "yellow", "magenta", "cyan"]
    many = {"title": "colors", "categories": ["c"], "sections": [{"name": "c", "category": "c", "rows": [
        row(f"색 {i} {h}", h, webp(h)) for i in range(10) for h in hues
    ]}]}
    (root / "Image/tags/colors.json").write_text(json.dumps(many), "utf8")
    d.reload("colors")
    d.resize(900, 500)
    d.show()
    from PySide6.QtTest import QTest

    for spot in (0, 0.5, 1, 0):  # Scrolled down too: the rows there get theirs.
        bar = d.list.verticalScrollBar()
        bar.setValue(int(bar.maximum() * spot))
        QTest.qWait(150)
        view = d.list.viewport().rect()
        shown = [d.list.item(i) for i in range(d.list.count()) if d.list.visualItemRect(d.list.item(i)).intersects(view)]
        assert shown and (spot == 0 or shown[0] is not d.list.item(0))
        for item in shown:
            img = item.icon().pixmap(tag_search.ICON).toImage()
            got = img.pixelColor(img.width() // 2, img.height() // 2)
            want = QColor(item.data(Qt.UserRole)["desc"])
            assert max(abs(got.red() - want.red()), abs(got.green() - want.green()), abs(got.blue() - want.blue())) < 40, (spot, item.text(), got.name())

    # The picked panel: what was put in, each with its own way out.
    from tag_search import take_out

    assert take_out("a, b, c", "b, c", keep=["c"]) == "a, c"
    d.search.clear()
    d.show_rows()
    by = lambda name: next(d.list.item(i) for i in range(d.list.count()) if d.list.item(i).data(Qt.UserRole)["tag"] == name)
    w.input.setPlainText("1girl")
    QTest.qWait(400)
    assert not d.picked and d.pickedList.isHidden() and not d.pickedEmpty.isHidden()
    d.use(by("색 0 red"))
    d.use(by("색 0 lime"))
    assert w.input.toPlainText() == "1girl, red, lime"
    assert [x["name"] for x in d.picked.values()] == ["색 0 red", "색 0 lime"]
    assert d.pickedList.count() == 2 and d.pickedTitle.text() == "선택한 태그 2개"
    # Each picked one shows its picture too.
    from PySide6.QtWidgets import QLabel
    for i, color in enumerate(("red", "lime")):
        pic = d.pickedList.itemWidget(d.pickedList.item(i)).findChild(QLabel)
        img = pic.pixmap().toImage()
        got, want = img.pixelColor(img.width() // 2, img.height() // 2), QColor(color)
        assert img.width() == tag_search.PICKED and max(abs(got.red() - want.red()), abs(got.green() - want.green()), abs(got.blue() - want.blue())) < 40
    # A long name is cut with ... so its × stays inside the panel, at any width.
    from PySide6.QtWidgets import QPushButton
    key = next(iter(d.picked))
    d.picked[key]["name"] = "아주 긴 이름 " * 12
    d.show_picked()
    for width in (900, 1300):
        d.resize(width, 600)
        QTest.qWait(50)
        view = d.pickedList.viewport()
        for i in range(d.pickedList.count()):
            row = d.pickedList.itemWidget(d.pickedList.item(i))
            drop = row.findChild(QPushButton)
            right = drop.mapTo(view, drop.rect().topRight()).x()
            assert drop.isVisible() and 0 < right <= view.width(), (width, right, view.width())
    assert row.findChild(QLabel, "pickedName").toolTip() and "…" in d.pickedList.itemWidget(d.pickedList.item(0)).findChild(QLabel, "pickedName").text()
    d.picked[key]["name"] = "색 0 red"
    d.show_picked()
    # The same tag picked through another row stays while that one is picked.
    d.use(by("색 1 red"))
    assert w.input.toPlainText() == "1girl, red, lime" and len(d.picked) == 3
    d.unpick(next(iter(d.picked)))
    assert w.input.toPlainText() == "1girl, red, lime" and len(d.picked) == 2
    d.unpick(next(k for k, x in d.picked.items() if x["name"] == "색 0 lime"))
    assert w.input.toPlainText() == "1girl, red" and "lime" in w.status.text()
    assert not by("색 0 lime").text().startswith("✓") and by("색 1 red").text().startswith("✓")
    # Taken out by hand: the panel follows the prompt.
    w.input.setPlainText("1girl")
    QTest.qWait(400)
    assert not d.picked and d.pickedTitle.text() == "선택한 태그"
    assert not by("색 1 red").text().startswith("✓")
    d.use(by("색 2 blue"))
    d.use(by("색 2 cyan"))
    w.input.setPlainText(w.input.toPlainText() + ", night")
    d.unpick_all()
    assert w.input.toPlainText() == "1girl, night" and not d.picked and not d.clearPicked.isEnabled()

    # Opening again after a restart reads the copies.
    d.close()
    w.tagSearch = None
    tag_search._books.clear()
    d = open_tags(w)
    assert d.tree.topLevelItem(0).text(0) == "전체 (67)"
    w.close()
print("tag search OK")
