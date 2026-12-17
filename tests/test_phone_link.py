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
    assert d["rows"][0]["whole"] is False
    # Rows kept whole, as made from a note folder: not split at their commas.
    book["sections"][0]["rows"].append({"tag": "구름", "desc": "(clouds, sky:1.2)", "literal": True})
    (tags / "fake.json").write_text(json.dumps(book, ensure_ascii=False), "utf8")
    d = request(port, "GET", "/api/tags?q=clouds", key=key)["json"]
    assert d["rows"][0]["whole"] is True and d["rows"][0]["prompt"] == "(clouds, sky:1.2)"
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

    # Files from the phone: sent as they are, up to 50 MB, kept in their own folder.
    def fetch(path, data=b"", headers=None, method="POST", signed=True, origin=True):
        box = {}

        def go():
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
            h = dict(headers or {})
            if origin:
                h["X-Kuma"] = "1"
            if signed:
                h["Cookie"] = f"{phone_link.COOKIE}={key}"
            c.request(method, path, data if method == "POST" else None, h)
            r = c.getresponse()
            box.update(status=r.status, data=r.read(), headers=dict(r.getheaders()))
            c.close()

        t = threading.Thread(target=go)
        t.start()
        while t.is_alive():
            QTest.qWait(10)
        if "json" in box["headers"].get("Content-Type", ""):
            box["json"] = json.loads(box["data"])
        return box

    from urllib.parse import quote as q

    png = made.read_bytes()
    uploads = studio.OUT / "Phone" / "uploads"
    assert fetch("/api/upload?name=a.png", png, signed=False)["status"] == 401
    assert fetch("/api/upload?name=a.png", png, origin=False)["status"] == 403
    r = fetch("/api/upload?name=" + q("내 사진.jpeg"), png)  # A PNG, whatever its name says.
    assert r["status"] == 200 and r["json"]["kind"] == "image" and r["json"]["name"] == "내 사진.png", r
    photo = r["json"]["id"]
    assert (uploads / photo).read_bytes() == png
    r = fetch("/api/upload?name=" + q("../../notes.txt"), "할 일: 고양이 그리기".encode())
    assert r["status"] == 200 and r["json"]["kind"] == "file" and (uploads / r["json"]["id"]).parent == uploads
    note = r["json"]["id"]
    for name, data, words in (
        ("x.heic", b"\0\0\0\x18ftypheic" + b"\0" * 40, "HEIC"),
        ("x.png", b"not a picture at all", "이미지 파일이 아닙니다"),
        ("run.exe", b"hello", "실행 파일"),
        ("run.txt", b"MZ\x90\0" + b"\0" * 60, "실행 파일"),
    ):
        r = fetch("/api/upload?name=" + name, data)
        assert r["status"] == 415 and words in r["json"]["error"], (name, r)
    before = sorted(p.name for p in uploads.iterdir())
    assert all(not n.startswith(".") for n in before) and len(before) == 2  # Refused ones are not kept.
    import socket as sk

    with sk.create_connection(("127.0.0.1", port)) as s:  # Too big: refused before reading it.
        s.sendall(f"POST /api/upload?name=big.bin HTTP/1.1\r\nHost: x\r\nX-Kuma: 1\r\nCookie: {phone_link.COOKIE}={key}\r\nContent-Length: {50 * 1024 * 1024 + 1}\r\n\r\n".encode())
        reply = b""
        while b"\r\n\r\n" not in reply:
            QTest.qWait(10)
            reply += s.recv(4096)
    assert reply.startswith(b"HTTP/1.0 413") or reply.startswith(b"HTTP/1.1 413"), reply[:40]
    stale = uploads / "0123456789ab-old.txt"
    stale.write_text("old", "utf8")
    os.utime(stale, (time.time() - 4 * 86400,) * 2)
    assert fetch("/api/upload?name=new.txt", b"new")["status"] == 200 and not stale.exists()

    # A photo to edit, and photos to follow: the request takes them, the PC keeps its own.
    s = request(port, "GET", "/api/state", key=key)["json"]
    assert "WAI" in s["edits"] and s["refMost"] == 4
    w.artModel.addItem("Krea", dict(turbo=False, name="Krea", path="Krea", krea=True))
    assert request(port, "GET", "/api/state", key=key)["json"]["krea"] == ["Krea"]
    sent = []
    with patch.object(w, "submit", side_effect=lambda job: (sent.append(job), w.lock(True))):
        r = request(port, "POST", "/api/make", {"prompt": "make it night", "model": "WAI", "size": "832 × 1216", "base": photo}, key=key)
        w.lock(False)
        assert r["status"] == 200, r
        assert sent[-1]["source"] and sent[-1]["source"][0].width() == 900 and w.base is None
        r = request(port, "POST", "/api/make", {"prompt": "a", "model": "WAI", "refs": [photo]}, key=key)
        assert r["status"] == 409 and "Krea 2" in r["json"]["error"]
        r = request(port, "POST", "/api/make", {"prompt": "a", "base": "0123456789ab-gone.png"}, key=key)
        assert r["status"] == 409 and "다시 올려" in r["json"]["error"]
        r = request(port, "POST", "/api/make", {"prompt": "a", "base": note}, key=key)
        assert r["status"] == 409 and "다시 올려" in r["json"]["error"]  # Not a picture.
        w.refs = [(QImage(8, 8, QImage.Format_RGB32), "pc.png")]
        r = request(port, "POST", "/api/make", {"prompt": "same cat", "model": "Krea", "refs": [photo, photo]}, key=key)
        w.lock(False)
        assert r["status"] == 200, r
        assert len(sent[-1]["refs"]) == 2 and [p for _, p in w.refs] == ["pc.png"]
        r = request(port, "POST", "/api/make", {"prompt": "a", "model": "Krea", "refs": [photo] * 5}, key=key)
        assert r["status"] == 409 and "4장까지" in r["json"]["error"]
    w.refs = []
    w.show_refs()
    w.artModel.setCurrentIndex(w.artModel.findText("WAI"))

    # Files in the chat: this message only, and what was on the PC stays.
    w.mode(0)
    w.input.docs = [(root / "pc-note.txt", "pc")]
    chats = []
    with patch.object(w, "submit", side_effect=lambda job: chats.append(job)):
        r = request(port, "POST", "/api/chat", {"text": "what is this?", "model": "Qwen", "files": [photo]}, key=key)
        assert r["status"] == 409 and "Vision" in r["json"]["error"]
        with patch.object(type(w.input), "supported", lambda self: True):
            r = request(port, "POST", "/api/chat", {"text": "", "model": "Qwen", "files": [photo, note]}, key=key)
        assert r["status"] == 200, r
        job = chats[-1]
        assert len(job["images"]) == 1 and job["images"][0].startswith(b"\x89PNG")
        assert len(job["docs"]) == 1 and "고양이" in job["docs"][0][1] and job["prompt"]
        assert w.input.docs == [(root / "pc-note.txt", "pc")] and w.input.images == []
        r = request(port, "POST", "/api/chat", {"text": "a", "files": ["../phone.ini"]}, key=key)
        assert r["status"] == 409 and "다시 올려" in r["json"]["error"]
        r = request(port, "POST", "/api/chat", {"text": "a", "files": [note] * 9}, key=key)
        assert r["status"] == 409 and "8개까지" in r["json"]["error"]
    w.input.docs = []
    w.mode(1)

    # Made videos: listed, played in pieces, kept; others turned into MP4 first.
    vf = w.videos.folder
    (vf / "Exports" / "run1").mkdir(parents=True, exist_ok=True)
    (vf / "ref-videos").mkdir(parents=True, exist_ok=True)
    clip = vf / "Exports" / "run1" / "film.mp4"
    clip.write_bytes(bytes(range(256)) * 4)
    raw = vf / "H3_20261217_101010_000001_5.avi"
    raw.write_bytes(b"RIFF....AVI fake")
    (vf / "ref-videos" / "skip.mp4").write_bytes(b"x")
    v = {x["id"]: x for x in request(port, "GET", "/api/videos", key=key)["json"]["videos"]}
    assert set(v) == {"Exports/run1/film.mp4", raw.name} and v["Exports/run1/film.mp4"]["plays"] and not v[raw.name]["plays"]
    r = fetch("/video?v=" + q("Exports/run1/film.mp4"), method="GET")
    assert r["status"] == 200 and r["data"] == clip.read_bytes() and r["headers"]["Content-Type"] == "video/mp4"
    r = fetch("/video?v=" + q("Exports/run1/film.mp4"), method="GET", headers={"Range": "bytes=10-19"})
    assert r["status"] == 206 and r["data"] == bytes(range(10, 20)) and r["headers"]["Content-Range"] == "bytes 10-19/1024"
    r = fetch("/video?v=" + q("Exports/run1/film.mp4") + "&dl=1", method="GET", headers={"Range": "bytes=-4"})
    assert r["status"] == 206 and r["data"] == bytes(range(252, 256)) and "attachment" in r["headers"]["Content-Disposition"]
    assert fetch("/video?v=" + q("Exports/run1/film.mp4"), method="GET", headers={"Range": "bytes=2000-"})["status"] == 416
    for bad in ("../phone.ini", "ref-videos/skip.mp4", "Exports/../../phone.ini", ""):
        assert fetch("/video?v=" + q(bad), method="GET")["status"] == 404, bad
    assert fetch("/video?v=" + q("Exports/run1/film.mp4"), method="GET", signed=False)["status"] == 401
    assert fetch("/video?v=" + q(raw.name), method="GET")["status"] == 409  # Not yet turned into MP4.

    def until_ready():
        for _ in range(300):
            r = request(port, "POST", "/api/video/prepare", {"v": raw.name}, key=key)
            if r["status"] != 200 or r["json"]["ready"]:
                return r
            QTest.qWait(20)
        raise AssertionError("never ready")

    import subprocess as sp

    import video_local

    def no_ffmpeg(root):
        raise ValueError("Image 폴더에 로컬 ffmpeg.exe가 필요합니다.")

    with patch.object(video_local, "ffmpeg", no_ffmpeg):
        r = until_ready()
    assert r["status"] == 409 and "ffmpeg" in r["json"]["error"], r
    calls = []

    def fake_run(args, **kw):
        calls.append(args)
        Path(args[-1]).write_bytes(b"converted mp4")
        return sp.CompletedProcess(args, 0, b"", b"")

    with patch.object(video_local, "ffmpeg", lambda root: Path("ffmpeg.exe")), patch.object(phone_link.subprocess, "run", fake_run):
        assert until_ready()["json"]["ready"]
    assert calls and "libx264" in calls[0] and "+faststart" in calls[0] and calls[0][calls[0].index("-i") + 1] == str(raw)
    r = fetch("/video?v=" + q(raw.name) + "&dl=1", method="GET")
    assert r["status"] == 200 and r["data"] == b"converted mp4"
    assert raw.stem + ".mp4" in r["headers"]["Content-Disposition"]
    assert len(list((studio.OUT / "Phone" / "videos").glob("*.mp4"))) == 1

    # Workflows: made on the PC, run from the phone, followed step by step.
    import workflows as wf

    ask, draw, film = wf.node("ask"), wf.node("make", model="WAI"), wf.node("video")
    pic_in = wf.node("open")
    story = dict(id="flow-story", name="고양이 이야기", nodes=[ask, draw, film], links=[wf.link(ask, draw, "text"), wf.link(draw, film, "image")])
    redo = dict(id="flow-redo", name="사진 다듬기", nodes=[pic_in, wf.node("enlarge")], links=[])
    redo["links"] = [wf.link(pic_in, redo["nodes"][1], "image")]
    kept_flows = w.workflows.items
    w.workflows.items = [story, redo]
    d = request(port, "GET", "/api/flows", key=key)["json"]
    assert [f["name"] for f in d["flows"]] == ["고양이 이야기", "사진 다듬기"] and not d["flowBusy"]
    assert d["flows"][0]["asks"] and not d["flows"][0]["picture"] and d["flows"][1]["picture"] and not d["flows"][1]["asks"]
    assert [b["title"] for b in d["flows"][0]["boxes"] if b["work"]] == ["만들기", "영상"]
    submitted = []

    def fake_submit(flow, text, start):
        submitted.append((flow, text, start))
        w.running = dict(flow=flow, art=1)

    with patch.object(w, "submit_flow", fake_submit), patch.object(wf, "problem", lambda *a: None):
        r = request(port, "POST", "/api/flow/run", {"id": "flow-story", "text": "  a cat on the moon ", "photo": photo}, key=key)
        assert r["status"] == 200, r
        flow, text, start = submitted[-1]
        assert flow == story and flow is not story and text == "a cat on the moon" and start == (None, None)  # No picture box: no photo.
        assert request(port, "GET", "/api/flows", key=key)["json"]["flowBusy"]
        with patch.object(w, "interrupt") as stopped:
            assert request(port, "POST", "/api/flow/stop", {}, key=key)["status"] == 200 and stopped.called
        w.running = None
        with patch.object(type(w.extras), "upscalers", root / "no-upscalers", create=True):
            r = request(port, "POST", "/api/flow/run", {"id": "flow-redo", "text": "ignored", "photo": photo}, key=key)
        assert r["status"] == 409 and "확대 모델" in r["json"]["error"], r
        fake_up = root / "upscalers"
        fake_up.mkdir(exist_ok=True)
        from image_tools import UPSCALERS

        for f in UPSCALERS.values():
            (fake_up / f).write_bytes(b"x")
        w.extras.upscalers, before_up = fake_up, w.extras.upscalers
        r = request(port, "POST", "/api/flow/run", {"id": "flow-redo", "text": "ignored", "photo": photo}, key=key)
        w.extras.upscalers, w.running = before_up, None
        assert r["status"] == 200, r
        assert submitted[-1][1] == "" and submitted[-1][2] == (uploads / photo, None)
        r = request(port, "POST", "/api/flow/run", {"id": "flow-redo", "photo": "../phone.ini"}, key=key)
        assert r["status"] == 409 and "다시 올려" in r["json"]["error"]
        r = request(port, "POST", "/api/flow/run", {"id": "gone"}, key=key)
        assert r["status"] == 409 and "찾지 못했습니다" in r["json"]["error"]
    with patch.object(w, "submit_flow", fake_submit), patch.object(wf, "problem", lambda *a: ("영상 모델을 고르세요.", film["id"])):
        r = request(port, "POST", "/api/flow/run", {"id": "flow-story", "text": "a"}, key=key)
        assert r["status"] == 409 and r["json"]["error"] == "영상 · 영상 모델을 고르세요." and len(submitted) == 2
    assert request(port, "POST", "/api/flow/stop", {}, key=key)["status"] == 409
    # The steps as the work thread tells them; results only from that run.
    done_pic, done_text = root / "flow-out.png", root / "story.txt"
    done_pic.write_bytes(png)
    done_text.write_text("첫 장면: 달 위의 고양이", "utf8")

    def say(state, node="", path="", text=""):
        w.bus.event.emit("flow", json.dumps(dict(flow="flow-story", node=node, state=state, path=str(path), text=text)))
        QTest.qWait(20)

    say("start")
    say("running", draw["id"], text="1/2")
    run = request(port, "GET", "/api/flows", key=key)["json"]["run"]
    assert run["name"] == "고양이 이야기" and run["steps"] == {draw["id"]: "running"} and run["text"] == "1/2"
    say("done", draw["id"], done_pic)
    say("done", ask["id"], done_text)
    say("running", film["id"])
    say("failed", text="중지했습니다.")
    run = request(port, "GET", "/api/flows", key=key)["json"]["run"]
    assert run["state"] == "failed" and run["steps"][film["id"]] == "failed" and run["steps"][draw["id"]] == "done"
    assert [(o["kind"], o["at"]) for o in run["outputs"]] == [("image", 0), ("text", 1)] and "달 위의" in run["outputs"][1]["text"]
    r = fetch("/flowout?i=0", method="GET")
    assert r["status"] == 200 and r["data"] == png and r["headers"]["Content-Type"] == "image/png"
    r = fetch("/flowout?i=1&dl=1", method="GET")
    assert r["status"] == 200 and "attachment" in r["headers"]["Content-Disposition"] and r["headers"]["Content-Type"].startswith("text/plain")
    for bad in ("2", "-9", "x", "../0", ""):
        assert fetch("/flowout?i=" + q(bad), method="GET")["status"] == 404, bad
    assert fetch("/flowout?i=0", method="GET", signed=False)["status"] == 401
    say("start")  # A new run forgets the last one's files.
    assert fetch("/flowout?i=0", method="GET")["status"] == 404

    # The model of each box, picked from the phone and saved as the PC would.
    writer = wf.node("novel")
    hand = wf.node("scene_text", parts=["여우가 깬다.", ""])
    story["nodes"] += [writer, hand]
    fake_models = {"WAI": {}, "Turbo": {"turbo": True}}
    saved = []

    def fake_save(items):
        saved.append(items)
        w.workflows.items = items

    def box(fid, nid):
        f = next(x for x in request(port, "GET", "/api/flows", key=key)["json"]["flows"] if x["id"] == fid)
        return next(b for b in f["boxes"] if b["id"] == nid)

    def pick(nid, value, fid="flow-story"):
        return request(port, "POST", "/api/flow/model", {"id": fid, "node": nid, "value": value}, key=key)

    with patch.object(w.image_access, "entries", lambda: fake_models), patch.object(w.workflows, "save", fake_save):
        b = box("flow-story", draw["id"])
        assert b["pick"]["key"] == "model" and b["pick"]["value"] == "WAI"
        assert [c[1] for c in b["pick"]["choices"]] == ["WAI", "Turbo"]
        assert box("flow-story", ask["id"])["pick"] is None  # Asks: no model.
        assert box("flow-story", writer["id"])["pick"]["key"] == "llm"
        assert box("flow-story", writer["id"])["pick"]["choices"][0] == ["대화에서 고른 모델", ""]
        assert film["model"] in [c[1] for c in box("flow-story", film["id"])["pick"]["choices"]] or not film["model"]
        draw_shape = next(n for n in w.workflows.items[0]["nodes"] if n["id"] == draw["id"]).get("shape")
        r = pick(draw["id"], "Turbo")
        assert r["status"] == 200, r
        now = next(n for n in saved[-1][0]["nodes"] if n["id"] == draw["id"])
        assert now["model"] == "Turbo" and (draw_shape is None or now["shape"] in ("square", "landscape", "portrait"))
        assert saved[-1][1] == redo and box("flow-story", draw["id"])["pick"]["value"] == "Turbo"
        assert pick(draw["id"], "Missing")["status"] == 409  # Not on the PC.
        assert pick(ask["id"], "WAI")["status"] == 409  # No model to pick.
        assert pick(draw["id"], "WAI", "gone")["status"] == 409
        assert pick(writer["id"], "")["status"] == 200 and len(saved) == 1  # Unchanged: nothing saved.
        page = w.flowDialog
        if page is not None:
            with patch.object(page, "flow", saved[-1][0]), patch.object(page, "running", "flow-story"):
                assert "실행 중" in pick(draw["id"], "WAI")["json"]["error"]
            with patch.object(page, "flow", saved[-1][0]), patch.object(page, "running", ""), patch.object(page, "dirty", lambda: True):
                assert "PC에서 저장한" in pick(draw["id"], "WAI")["json"]["error"]
        assert len(saved) == 1
        r = request(port, "POST", "/api/flow/model", {"id": "flow-story", "node": draw["id"], "value": "WAI"})
        assert r["status"] == 401
        # A novel's chapters and chapter length.
        b = box("flow-story", writer["id"])
        assert b["chapters"] == 12 and b["length"] == 1500 and box("flow-story", draw["id"])["chapters"] is None

        def setting(what, nid, value):
            return request(port, "POST", "/api/flow/" + what, {"id": "flow-story", "node": nid, "value": value}, key=key)

        assert setting("chapters", writer["id"], 1)["status"] == 200 and box("flow-story", writer["id"])["chapters"] == 1
        assert setting("chapters", writer["id"], "37")["status"] == 200 and box("flow-story", writer["id"])["chapters"] == 37
        for bad in (0, 101, "x", None, 2.5):
            assert setting("chapters", writer["id"], bad)["status"] == 409, bad
        assert setting("chapters", draw["id"], 3)["status"] == 409  # Not a novel.
        assert setting("length", writer["id"], 2500)["status"] == 200 and box("flow-story", writer["id"])["length"] == 2500
        for bad in (2000, "800", True, None):
            assert setting("length", writer["id"], bad)["status"] == 409, bad
        assert box("flow-story", writer["id"])["chapters"] == 37 and len(saved) == 4
        assert request(port, "POST", "/api/flow/length", {"id": "flow-story", "node": writer["id"], "value": 800})["status"] == 401
        # Scenes written by hand, read and changed from the phone.
        assert box("flow-story", hand["id"])["parts"] == ["여우가 깬다.", ""] and box("flow-story", writer["id"])["parts"] is None
        assert box("flow-story", hand["id"])["pick"] is None
        assert setting("parts", hand["id"], ["여우가 깬다.", "여우가 달린다."])["status"] == 200
        assert box("flow-story", hand["id"])["parts"] == ["여우가 깬다.", "여우가 달린다."] and len(saved) == 5
        for bad in ([], "x", [1], ["a"] * 121, ["x" * 4001], None):
            assert setting("parts", hand["id"], bad)["status"] == 409, bad
        assert setting("parts", writer["id"], ["a"])["status"] == 409  # Not a scene box.
        assert request(port, "POST", "/api/flow/parts", {"id": "flow-story", "node": hand["id"], "value": ["a"]})["status"] == 401
        assert len(saved) == 5
    w.workflows.items = kept_flows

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

# The page's own script: whole prompts go in and out in one piece.
from PySide6.QtQml import QJSEngine

page = phone_link.PAGE
script = page[page.index("const parts="):page.index("const picked=")]
script += page[page.index("function span("):page.index("function useTag(")]
engine = QJSEngine()  # Kept: its values die with it.
got = engine.evaluate(script + r'''
const R={prompt:"(clouds, sky:1.2)",whole:true},out=[];
let t=addWhole("girl, smile",R.prompt);out.push(t,has(t,R),dropWhole(t,R.prompt));
out.push(has("cart, seal",{prompt:"art, sea",whole:true}),dropWhole("(clouds, sky:1.2), girl",R.prompt));
out.push(addWhole("",R.prompt),has("girl, smile",{prompt:"smile",whole:false}));
JSON.stringify(out)''').toString()
assert json.loads(got) == ["girl, smile, (clouds, sky:1.2)", True, "girl, smile", False, "girl", "(clouds, sky:1.2)", True], got
print("phone link OK")
