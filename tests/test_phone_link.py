"""The phone page: code, keys, making an image, pictures, and what is refused."""

import app_path
import http.client
import json
import os
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["KUMA_LANG"] = "ko"
os.environ["KUMA_STRATA_ROOT"] = temp.name
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

app = QApplication([])
import phone_link
import studio
from phone_link import PhoneLink, allowed

root = Path(temp.name)
studio.APP = root / "app"
studio.APP.mkdir()

# Who may connect.
for ip in ("127.0.0.1", "192.168.0.7", "10.1.2.3", "172.20.0.5", "100.101.102.103", "::1", "::ffff:192.168.0.9"):
    assert allowed(ip), ip
for ip in ("8.8.8.8", "1.1.1.1", "100.128.0.1", "2001:4860::8888", "nonsense"):
    assert not allowed(ip), ip


def request(port, method, path, body=None, key="", origin=True):
    """From another thread, as the phone; the window keeps running meanwhile."""
    box = {}

    def go():
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        headers = {}
        if body is not None:
            headers["Content-Type"] = "application/json"
            if origin:
                headers["X-Kuma"] = "1"
        if key:
            headers["Cookie"] = f"{phone_link.COOKIE}={key}"
        c.request(method, path, json.dumps(body) if body is not None else None, headers)
        r = c.getresponse()
        box.update(status=r.status, data=r.read(), cookie=r.getheader("Set-Cookie") or "", kind=r.getheader("Content-Type"))
        c.close()

    t = threading.Thread(target=go)
    t.start()
    while t.is_alive():
        QTest.qWait(10)
    if "json" in (box.get("kind") or ""):
        box["json"] = json.loads(box["data"])
    return box


