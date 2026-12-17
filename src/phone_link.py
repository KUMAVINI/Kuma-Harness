"""Use the image studio from a phone: a small web page on the home network.

The page asks for the code shown on the PC. After that the phone keeps a key
(a cookie) until the codes are renewed on the PC. Only addresses of home
networks and Tailscale may connect."""

import hashlib
import html
import ipaddress
import json
import mimetypes
import os
import re
import secrets
import socket
import socketserver
import subprocess
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

from PySide6.QtCore import QBuffer, QByteArray, QFile, QIODevice, QObject, Qt, Signal, Slot
from PySide6.QtGui import QImage, QImageReader

from lang import tr

PORT = 8765
COOKIE = "kuma_phone"
TAILSCALE = ipaddress.ip_network("100.64.0.0/10")
MOST_PROMPT = 4000
TAGS_AT_ONCE = 60
MOST_MESSAGE = 20000  # What the phone may send at once.
MESSAGES = 30  # Recent messages the phone shows.
MESSAGE_TEXT = 12000
THINKING = re.compile(r"(?s)<think>.*?(</think>|$)")
PICTURE = re.compile(r"data:image/(png|jpeg|webp|gif);base64,")
NAME = re.compile(r"[\w .()-]{1,160}\.png", re.A)
# Files the phone sends: pictures for the studio, files for the chat.
MOST_UPLOAD = 50 * 1024 * 1024
UPLOAD_DAYS = 3  # Sent files are kept this long, then removed.
UPLOAD_ID = re.compile(r"[0-9a-f]{12}-[^\\/:*?\"<>|\x00-\x1f]{1,120}")
MOST_FILES = 8
PICTURE_FILES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
PROGRAM_FILES = {
    ".exe", ".dll", ".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".msi",
    ".msp", ".scr", ".lnk", ".com", ".jar", ".hta", ".cpl", ".reg", ".sys", ".pif", ".url", ".appx", ".msix",
}
# Made videos the phone may play or keep. Others are turned into MP4 first.
VIDEO_FILES = {".mp4", ".m4v", ".webm", ".mov", ".avi", ".mkv"}
PLAYS = {".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm"}
VIDEOS_KEPT = 12  # Converted copies kept for the phone.


def allowed(ip):
    """Home networks, Tailscale and this PC. Not the open internet."""
    try:
        a = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return False
    if a.version == 6 and a.ipv4_mapped:
        a = a.ipv4_mapped
    return a.is_loopback or a.is_private or (a.version == 4 and a in TAILSCALE)


def addresses():
    """This PC's addresses a phone can reach, home network first."""
    found = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.append(info[4][0])
    except OSError:
        pass
    try:  # The address used to go out. Nothing is sent.
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 9))
        found.insert(0, s.getsockname()[0])
        s.close()
    except OSError:
        pass
    keep = []
    for ip in found:
        a = ipaddress.ip_address(ip)
        if ip not in keep and not a.is_loopback and not a.is_link_local and allowed(ip):
            keep.append(ip)
    return sorted(keep, key=lambda ip: (ipaddress.ip_address(ip) in TAILSCALE, ip))


def digest(key):
    return hashlib.sha256(key.encode()).hexdigest()


def thumbnail(path, size=360):
    img = QImage(str(path))
    if img.isNull():
        return b""
    img = img.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.WriteOnly)
    img.convertToFormat(QImage.Format_RGB32).save(buf, "JPG", 82)
    buf.close()
    return bytes(data)


def sniff(head):
    """The kind of picture the first bytes show, or ""."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if head[:2] == b"BM":
        return ".bmp"
    return ""


def heic(head):
    return head[4:8] == b"ftyp" and head[8:12] in (b"heic", b"heix", b"hevc", b"heim", b"heis", b"mif1", b"msf1", b"avif")


def safe_name(name):
    """A file name without folders or characters Windows refuses."""
    name = re.split(r"[\\/]", str(name or ""))[-1]
    name = re.sub(r'[:*?"<>|\x00-\x1f]', "_", name).strip(" .")
    stem, suffix = os.path.splitext(name)
    return (stem[: 100 - len(suffix[:12])] + suffix[:12]) or "file"


class Server(ThreadingHTTPServer):
    def server_bind(self):
        # Not HTTPServer's: it looks up the host's full name, seconds on some
        # networks, while the window waits. The name is not used here.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "kuma", self.server_address[1]


class Bridge(QObject):
    """Runs work for the web page on the window's thread."""

    call = Signal(object)

    def __init__(self):
        super().__init__()
        self.call.connect(self.run, Qt.QueuedConnection)

    @Slot(object)
    def run(self, box):
        try:
            box["result"] = box["fn"]()
        except Exception as e:  # Told to the phone, not raised in the window.
            box["error"] = e
        finally:
            box["done"].set()


