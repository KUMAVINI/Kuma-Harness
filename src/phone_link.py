"""Use the image studio from a phone: a small web page on the home network.

The page asks for the code shown on the PC. After that the phone keeps a key
(a cookie) until the codes are renewed on the PC. Only addresses of home
networks and Tailscale may connect."""

import hashlib
import html
import ipaddress
import json
import re
import secrets
import socket
import socketserver
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

from PySide6.QtCore import QBuffer, QByteArray, QFile, QIODevice, QObject, Qt, Signal, Slot
from PySide6.QtGui import QImage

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
        )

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

    def make(self, prompt, model="", size="", loras=None):
        """Start an image like the generate button. Returns the problem, if any."""
        w = self.w
        prompt = (prompt or "").strip()
        if not prompt:
            return tr("설명을 입력하세요.")
        if len(prompt) > MOST_PROMPT:
            return tr("설명이 너무 깁니다.")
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
        if size:
            w.sizebox.setCurrentText(size)
        try:
            width, height = w.dimensions()
        except ValueError as e:
            return str(e)
        if width * height > 1600000:
            return tr("휴대폰에서는 1.6MP 이하 크기로 만듭니다. 더 작은 크기를 고르세요.")
        if w.pages.currentIndex() != 1:
            w.mode(1)
        busy, waiting = bool(w.busy), len(w.waiting)
        w.input.setPlainText(prompt)
        w.start()
        if (w.busy and not busy) or len(w.waiting) > waiting:
            return ""
        return w.status.text() or tr("시작하지 못했습니다.")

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

    def chat(self, text, model=""):
        """Send a message like the send button, without files or tools. Returns the problem, if any."""
        w = self.w
        text = (text or "").strip()
        if not text:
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
        # What is on the PC stays: its typing, attachments, file and edit mode.
        box = w.input
        kept = (box.toPlainText(), box.images, box.docs, box.folders, w.file, w.edit.isChecked())
        box.images, box.docs, box.folders, w.file = [], [], [], None
        w.edit.blockSignals(True)
        w.edit.setChecked(False)
        try:
            box.setPlainText(text)
            job = w.compose()
        finally:
            box.images, box.docs, box.folders, w.file = kept[1:5]
            w.edit.setChecked(kept[5])
            w.edit.blockSignals(False)
            box.setPlainText(kept[0])
        if not job:
            return w.status.text() or tr("시작하지 못했습니다.")
        job.update(
            file=None, data=None, notes=[], editing=False, tools=False, about=False, look=False,
            images=(), docs=(), shown=w.display_prompt(text),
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
            if PICTURE.match(r["img"]):
                img = f"/tagimg?b={quote(r['book'])}&s={r['si']}&r={r['ri']}&v={stamps[r['book']]}"
            shown.append(dict(id=f"{r['book']}/{r['si']}/{r['ri']}", tag=r["tag"], prompt=prompt, line=line[:200], img=img))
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
                    m = PICTURE.match(r["img"])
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
                prompt, model, size = (str(data.get(k) or "") for k in ("prompt", "model", "size"))
                loras = data.get("loras")
                problem = self.link.on_main(lambda: self.link.make(prompt, model, size, loras))
            elif path == "/api/stop":
                problem = self.link.on_main(self.link.halt)
            elif path == "/api/delete":
                name = str(data.get("name") or "")
                problem = self.link.on_main(lambda: self.link.delete(name))
            elif path == "/api/chat":
                text, model = (str(data.get(k) or "") for k in ("text", "model"))
                problem = self.link.on_main(lambda: self.link.chat(text, model))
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
    "도구와 첨부 파일은 휴대폰에서 쓰지 않습니다. PC 화면에 열린 대화에 이어집니다.",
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
header{display:flex;align-items:center;gap:10px;padding:calc(10px + env(safe-area-inset-top)) 16px 10px;position:sticky;top:0;z-index:5;background:#17181cf0;backdrop-filter:blur(8px);margin-bottom:4px}header b{font-size:19px}header span{color:var(--muted);font-size:14px}
nav{margin-left:auto;display:flex;background:var(--card);border:1px solid var(--line);border-radius:11px;padding:3px}nav button{border:0;background:none;padding:7px 14px;font-size:15px;border-radius:9px}nav button.on{background:#3a3e48;font-weight:700}
.msg{padding:10px 12px;border-radius:12px;margin:8px 0;white-space:pre-wrap;word-break:break-word;font-size:15px}.msg.me{background:#3a2f26;margin-left:12%}.msg.ai{background:#1b1d22;border:1px solid var(--line);margin-right:3%}
.msg small{display:block;color:var(--muted);font-size:12px;margin-bottom:3px}.msg.live{border-color:var(--accent)}
main{padding:0 14px;max-width:760px;margin:auto}.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px;margin-bottom:14px}
label{display:block;color:var(--muted);font-size:13px;margin:10px 0 5px}textarea,select,input{width:100%;background:#1b1d22;color:var(--text);border:1px solid var(--line);border-radius:10px;padding:11px;font:inherit}
textarea{min-height:110px;resize:vertical}.row{display:flex;gap:10px}.row>div{flex:1;min-width:0}
button{font:inherit;border-radius:11px;border:1px solid var(--line);background:#2a2d35;color:var(--text);padding:12px 16px}
button.go{background:var(--accent);color:#231914;border:0;font-weight:700;flex:1}button:disabled{opacity:.5}
.actions{display:flex;gap:10px;margin-top:14px}.state{color:var(--muted);font-size:14px;margin-top:10px;min-height:20px}
.state.busy{color:var(--accent)}.err{color:#ff8a8a;font-size:14px;margin-top:8px;min-height:18px}.note{color:var(--muted);font-size:12px;margin-top:8px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(104px,1fr));gap:6px}.grid img{width:100%;aspect-ratio:1;object-fit:cover;border-radius:8px;background:#2a2f3a;display:block}
h2{font-size:15px;margin:0 0 10px}#view{position:fixed;inset:0;background:#0b0c0e;display:none;flex-direction:column;padding:calc(8px + env(safe-area-inset-top)) 12px calc(12px + env(safe-area-inset-bottom));z-index:9}
#view .top{display:flex;align-items:center;justify-content:space-between;color:var(--muted);font-size:14px;margin-bottom:6px}#big{touch-action:pan-y}
#view img{flex:1;min-height:0;object-fit:contain;width:100%}#view p{color:var(--muted);font-size:13px;max-height:22vh;overflow:auto;margin:8px 2px;white-space:pre-wrap}
#view .actions a{flex:1;text-align:center;text-decoration:none;color:#231914;background:var(--accent);border-radius:11px;padding:12px;font-weight:700}
.code{font-size:28px;letter-spacing:8px;text-align:center}
.lab{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:10px 0 5px}.lab label{margin:0}.lab span{display:flex;gap:6px}
.run{height:3px;border-radius:2px;margin-top:10px;background:linear-gradient(90deg,transparent,var(--accent),transparent) no-repeat;background-size:40% 100%;animation:run 1.3s linear infinite}
@keyframes run{from{background-position:-60% 0}to{background-position:160% 0}}
@media(max-width:380px){.row{flex-direction:column;gap:0}}
#chat{padding-bottom:96px}.compose{position:fixed;left:0;right:0;bottom:0;z-index:6;background:#17181cf5;border-top:1px solid var(--line);padding:10px 14px calc(10px + env(safe-area-inset-bottom))}
.compose>div{max-width:732px;margin:auto;display:flex;gap:8px;align-items:flex-end}.compose textarea{min-height:48px;max-height:30vh;resize:none;padding:12px}.compose .go{flex:none;padding:13px 18px}button.small{padding:7px 12px;font-size:14px;border-radius:9px}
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
</style></head><body>
<header><b>kuma</b><span id="title"></span><nav id="tabs" hidden><button id="tabImg"></button><button id="tabChat"></button></nav></header>
<main>
<section class="card" id="login" hidden><h2 id="t_login"></h2><input id="code" class="code" inputmode="numeric" autocomplete="one-time-code" maxlength="6"><div class="actions"><button class="go" id="enter"></button></div><div class="err" id="loginErr"></div></section>
<section id="app" hidden>
<div class="card"><div class="lab"><label for="prompt" id="t_prompt"></label><button class="small" id="openTags"></button></div><textarea id="prompt"></textarea>
<div class="row"><div><label for="model" id="t_model"></label><select id="model"></select></div><div><label for="size" id="t_size"></label><select id="size"></select></div></div>
<div class="lab"><label>LoRA</label><button class="small" id="openLoras"></button></div><div id="mylora"></div><div id="nolora"></div>
<div class="actions"><button class="go" id="make"></button><button id="stop"></button></div>
<div class="run" id="run" hidden></div><div class="state" id="state"></div><div class="err" id="err"></div><div class="note" id="t_note"></div></div>
<div class="card"><h2 id="t_recent"></h2><div class="grid" id="grid"></div><div class="note" id="none"></div></div>
</section>
<section id="chat" hidden><div class="card"><div class="lab"><label for="cmodel" id="t_cmodel"></label><span><button class="small" id="cstop"></button><button class="small" id="cnew"></button></span></div><select id="cmodel"></select>
<div id="msgs"></div><div class="note" id="cnone"></div><div class="run" id="crun" hidden></div><div class="state" id="cstate"></div><div class="err" id="cerr"></div>
<div class="note" id="t_cnote"></div></div>
<div class="compose"><div><textarea id="ctext" rows="1"></textarea><button class="go" id="send"></button></div></div></section></main>
<div id="tags"><div class="bar"><input id="q" type="search" enterkeyhint="search"><button id="tclose"></button></div><select id="where"></select>
<div id="picked"><div class="ph"><span id="ptitle"></span><button class="small" id="pclear"></button></div><div class="chips" id="chips"></div></div>
<div id="tbox"><div id="tlist"></div><div class="note" id="tnote"></div><button id="tmore" hidden></button></div></div>
<div id="loras"><div class="bar"><input id="lq" type="search" enterkeyhint="search"><button id="lclose"></button></div>
<div id="lbox"><div id="llist"></div><div class="note" id="lnote"></div></div></div>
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
function show(signed){signedIn=signed;$("login").hidden=signed;$("tabs").hidden=!signed;$("app").hidden=!signed||tab!=="img";$("chat").hidden=!signed||tab!=="chat";
 $("tabImg").classList.toggle("on",tab==="img");$("tabChat").classList.toggle("on",tab==="chat");if(!signed)$("code").focus()}
function fill(box,items,current){const now=[...box.options].map(o=>o.value).join("\n");if(now!==items.join("\n")){box.innerHTML="";for(const x of items){const o=document.createElement("option");o.value=o.textContent=x;box.append(o)}}if(document.activeElement!==box&&!box.dataset.touched)box.value=current}
async function refresh(){try{const s=await call("/api/state");show(true);fill($("model"),s.models,s.model);fill($("size"),s.sizes,s.size);loraMost=s.loraMost||3;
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
$("model").onchange=async e=>{e.target.dataset.touched=1;try{const d=await loadLoras();const ok=new Set(d.map(x=>x.name)),kept=mine.filter(x=>ok.has(x.name));
 if(kept.length!==mine.length){mine=kept;loraTouched=true;showMine();$("err").textContent=t("이 모델에 맞지 않는 LoRA를 뺐습니다.")}}catch(_){}};
$("enter").onclick=async()=>{$("loginErr").textContent="";try{await call("/api/login",{code:$("code").value});$("code").value="";tick()}catch(e){$("loginErr").textContent=e.message}};
$("code").onkeydown=e=>{if(e.key==="Enter")$("enter").click()};
$("make").onclick=async()=>{$("err").textContent="";$("make").disabled=true;try{const body={prompt:$("prompt").value,model:$("model").value,size:$("size").value};if(loraTouched)body.loras=mine.map(x=>[x.name,+x.weight]);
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
function pic(src,tag){const e=document.createElement(src?"img":"i");if(src){e.src=src;e.loading="lazy";e.alt=""}return e}
function useTag(r){const box=$("prompt"),text=box.value,shared=lows(others(r.id)),covered=parts(r.prompt).every(x=>shared.has(x.toLowerCase()));
 if(!picked.has(r.id)&&(!holds(text,r.prompt)||covered)){if(!holds(text,r.prompt))box.value=addTo(text,r.prompt);picked.set(r.id,{name:r.tag,prompt:r.prompt,img:r.img})}
 else{picked.delete(r.id);box.value=takeOut(text,r.prompt,others(r.id))}syncTags()}
function unpick(id){const x=picked.get(id);if(!x)return;picked.delete(id);$("prompt").value=takeOut($("prompt").value,x.prompt,others(id));syncTags()}
function syncTags(){const text=$("prompt").value;for(const[k,x]of[...picked])if(!holds(text,x.prompt))picked.delete(k);
 for(const el of $("tlist").children){const on=holds(text,el._r.prompt);el.classList.toggle("on",on);el.querySelector("b").textContent=(on?"✓ ":"")+el._r.tag}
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
function closeTags(){$("tags").style.display="none";$("loras").style.display="none";$("view").style.display="none"}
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
$("cstop").textContent=t("중지");$("cnew").textContent=t("새 대화");$("ctext").placeholder=t("메시지를 입력하세요");$("t_cnote").textContent=t("도구와 첨부 파일은 휴대폰에서 쓰지 않습니다. PC 화면에 열린 대화에 이어집니다.");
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
$("tabImg").onclick=()=>pick("img");$("tabChat").onclick=()=>pick("chat");
$("cmodel").onchange=e=>{e.target.dataset.touched=1};
function grow(){const b=$("ctext");b.style.height="auto";b.style.height=Math.min(b.scrollHeight+2,innerHeight*.3)+"px"}$("ctext").oninput=grow;
$("send").onclick=async()=>{$("cerr").textContent="";$("send").disabled=true;try{await call("/api/chat",{text:$("ctext").value,model:$("cmodel").value});$("ctext").value="";grow();delete $("cmodel").dataset.touched;chatKey="";setTimeout(()=>scrollTo(0,document.body.scrollHeight),300)}catch(e){$("cerr").textContent=e.message}$("send").disabled=false;refreshChat()};
$("cstop").onclick=async()=>{try{await call("/api/chat/stop",{})}catch(e){$("cerr").textContent=e.message}refreshChat()};
$("cnew").onclick=async()=>{try{await call("/api/chat/new",{});chatKey=""}catch(e){$("cerr").textContent=e.message}refreshChat()};
function tick(){if(document.hidden)return;tab==="chat"?refreshChat():refresh()}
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