with patch.object(studio, "models", lambda: ""):
    w = studio.Studio()
    assert w.phoneButton.accessibleName() == "휴대폰 연결" and not w.phone.running  # Off unless asked.
    w.artModel.addItem("WAI", dict(turbo=False, name="WAI", path="WAI"))
    w.artModel.addItem("Other", dict(turbo=False, name="Other", path="Other"))
    w.artModel.setCurrentIndex(w.artModel.findText("WAI"))
    w.mode(1)
    prefs = QSettings(str(root / "phone.ini"), QSettings.IniFormat)
    link = w.phone = PhoneLink(w, prefs)
    assert link.start("127.0.0.1", 0) == ""
    port = link.port()

    # The page itself is open; everything else needs the code.
    r = request(port, "GET", "/")
    assert r["status"] == 200 and b"kuma" in r["data"] and "휴대폰 연결".encode() in r["data"]
    assert request(port, "GET", "/api/state")["status"] == 401
    assert request(port, "GET", "/img/x.png")["status"] == 401
    assert request(port, "POST", "/api/make", {"prompt": "a cat"})["status"] == 401
    # A wrong code, and a form from another site, get nothing.
    r = request(port, "POST", "/api/login", {"code": "000000" if link.code != "000000" else "111111"})
    assert r["status"] == 401 and "맞지 않습니다" in r["json"]["error"] and not r["cookie"]
    assert request(port, "POST", "/api/login", {"code": link.code}, origin=False)["status"] == 403
    r = request(port, "POST", "/api/login", {"code": link.code})
    assert r["status"] == 200 and "HttpOnly" in r["cookie"] and "SameSite=Strict" in r["cookie"]
    key = r["cookie"].split(";")[0].split("=", 1)[1]
    assert key not in prefs.value("phone/keys")  # Only a digest is kept.

    # State: the PC's models and sizes, and the recent images.
    made = studio.OUT / "cat.png"
    img = QImage(900, 600, QImage.Format_RGB32)
    img.fill(QColor("orange"))
    img.save(str(made))
    made.with_suffix(".txt").write_text("a cat on a roof", "utf8")
    (studio.OUT / "loose.png").write_bytes(made.read_bytes())  # Not from the studio: not shown.
    r = request(port, "GET", "/api/state", key=key)
    s = r["json"]
    assert r["status"] == 200 and s["models"] == ["WAI", "Other"] and s["model"] == "WAI" and not s["busy"]
    assert [i["name"] for i in s["images"]] == ["cat.png"] and s["images"][0]["prompt"] == "a cat on a roof"
    assert link.phones() == 1

    # Pictures: small and whole, and nothing outside the results.
    r = request(port, "GET", "/img/cat.png?small=1", key=key)
    small = QImage.fromData(r["data"])
    assert r["kind"] == "image/jpeg" and max(small.width(), small.height()) == 360
    r = request(port, "GET", "/img/cat.png", key=key)
    assert r["kind"] == "image/png" and QImage.fromData(r["data"]).width() == 900
    for bad in ("/img/loose.png", "/img/..%2Fphone.ini", "/img/..%5C..%5Cx.png", "/img/cat.txt"):
        assert request(port, "GET", bad, key=key)["status"] == 404, bad

    # Deleting from the phone: to the Recycle Bin (here, a stand-in), with its settings.
    binned = []

    class Bin:
        """QFile with a Recycle Bin that only notes and removes."""

        def __init__(self, name):
            self.name = name

        def moveToTrash(self):
            binned.append(Path(self.name).name)
            os.remove(self.name)
            return True

    for name in ("dog.png", "fox.png"):
        (studio.OUT / name).write_bytes(made.read_bytes())
        (studio.OUT / name).with_suffix(".txt").write_text("a dog", "utf8")
    w.refresh_gallery()  # fox is in the gallery, dog only on disk once fox is listed.
    with patch.object(studio, "QFile", Bin), patch.object(phone_link, "QFile", Bin):
        assert request(port, "POST", "/api/delete", {"name": "fox.png"})["status"] == 401
        for name in ("fox.png", "dog.png"):
            r = request(port, "POST", "/api/delete", {"name": name}, key=key)
            assert r["status"] == 200, r
            assert not (studio.OUT / name).exists() and not (studio.OUT / name).with_suffix(".txt").exists()
        for bad in ("fox.png", "loose.png", "../phone.ini", ""):
            assert request(port, "POST", "/api/delete", {"name": bad}, key=key)["status"] == 409, bad
    assert sorted(binned) == ["dog.png", "dog.txt", "fox.png", "fox.txt"] and (studio.OUT / "cat.png").exists()
    assert [i["name"] for i in request(port, "GET", "/api/state", key=key)["json"]["images"]] == ["cat.png"]

    # Tags: found on the PC, put in the phone's own prompt there.
    from tag_search import image_data

    assert request(port, "GET", "/api/tags")["status"] == 401
    r = request(port, "GET", "/api/tags", key=key)
    assert r["status"] == 200 and r["json"]["empty"] and r["json"]["rows"] == []
    tags = Path(w.extras.loras).parent / "tags"
    tags.mkdir(parents=True, exist_ok=True)
    dot = QImage(40, 40, QImage.Format_RGB32)
    dot.fill(QColor("green"))
    rows = [{"tag": "웃음", "desc": "smile, open mouth", "img": image_data(dot)},
            {"tag": "윙크", "desc": "wink", "img": "data:image/svg+xml;base64,PHN2Zy8+"}]
    rows += [{"tag": f"배경 {i}", "desc": f"background {i}"} for i in range(70)]
    book = {"title": "fake", "categories": ["표정", "배경"], "sections": [
        {"name": "얼굴", "category": "표정", "rows": rows[:2]},
        {"name": "배경", "category": "배경", "rows": rows[2:]},
    ]}
    (tags / "fake.json").write_text(json.dumps(book, ensure_ascii=False), "utf8")
    d = request(port, "GET", "/api/tags?q=smile", key=key)["json"]
    assert d["total"] == 1 and d["rows"][0]["tag"] == "웃음" and d["rows"][0]["prompt"] == "smile, open mouth"
    assert d["places"] == [{"name": "fake", "categories": ["표정", "배경"]}]
    r = request(port, "GET", d["rows"][0]["img"], key=key)
    assert r["status"] == 200 and r["kind"] in ("image/webp", "image/png")
    assert QImage.fromData(r["data"]).width() == 40
    d = request(port, "GET", "/api/tags?q=" + "%EC%9C%99%ED%81%AC", key=key)["json"]  # 윙크
    assert d["total"] == 1 and d["rows"][0]["img"] == ""  # Not an image kind we serve.
    assert request(port, "GET", "/tagimg?b=fake&s=0&r=1", key=key)["status"] == 404
    assert request(port, "GET", "/tagimg?b=fake&s=x&r=1", key=key)["status"] == 404
    assert request(port, "GET", "/tagimg?b=fake&s=0&r=0")["status"] == 401
    d = request(port, "GET", "/api/tags?category=%EB%B0%B0%EA%B2%BD", key=key)["json"]  # 배경
    assert d["total"] == 70 and len(d["rows"]) == phone_link.TAGS_AT_ONCE
    more = request(port, "GET", f"/api/tags?category=%EB%B0%B0%EA%B2%BD&from={len(d['rows'])}", key=key)["json"]
    assert len(more["rows"]) == 10 and "places" not in more
    assert not {x["id"] for x in d["rows"]} & {x["id"] for x in more["rows"]}
    assert request(port, "GET", "/api/tags?book=other", key=key)["json"]["total"] == 0
    assert w.input.toPlainText() == ""  # The PC's prompt is not touched.

    # LoRAs: those that fit the model, with the library's notes and picture.
    import struct

    from lora_library import Library

    def safetensors(path, names):
        head = json.dumps({n: {"dtype": "F16", "shape": [1], "data_offsets": [0, 2]} for n in names}).encode()
        path.write_bytes(struct.pack("<Q", len(head)) + head + b"\0\0")

    lo = Path(w.extras.loras)
    lo.mkdir(parents=True, exist_ok=True)
    for name in ("aa", "bb", "cc", "dd"):
        safetensors(lo / f"{name}.safetensors", ["lora_unet_input_blocks_7_1_proj_in.lora_down.weight"])
    safetensors(lo / "anima_only.safetensors", ["blocks.0.cross_attn.q_proj.lora_down.weight"])
    Library(lo).set_note("aa", weight=0.6, trigger="aa style, flat color", memo="watercolor look")
    face = QImage(300, 200, QImage.Format_RGB32)
    face.fill(QColor("purple"))
    face.save(str(lo / "aa.png"))
    w.artModel.addItem("Anima", dict(anima=True, turbo=False, name="Anima", path="Anima"))
    w.extras.list_loras()
    assert request(port, "GET", "/api/loras?model=WAI")["status"] == 401
    d = request(port, "GET", "/api/loras?model=WAI", key=key)["json"]["loras"]
    assert [x["name"] for x in d] == ["aa", "bb", "cc", "dd"], d
    assert d[0]["weight"] == 0.6 and d[0]["trigger"] == "aa style, flat color" and d[0]["memo"] == "watercolor look"
    assert d[0]["img"] and not d[1]["img"]
    r = request(port, "GET", d[0]["img"], key=key)
    assert r["kind"] == "image/jpeg" and max(QImage.fromData(r["data"]).width(), QImage.fromData(r["data"]).height()) == 200
    for bad in ("/lorapic?n=bb", "/lorapic?n=..%2Faa", "/lorapic?n="):
        assert request(port, "GET", bad, key=key)["status"] == 404, bad
    assert request(port, "GET", "/lorapic?n=aa")["status"] == 401
    assert [x["name"] for x in request(port, "GET", "/api/loras?model=Anima", key=key)["json"]["loras"]] == ["anima_only"]
    assert request(port, "GET", "/api/loras?model=Missing", key=key)["json"]["loras"] == []
    s = request(port, "GET", "/api/state", key=key)["json"]
    assert s["loras"] == [] and s["loraMost"] == 3

    # Making an image goes the way of the generate button.
    jobs = []
    with patch.object(w, "submit", side_effect=lambda job: (jobs.append(job), w.lock(True))):
        r = request(port, "POST", "/api/make", {"prompt": "a fox in snow", "model": "Other", "size": "832 × 1216"}, key=key)
        assert r["status"] == 200, r
        assert len(jobs) == 1 and jobs[0]["prompt"] == "a fox in snow" and jobs[0]["art"]
        assert w.artModel.currentText() == "Other" and w.input.toPlainText() == "a fox in snow"
        assert request(port, "GET", "/api/state", key=key)["json"]["busy"]
        with patch.object(w, "interrupt") as stopped:
            assert request(port, "POST", "/api/stop", {}, key=key)["status"] == 200 and stopped.called
    w.lock(False)
    # LoRAs chosen on the phone replace the PC's rows; none sent keeps them.
    def make(body):
        r = request(port, "POST", "/api/make", body, key=key)
        w.lock(False)
        return r

    with patch.object(w, "submit", side_effect=lambda job: (jobs.append(job), w.lock(True))):
        body = {"prompt": "a fox", "model": "WAI", "loras": [["aa", 0.5], ["aa", 1], ["bb", 9]]}
        assert make(body)["status"] == 200
        assert jobs[-1]["extra"]["loras"] == [["aa", 0.5], ["bb", 2.0]], jobs[-1]
        assert request(port, "GET", "/api/state", key=key)["json"]["loras"] == [["aa", 0.5], ["bb", 2.0]]
        assert make({"prompt": "a fox"})["status"] == 200
        assert jobs[-1]["extra"]["loras"] == [["aa", 0.5], ["bb", 2.0]]
        assert make({"prompt": "a fox", "loras": []})["status"] == 200
        assert jobs[-1]["extra"]["loras"] == []
        r = make({"prompt": "a", "loras": [["anima_only", 1]]})
        assert r["status"] == 409 and "맞지 않는" in r["json"]["error"]
        r = make({"prompt": "a", "loras": [[n, 1] for n in ("aa", "bb", "cc", "dd")]})
        assert r["status"] == 409 and "3개까지" in r["json"]["error"]
        n = len(jobs)
        r = make({"prompt": "a", "model": "Anima", "loras": [["anima_only", 0.7]]})
        assert r["status"] == 200 and jobs[-1]["extra"]["loras"] == [["anima_only", 0.7]] and len(jobs) == n + 1
    w.artModel.setCurrentIndex(w.artModel.findText("WAI"))

    # Chat: goes on in the chat open on the PC, without files or tools.
    assert request(port, "GET", "/api/chat")["status"] == 401
    w.model.addItem("Qwen", "qwen-key")
    c = request(port, "GET", "/api/chat", key=key)["json"]
    assert "Qwen" in c["models"] and c["messages"] == [] and c["live"] is None
    w.mode(0)
    w.input.setPlainText("PC draft")
    w.edit.setChecked(True)  # Turns tools off, so tools come after.
    w.toolsBox.setChecked(True)
    w.file = root / "outside.txt"  # Would be refused, and must not go along.
    chats = []
    with patch.object(w, "submit", side_effect=lambda job: chats.append(job)):
        r = request(port, "POST", "/api/chat", {"text": "hello there", "model": "Qwen"}, key=key)
        assert r["status"] == 200, r
        job = chats[-1]
        assert job["prompt"] == "hello there" and not job["art"] and job["talk"] is w.talk and job["key"] == "qwen-key"
        assert not job["tools"] and job["data"] is None and job["file"] is None and not job["editing"] and job["images"] == ()
        assert w.input.toPlainText() == "PC draft" and w.file == root / "outside.txt" and w.edit.isChecked()
        assert w.toolsBox.isChecked()
        for body, words in (({"text": " "}, "입력"), ({"text": "x" * 30000}, "너무 깁니다"), ({"text": "a", "model": "Nope"}, "PC에 없습니다")):
            r = request(port, "POST", "/api/chat", body, key=key)
            assert r["status"] == 409 and words in r["json"]["error"], (body, r["json"])
        assert len(chats) == 1
    w.edit.setChecked(False)
    w.file = None
    w.history = [dict(role="user", content="hi"), dict(role="assistant", content="<think>hmm</think>hello back", display="Qwen")]
    c = request(port, "GET", "/api/chat", key=key)["json"]
    assert [(m["me"], m["text"]) for m in c["messages"]] == [(True, "hi"), (False, "hello back")] and c["total"] == 2
    w.running, w.live = dict(art=0, talk=w.talk, shown="and now?", name="Qwen"), "so<think>still"
    c = request(port, "GET", "/api/chat", key=key)["json"]
    assert c["live"] == {"asked": "and now?", "text": "so", "name": "Qwen"} and not c["elsewhere"]
    with patch.object(w, "interrupt") as stopped:
        assert request(port, "POST", "/api/chat/stop", {}, key=key)["status"] == 200 and stopped.called
    w.running, w.live = None, ""
    assert request(port, "POST", "/api/chat/stop", {}, key=key)["status"] == 409
    # A new chat, unless the PC holds unsent typing.
    r = request(port, "POST", "/api/chat/new", {}, key=key)
    assert r["status"] == 409 and "보내지 않은" in r["json"]["error"] and w.history
    w.input.setPlainText("")
    assert request(port, "POST", "/api/chat/new", {}, key=key)["status"] == 200 and not w.history
    w.toolsBox.setChecked(False)
    w.mode(1)
    # What is refused, with the reason.
    for body, words in (
        ({"prompt": "  "}, "설명을 입력"),
        ({"prompt": "x" * 5000}, "너무 깁니다"),
        ({"prompt": "a", "model": "Missing"}, "PC에 없습니다"),
        ({"prompt": "a", "size": "2048 × 2048"}, "1.6MP"),
        ({"prompt": "a", "size": "abc"}, "1024 x 1536"),
    ):
        r = request(port, "POST", "/api/make", body, key=key)
        assert r["status"] == 409 and words in r["json"]["error"], (body, r["json"])
    w.base = QImage(64, 64, QImage.Format_RGB32)
    r = request(port, "POST", "/api/make", {"prompt": "a"}, key=key)
    assert r["status"] == 409 and "수정하는 중" in r["json"]["error"]
    w.base = None
    assert request(port, "POST", "/api/stop", {}, key=key)["status"] == 409

    # Guessing the code: locked for a while, then a new code on the PC.
    link.fails = link.failsTotal = 0
    for _ in range(5):
        request(port, "POST", "/api/login", {"code": "x"})
    r = request(port, "POST", "/api/login", {"code": link.code})
    assert r["status"] == 401 and "잠시 후" in r["json"]["error"]
    link.lockedUntil = 0
    old = link.code
    link.failsTotal = 29
    request(port, "POST", "/api/login", {"code": "x"})
    assert link.code != old

    # The key lasts across restarts, until the codes are renewed.
    link.stop()
    again = PhoneLink(w, prefs)
    w.phone = again
    assert again.start("127.0.0.1", 0) == ""
    assert request(again.port(), "GET", "/api/state", key=key)["status"] == 200
    again.renew()
    assert request(again.port(), "GET", "/api/state", key=key)["status"] == 401
    again.stop()
    assert not again.running

    # The window on the PC: on, address and code, off.
    from PySide6.QtWidgets import QDialog

    from interface import Switch

    seen = {}

    def look(dlg):
        switch = next(x for x in dlg.findChildren(Switch) if not x.text())
        keep = next(x for x in dlg.findChildren(Switch) if x.text())
        keep.click()
        seen["auto"] = again.prefs.value("phone/auto") == "true"
        keep.click()
        with patch.object(phone_link, "addresses", lambda: ["192.168.0.20"]), patch.object(
            again, "start", lambda host="0.0.0.0", port=None: PhoneLink.start(again, "127.0.0.1", 0)
        ):
            switch.click()
            texts = [x.text() for x in dlg.findChildren(phone_link_label_type())]
            seen["on"] = again.running and any("192.168.0.20" in t for t in texts) and any(again.code[:3] in t for t in texts)
            switch.click()
            seen["off"] = not again.running
        return 0

    def phone_link_label_type():
        from PySide6.QtWidgets import QLabel

        return QLabel

    with patch.object(QDialog, "exec", look):
        phone_link.open_phone(w)
    assert seen == {"auto": True, "on": True, "off": True}, seen
    assert again.prefs.value("phone/auto") == "false"
    assert again.changed is None

    # The same controls in Settings, under 웹페이지; they work without Save.
    from settings_ui import SettingsWindow

    s = SettingsWindow(w, "web")
    assert s.stack.currentWidget() is s.webPage and again.changed is s.webShow
    switch = next(x for x in s.webPage.findChildren(Switch) if not x.text())
    with patch.object(phone_link, "addresses", lambda: ["192.168.0.20"]), patch.object(
        again, "start", lambda host="0.0.0.0", port=None: PhoneLink.start(again, "127.0.0.1", 0)
    ):
        switch.click()
        texts = [x.text() for x in s.webPage.findChildren(phone_link_label_type())]
        assert again.running and any("192.168.0.20" in t for t in texts)
        assert not s.dirty()
        switch.click()
        assert not again.running
    s.done(0)
    assert again.changed is None
    w.close()
print("phone link OK")