class PhoneLink:
    def __init__(self, w, prefs=None):
        from monitor import prefs as kept

        self.w = w
        self.prefs = prefs or kept()
        self.bridge = Bridge()
        self.server = None
        self.thread = None
        self.code = self.new_code()
        self.fails, self.lockedUntil, self.failsTotal = 0, 0.0, 0
        self.guard = threading.Lock()
        self.thumbs = {}
        self.seen = {}  # Key digest -> last time a phone used it.
        self.changed = None  # Called on the window's thread when something changes.
        self.flowRun = {}  # The workflow that runs or ran last, as its steps tell it.
        bus = getattr(w, "bus", None)
        if bus is not None:
            bus.event.connect(self.heard)

    # Codes and keys

    @staticmethod
    def new_code():
        return f"{secrets.randbelow(10**6):06d}"

    def keys(self):
        value = self.prefs.value("phone/keys", "[]")
        try:
            keys = json.loads(value) if isinstance(value, str) else []
        except ValueError:
            keys = []
        return [k for k in keys if isinstance(k, str)]

    def renew(self):
        """New code, and every phone has to enter it again."""
        with self.guard:
            self.code = self.new_code()
            self.prefs.setValue("phone/keys", "[]")
            self.seen.clear()
            self.fails, self.failsTotal = 0, 0

    def login(self, code):
        """A key for the phone, or the problem."""
        with self.guard:
            now = time.monotonic()
            if now < self.lockedUntil:
                return None, tr("잠시 후 다시 입력하세요.")
            if not isinstance(code, str) or not secrets.compare_digest(code.strip(), self.code):
                self.fails += 1
                self.failsTotal += 1
                if self.fails >= 5:
                    self.fails, self.lockedUntil = 0, now + 60
                if self.failsTotal >= 30:  # Someone is guessing: the PC shows a new one.
                    self.code, self.failsTotal = self.new_code(), 0
                    self.tell()
                return None, tr("코드가 맞지 않습니다.")
            self.fails = 0
            key = secrets.token_urlsafe(32)
            keys = [*self.keys(), digest(key)][-10:]
            self.prefs.setValue("phone/keys", json.dumps(keys))
            self.seen[digest(key)] = time.time()
        self.tell()
        return key, ""

    def knows(self, key):
        if not key:
            return False
        d = digest(key)
        if d in self.keys():
            self.seen[d] = time.time()
            return True
        return False

    def phones(self):
        """Phones seen in the last minutes."""
        now = time.time()
        return sum(1 for t in self.seen.values() if now - t < 300)

    def tell(self):
        if self.changed:
            self.bridge.call.emit(dict(fn=self.changed, done=threading.Event()))

    # The server

    @property
    def running(self):
        return self.server is not None

    def port(self):
        return self.server.server_address[1] if self.server else int(self.prefs.value("phone/port", PORT))

    def start(self, host="0.0.0.0", port=None):
        """Start serving. Returns the problem, if any."""
        if self.server:
            return ""
        port = PORT if port is None else port
        link = self

        class Handler(Page):
            pass

        Handler.link = link
        tried = [port] if port == 0 else range(port, port + 10)
        problem = ""
        for p in tried:
            try:
                self.server = Server((host, p), Handler)
                break
            except OSError as e:
                problem = str(e)
        if not self.server:
            return tr("휴대폰 연결을 열지 못했습니다: {0}", problem)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, name="phone", daemon=True)
        self.thread.start()
        return ""

    def stop(self):
        server, self.server = self.server, None
        if server:
            server.shutdown()
            server.server_close()

    def on_main(self, fn, timeout=20):
        box = dict(fn=fn, done=threading.Event())
        self.bridge.call.emit(box)
        if not box["done"].wait(timeout):
            raise TimeoutError(tr("PC가 응답하지 않습니다. 잠시 후 다시 해 보세요."))
        if "error" in box:
            raise box["error"]
        return box.get("result")

    # What the page can do, on the window's thread

    def state(self):
        w = self.w
        models = [w.artModel.itemText(i) for i in range(w.artModel.count()) if w.artModel.itemData(i)]
        sizes = [w.sizebox.itemText(i) for i in range(w.sizebox.count())]
        return dict(
            busy=bool(w.busy) or w.videos.process is not None,
            status=w.status.text(),
            waiting=len(w.waiting),
            models=models,
            model=w.artModel.currentText() if w.artModel.currentData() else "",
            sizes=sizes,
            size=w.sizebox.currentText(),
            editing=w.base is not None,
            loras=[[p.currentData(), round(x.value(), 2)] for p, x in w.extras.loraRows if p.currentData()],
            loraMost=len(w.extras.loraRows),
            edits=[w.artModel.itemText(i) for i in range(w.artModel.count()) if w.edits(w.artModel.itemData(i))],
            krea=[w.artModel.itemText(i) for i in range(w.artModel.count()) if (w.artModel.itemData(i) or {}).get("krea")],
            refMost=self.ref_most(),
        )

    @staticmethod
    def ref_most():
        from krea_refs import MOST

        return MOST

    def entry(self, model):
        w = self.w
        at = w.artModel.findText(model) if model else w.artModel.currentIndex()
        return w.artModel.itemData(at) if at >= 0 else None

    def loras(self, model=""):
        """The LoRAs that fit the model, with what the library keeps about them."""
        from lora_library import Library

        entry = self.entry(model)
        if not entry:
            return dict(loras=[])
        e = self.w.extras
        library = Library(e.loras)
        found = []
        for name in e.usable_loras(entry):
            note = library.note(name)
            pic = library.picture(e.loras / f"{name}.safetensors")
            img = ""
            if pic:
                try:
                    img = f"/lorapic?n={quote(name)}&v={int(pic.stat().st_mtime)}"
                except OSError:
                    pass
            found.append(dict(name=name, memo=note["memo"][:300], trigger=note["trigger"][:300], weight=note["weight"], img=img))
        return dict(loras=found)

    def lora_picture(self, name):
        from lora_library import Library

        e = self.w.extras
        folder = Path(e.loras).resolve()
        path = (folder / f"{name}.safetensors").resolve()
        if not name or path.parent != folder or not path.is_file():
            return None
        pic = Library(folder).picture(path)
        return thumbnail(pic, 200) if pic else None

    def make(self, prompt, model="", size="", loras=None, base="", refs=()):
        """Start an image like the generate button. Returns the problem, if any.
        base and refs are pictures sent from the phone: one to edit, some to follow."""
        w = self.w
        prompt = (prompt or "").strip()
        if not prompt:
            return tr("설명을 입력하세요.")
        if len(prompt) > MOST_PROMPT:
            return tr("설명이 너무 깁니다.")
        refs = [str(x) for x in refs] if isinstance(refs, list) else []
        sent = [self.upload_path(x) for x in ([base] if base else []) + refs]
        if None in sent or any(p.suffix.lower() not in PICTURE_FILES for p in sent):
            return tr("올린 파일을 찾지 못했습니다. 다시 올려 주세요.")
        if len(refs) > self.ref_most():
            return tr("참조 이미지는 {0}장까지 넣을 수 있습니다.", self.ref_most())
        if w.videos.process is not None:
            return tr("영상 생성이 끝난 뒤 다시 시도하세요.")
        if w.base is not None:
            return tr("PC에서 이미지를 수정하는 중입니다. PC에서 수정할 이미지를 빼면 여기서 만들 수 있습니다.")
        if model:
            at = w.artModel.findText(model)
            if at < 0 or not w.artModel.itemData(at):
                return tr("그 모델이 PC에 없습니다.")
            if at != w.artModel.currentIndex():
                w.artModel.setCurrentIndex(at)
        if not w.artModel.currentData():
            return tr("PC에서 이미지 모델을 먼저 준비하세요.")
        if loras is not None:  # From the phone: these and no others.
            usable = w.extras.usable_loras()
            pairs = []
            for x in loras if isinstance(loras, list) else []:
                try:
                    name, weight = str(x[0]), float(x[1])
                except (TypeError, ValueError, IndexError):
                    continue
                if name not in usable:
                    return tr("이 모델에 맞지 않는 LoRA입니다: {0}", name)
                if name not in [n for n, _ in pairs]:
                    pairs.append((name, max(-2.0, min(2.0, weight))))
            if len(pairs) > len(w.extras.loraRows):
                return tr("LoRA는 {0}개까지 쓸 수 있습니다.", len(w.extras.loraRows))
            w.extras.set_loras(pairs)
        if refs and not w.krea():
            return tr("참조 사진은 Krea 2 모델에서만 쓸 수 있습니다.")
        if size:
            w.sizebox.setCurrentText(size)
        if w.pages.currentIndex() != 1:
            w.mode(1)
        # The request keeps its own copy of the pictures, so the PC's are put back after.
        kept, placed = list(w.refs), False
        try:
            if base:
                if not w.set_base(sent[0]):
                    return w.status.text() or tr("이미지 파일을 열 수 없습니다.")
                placed = True
            if refs:
                from vision import read_image

                try:
                    w.refs = [(read_image(p, 2048), str(p)) for p in sent[1 if base else 0 :]]
                except (ValueError, OSError) as e:
                    return str(e)
            try:
                width, height = w.dimensions()
            except ValueError as e:
                return str(e)
            if width * height > 1600000:
                return tr("휴대폰에서는 1.6MP 이하 크기로 만듭니다. 더 작은 크기를 고르세요.")
            busy, waiting = bool(w.busy), len(w.waiting)
            w.input.setPlainText(prompt)
            w.start()
            if (w.busy and not busy) or len(w.waiting) > waiting:
                return ""
            return w.status.text() or tr("시작하지 못했습니다.")
        finally:
            if placed:
                w.clear_base()
            if refs:
                w.refs = kept
                w.show_refs()

    # Chat, on the window's thread. It goes on in the chat open on the PC.

    @staticmethod
    def readable(text):
        text = THINKING.sub("", text if isinstance(text, str) else str(text or "")).strip()
        return text if len(text) <= MESSAGE_TEXT else text[:MESSAGE_TEXT].rstrip() + " …"

    def chat_state(self):
        w = self.w
        models = [w.model.itemText(i) for i in range(w.model.count()) if w.model.itemData(i)]
        messages = [
            dict(me=m.get("role") == "user", text=self.readable(m.get("content")), name=m.get("display", ""))
            for m in w.history[-MESSAGES:]
        ]
        live = None
        running = w.running
        if running and not running["art"] and running["talk"] is w.talk:
            live = dict(asked=self.readable(running["shown"]), text=self.readable(w.live), name=running["name"])
        return dict(
            models=models,
            model=w.model.currentText() if w.model.currentData() else "",
            messages=messages,
            total=len(w.history),
            live=live,
            asking=bool(live and w.asking),
            elsewhere=bool(running) and live is None,
            waiting=sum(1 for j in w.waiting if not j["art"]),
            status=w.status.text(),
        )

    def chat(self, text, model="", files=()):
        """Send a message like the send button, without tools. Files sent from the
        phone go with this message only. Returns the problem, if any."""
        w = self.w
        text = (text or "").strip()
        files = [str(x) for x in files] if isinstance(files, list) else []
        sent = [self.upload_path(x) for x in files]
        if None in sent:
            return tr("올린 파일을 찾지 못했습니다. 다시 올려 주세요.")
        if len(sent) > MOST_FILES:
            return tr("파일은 한 번에 {0}개까지 보낼 수 있습니다.", MOST_FILES)
        pictures = [p for p in sent if p.suffix.lower() in PICTURE_FILES]
        if len(pictures) > 4:
            return tr("한 번에 최대 4장까지 첨부할 수 있습니다.")
        if not text and not sent:
            return tr("메시지를 입력하세요.")
        if len(text) > MOST_MESSAGE:
            return tr("메시지가 너무 깁니다.")
        if w.videos.process is not None:
            return tr("영상 생성이 끝난 뒤 다시 시도하세요.")
        if text in getattr(w, "starters", ()):
            return tr("PC에서 파일을 고르는 문구라 휴대폰에서는 보낼 수 없습니다. 다른 말로 써 보세요.")
        if model:
            at = w.model.findText(model)
            if at < 0 or not w.model.itemData(at):
                return tr("그 모델이 PC에 없습니다.")
            if at != w.model.currentIndex():
                w.model.setCurrentIndex(at)
        if not w.model.currentData():
            return tr("PC에서 대화 모델을 먼저 준비하세요.")
        if w.pages.currentIndex() != 0:
            w.mode(0)
        box = w.input
        if pictures and not box.supported():
            return tr("이미지를 보려면 Vision이 설치된 Gemma 4 또는 Qwen4 모델을 선택하세요.")
        # What is on the PC stays: its typing, attachments, file and edit mode.
        kept = (box.toPlainText(), box.images, box.docs, box.folders, w.file, w.edit.isChecked())
        box.images, box.docs, box.folders, w.file = [], [], [], None
        w.edit.blockSignals(True)
        w.edit.setChecked(False)
        problem, job = "", None
        try:
            for p in sent:
                try:
                    if p in pictures:
                        from vision import read_image

                        buffer = QBuffer()
                        buffer.open(QIODevice.WriteOnly)
                        if not read_image(p, 1280).save(buffer, "PNG"):
                            raise ValueError(tr("이미지 변환 실패"))
                        box.images.append(bytes(buffer.data()))
                    else:
                        box.add_file(p)
                except (ValueError, OSError) as e:
                    problem = f"{p.name.split('-', 1)[-1]} · {e}"
                    break
            if not problem:
                box.setPlainText(text)
                job = w.compose()
        finally:
            box.images, box.docs, box.folders, w.file = kept[1:5]
            w.edit.setChecked(kept[5])
            w.edit.blockSignals(False)
            box.setPlainText(kept[0])
            box.refresh()
        if problem:
            return problem
        if not job:
            return w.status.text() or tr("시작하지 못했습니다.")
        job.update(
            file=None, data=None, notes=[], editing=False, tools=False, about=False, look=False,
            shown=w.display_prompt(job["prompt"], job["images"], job["docs"]),
        )
        if not w.busy and not w.waiting:
            w.patch = None
        w.submit(job)
        return ""

    def new_chat(self):
        w = self.w
        if w.pages.currentIndex() != 0:
            w.mode(0)
        if not w.history:
            return ""
        if w.input.images or w.patch or (w.input.toPlainText().strip() and not w.book.current):
            return tr("PC 입력칸에 보내지 않은 내용이 있어 새 대화를 열지 않았습니다.")
        return "" if w.switch_chat() is not False else tr("새 대화를 열지 못했습니다.")

    def halt_chat(self):
        w = self.w
        if w.running and not w.running["art"]:
            w.interrupt()
            return ""
        return tr("멈출 대화가 없습니다.")

    def delete(self, name):
        """Send a made image to the PC's Recycle Bin, as the gallery's delete does."""
        w = self.w
        path = self.image_path(name)
        if path is None:
            return tr("이미지를 찾지 못했습니다.")
        shown = [w.gallery.item(i).data(Qt.UserRole) for i in range(w.gallery.count())]
        if str(path) in shown:
            w.delete_image(path)
        elif QFile(str(path)).moveToTrash():
            for suffix in (".txt", ".model", ".edit", ".more"):
                if path.with_suffix(suffix).exists():
                    QFile(str(path.with_suffix(suffix))).moveToTrash()
        if path.exists():
            return tr("이미지를 휴지통으로 옮기지 못했습니다. 다른 프로그램에서 열려 있는지 확인하세요.")
        self.thumbs = {k: v for k, v in self.thumbs.items() if k[0] != path.name}
        return ""

    # Workflows, made on the PC and run from the phone

    def heard(self, kind, text):
        """News from the work thread. Only a workflow's steps are kept."""
        if kind != "flow":
            return
        try:
            data = json.loads(text)
        except ValueError:
            return
        with self.guard:
            run, state, node = self.flowRun, data.get("state"), data.get("node") or ""
            if state == "start" or run.get("flow") != data.get("flow"):
                run = self.flowRun = dict(flow=data.get("flow"), state="running", steps={}, text="", outputs=[], time=time.time())
            if state in ("end", "failed"):
                run["state"] = state
                run["text"] = data.get("text") or ""
                if state == "failed":
                    for k, v in run["steps"].items():
                        if v == "running":
                            run["steps"][k] = "failed"
            elif state == "running" and node:
                run["steps"][node] = "running"
                run["text"] = data.get("text") or ""
            elif state == "done" and node:
                run["steps"][node] = "done"
                run["text"] = ""
                path = data.get("path") or ""
                if path and path not in run["outputs"]:
                    run["outputs"].append(path)

    def flow_list(self):
        from workflows import asks, draws, films, in_order, takes_picture, titles

        w, names = self.w, titles()
        found = []
        for f in w.workflows.items:
            shown, picks = in_order(f), self.flow_picks(f)
            found.append(dict(
                id=f["id"], name=f["name"], asks=asks(f), picture=takes_picture(f), films=films(f),
                boxes=[dict(id=n["id"], title=names.get(n["type"], n["type"]), work=n in draws(f),
                            pick=picks.get(n["id"]),
                            chapters=n.get("chapters") if n["type"] == "novel" else None,
                            length=n.get("length") if n["type"] == "novel" else None,
                            parts=n["parts"] if n["type"] == "scene_text" else None) for n in shown],
            ))  # fmt: skip
        job = w.running or {}
        with self.guard:
            run = json.loads(json.dumps(self.flowRun))
        if run:
            run["name"] = next((f["name"] for f in w.workflows.items if f["id"] == run["flow"]), "")
            run["outputs"] = [self.flow_output(i, p) for i, p in enumerate(run["outputs"])]
            run["outputs"] = [x for x in run["outputs"] if x]
        return dict(
            flows=found, run=run,
            busy=bool(w.busy) or w.videos.process is not None,
            flowBusy=bool(job.get("flow")),
            queued=sum(1 for j in w.waiting if isinstance(j, dict) and j.get("flow")),
            status=w.status.text(), waiting=len(w.waiting),
        )  # fmt: skip

    def flow_picks(self, flow, real=False):
        """The model each box uses and the ones it may use, as the PC's workflow page offers them.
        real: only models that exist, without the one a box names but the PC no longer has."""
        from model_store import EROS
        from workflows import VIDEO_MODELS, can_change

        w = self.w
        entries = w.image_access.entries()
        chat = w.model
        writers = [(tr("대화에서 고른 모델"), "")] + [
            (chat.itemText(i), chat.itemData(i)) for i in range(chat.count()) if chat.itemData(i)
        ]
        picks = {}
        for n in flow["nodes"]:
            kind = n["type"]
            if kind == "make":
                key, choices = "model", [(x, x) for x in entries]
            elif kind == "edit":
                key, choices = "model", [(x, x) for x, e in entries.items() if can_change(e)]
            elif kind in ("video", "hires_video", "long_video"):
                key = "model"
                choices = [(x, x) for x in VIDEO_MODELS if x != EROS or n.get("model") == EROS or not w.store.missing(EROS)]
            elif kind in ("write", "novel"):
                key, choices = "llm", writers
            else:
                continue
            value = n.get(key) or ""
            if not real and value not in [v for _, v in choices]:
                choices = choices + [(tr("없는 모델") if value else tr("모델 선택"), value)]
            picks[n["id"]] = dict(key=key, value=value, choices=[[a, b] for a, b in choices])
        return picks

    def set_flow_model(self, fid, node, value):
        """Change the model of one box of a saved workflow, as the PC's page would. Returns the problem."""
        return self.set_flow_value(fid, node, "model", value)

    def set_flow_chapters(self, fid, node, value):
        return self.set_flow_value(fid, node, "chapters", value)

    def set_flow_length(self, fid, node, value):
        return self.set_flow_value(fid, node, "length", value)

    def set_flow_parts(self, fid, node, value):
        return self.set_flow_value(fid, node, "parts", value)

    def set_flow_value(self, fid, node, what, value):
        """Change one setting of one box of a saved workflow: its model or a novel's chapters."""
        import copy

        from image_tools import SHAPES, TURBO
        from novel import CHAPTERS

        w = self.w
        items = list(w.workflows.items)
        at = next((i for i, f in enumerate(items) if f["id"] == fid), None)
        if at is None:
            return tr("워크플로를 찾지 못했습니다. PC에서 지웠는지 확인하세요.")
        flow = copy.deepcopy(items[at])
        n = next((x for x in flow["nodes"] if x["id"] == node), None)
        if what == "chapters":
            if not n or n["type"] != "novel":
                return tr("장편소설 상자가 아닙니다.")
            if isinstance(value, str) and value.strip().isdigit():
                value = int(value)
            elif type(value) is not int:
                value = 0  # Not 2.5, not True.
            if value not in CHAPTERS:
                return tr("장 수는 {0}~{1}장 사이로 정하세요.", CHAPTERS[0], CHAPTERS[-1])
            key = "chapters"
        elif what == "length":
            from novel import LENGTHS

            if not n or n["type"] != "novel":
                return tr("장편소설 상자가 아닙니다.")
            if value not in LENGTHS or type(value) is not int:
                return tr("한 장 길이를 다시 고르세요.")
            key = "length"
        elif what == "parts":
            from workflows import PART_MAX, SCENES_MAX

            if not n or n["type"] != "scene_text":
                return tr("장면별 글쓰기 상자가 아닙니다.")
            if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
                return tr("장면 글을 읽지 못했습니다. 다시 저장하세요.")
            if not 1 <= len(value) <= SCENES_MAX:
                return tr("장면은 1~{0}개까지 적을 수 있습니다.", SCENES_MAX)
            if any(len(x) > PART_MAX for x in value):
                return tr("한 장면은 {0}자까지 적을 수 있습니다.", PART_MAX)
            key = "parts"
        else:
            pick = self.flow_picks(flow, real=True).get(node) if n else None
            if pick is None:
                return tr("이 상자는 모델을 고르지 않습니다.")
            if value not in [v for _, v in pick["choices"]]:
                return tr("그 모델이 PC에 없습니다.")
            key = pick["key"]
        page = getattr(w, "flowDialog", None)
        shown = page is not None and (page.flow or {}).get("id") == fid
        if shown and page.running == fid:
            return tr("실행 중인 워크플로는 바꿀 수 없습니다. 끝난 뒤 다시 하세요.")
        if shown and page.dirty():
            return tr("PC에서 이 워크플로를 고치는 중입니다. PC에서 저장한 뒤 다시 하세요.")
        if n.get(key) == value:
            return ""
        n[key] = value
        if n["type"] == "make":  # A turbo model has its own sizes.
            sizes = TURBO if w.image_access.entries().get(value, {}).get("turbo") else SHAPES
            if n.get("shape") not in sizes:
                n["shape"] = next(iter(sizes))
        items[at] = flow
        try:
            w.workflows.save(items)
        except OSError as e:
            return str(e)
        if shown:  # The PC shows the same workflow: show what was saved.
            page.load(copy.deepcopy(flow), True)
        return ""

    def flow_output(self, at, path):
        """What a finished step made, as the phone can show it."""
        p = Path(path)
        try:
            if not p.is_file():
                return None
            size = p.stat().st_size
        except OSError:
            return None
        kind = p.suffix.lower()
        found = dict(at=at, name=p.name, size=size)
        if kind in PICTURE_FILES:
            return found | dict(kind="image")
        if kind in VIDEO_FILES:
            try:
                vid = p.resolve().relative_to(self.video_folder().resolve()).as_posix()
            except ValueError:
                vid = ""
            return found | dict(kind="video", v=vid if self.video_path(vid) else "")
        if kind in (".txt", ".md"):
            try:
                text = p.read_text("utf-8", "replace")
            except OSError:
                return None
            return found | dict(kind="text", text=text[:6000], more=len(text) > 6000)
        return found | dict(kind="file")

    def flow_file(self, at):
        """A finished step's file, only from the run the phone can see."""
        with self.guard:
            outputs = list(self.flowRun.get("outputs", []))
        try:
            p = Path(outputs[int(at)])
        except (ValueError, IndexError, TypeError):
            return None
        return p if p.is_file() else None

    def run_flow(self, fid, text="", photo=""):
        """Start a saved workflow like the run button on the PC. Returns the problem, if any."""
        import copy

        from image_tools import UPSCALERS
        from workflows import asks, by_id, needs_upscaler, problem, takes_picture, titles

        w = self.w
        flow = next((f for f in w.workflows.items if f["id"] == fid), None)
        if flow is None:
            return tr("워크플로를 찾지 못했습니다. PC에서 지웠는지 확인하세요.")
        text = (text or "").strip() if asks(flow) else ""
        if len(text) > MOST_PROMPT:
            return tr("설명이 너무 깁니다.")
        path = None
        if photo and takes_picture(flow):
            path = self.upload_path(photo)
            if path is None or path.suffix.lower() not in PICTURE_FILES:
                return tr("올린 파일을 찾지 못했습니다. 다시 올려 주세요.")
        wrong = problem(w, flow, text, path is not None)
        if wrong:
            n = by_id(flow).get(wrong[1])
            return f"{titles().get(n['type'], '')} · {wrong[0]}" if n else wrong[0]
        if w.videos.process is not None:
            return tr("영상 생성이 끝난 뒤 다시 시도하세요.")
        if needs_upscaler(flow) and not all((w.extras.upscalers / f).is_file() for f in UPSCALERS.values()):
            return tr("확대 모델이 없습니다. PC의 이미지 설정에서 먼저 받으세요.")
        waiting = len(w.waiting)
        w.submit_flow(copy.deepcopy(flow), text, (path, None))
        if not (w.running or {}).get("flow") and len(w.waiting) <= waiting:
            return w.status.text() or tr("시작하지 못했습니다.")
        return ""

    def halt_flow(self):
        w = self.w
        if (w.running or {}).get("flow"):
            w.interrupt()
            return ""
        return tr("멈출 워크플로가 없습니다.")

    def halt(self):
        w = self.w
        if w.busy and w.pages.currentIndex() == 1:
            w.interrupt()
            return ""
        return tr("멈출 이미지 작업이 없습니다.")

    # Files, on the server's thread

    def folder(self):
        return Path(self.w.outputFolder)

    def images(self, most=60):
        from image_picker import recent_images

        found = []
        for p in recent_images(self.w, most):
            try:
                text = p.with_suffix(".txt").read_text("utf8", errors="replace")[:600]
                found.append(dict(name=p.name, time=int(p.stat().st_mtime), prompt=text))
            except OSError:
                continue
        return found

    def image_path(self, name):
        if not NAME.fullmatch(name or ""):
            return None
        folder = self.folder().resolve()
        path = (folder / name).resolve()
        if path.parent != folder or not path.is_file() or not path.with_suffix(".txt").exists():
            return None
        return path

    # Files sent from the phone, on the server's thread

    def uploads(self):
        return Path(self.w.outputFolder) / "Phone" / "uploads"

    def upload_path(self, name):
        name = str(name or "")
        if not UPLOAD_ID.fullmatch(name):
            return None
        folder = self.uploads().resolve()
        path = (folder / name).resolve()
        return path if path.parent == folder and path.is_file() else None

    def clean_uploads(self):
        """Old sent files, and parts of ones that never arrived."""
        now = time.time()
        for p in self.uploads().glob("*"):
            try:
                age = now - p.stat().st_mtime
                if p.is_file() and (age > UPLOAD_DAYS * 86400 or (p.name.startswith(".") and age > 3600)):
                    p.unlink()
            except OSError:
                pass

    def receive(self, stream, size, name):
        """Keep a file the phone sends. Returns what the page needs, or raises ValueError."""
        folder = self.uploads()
        folder.mkdir(parents=True, exist_ok=True)
        self.clean_uploads()
        part = folder / f".{secrets.token_hex(8)}.part"
        got = 0
        try:
            with part.open("wb") as f:
                while got < size:
                    chunk = stream.read(min(1 << 20, size - got))
                    if not chunk:
                        break
                    f.write(chunk)
                    got += len(chunk)
            if got != size:
                raise ValueError(tr("파일을 끝까지 받지 못했습니다. 다시 보내 주세요."))
            with part.open("rb") as f:
                head = f.read(32)
            name = safe_name(name)
            stem, suffix = os.path.splitext(name)
            kind = sniff(head)
            if kind:
                reader = QImageReader(str(part))
                reader.setDecideFormatFromContent(True)
                readable = reader.canRead()
                del reader  # It holds the file open; Windows would refuse to rename it.
                if not readable:
                    raise ValueError(tr("이미지 파일을 열 수 없습니다."))
                if suffix.lower() not in ({".jpg", ".jpeg"} if kind == ".jpg" else {kind}):
                    name = stem + kind
            elif heic(head):
                raise ValueError(tr("HEIC 사진은 받을 수 없습니다. JPG로 바꿔서 보내 주세요."))
            elif suffix.lower() in PICTURE_FILES:
                raise ValueError(tr("이미지 파일이 아닙니다."))
            elif suffix.lower() in PROGRAM_FILES or head.startswith(b"MZ"):
                raise ValueError(tr("실행 파일은 받지 않습니다."))
            path = folder / f"{secrets.token_hex(6)}-{name}"
            os.replace(part, path)
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        return dict(id=path.name, name=name, kind="image" if kind else "file", size=size)

    # Made videos, on the server's thread

    def video_folder(self):
        return Path(self.w.videos.folder)

    def videos(self, most=40):
        folder = self.video_folder()
        found = []
        for p in [*folder.glob("*"), *(folder / "Exports").rglob("*")]:
            try:
                if p.suffix.lower() in VIDEO_FILES and p.is_file():
                    st = p.stat()
                    found.append((st.st_mtime, p, st.st_size))
            except OSError:
                continue
        found.sort(key=lambda x: x[0], reverse=True)
        return [
            dict(id=p.relative_to(folder).as_posix(), name=p.name, time=int(t), size=n, plays=p.suffix.lower() in PLAYS)
            for t, p, n in found[:most]
        ]

    def video_path(self, vid):
        vid = str(vid or "")
        if not vid or "\x00" in vid or len(vid) > 400:
            return None
        folder = self.video_folder().resolve()
        path = (folder / vid).resolve()
        if path.suffix.lower() not in VIDEO_FILES or not path.is_file():
            return None
        if path.parent != folder and not path.is_relative_to(folder / "Exports"):
            return None
        return path

    def playable(self, path):
        """The file the phone plays: the video, or its MP4 copy."""
        if path.suffix.lower() in PLAYS:
            return path
        st = path.stat()
        key = hashlib.sha1(f"{path}|{st.st_mtime_ns}|{st.st_size}".encode()).hexdigest()[:16]
        return Path(self.w.outputFolder) / "Phone" / "videos" / f"{key}.mp4"

    def prepare(self, vid):
        """Make the phone's copy if it needs one. Returns ready, or raises ValueError."""
        path = self.video_path(vid)
        if path is None:
            raise ValueError(tr("영상을 찾지 못했습니다."))
        target = self.playable(path)
        if target.is_file():
            return dict(ready=True)
        with self.guard:
            converting = getattr(self, "converting", None)
            if converting is None:
                converting = self.converting = {}
            if target in converting:
                problem = converting[target]
                if problem:
                    del converting[target]
                    raise ValueError(tr("영상을 mp4로 바꾸지 못했습니다: {0}", problem))
                return dict(ready=False)
            converting[target] = ""
        threading.Thread(target=self.convert, args=(path, target), name="phone-video", daemon=True).start()
        return dict(ready=False)

    def convert(self, path, target):
        from video_local import ffmpeg

        temp = target.with_name(target.stem + ".part.mp4")
        problem = ""
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            run = subprocess.run(
                [
                    str(ffmpeg(self.w.store.root)), "-hide_banner", "-loglevel", "error", "-y", "-i", str(path),
                    "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264", "-preset", "veryfast",
                    "-crf", "22", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
                    "-movflags", "+faststart", str(temp),
                ],
                capture_output=True, timeout=1800, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if run.returncode or not temp.is_file():
                problem = (run.stderr.decode("utf8", "replace").strip().splitlines() or ["ffmpeg"])[-1][:200]
            else:
                os.replace(temp, target)
                kept = sorted(target.parent.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
                for old in kept[VIDEOS_KEPT:]:
                    if old != target and not old.name.endswith(".part.mp4"):
                        old.unlink(missing_ok=True)
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            problem = str(e)[:200]
        finally:
            temp.unlink(missing_ok=True)
            with self.guard:
                if problem:
                    self.converting[target] = problem
                else:
                    self.converting.pop(target, None)

    # Tags, on the server's thread. The phone puts them in its own prompt.

    def tag_books(self):
        from tag_search import books

        return books(Path(self.w.extras.loras).parent / "tags")[0]

    def tags(self, text="", book="", category="", start=0):
        from tag_search import find, prompt_of

        found = self.tag_books()
        stamps = {}
        rows = []
        for b in found:
            if book and b["name"] != book:
                continue
            try:
                stamps[b["name"]] = int(b["path"].stat().st_mtime)
            except OSError:
                stamps[b["name"]] = 0
            rows += [r for r in b["rows"] if not category or r["category"] == category]
        hits, total = find(rows, text[:200], most=len(rows))
        shown = []
        for r in hits[start : start + TAGS_AT_ONCE]:
            prompt = prompt_of(r)
            line = prompt if prompt != r["tag"] else (r["desc"] if r["desc"] != r["tag"] else "")
            img = ""
            src = r["img"]
            if isinstance(src, Path) or (isinstance(src, str) and PICTURE.match(src)):
                img = f"/tagimg?b={quote(r['book'])}&s={r['si']}&r={r['ri']}&v={stamps[r['book']]}"
            # Prompts that go in whole, such as "(a, b:1.2)": not split at commas.
            whole = bool(r.get("literal") or r.get("obsidian")) and ("," in prompt or "\n" in prompt)
            shown.append(
                dict(id=f"{r['book']}/{r['si']}/{r['ri']}", tag=r["tag"], prompt=prompt, line=line[:200], img=img, whole=whole)
            )
        data = dict(rows=shown, total=total, empty=not found)
        if not start:
            places = []
            for b in found:
                cats = []
                for r in b["rows"]:
                    if r["category"] not in cats:
                        cats.append(r["category"])
                places.append(dict(name=b["name"], categories=cats))
            data["places"] = places
        return data

    def tag_picture(self, book, si, ri):
        """The picture of one tag row: bytes and kind, or None."""
        import base64
        import binascii

        for b in self.tag_books():
            if b["name"] != book:
                continue
            for r in b["rows"]:
                if r["si"] == si and r["ri"] == ri:
                    if isinstance(r["img"], Path):  # A picture file, as in a note folder.
                        data = thumbnail(r["img"], 256)
                        return (data, "image/jpeg") if data else None
                    m = PICTURE.match(r["img"]) if isinstance(r["img"], str) else None
                    if not m:
                        return None
                    try:
                        return base64.b64decode(r["img"][m.end() :]), "image/" + m.group(1)
                    except (binascii.Error, ValueError):
                        return None
        return None

    def thumb(self, path):
        key = (path.name, path.stat().st_mtime_ns)
        if key not in self.thumbs:
            if len(self.thumbs) > 300:
                self.thumbs.clear()
            self.thumbs[key] = thumbnail(path)
        return self.thumbs[key]


class Page(BaseHTTPRequestHandler):
    link = None
    server_version = "kuma"
    sys_version = ""

    def log_message(self, *args):
        pass  # Nothing on the console.

    # Replies

    def send(self, code, body, kind="application/json; charset=utf-8", headers=()):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False)
        if isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store" if "json" in kind or "html" in kind else "private, max-age=86400")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def problem(self, code, text):
        self.send(code, {"error": text})

    def send_file(self, path, kind, download=""):
        """A file in pieces as asked (Range), so videos play and seek on phones."""
        size = path.stat().st_size
        start, end, code = 0, size - 1, 200
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", (self.headers.get("Range") or "").strip())
        if m and size and (m[1] or m[2]):
            if m[1]:
                start, end = int(m[1]), min(size - 1, int(m[2])) if m[2] else size - 1
            else:
                start = max(0, size - int(m[2]))
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            code = 206
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(end - start + 1 if size else 0))
        self.send_header("Accept-Ranges", "bytes")
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Cache-Control", "private, max-age=3600")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if download:
            plain = re.sub(r"[^A-Za-z0-9._-]", "_", download) or "video.mp4"
            self.send_header("Content-Disposition", f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(download)}")
        self.end_headers()
        if self.command == "HEAD" or not size:
            return
        try:
            with path.open("rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (ConnectionError, OSError):
            self.close_connection = True

    def upload(self):
        """A file from the phone, sent as is (not JSON), up to MOST_UPLOAD."""
        if not self.gate(posting=True) or not self.signed():
            self.close_connection = True
            return
        try:
            n = int(self.headers.get("Content-Length") or -1)
        except ValueError:
            n = -1
        if not 0 < n <= MOST_UPLOAD:
            self.close_connection = True
            return self.problem(413, tr("파일은 50MB까지 보낼 수 있습니다."))
        name = parse_qs(urlparse(self.path).query).get("name", [""])[0]
        try:
            found = self.link.receive(self.rfile, n, name)
        except ValueError as e:
            self.close_connection = True
            return self.problem(415, str(e))
        except OSError as e:
            self.close_connection = True
            return self.problem(500, tr("PC에서 오류가 났습니다: {0}", e))
        self.send(200, found)

    def key(self):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except Exception:
            return ""
        return cookie[COOKIE].value if COOKIE in cookie else ""

    def gate(self, posting=False):
        """True if this request may go on. Otherwise it was answered."""
        if not allowed(self.client_address[0]):
            self.problem(403, tr("집 네트워크에서만 쓸 수 있습니다."))
            return False
        if posting and self.headers.get("X-Kuma") != "1":
            self.problem(403, "forbidden")  # Not from our page.
            return False
        return True

    def signed(self):
        if self.link.knows(self.key()):
            return True
        self.problem(401, tr("PC에 보이는 코드를 입력하세요."))
        return False

    def body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return {}
        if not 0 < n <= 65536:
            self.close_connection = True
            return {}
        try:
            data = json.loads(self.rfile.read(n))
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    # Routes

    def do_GET(self):
        if not self.gate():
            return
        url = urlparse(self.path)
        if url.path == "/":
            return self.send(200, page(), "text/html; charset=utf-8")
        if url.path == "/api/state":
            if self.signed():
                try:
                    data = self.link.on_main(self.link.state)
                except TimeoutError as e:
                    return self.problem(503, str(e))
                self.send(200, {**data, "images": self.link.images()})
            return
        if url.path == "/api/tags":
            if not self.signed():
                return
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            try:
                start = max(0, int(q.get("from") or 0))
            except ValueError:
                start = 0
            return self.send(200, self.link.tags(q.get("q", ""), q.get("book", ""), q.get("category", ""), start))
        if url.path == "/api/chat":
            if not self.signed():
                return
            try:
                return self.send(200, self.link.on_main(self.link.chat_state))
            except TimeoutError as e:
                return self.problem(503, str(e))
        if url.path == "/api/loras":
            if not self.signed():
                return
            model = parse_qs(url.query).get("model", [""])[0]
            try:
                return self.send(200, self.link.on_main(lambda: self.link.loras(model)))
            except TimeoutError as e:
                return self.problem(503, str(e))
        if url.path == "/lorapic":
            if not self.signed():
                return
            name = parse_qs(url.query).get("n", [""])[0]
            try:
                data = self.link.on_main(lambda: self.link.lora_picture(name))
            except TimeoutError as e:
                return self.problem(503, str(e))
            if not data:
                return self.problem(404, tr("이미지를 찾지 못했습니다."))
            return self.send(200, data, "image/jpeg")
        if url.path == "/tagimg":
            if not self.signed():
                return
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            try:
                found = self.link.tag_picture(q.get("b", ""), int(q.get("s", "")), int(q.get("r", "")))
            except ValueError:
                found = None
            if not found:
                return self.problem(404, tr("이미지를 찾지 못했습니다."))
            return self.send(200, found[0], found[1])
        if url.path == "/api/videos":
            if not self.signed():
                return
            return self.send(200, {"videos": self.link.videos()})
        if url.path == "/api/flows":
            if not self.signed():
                return
            try:
                return self.send(200, self.link.on_main(self.link.flow_list))
            except TimeoutError as e:
                return self.problem(503, str(e))
        if url.path == "/flowout":
            if not self.signed():
                return
            q = parse_qs(url.query)
            path = self.link.flow_file(q.get("i", [""])[0])
            if path is None:
                return self.problem(404, tr("결과 파일을 찾지 못했습니다."))
            kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            if kind not in ("image/png", "image/jpeg", "image/webp", "image/gif", "video/mp4", "video/webm", "text/plain"):
                kind = "application/octet-stream"
            if kind.startswith("text/"):
                kind += "; charset=utf-8"
            return self.send_file(path, kind, path.name if "dl" in q else "")
        if url.path == "/video":
            if not self.signed():
                return
            q = parse_qs(url.query)
            path = self.link.video_path(q.get("v", [""])[0])
            if path is None:
                return self.problem(404, tr("영상을 찾지 못했습니다."))
            target = self.link.playable(path)
            if not target.is_file():
                return self.problem(409, tr("영상을 mp4로 바꾸는 중입니다."))
            name = path.stem + target.suffix if "dl" in q else ""
            return self.send_file(target, PLAYS.get(target.suffix.lower(), "video/mp4"), name)
        if url.path.startswith("/img/"):
            if not self.signed():
                return
            path = self.link.image_path(unquote(url.path[5:]))
            if path is None:
                return self.problem(404, tr("이미지를 찾지 못했습니다."))
            small = "small" in parse_qs(url.query)
            try:
                data = self.link.thumb(path) if small else path.read_bytes()
            except OSError:
                return self.problem(404, tr("이미지를 찾지 못했습니다."))
            return self.send(200, data, "image/jpeg" if small else "image/png")
        self.problem(404, "not found")

    def do_POST(self):
        if urlparse(self.path).path == "/api/upload":
            return self.upload()
        data = self.body()  # Read first: closing on unread data resets the phone's connection.
        if not self.gate(posting=True):
            return
        path = urlparse(self.path).path
        if path == "/api/login":
            key, problem = self.link.login(data.get("code"))
            if not key:
                return self.problem(401, problem)
            return self.send(
                200,
                {"ok": True},
                headers=[("Set-Cookie", f"{COOKIE}={key}; HttpOnly; SameSite=Strict; Path=/; Max-Age=31536000")],
            )
        if not self.signed():
            return
        try:
            if path == "/api/make":
                prompt, model, size, base = (str(data.get(k) or "") for k in ("prompt", "model", "size", "base"))
                loras, refs = data.get("loras"), data.get("refs") or []
                problem = self.link.on_main(lambda: self.link.make(prompt, model, size, loras, base, refs))
            elif path == "/api/stop":
                problem = self.link.on_main(self.link.halt)
            elif path == "/api/delete":
                name = str(data.get("name") or "")
                problem = self.link.on_main(lambda: self.link.delete(name))
            elif path == "/api/chat":
                text, model = (str(data.get(k) or "") for k in ("text", "model"))
                files = data.get("files") or []
                problem = self.link.on_main(lambda: self.link.chat(text, model, files))
            elif path == "/api/video/prepare":
                try:
                    return self.send(200, self.link.prepare(str(data.get("v") or "")))
                except ValueError as e:
                    problem = str(e)
            elif path == "/api/flow/run":
                fid, text, photo = (str(data.get(k) or "") for k in ("id", "text", "photo"))
                problem = self.link.on_main(lambda: self.link.run_flow(fid, text, photo))
            elif path == "/api/flow/model":
                fid, node, value = (str(data.get(k) or "") for k in ("id", "node", "value"))
                problem = self.link.on_main(lambda: self.link.set_flow_model(fid, node, value))
            elif path == "/api/flow/chapters":
                fid, node, value = str(data.get("id") or ""), str(data.get("node") or ""), data.get("value")
                problem = self.link.on_main(lambda: self.link.set_flow_chapters(fid, node, value))
            elif path == "/api/flow/length":
                fid, node, value = str(data.get("id") or ""), str(data.get("node") or ""), data.get("value")
                problem = self.link.on_main(lambda: self.link.set_flow_length(fid, node, value))
            elif path == "/api/flow/parts":
                fid, node, value = str(data.get("id") or ""), str(data.get("node") or ""), data.get("value")
                problem = self.link.on_main(lambda: self.link.set_flow_parts(fid, node, value))
            elif path == "/api/flow/stop":
                problem = self.link.on_main(self.link.halt_flow)
            elif path == "/api/chat/new":
                problem = self.link.on_main(self.link.new_chat)
            elif path == "/api/chat/stop":
                problem = self.link.on_main(self.link.halt_chat)
            else:
                return self.problem(404, "not found")
        except TimeoutError as e:
            return self.problem(503, str(e))
        except Exception as e:  # Told to the phone instead of a dropped connection.
            return self.problem(500, tr("PC에서 오류가 났습니다: {0}", e))
        if problem:
            return self.problem(409, problem)
        self.send(200, {"ok": True})


WORDS = (
    "휴대폰 연결", "PC에 보이는 6자리 코드를 입력하세요.", "연결", "설명", "만들 이미지를 설명하세요",
    "모델", "크기", "만들기", "중지", "최근 이미지", "아직 이미지가 없습니다.", "저장", "닫기",
    "PC와 연결이 끊겼습니다. 같은 와이파이인지, PC에서 휴대폰 연결이 켜져 있는지 확인하세요.",
    "만드는 중", "대기 {0}개", "쉬는 중", "요청했습니다.",
    "고급 설정은 PC 화면의 설정을 그대로 씁니다.", "설명 다시 쓰기",
    "태그 찾기", "이름이나 프롬프트로 찾기 (예: 웃음, smile)", "전체", "선택한 태그 {0}개", "선택한 태그",
    "모두 해제", "더 보기", "찾은 태그가 없습니다.", "태그 {0}개", "빼기",
    "아직 태그 파일이 없습니다. PC의 태그 찾기에서 태그 파일을 넣으세요.", "누르면 설명에 넣고, 다시 누르면 뺍니다.",
    "LoRA 고르기", "LoRA 찾기", "LoRA 강도", "LoRA 없음", "LoRA는 {0}개까지 쓸 수 있습니다.",
    "이 모델에 맞는 LoRA가 없습니다. PC의 LoRA 설정에서 추가하세요.", "누르면 넣고, 다시 누르면 뺍니다. 트리거 단어는 설명에 붙습니다.",
    "이 모델에 맞지 않는 LoRA를 뺐습니다.",
    "삭제", "이 이미지를 PC의 휴지통으로 옮길까요?", "휴지통으로 옮겼습니다.",
    "이미지", "대화", "보내기", "새 대화", "메시지를 입력하세요", "답하는 중", "아직 대화가 없습니다.",
    "PC에서 확인이 필요합니다. PC 화면에서 허용하거나 거절하세요.", "PC가 다른 작업을 하는 중입니다. 끝나면 이어서 답합니다.",
    "도구는 휴대폰에서 쓰지 않습니다. 첨부 파일은 이번 메시지에만 보냅니다. PC 화면에 열린 대화에 이어집니다.",
    "영상", "최근 영상", "아직 영상이 없습니다.", "받기", "영상을 mp4로 바꾸는 중입니다.", "AVI 영상은 열 때 mp4로 바꿉니다.",
    "사진", "편집할 사진", "편집할 사진 바꾸기", "참조 사진", "편집", "참조", "올리는 중 {0}%",
    "파일은 50MB까지 보낼 수 있습니다.", "파일 첨부", "올리지 못한 파일을 빼고 다시 누르세요.",
    "파일을 올리는 중입니다. 끝나면 다시 누르세요.", "이 모델에서는 넣은 사진을 쓸 수 없습니다. 다른 모델을 고르세요.",
    "사진 편집은 수정을 지원하는 모델에서 쓸 수 있습니다.", "참조 이미지는 {0}장까지 넣을 수 있습니다.",
    "파일은 한 번에 {0}개까지 보낼 수 있습니다.",
    "워크플로", "워크플로 실행", "그릴 것", "이번 실행에 넣을 글을 적으세요", "시작 사진", "시작 사진 고르기", "시작 사진 바꾸기",
    "실행", "진행", "실행 중", "모두 마쳤습니다.", "PC가 다른 작업을 하는 중입니다.",
    "저장된 워크플로가 없습니다. PC의 워크플로 화면에서 만드세요.", "워크플로를 만들거나 고치는 것은 PC에서 합니다.",
    "글 쓸 모델", "저장했습니다.", "모델, 장 수, 길이는 여기서 바꿀 수 있고, 다른 설정은 PC에서 고칩니다.",
    "장 수", "한 장 길이", "짧게 · 약 {0}단어", "보통 · 약 {0}단어", "길게 · 약 {0}단어",
    "장면 {0}", "장면 추가", "비운 장면은 저장할 때 빠집니다.",
)


def page():
    words = {k: tr(k) for k in WORDS}
    return PAGE.replace("__WORDS__", json.dumps(words, ensure_ascii=False).replace("<", "\\u003c")).replace(
        "__TITLE__", html.escape(tr("휴대폰 연결"))
    )


PAGE = r"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#17181c"><title>kuma · __TITLE__</title>
<style>
:root{color-scheme:dark;--bg:#17181c;--card:#22242b;--line:#333741;--text:#e8e9ee;--muted:#9aa0ad;--accent:#ffb36d}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:16px/1.45 system-ui,-apple-system,"Malgun Gothic",sans-serif;padding:0 0 40px}
header{display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px;padding:calc(10px + env(safe-area-inset-top)) 14px 10px;position:sticky;top:0;z-index:5;background:#17181cf2;backdrop-filter:blur(10px);border-bottom:1px solid #ffffff0d;margin-bottom:12px}
header b{font-size:19px;letter-spacing:.3px}header b::first-letter{color:var(--accent)}header span{color:var(--muted);font-size:13px}
nav{order:3;flex-basis:100%;display:grid;grid-template-columns:repeat(4,1fr);background:#1b1d22;border:1px solid var(--line);border-radius:12px;padding:3px;gap:2px}
nav button{border:0;background:none;padding:9px 4px;font-size:14px;border-radius:9px;color:var(--muted);white-space:nowrap}nav button.on{background:#33363f;color:var(--text);font-weight:700;box-shadow:inset 0 -2px 0 var(--accent)}
@media(min-width:620px){nav{order:0;flex-basis:auto;margin-left:auto;width:380px}}
.msg{padding:10px 12px;border-radius:12px;margin:8px 0;white-space:pre-wrap;word-break:break-word;font-size:15px}.msg.me{background:#3a2f26;margin-left:12%}.msg.ai{background:#1b1d22;border:1px solid var(--line);margin-right:3%}
.msg small{display:block;color:var(--muted);font-size:12px;margin-bottom:3px}.msg.live{border-color:var(--accent)}
main{padding:0 12px;max-width:760px;margin:auto}.card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:16px;margin-bottom:14px;box-shadow:0 1px 0 #ffffff08 inset,0 6px 18px #0000002e}
label{display:block;color:var(--muted);font-size:13px;font-weight:600;margin:12px 0 6px}textarea,select,input{width:100%;background:#1b1d22;color:var(--text);border:1px solid var(--line);border-radius:10px;padding:11px;font:inherit;outline:none;transition:border-color .15s}
textarea:focus,select:focus,input:focus{border-color:#ffb36d99}.lab.sep{border-top:1px solid var(--line);margin-top:16px;padding-top:14px}
textarea{min-height:110px;resize:vertical}.row{display:flex;gap:10px}.row>div{flex:1;min-width:0}
button{font:inherit;border-radius:11px;border:1px solid var(--line);background:#2a2d35;color:var(--text);padding:12px 16px;cursor:pointer;-webkit-tap-highlight-color:transparent}
button:active{transform:scale(.98)}button.go{background:var(--accent);color:#231914;border:0;font-weight:700;flex:1}button:disabled{opacity:.45}
.actions{display:flex;gap:10px;margin-top:14px}.state{color:var(--muted);font-size:14px;margin-top:10px;min-height:20px}
.state.busy{color:var(--accent)}.err{color:#ff8a8a;font-size:14px;margin-top:8px;min-height:18px}.note{color:var(--muted);font-size:12px;margin-top:8px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(104px,1fr));gap:6px}.grid img{width:100%;aspect-ratio:1;object-fit:cover;border-radius:8px;background:#2a2f3a;display:block}
h2{font-size:16px;margin:0 0 10px}#view{position:fixed;inset:0;background:#0b0c0e;display:none;flex-direction:column;padding:calc(8px + env(safe-area-inset-top)) 12px calc(12px + env(safe-area-inset-bottom));z-index:9}
#view .top{display:flex;align-items:center;justify-content:space-between;color:var(--muted);font-size:14px;margin-bottom:6px}#big{touch-action:pan-y}
#view img{flex:1;min-height:0;object-fit:contain;width:100%}#view p{color:var(--muted);font-size:13px;max-height:22vh;overflow:auto;margin:8px 2px;white-space:pre-wrap}
#view .actions a{flex:1;text-align:center;text-decoration:none;color:#231914;background:var(--accent);border-radius:11px;padding:12px;font-weight:700}
.code{font-size:28px;letter-spacing:8px;text-align:center}
.lab{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:10px 0 5px}.lab label{margin:0}.lab span{display:flex;gap:6px}
.run{height:3px;border-radius:2px;margin-top:10px;background:linear-gradient(90deg,transparent,var(--accent),transparent) no-repeat;background-size:40% 100%;animation:run 1.3s linear infinite}
@keyframes run{from{background-position:-60% 0}to{background-position:160% 0}}
@media(max-width:380px){.row{flex-direction:column;gap:0}}
#chat{padding-bottom:96px}.compose{position:fixed;left:0;right:0;bottom:0;z-index:6;background:#17181cf5;border-top:1px solid var(--line);padding:10px 14px calc(10px + env(safe-area-inset-bottom))}
.compose>div{max-width:732px;margin:auto;display:flex;gap:8px;align-items:flex-end}.compose textarea{min-height:48px;max-height:30vh;resize:none;padding:12px}.compose .go{flex:none;padding:13px 18px}button.small{padding:6px 13px;font-size:13px;border-radius:20px;background:#2d3039}
#tags{position:fixed;inset:0;background:var(--bg);display:none;flex-direction:column;z-index:8;padding:10px 12px 0}
#tags .bar{display:flex;gap:8px}#tags .bar input{flex:1;min-width:0}#where{margin-top:8px}
#picked{margin-top:8px}#picked .ph{display:flex;align-items:center;justify-content:space-between;color:var(--muted);font-size:13px;margin-bottom:6px}
.chips{display:flex;flex-wrap:wrap;gap:6px;max-height:20vh;overflow:auto}.chip{display:flex;align-items:center;gap:6px;background:var(--card);border:1px solid var(--line);border-radius:20px;padding:3px 2px 3px 3px;font-size:14px;max-width:100%}
.chip img,.chip i{width:28px;height:28px;border-radius:50%;object-fit:cover;background:#2a2f3a;flex:none}.chip span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.chip button{padding:2px 10px;background:none;border:0;font-size:18px;line-height:1}
#tbox{flex:1;overflow:auto;margin-top:8px;padding-bottom:30px}.trow{display:flex;gap:10px;align-items:center;padding:7px 4px;border-bottom:1px solid var(--line)}
.trow img,.trow i{width:56px;height:56px;border-radius:8px;object-fit:cover;background:#2a2f3a;flex:none}.trow div{min-width:0;flex:1}.trow b{display:block;font-weight:600}
.trow small{color:var(--muted);display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.trow.on{background:#ffb36d14}.trow.on b{color:var(--accent)}
#tmore{width:100%;margin-top:10px}button.danger{color:#ff8a8a;border-color:#5a3236;background:#2a1f22;flex:none}
#loras{position:fixed;inset:0;background:var(--bg);display:none;flex-direction:column;z-index:8;padding:10px 12px 0}#loras .bar{display:flex;gap:8px}#loras .bar input{flex:1;min-width:0}
#lbox{flex:1;overflow:auto;margin-top:8px;padding-bottom:30px}.trow small.memo{white-space:normal;max-height:2.9em}
.mine{display:flex;align-items:center;gap:8px;margin-top:6px}.mine img,.mine i{width:36px;height:36px;border-radius:7px;object-fit:cover;background:#2a2f3a;flex:none}
.mine span{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.mine input{width:74px;padding:7px;text-align:center}.mine button{padding:6px 11px;font-size:17px}
#nolora{color:var(--muted);font-size:14px;margin-top:4px}
.ups{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px}.ups:empty{display:none}.chip.bad{border-color:#5a3236;color:#ff8a8a}.chip i{display:flex;align-items:center;justify-content:center;font-style:normal}
.compose .ups{margin:0 auto 8px}.compose #attach{flex:none;padding:12px 14px;font-size:18px}
.trow i.play{display:flex;align-items:center;justify-content:center;font-style:normal;font-size:22px;color:var(--accent)}
#vview{position:fixed;inset:0;background:#0b0c0e;display:none;flex-direction:column;padding:calc(8px + env(safe-area-inset-top)) 12px calc(12px + env(safe-area-inset-bottom));z-index:9}
#vview .top{display:flex;align-items:center;justify-content:space-between;gap:8px;color:var(--muted);font-size:14px;margin-bottom:6px}#vview .top span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#vview video{flex:1;min-height:0;width:100%;background:#000}#vview p{color:var(--muted);font-size:14px;margin:8px 2px;min-height:20px}
#vview .actions a{flex:1;text-align:center;text-decoration:none;color:#231914;background:var(--accent);border-radius:11px;padding:12px;font-weight:700}
#fpicks{display:flex;flex-direction:column;gap:10px;margin-top:12px}#fpicks:empty{display:none}
.sbox{background:#1b1d22;border:1px solid var(--line);border-radius:12px;padding:4px 12px 12px}.sbox .sh{display:flex;align-items:center;gap:8px;font-weight:600;font-size:15px;padding:8px 0 2px}
.sbox .sh b{display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;border-radius:50%;background:var(--accent);color:#231914;font-size:12px;flex:none}
.sbox label{margin-top:8px}.sbox select,.sbox input{background:var(--card)}#fboxes{display:flex;flex-wrap:wrap;gap:4px;margin-top:10px}#fboxes:empty{display:none}
#fboxes span{background:#2a2d35;border-radius:20px;padding:3px 10px;font-size:12px;color:var(--text)}#fboxes i{font-style:normal;color:var(--muted);align-self:center}
.step{display:flex;align-items:center;gap:8px;padding:9px 2px;border-bottom:1px solid var(--line);font-size:14px}.step:last-child{border-bottom:0}.step.running{color:var(--accent)}.step.done{color:#8fd18f}.step.failed{color:#ff8a8a}.state.bad{color:#ff8a8a}
#fimgs{margin-top:10px}#fout details{margin-top:8px}#fout pre{white-space:pre-wrap;word-break:break-word;font:13px/1.5 inherit;max-height:45vh;overflow:auto;background:#1b1d22;padding:10px;border-radius:8px}
#fout a{color:var(--accent)}.fl{display:block;margin-top:8px}
</style></head><body>
<header><b>kuma</b><span id="title"></span><nav id="tabs" hidden><button id="tabImg"></button><button id="tabChat"></button><button id="tabVid"></button><button id="tabFlow"></button></nav></header>
<main>
<section class="card" id="login" hidden><h2 id="t_login"></h2><input id="code" class="code" inputmode="numeric" autocomplete="one-time-code" maxlength="6"><div class="actions"><button class="go" id="enter"></button></div><div class="err" id="loginErr"></div></section>
<section id="app" hidden>
<div class="card"><div class="lab"><label for="prompt" id="t_prompt"></label><button class="small" id="openTags"></button></div><textarea id="prompt"></textarea>
<div class="row"><div><label for="model" id="t_model"></label><select id="model"></select></div><div><label for="size" id="t_size"></label><select id="size"></select></div></div>
<div class="lab sep"><label>LoRA</label><button class="small" id="openLoras"></button></div><div id="mylora"></div><div id="nolora"></div>
<div class="lab sep"><label id="t_photos"></label><span><button class="small" id="addBase"></button><button class="small" id="addRef"></button></span></div><div class="ups" id="imgUps"></div><div class="note" id="photoNote"></div>
<input type="file" id="pickBase" accept="image/*" hidden><input type="file" id="pickRef" accept="image/*" multiple hidden>
<div class="actions"><button class="go" id="make"></button><button id="stop"></button></div>
<div class="run" id="run" hidden></div><div class="state" id="state"></div><div class="err" id="err"></div><div class="note" id="t_note"></div></div>
<div class="card"><h2 id="t_recent"></h2><div class="grid" id="grid"></div><div class="note" id="none"></div></div>
</section>
<section id="chat" hidden><div class="card"><div class="lab"><label for="cmodel" id="t_cmodel"></label><span><button class="small" id="cstop"></button><button class="small" id="cnew"></button></span></div><select id="cmodel"></select>
<div id="msgs"></div><div class="note" id="cnone"></div><div class="run" id="crun" hidden></div><div class="state" id="cstate"></div><div class="err" id="cerr"></div>
<div class="note" id="t_cnote"></div></div>
<div class="compose"><div class="ups" id="chatUps"></div><div><button id="attach">+</button><textarea id="ctext" rows="1"></textarea><button class="go" id="send"></button></div><input type="file" id="pickFile" multiple hidden></div></section>
<section id="vids" hidden><div class="card"><h2 id="t_vids"></h2><div id="vlist"></div><div class="note" id="vnone"></div><div class="err" id="verr"></div><div class="note" id="t_vnote"></div></div></section>
<section id="flows" hidden><div class="card" id="flowCard"><h2 id="t_flows"></h2><select id="flow"></select><div class="note" id="fboxes"></div><div id="fpicks"></div>
<div id="faskBox"><label for="fask" id="t_fask"></label><textarea id="fask"></textarea></div>
<div id="fpic"><div class="lab"><label id="t_fpic"></label><button class="small" id="fphoto"></button></div><div class="ups" id="fUps"></div></div><input type="file" id="pickStart" accept="image/*" hidden>
<div class="actions"><button class="go" id="frun"></button><button id="fstop"></button></div>
<div class="run" id="fbar" hidden></div><div class="state" id="fstate"></div><div class="err" id="ferr"></div>
<label id="t_fsteps" hidden></label><div id="fsteps"></div><div class="grid" id="fimgs"></div><div id="fout"></div><div class="note" id="t_fnote"></div></div>
<div class="card note" id="fnone" hidden></div></section></main>
<div id="tags"><div class="bar"><input id="q" type="search" enterkeyhint="search"><button id="tclose"></button></div><select id="where"></select>
<div id="picked"><div class="ph"><span id="ptitle"></span><button class="small" id="pclear"></button></div><div class="chips" id="chips"></div></div>
<div id="tbox"><div id="tlist"></div><div class="note" id="tnote"></div><button id="tmore" hidden></button></div></div>
<div id="loras"><div class="bar"><input id="lq" type="search" enterkeyhint="search"><button id="lclose"></button></div>
<div id="lbox"><div id="llist"></div><div class="note" id="lnote"></div></div></div>
<div id="vview"><div class="top"><span id="vtitle"></span><button class="small" id="vclose"></button></div><video id="vplay" controls playsinline preload="metadata"></video><p id="vstate"></p><div class="actions"><a id="vsave" download hidden></a></div></div>
<div id="view"><div class="top"><span id="count"></span><button class="small" id="close"></button></div><img id="big" alt=""><p id="about"></p><div class="actions"><a id="save" download></a><button id="again"></button><button id="del" class="danger"></button></div></div>
<script>
const W=__WORDS__,$=id=>document.getElementById(id);let last=null,shown=0,typing=false,imgs=[];
const t=(k,...a)=>(W[k]||k).replace(/\{(\d)\}/g,(_,i)=>a[i]);
$("title").textContent=t("휴대폰 연결");$("t_login").textContent=t("PC에 보이는 6자리 코드를 입력하세요.");$("enter").textContent=t("연결");
$("t_prompt").textContent=t("설명");$("prompt").placeholder=t("만들 이미지를 설명하세요");$("t_model").textContent=t("모델");$("t_size").textContent=t("크기");
$("make").textContent=t("만들기");$("stop").textContent=t("중지");$("t_recent").textContent=t("최근 이미지");$("save").textContent=t("저장");$("close").textContent=t("닫기");
$("again").textContent=t("설명 다시 쓰기");$("t_note").textContent=t("고급 설정은 PC 화면의 설정을 그대로 씁니다.");
async function call(path,body){const r=await fetch(path,body===undefined?{credentials:"same-origin"}:{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Kuma":"1"},body:JSON.stringify(body)});
 let d={};try{d=await r.json()}catch(e){}if(r.status===401&&path!=="/api/login"){show(false)}if(!r.ok)throw new Error(d.error||r.status);return d}
let tab=localStorage.getItem("kumaTab")||"img",signedIn=false;
function show(signed){signedIn=signed;$("login").hidden=signed;$("tabs").hidden=!signed;$("app").hidden=!signed||tab!=="img";$("chat").hidden=!signed||tab!=="chat";$("vids").hidden=!signed||tab!=="vids";$("flows").hidden=!signed||tab!=="flows";
 $("tabImg").classList.toggle("on",tab==="img");$("tabChat").classList.toggle("on",tab==="chat");$("tabVid").classList.toggle("on",tab==="vids");$("tabFlow").classList.toggle("on",tab==="flows");if(!signed)$("code").focus()}
function fill(box,items,current){const now=[...box.options].map(o=>o.value).join("\n");if(now!==items.join("\n")){box.innerHTML="";for(const x of items){const o=document.createElement("option");o.value=o.textContent=x;box.append(o)}}if(document.activeElement!==box&&!box.dataset.touched)box.value=current}
async function refresh(){try{const s=await call("/api/state");show(true);fill($("model"),s.models,s.model);fill($("size"),s.sizes,s.size);loraMost=s.loraMost||3;
 const able=JSON.stringify([s.edits,s.krea,s.refMost]);if(able!==ableKey){ableKey=able;editModels=s.edits||[];kreaModels=s.krea||[];refMost=s.refMost||4;showPhotos()}
 if(!loraTouched){const now=(s.loras||[]).map(([n,w])=>({name:n,weight:w,img:(known[n]||{}).img||""}));if(JSON.stringify(now)!==JSON.stringify(mine)){mine=now;showMine()}}
 $("state").textContent=s.busy?t("만드는 중")+" · "+s.status+(s.waiting?" · "+t("대기 {0}개",s.waiting):""):t("쉬는 중")+(s.status?" · "+s.status:"");
 $("state").className="state"+(s.busy?" busy":"");$("stop").disabled=!s.busy;$("run").hidden=!s.busy;imgs=s.images;
 const key=s.images.map(i=>i.name+i.time).join();if(key!==last){last=key;const g=$("grid");g.innerHTML="";
  for(const i of s.images){const img=document.createElement("img");img.loading="lazy";img.src="/img/"+encodeURIComponent(i.name)+"?small=1&v="+i.time;img.alt=i.prompt.slice(0,80);img.onclick=()=>open_(i);g.append(img)}
  $("none").textContent=s.images.length?"":t("아직 이미지가 없습니다.")}
 $("err").textContent="";}catch(e){if(e instanceof TypeError){$("err").textContent=t("PC와 연결이 끊겼습니다. 같은 와이파이인지, PC에서 휴대폰 연결이 켜져 있는지 확인하세요.")}}}
function open_(i){shown=i;$("big").src="/img/"+encodeURIComponent(i.name)+"?v="+i.time;$("about").textContent=i.prompt;$("save").href=$("big").src;$("save").download=i.name;
 const k=imgs.findIndex(x=>x.name===i.name);$("count").textContent=k>=0?(k+1)+" / "+imgs.length:"";
 if($("view").style.display!=="flex"){$("view").style.display="flex";history.pushState({tags:1},"")}}
function hideView(){if($("view").style.display!=="flex")return;history.state&&history.state.tags?history.back():$("view").style.display="none"}
function step(d){const k=imgs.findIndex(x=>x.name===shown.name)+d;if(k>=0&&k<imgs.length)open_(imgs[k])}
let touch=null;$("big").addEventListener("touchstart",e=>{touch=[e.touches[0].clientX,e.touches[0].clientY]},{passive:true});
$("big").addEventListener("touchend",e=>{if(!touch)return;const dx=e.changedTouches[0].clientX-touch[0],dy=e.changedTouches[0].clientY-touch[1];touch=null;if(Math.abs(dx)>50&&Math.abs(dx)>Math.abs(dy)*1.5)step(dx<0?1:-1)});
addEventListener("keydown",e=>{if($("view").style.display!=="flex")return;if(e.key==="ArrowRight")step(1);else if(e.key==="ArrowLeft")step(-1);else if(e.key==="Escape")hideView()});
$("close").onclick=hideView;
$("del").textContent=t("삭제");
$("del").onclick=async()=>{if(!shown||!confirm(t("이 이미지를 PC의 휴지통으로 옮길까요?")))return;
 try{await call("/api/delete",{name:shown.name});hideView();last=null;$("state").textContent=t("휴지통으로 옮겼습니다.");refresh()}catch(e){alert(e.message)}};
$("again").onclick=()=>{$("prompt").value=shown.prompt.split("\n")[0];hideView();$("prompt").focus()};
$("size").onchange=e=>{e.target.dataset.touched=1};
$("model").onchange=async e=>{e.target.dataset.touched=1;showPhotos();try{const d=await loadLoras();const ok=new Set(d.map(x=>x.name)),kept=mine.filter(x=>ok.has(x.name));
 if(kept.length!==mine.length){mine=kept;loraTouched=true;showMine();$("err").textContent=t("이 모델에 맞지 않는 LoRA를 뺐습니다.")}}catch(_){}};
$("enter").onclick=async()=>{$("loginErr").textContent="";try{await call("/api/login",{code:$("code").value});$("code").value="";tick()}catch(e){$("loginErr").textContent=e.message}};
$("code").onkeydown=e=>{if(e.key==="Enter")$("enter").click()};
$("make").onclick=async()=>{$("err").textContent="";const wait=ready([...(base?[base]:[]),...refs]);if(wait){$("err").textContent=wait;return}
 $("make").disabled=true;try{const body={prompt:$("prompt").value,model:$("model").value,size:$("size").value};if(loraTouched)body.loras=mine.map(x=>[x.name,+x.weight]);
 if(base)body.base=base.id;if(refs.length)body.refs=refs.map(x=>x.id);
 await call("/api/make",body);loraTouched=false;$("state").textContent=t("요청했습니다.");delete $("model").dataset.touched;delete $("size").dataset.touched}catch(e){$("err").textContent=e.message}$("make").disabled=false;refresh()};
$("stop").onclick=async()=>{try{await call("/api/stop",{})}catch(e){$("err").textContent=e.message}refresh()};
$("openTags").textContent=t("태그 찾기");$("q").placeholder=t("이름이나 프롬프트로 찾기 (예: 웃음, smile)");$("tclose").textContent=t("닫기");
$("pclear").textContent=t("모두 해제");$("tmore").textContent=t("더 보기");
const parts=s=>s.split(",").map(x=>x.trim()).filter(Boolean),lows=a=>new Set(a.map(x=>x.toLowerCase()));
const holds=(text,p)=>{const have=lows(parts(text)),ps=parts(p);return ps.length>0&&ps.every(x=>have.has(x.toLowerCase()))};
function takeOut(text,p,keep){const k=lows(keep);const gone=new Set([...lows(parts(p))].filter(x=>!k.has(x)));return parts(text).filter(x=>!gone.has(x.toLowerCase())).join(", ")}
function addTo(text,p){const have=lows(parts(text)),more=[];for(const x of parts(p)){if(!have.has(x.toLowerCase())){have.add(x.toLowerCase());more.push(x)}}
 const body=text.replace(/[\s,]+$/,"");return(body&&more.length?body+", ":body)+more.join(", ")}
const picked=new Map();let seq=0,tTimer=0;
function others(id){const o=[];for(const[k,x]of picked)if(k!==id)o.push(...parts(x.prompt));return o}
function span(text,p){let stop=text.length;while(p&&stop>=p.length){const s=text.lastIndexOf(p,stop-p.length);if(s<0)return null;
 const l=text.slice(0,s).replace(/\s+$/,""),r=text.slice(s+p.length).replace(/^\s+/,"");if((!l||l.endsWith(","))&&(!r||r.startsWith(",")||p.endsWith(",")))return[l,r];stop=s}return null}
const has=(text,r)=>r.whole?span(text,r.prompt)!==null:holds(text,r.prompt);
function addWhole(text,p){const body=text.replace(/\s+$/,"");return body+(body?(body.endsWith(",")?" ":", "):"")+p}
function dropWhole(text,p){const s=span(text,p);if(!s)return text;return[s[0].replace(/,$/,"").replace(/\s+$/,""),s[1].replace(/^,/,"").replace(/^\s+/,"")].filter(Boolean).join(", ")}
function pic(src,tag){const e=document.createElement(src?"img":"i");if(src){e.src=src;e.loading="lazy";e.alt=""}return e}
function useTag(r){if(!r.prompt)return;if(r.whole){const box=$("prompt"),text=box.value;
  if(!picked.has(r.id)&&!has(text,r)){box.value=addWhole(text,r.prompt);picked.set(r.id,{name:r.tag,prompt:r.prompt,img:r.img,whole:true})}
  else{picked.delete(r.id);box.value=dropWhole(text,r.prompt)}syncTags();return}
 const box=$("prompt"),text=box.value,shared=lows(others(r.id)),covered=parts(r.prompt).every(x=>shared.has(x.toLowerCase()));
 if(!picked.has(r.id)&&(!holds(text,r.prompt)||covered)){if(!holds(text,r.prompt))box.value=addTo(text,r.prompt);picked.set(r.id,{name:r.tag,prompt:r.prompt,img:r.img})}
 else{picked.delete(r.id);box.value=takeOut(text,r.prompt,others(r.id))}syncTags()}
function unpick(id){const x=picked.get(id);if(!x)return;picked.delete(id);$("prompt").value=x.whole?dropWhole($("prompt").value,x.prompt):takeOut($("prompt").value,x.prompt,others(id));syncTags()}
function syncTags(){const text=$("prompt").value;for(const[k,x]of[...picked])if(!has(text,x))picked.delete(k);
 for(const el of $("tlist").children){const on=has(text,el._r);el.classList.toggle("on",on);el.querySelector("b").textContent=(on?"✓ ":"")+el._r.tag}
 const c=$("chips");c.innerHTML="";for(const[k,x]of picked){const chip=document.createElement("span");chip.className="chip";const n=document.createElement("span");n.textContent=x.name;
  const b=document.createElement("button");b.textContent="×";b.setAttribute("aria-label",t("빼기")+" · "+x.name);b.onclick=()=>unpick(k);chip.append(pic(x.img),n,b);c.append(chip)}
 $("ptitle").textContent=picked.size?t("선택한 태그 {0}개",picked.size):t("선택한 태그");$("pclear").disabled=!picked.size;
 $("openTags").textContent=t("태그 찾기")+(picked.size?" · "+picked.size:"")}
function fillWhere(places){const box=$("where"),keep=box.value,items=[["\n",t("전체")]];
 for(const b of places){items.push([b.name+"\n",b.name]);if(b.categories.length>1)for(const c of b.categories)items.push([b.name+"\n"+c,b.name+" · "+c])}
 const key=items.map(x=>x[0]).join("|");if(box.dataset.key===key)return;box.dataset.key=key;box.innerHTML="";
 for(const[v,n]of items){const o=document.createElement("option");o.value=v;o.textContent=n;box.append(o)}box.value=items.some(x=>x[0]===keep)?keep:"\n"}
async function findTags(more){const n=++seq,from=more?$("tlist").children.length:0,[b,c]=($("where").value||"\n").split("\n");
 try{const d=await call("/api/tags?q="+encodeURIComponent($("q").value)+"&book="+encodeURIComponent(b||"")+"&category="+encodeURIComponent(c||"")+"&from="+from);
  if(n!==seq)return;if(d.places)fillWhere(d.places);const list=$("tlist");if(!more){list.innerHTML="";$("tbox").scrollTop=0}
  for(const r of d.rows){const el=document.createElement("div");el.className="trow";el._r=r;const box=document.createElement("div"),name=document.createElement("b"),line=document.createElement("small");
   line.textContent=r.line;box.append(name,line);el.append(pic(r.img),box);el.onclick=()=>useTag(r);list.append(el)}
  $("tmore").hidden=list.children.length>=d.total;
  $("tnote").textContent=d.empty?t("아직 태그 파일이 없습니다. PC의 태그 찾기에서 태그 파일을 넣으세요."):d.total?t("태그 {0}개",d.total)+" · "+t("누르면 설명에 넣고, 다시 누르면 뺍니다."):t("찾은 태그가 없습니다.");
  syncTags()}catch(e){if(n===seq)$("tnote").textContent=e instanceof TypeError?t("PC와 연결이 끊겼습니다. 같은 와이파이인지, PC에서 휴대폰 연결이 켜져 있는지 확인하세요."):e.message}}
function openTags(){$("tags").style.display="flex";history.pushState({tags:1},"");if(!$("tlist").children.length)findTags(false);syncTags()}
function closeTags(){$("tags").style.display="none";$("loras").style.display="none";$("view").style.display="none";if($("vview").style.display==="flex")hideVid()}
let mine=[],loraTouched=false,loraMost=3,known={},lorasFor=null;
async function loadLoras(){const m=$("model").value,d=await call("/api/loras?model="+encodeURIComponent(m));lorasFor=m;for(const x of d.loras){x._for=m;known[x.name]=x}return d.loras}
function showMine(){const box=$("mylora");box.innerHTML="";for(const x of mine){const row=document.createElement("div");row.className="mine";const n=document.createElement("span");n.textContent=x.name;
  const w=document.createElement("input");w.type="number";w.step="0.05";w.min="-2";w.max="2";w.inputMode="decimal";w.value=x.weight;w.setAttribute("aria-label",t("LoRA 강도")+" · "+x.name);
  w.onchange=()=>{const v=Math.max(-2,Math.min(2,parseFloat(w.value)||0));x.weight=Math.round(v*100)/100;w.value=x.weight;loraTouched=true};
  const b=document.createElement("button");b.textContent="×";b.setAttribute("aria-label",t("빼기")+" · "+x.name);b.onclick=()=>{mine=mine.filter(y=>y!==x);loraTouched=true;showMine()};
  row.append(pic(x.img||(known[x.name]||{}).img),n,w,b);box.append(row)}
 $("nolora").textContent=mine.length?"":t("LoRA 없음");$("openLoras").textContent=t("LoRA 고르기")+(mine.length?" · "+mine.length:"");markLoras()}
function markLoras(){for(const el of $("llist").children){const on=mine.some(x=>x.name===el._r.name);el.classList.toggle("on",on);el.querySelector("b").textContent=(on?"✓ ":"")+el._r.name}}
function useLora(r){const at=mine.findIndex(x=>x.name===r.name);if(at>=0){mine.splice(at,1)}else{if(mine.length>=loraMost){$("lnote").textContent=t("LoRA는 {0}개까지 쓸 수 있습니다.",loraMost);return}
  mine.push({name:r.name,weight:r.weight,img:r.img});if(r.trigger)$("prompt").value=addTo($("prompt").value,r.trigger)}loraTouched=true;showMine();syncTags()}
function showLoras(){const q=$("lq").value.toLowerCase().trim(),list=$("llist");list.innerHTML="";let n=0;
 for(const r of Object.values(known)){if(r._for!==lorasFor)continue;if(q&&!(r.name+" "+r.memo+" "+r.trigger).toLowerCase().includes(q))continue;n++;
  const el=document.createElement("div");el.className="trow";el._r=r;const box=document.createElement("div"),name=document.createElement("b"),line=document.createElement("small");line.className="memo";
  line.textContent=[r.memo,r.trigger].filter(Boolean).join(" · ");box.append(name,line);el.append(pic(r.img),box);el.onclick=()=>useLora(r);list.append(el)}
 $("lnote").textContent=n?t("누르면 넣고, 다시 누르면 뺍니다. 트리거 단어는 설명에 붙습니다."):t("이 모델에 맞는 LoRA가 없습니다. PC의 LoRA 설정에서 추가하세요.");markLoras()}
async function openLoras(){$("loras").style.display="flex";history.pushState({tags:1},"");$("lnote").textContent="";
 try{await loadLoras();showLoras()}catch(e){$("lnote").textContent=e instanceof TypeError?t("PC와 연결이 끊겼습니다. 같은 와이파이인지, PC에서 휴대폰 연결이 켜져 있는지 확인하세요."):e.message}}
$("openLoras").onclick=openLoras;$("lclose").onclick=()=>history.state&&history.state.tags?history.back():closeTags();
$("lq").placeholder=t("LoRA 찾기");$("lclose").textContent=t("닫기");$("lq").oninput=showLoras;showMine();
$("openTags").onclick=openTags;$("tclose").onclick=()=>history.state&&history.state.tags?history.back():closeTags();
addEventListener("popstate",closeTags);
$("q").oninput=()=>{clearTimeout(tTimer);tTimer=setTimeout(()=>findTags(false),250)};$("q").onkeydown=e=>{if(e.key==="Enter")e.target.blur()};
$("where").onchange=()=>findTags(false);$("tmore").onclick=()=>findTags(true);
$("pclear").onclick=()=>{let text=$("prompt").value;for(const x of picked.values())text=takeOut(text,x.prompt,[]);picked.clear();$("prompt").value=text;syncTags()};
$("prompt").oninput=()=>syncTags();
$("tabImg").textContent=t("이미지");$("tabChat").textContent=t("대화");$("t_cmodel").textContent=t("모델");$("send").textContent=t("보내기");
$("cstop").textContent=t("중지");$("cnew").textContent=t("새 대화");$("ctext").placeholder=t("메시지를 입력하세요");$("t_cnote").textContent=t("도구는 휴대폰에서 쓰지 않습니다. 첨부 파일은 이번 메시지에만 보냅니다. PC 화면에 열린 대화에 이어집니다.");
let chatKey="",asked="";
function bubble(me,text,name,live){const d=document.createElement("div");d.className="msg "+(me?"me":"ai")+(live?" live":"");if(!me&&name){const n=document.createElement("small");n.textContent=name;d.append(n)}
 d.append(document.createTextNode(text||(live?"…":"")));return d}
async function refreshChat(){try{const c=await call("/api/chat");show(true);fill($("cmodel"),c.models,c.model);
 const key=JSON.stringify([c.total,c.messages.length&&c.messages[c.messages.length-1].text.length,c.live]);
 if(key!==chatKey){chatKey=key;const near=innerHeight+scrollY>=document.body.scrollHeight-160;const box=$("msgs");box.innerHTML="";
  for(const m of c.messages)box.append(bubble(m.me,m.text,m.name));if(c.live){box.append(bubble(true,c.live.asked));box.append(bubble(false,c.live.text,c.live.name,true))}
  $("cnone").textContent=c.messages.length||c.live?"":t("아직 대화가 없습니다.");if(near)scrollTo(0,document.body.scrollHeight)}
 $("cstate").textContent=c.asking?t("PC에서 확인이 필요합니다. PC 화면에서 허용하거나 거절하세요."):c.live?t("답하는 중")+(c.status?" · "+c.status:""):c.elsewhere?t("PC가 다른 작업을 하는 중입니다. 끝나면 이어서 답합니다."):"";
 $("cstate").className="state"+(c.live?" busy":"");$("cstop").disabled=!c.live;$("crun").hidden=!c.live;$("cerr").textContent=""}
 catch(e){if(e instanceof TypeError)$("cerr").textContent=t("PC와 연결이 끊겼습니다. 같은 와이파이인지, PC에서 휴대폰 연결이 켜져 있는지 확인하세요.")}}
function pick(which){tab=which;localStorage.setItem("kumaTab",tab);show(signedIn);tick()}
$("tabImg").onclick=()=>pick("img");$("tabChat").onclick=()=>pick("chat");$("tabVid").onclick=()=>pick("vids");$("tabFlow").onclick=()=>pick("flows");
$("cmodel").onchange=e=>{e.target.dataset.touched=1};
function grow(){const b=$("ctext");b.style.height="auto";b.style.height=Math.min(b.scrollHeight+2,innerHeight*.3)+"px";$("chat").style.paddingBottom=(document.querySelector(".compose").offsetHeight+16)+"px"}$("ctext").oninput=grow;
$("send").onclick=async()=>{$("cerr").textContent="";const wait=ready(cfiles);if(wait){$("cerr").textContent=wait;return}$("send").disabled=true;
 try{await call("/api/chat",{text:$("ctext").value,model:$("cmodel").value,files:cfiles.map(x=>x.id)});$("ctext").value="";for(const u of cfiles)if(u.url)URL.revokeObjectURL(u.url);cfiles=[];showFiles();grow();delete $("cmodel").dataset.touched;chatKey="";setTimeout(()=>scrollTo(0,document.body.scrollHeight),300)}catch(e){$("cerr").textContent=e.message}$("send").disabled=false;refreshChat()};
const MAXUP=50*1024*1024;let base=null,refs=[],cfiles=[],editModels=[],kreaModels=[],refMost=4,ableKey="";
function upload(file,onp){return new Promise((ok,no)=>{if(file.size>MAXUP){no(new Error(t("파일은 50MB까지 보낼 수 있습니다.")));return}
 const x=new XMLHttpRequest();x.open("POST","/api/upload?name="+encodeURIComponent(file.name));x.setRequestHeader("X-Kuma","1");x.setRequestHeader("Content-Type","application/octet-stream");
 x.upload.onprogress=e=>{if(e.lengthComputable&&onp)onp(e.loaded/e.total)};
 x.onload=()=>{let d={};try{d=JSON.parse(x.responseText)}catch(_){}if(x.status===401)show(false);x.status===200?ok(d):no(new Error(d.error||x.status))};
 x.onerror=()=>no(new Error(t("PC와 연결이 끊겼습니다. 같은 와이파이인지, PC에서 휴대폰 연결이 켜져 있는지 확인하세요.")));x.send(file)})}
function upItem(file,role){return{name:file.name,role:role,url:file.type.indexOf("image/")===0?URL.createObjectURL(file):"",pct:0,id:"",err:""}}
async function sendFile(u,file,redraw){try{const d=await upload(file,p=>{u.pct=Math.round(p*100);redraw()});u.id=d.id;u.name=d.name}catch(e){u.err=e.message}redraw()}
function ready(list){if(list.some(u=>u.err))return t("올리지 못한 파일을 빼고 다시 누르세요.");if(list.some(u=>!u.id))return t("파일을 올리는 중입니다. 끝나면 다시 누르세요.");return""}
function chips2(box,items,drop){box.innerHTML="";for(const u of items){const c=document.createElement("span");c.className="chip"+(u.err?" bad":"");const n=document.createElement("span");
  n.textContent=(u.role?u.role+" · ":"")+(u.err?u.name+" · "+u.err:u.id?u.name:t("올리는 중 {0}%",u.pct));const ic=u.url?pic(u.url):document.createElement("i");if(!u.url)ic.textContent="📄";
  const b=document.createElement("button");b.textContent="×";b.setAttribute("aria-label",t("빼기")+" · "+u.name);b.onclick=()=>{if(u.url)URL.revokeObjectURL(u.url);drop(u)};c.append(ic,n,b);box.append(c)}}
function showPhotos(){const m=$("model").value,canEdit=editModels.indexOf(m)>=0,canRef=kreaModels.indexOf(m)>=0;
 $("addBase").hidden=!canEdit;$("addRef").hidden=!canRef;$("addBase").textContent=base?t("편집할 사진 바꾸기"):t("편집할 사진");
 $("addRef").textContent=t("참조 사진")+(refs.length?" · "+refs.length+"/"+refMost:"");$("addRef").disabled=refs.length>=refMost;
 chips2($("imgUps"),[...(base?[base]:[]),...refs],u=>{if(u===base)base=null;else refs=refs.filter(x=>x!==u);showPhotos()});
 $("photoNote").textContent=(base&&!canEdit)||(refs.length&&!canRef)?t("이 모델에서는 넣은 사진을 쓸 수 없습니다. 다른 모델을 고르세요."):!canEdit&&!canRef&&!base&&!refs.length?t("사진 편집은 수정을 지원하는 모델에서 쓸 수 있습니다."):""}
function showFiles(){chips2($("chatUps"),cfiles,u=>{cfiles=cfiles.filter(x=>x!==u);showFiles()});grow()}
$("t_photos").textContent=t("사진");$("attach").setAttribute("aria-label",t("파일 첨부"));$("attach").title=t("파일 첨부");
$("addBase").onclick=()=>$("pickBase").click();$("addRef").onclick=()=>$("pickRef").click();$("attach").onclick=()=>$("pickFile").click();
$("pickBase").onchange=e=>{const f=e.target.files[0];e.target.value="";if(!f)return;if(base&&base.url)URL.revokeObjectURL(base.url);const u=base=upItem(f,t("편집"));showPhotos();sendFile(u,f,showPhotos)};
$("pickRef").onchange=e=>{for(const f of [...e.target.files]){if(refs.length>=refMost){$("err").textContent=t("참조 이미지는 {0}장까지 넣을 수 있습니다.",refMost);break}const u=upItem(f,t("참조"));refs.push(u);sendFile(u,f,showPhotos)}e.target.value="";showPhotos()};
$("pickFile").onchange=e=>{for(const f of [...e.target.files]){if(cfiles.length>=8){$("cerr").textContent=t("파일은 한 번에 {0}개까지 보낼 수 있습니다.",8);break}const u=upItem(f,"");cfiles.push(u);sendFile(u,f,showFiles)}e.target.value="";showFiles()};
let vidKey="",vshown=null,vtimer=0;
function mb(n){return n>=1048576?(n/1048576).toFixed(1)+" MB":Math.max(1,Math.round(n/1024))+" KB"}
function vsrc(v,dl){return "/video?v="+encodeURIComponent(v.id)+"&t="+v.time+(dl?"&dl=1":"")}
async function refreshVids(){try{const d=await call("/api/videos");show(true);const key=d.videos.map(v=>v.id+v.time).join("|");
 if(key!==vidKey){vidKey=key;const list=$("vlist");list.innerHTML="";for(const v of d.videos){const el=document.createElement("div");el.className="trow";const i=document.createElement("i");i.className="play";i.textContent="▶";
   const box=document.createElement("div"),n=document.createElement("b"),s=document.createElement("small");n.textContent=v.name;s.textContent=new Date(v.time*1000).toLocaleString()+" · "+mb(v.size);
   box.append(n,s);el.append(i,box);el.onclick=()=>openVid(v);list.append(el)}
  $("vnone").textContent=d.videos.length?"":t("아직 영상이 없습니다.")}$("verr").textContent=""}
 catch(e){if(e instanceof TypeError)$("verr").textContent=t("PC와 연결이 끊겼습니다. 같은 와이파이인지, PC에서 휴대폰 연결이 켜져 있는지 확인하세요.")}}
function openVid(v){vshown=v;clearTimeout(vtimer);$("vtitle").textContent=v.name;$("vplay").removeAttribute("src");$("vplay").load();$("vsave").hidden=true;$("vstate").textContent="";
 if($("vview").style.display!=="flex"){$("vview").style.display="flex";history.pushState({tags:1},"")}prep(v)}
async function prep(v){if(vshown!==v)return;try{const d=await call("/api/video/prepare",{v:v.id});if(vshown!==v)return;
  if(d.ready){$("vstate").textContent="";$("vplay").src=vsrc(v);$("vsave").href=vsrc(v,true);$("vsave").hidden=false}
  else{$("vstate").textContent=t("영상을 mp4로 바꾸는 중입니다.");vtimer=setTimeout(()=>prep(v),2000)}}catch(e){if(vshown===v)$("vstate").textContent=e.message}}
function hideVid(){clearTimeout(vtimer);vshown=null;$("vplay").pause();$("vplay").removeAttribute("src");$("vplay").load();$("vview").style.display="none"}
$("vclose").onclick=()=>history.state&&history.state.tags?history.back():hideVid();
$("tabVid").textContent=t("영상");$("t_vids").textContent=t("최근 영상");$("vclose").textContent=t("닫기");$("vsave").textContent=t("받기");$("t_vnote").textContent=t("AVI 영상은 열 때 mp4로 바꿉니다.");
let flowKey="",fRunKey="",flows=[],fphoto=null,fdown=false;
function curFlow(){const id=$("flow").value;return flows.find(f=>f.id===id)}
function showFlow(){const f=curFlow();$("faskBox").hidden=!(f&&f.asks);$("fpic").hidden=!(f&&f.picture);$("fphoto").textContent=fphoto?t("시작 사진 바꾸기"):t("시작 사진 고르기");
 chips2($("fUps"),fphoto?[fphoto]:[],()=>{fphoto=null;showFlow()});$("frun").disabled=!f;const path=$("fboxes");path.innerHTML="";if(f)f.boxes.filter(b=>b.work).forEach((b,i)=>{if(i){const a=document.createElement("i");a.textContent="→";path.append(a)}const s=document.createElement("span");s.textContent=b.title;path.append(s)});showPicks(f)}
function boxField(name,control){const d=document.createElement("div"),l=document.createElement("label");l.textContent=name;d.append(l,control);return d}
function saveOn(control,path,f,b,read,keep){control.onchange=async()=>{const want=read();control.disabled=true;$("ferr").textContent="";
  try{await call(path,{id:f.id,node:b.id,value:want});keep(want);$("fstate").textContent=t("저장했습니다.");flowKey=""}
  catch(e){control.value=read.old();$("ferr").textContent=e.message}control.disabled=false;refreshFlows()}}
function showParts(card,f,b){const list=document.createElement("div"),fields=[];
 const addField=text=>{const a=document.createElement("textarea");a.value=text;a.style.minHeight="72px";fields.push(a);list.append(boxField(t("장면 {0}",fields.length),a))};
 b.parts.forEach(addField);const more=document.createElement("button"),save=document.createElement("button"),row=document.createElement("div");
 more.textContent=t("장면 추가");more.onclick=()=>addField("");save.textContent=t("저장");save.className="go";row.className="row";row.append(more,save);
 save.onclick=async()=>{const want=fields.map(a=>a.value).filter(x=>x.trim());if(!want.length)want.push("");save.disabled=true;$("ferr").textContent="";
  try{await call("/api/flow/parts",{id:f.id,node:b.id,value:want});b.parts=want;$("fstate").textContent=t("저장했습니다.");flowKey=""}
  catch(e){$("ferr").textContent=e.message}save.disabled=false;refreshFlows()};
 const note=document.createElement("p");note.className="memo";note.textContent=t("비운 장면은 저장할 때 빠집니다.");card.append(list,note,row)}
function showPicks(f){const box=$("fpicks");box.innerHTML="";if(!f)return;let n=0;
 for(const b of f.boxes){if(!b.pick&&!b.parts)continue;n++;const card=document.createElement("div"),head=document.createElement("div"),num=document.createElement("b");
  card.className="sbox";head.className="sh";num.textContent=n;head.append(num,document.createTextNode(b.title));card.append(head);
  if(b.parts){showParts(card,f,b);box.append(card);continue}
  const s=document.createElement("select");
  for(const[text,value]of b.pick.choices){const o=document.createElement("option");o.value=value;o.textContent=text;s.append(o)}s.value=b.pick.value;
  const readS=()=>s.value;readS.old=()=>b.pick.value;saveOn(s,"/api/flow/model",f,b,readS,v=>b.pick.value=v);
  card.append(boxField(b.pick.key==="llm"?t("글 쓸 모델"):t("모델"),s));
  if(b.chapters!=null){const c=document.createElement("input");c.type="number";c.min=1;c.max=100;c.step=1;c.inputMode="numeric";c.value=b.chapters;
   const readC=()=>parseInt(c.value,10);readC.old=()=>b.chapters;saveOn(c,"/api/flow/chapters",f,b,readC,v=>b.chapters=v);
   const len=document.createElement("select");
   for(const[k,v]of[["짧게 · 약 {0}단어",800],["보통 · 약 {0}단어",1500],["길게 · 약 {0}단어",2500]]){const o=document.createElement("option");o.value=v;o.textContent=t(k,v.toLocaleString());len.append(o)}
   len.value=b.length;const readL=()=>parseInt(len.value,10);readL.old=()=>b.length;saveOn(len,"/api/flow/length",f,b,readL,v=>b.length=v);
   const row=document.createElement("div");row.className="row";row.append(boxField(t("장 수"),c),boxField(t("한 장 길이"),len));card.append(row)}
  box.append(card)}}
async function refreshFlows(){try{const d=await call("/api/flows");show(true);if(fdown){fdown=false;$("ferr").textContent=""}
 const key=JSON.stringify(d.flows.map(f=>[f.id,f.name,f.asks,f.picture,f.boxes]));
 if(key!==flowKey){flowKey=key;flows=d.flows;const box=$("flow"),keep=box.value||localStorage.getItem("kumaFlow")||"";box.innerHTML="";
  for(const f of flows){const o=document.createElement("option");o.value=f.id;o.textContent=f.name;box.append(o)}if(flows.some(f=>f.id===keep))box.value=keep;fRunKey="";showFlow()}
 $("fnone").hidden=!!flows.length;$("fnone").textContent=t("저장된 워크플로가 없습니다. PC의 워크플로 화면에서 만드세요.");$("flowCard").hidden=!flows.length;showRun(d)}
 catch(e){if(e instanceof TypeError){fdown=true;$("ferr").textContent=t("PC와 연결이 끊겼습니다. 같은 와이파이인지, PC에서 휴대폰 연결이 켜져 있는지 확인하세요.")}}}
function link(href,text,dl){const a=document.createElement("a");a.href=href;a.textContent=text;a.className="fl";if(dl)a.setAttribute("download","");else a.target="_blank";return a}
function showRun(d){const r=d.run||{},live=d.flowBusy,name=r.name?" · "+r.name:"";$("fstop").disabled=!live;$("fbar").hidden=!live;
 let s=live?t("실행 중")+name+(d.status?" · "+d.status:""):d.queued?t("대기 {0}개",d.queued):r.state==="end"?t("모두 마쳤습니다.")+name:r.state==="failed"?(r.name?r.name+" · ":"")+r.text:d.busy?t("PC가 다른 작업을 하는 중입니다."):t("쉬는 중");
 $("fstate").textContent=s;$("fstate").className="state"+(live?" busy":!d.queued&&r.state==="failed"?" bad":"");
 const runKey=JSON.stringify([r.flow,r.time,r.steps,r.state,r.text,(r.outputs||[]).map(o=>o.name+o.size)]);if(runKey===fRunKey)return;fRunKey=runKey;
 const f=flows.find(x=>x.id===r.flow),list=$("fsteps"),grid=$("fimgs"),out=$("fout");list.innerHTML="";grid.innerHTML="";out.innerHTML="";$("t_fsteps").hidden=!f;
 if(f)for(const b of f.boxes){if(!b.work)continue;const st=(r.steps||{})[b.id]||"",el=document.createElement("div");el.className="step "+st;
  el.textContent=(st==="done"?"✓ ":st==="running"?"● ":st==="failed"?"✕ ":"· ")+b.title+(st==="running"&&r.text?" · "+r.text:"");list.append(el)}
 for(const o of r.outputs||[]){const src="/flowout?i="+o.at+"&r="+Math.round(r.time||0);
  if(o.kind==="image"){const a=document.createElement("a");a.href=src;a.target="_blank";a.append(pic(src));grid.append(a)}
  else if(o.kind==="video"){const el=document.createElement("div");el.className="trow";const i=document.createElement("i");i.className="play";i.textContent="▶";const box=document.createElement("div"),n=document.createElement("b"),sm=document.createElement("small");
   n.textContent=o.name;sm.textContent=mb(o.size);box.append(n,sm);el.append(i,box);el.onclick=o.v?()=>openVid({id:o.v,name:o.name,time:Math.round(r.time||0)}):()=>{location.href=src+"&dl=1"};out.append(el)}
  else if(o.kind==="text"){const det=document.createElement("details"),sum=document.createElement("summary"),pre=document.createElement("pre");sum.textContent=o.name;pre.textContent=o.text+(o.more?"\n…":"");det.append(sum,pre,link(src+"&dl=1",t("받기"),true));out.append(det)}
  else out.append(link(src+"&dl=1",t("받기")+" · "+o.name,true))}}
$("flow").onchange=()=>{localStorage.setItem("kumaFlow",$("flow").value);showFlow()};
$("fphoto").onclick=()=>$("pickStart").click();
$("pickStart").onchange=e=>{const f=e.target.files[0];e.target.value="";if(!f)return;if(fphoto&&fphoto.url)URL.revokeObjectURL(fphoto.url);const u=fphoto=upItem(f,"");showFlow();sendFile(u,f,showFlow)};
$("frun").onclick=async()=>{const f=curFlow();if(!f)return;$("ferr").textContent="";const use=f.picture&&fphoto;if(use){const wait=ready([fphoto]);if(wait){$("ferr").textContent=wait;return}}
 $("frun").disabled=true;try{await call("/api/flow/run",{id:f.id,text:f.asks?$("fask").value:"",photo:use?fphoto.id:""});$("fstate").textContent=t("요청했습니다.");fRunKey=""}catch(e){$("ferr").textContent=e.message}$("frun").disabled=false;refreshFlows()};
$("fstop").onclick=async()=>{try{await call("/api/flow/stop",{})}catch(e){$("ferr").textContent=e.message}refreshFlows()};
$("tabFlow").textContent=t("워크플로");$("t_flows").textContent=t("워크플로 실행");$("t_fask").textContent=t("그릴 것");$("fask").placeholder=t("이번 실행에 넣을 글을 적으세요");
$("t_fpic").textContent=t("시작 사진");$("frun").textContent=t("실행");$("fstop").textContent=t("중지");$("t_fsteps").textContent=t("진행");
$("t_fnote").textContent=t("모델, 장 수, 길이는 여기서 바꿀 수 있고, 다른 설정은 PC에서 고칩니다.");
$("cstop").onclick=async()=>{try{await call("/api/chat/stop",{})}catch(e){$("cerr").textContent=e.message}refreshChat()};
$("cnew").onclick=async()=>{try{await call("/api/chat/new",{});chatKey=""}catch(e){$("cerr").textContent=e.message}refreshChat()};
function tick(){if(document.hidden)return;tab==="chat"?refreshChat():tab==="vids"?refreshVids():tab==="flows"?refreshFlows():refresh()}
show(false);$("login").hidden=true;tick();setInterval(tick,1500);
</script></body></html>"""


# The window on the PC


def panel(w, v, heading="title"):
    """The phone link controls, in their own window or in Settings.

    Changes take effect at once. Returns the row of buttons and the function
    that refreshes it; the caller clears link.changed when it closes."""
    from PySide6.QtWidgets import QHBoxLayout

    from interface import Switch, btn, label

    link = w.phone
    head = QHBoxLayout()
    head.addWidget(label(tr("휴대폰 연결"), heading), 1)
    on = Switch("")
    on.setAccessibleName(tr("휴대폰 연결"))
    head.addWidget(on)
    v.addLayout(head)
    about = label(tr("휴대폰 브라우저에서 이미지를 만들고 최근 이미지를 봅니다. 같은 와이파이에 연결된 휴대폰에서 아래 주소를 여세요."))
    about.setWordWrap(True)
    v.addWidget(about)
    where = label("", "cardtitle")
    where.setTextInteractionFlags(Qt.TextSelectableByMouse)
    where.setWordWrap(True)
    v.addWidget(where)
    code = label("", "title")
    code.setTextInteractionFlags(Qt.TextSelectableByMouse)
    v.addWidget(code)
    phones = label("")
    v.addWidget(phones)
    auto = Switch(tr("앱을 켤 때 같이 켜기"))
    auto.setChecked(link.prefs.value("phone/auto", "false") == "true")
    auto.clicked.connect(lambda: link.prefs.setValue("phone/auto", "true" if auto.isChecked() else "false"))
    v.addWidget(auto)
    note = label(
        tr(
            "처음 켤 때 Windows 방화벽이 물으면 '개인 네트워크'만 허용하세요. "
            "카페 같은 공용 와이파이에서는 켜지 마세요. 밖에서 쓰려면 공유기 포트를 열지 말고 Tailscale을 PC와 휴대폰에 설치해 그 주소로 여세요."
        ),
        "muted",
    )
    note.setWordWrap(True)
    v.addWidget(note)
    problem = label("", "notice")
    problem.setWordWrap(True)
    problem.hide()
    v.addWidget(problem)
    row = QHBoxLayout()
    renew = btn(tr("새 코드 · 모두 끊기"), lambda: (link.renew(), show()), kind="soft")
    renew.setToolTip(tr("코드를 바꾸고, 이미 연결한 휴대폰도 다시 코드를 넣게 합니다."))
    row.addWidget(renew)
    row.addStretch()
    v.addLayout(row)

    def show():
        running = link.running
        on.setChecked(running)
        if running:
            port = link.port()
            found = addresses()
            where.setText("\n".join(f"http://{ip}:{port}" for ip in found) or tr("이 PC의 네트워크 주소를 찾지 못했습니다."))
            code.setText(tr("코드 {0}", f"{link.code[:3]} {link.code[3:]}"))
            n = link.phones()
            phones.setText(tr("연결된 휴대폰 {0}대", n) if n else tr("아직 연결된 휴대폰이 없습니다."))
        where.setVisible(running)
        code.setVisible(running)
        phones.setVisible(running)
        renew.setEnabled(running)

    def flip():
        problem.hide()
        if on.isChecked() and not link.running:
            text = link.start()
            if text:
                problem.setText(text)
                problem.show()
        elif not on.isChecked() and link.running:
            link.stop()
        w.status.setText(tr("휴대폰 연결을 켰습니다.") if link.running else tr("휴대폰 연결을 껐습니다."))
        show()

    on.clicked.connect(flip)
    link.changed = show
    show()
    return row, show


def open_phone(w):
    from PySide6.QtWidgets import QDialog, QPushButton, QVBoxLayout

    from interface import btn

    link = w.phone
    dlg = QDialog(w)
    dlg.setWindowTitle(tr("휴대폰 연결"))
    dlg.setMinimumWidth(480)
    v = QVBoxLayout(dlg)
    v.setContentsMargins(20, 18, 20, 16)
    v.setSpacing(10)
    row, _ = panel(w, v)
    row.addWidget(btn(tr("닫기"), dlg.accept, kind="soft"))
    for x in dlg.findChildren(QPushButton):
        x.setAutoDefault(False)
    dlg.exec()
    link.changed = None
    dlg.deleteLater()


def setup(w):
    """Made with the window. Starts at once if it was asked to."""
    from PySide6.QtWidgets import QApplication

    from PySide6.QtCore import QTimer

    w.phone = PhoneLink(w)

    def begin():
        problem = w.phone.start()
        if problem:
            w.status.setText(problem)

    import os

    headless = os.environ.get("QT_QPA_PLATFORM") == "offscreen"  # Checks never open a port.
    if w.phone.prefs.value("phone/auto", "false") == "true" and not headless:
        QTimer.singleShot(0, begin)  # Once the window is whole.
    QApplication.instance().aboutToQuit.connect(w.phone.stop)
