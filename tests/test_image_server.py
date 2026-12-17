"""The image engine stays loaded between pictures (image_server.py).

A fake sd-server (a small Python HTTP server) stands in for the real one, so
no graphics card is used."""

import base64
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import app_path  # noqa: F401
import tempfile

temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["KUMA_LANG"] = "ko"
os.environ["KUMA_STRATA_ROOT"] = temp.name  # Never the real models or engines.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import image_server
from image_server import Painter, engine_folder, engine_name, split

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


def check_split():
    wai = ["sd-cli.exe", "-m", "wai.safetensors", "-p", "a fox", "-n", "", "-W", "832",
           "-H", "1216", "--steps", "24", "--cfg-scale", "5", "--sampling-method", "euler_a",
           "--vae-tiling", "-s", "42", "-o", "out.png"]  # fmt: skip
    load, body, out, pictures = split(wai)
    assert load == ["-m", "wai.safetensors", "--vae-tiling"], load
    assert body == {
        "prompt": "a fox", "negative_prompt": "", "width": 832, "height": 1216, "seed": 42,
        "sample_params": {"sample_steps": 24, "guidance": {"txt_cfg": 5.0}, "sample_method": "euler_a"},
    }, body  # fmt: skip
    assert out == Path("out.png") and pictures == {}
    # Krea and Anima load several files; they all start the engine.
    krea = ["sd-cli.exe", "--diffusion-model", "k.gguf", "--llm", "t.gguf", "--vae", "v.st",
            "--params-backend", "cpu", "-p", "x", "-W", "1024", "-H", "1024", "-o", "o.png"]  # fmt: skip
    assert split(krea)[0] == ["--diffusion-model", "k.gguf", "--llm", "t.gguf", "--vae", "v.st", "--params-backend", "cpu"]
    # A picture to change, a mask, a batch and hires.
    more = wai[:-2] + ["-i", "in.png", "--strength", "0.6", "--mask", "m.png", "-b", "3",
                       "--hires", "--hires-scale", "1.5", "--hires-denoising-strength", "0.4", "-o", "o.png"]  # fmt: skip
    _, body, _, pictures = split(more)
    assert body["strength"] == 0.6 and body["batch_count"] == 3
    assert body["hires"] == {"enabled": True, "scale": 1.5, "denoising_strength": 0.4}
    assert pictures == {"init_image": Path("in.png"), "mask_image": Path("m.png")}
    # Only sd-cli runs a DGL script or a flag the request has no field for.
    assert split(["sd-cli.exe", "-M", "dgl", "--script", "a.dgl"]) is None
    assert split(wai[:-2] + ["--unknown", "1", "-o", "o.png"]) is None
    assert split(["sd-cli.exe", "-p", "x", "-o", "o.png"]) is None  # No model.


def check_loras(root):
    folder = root / "loras"
    folder.mkdir()
    (folder / "Ink Style.safetensors").write_bytes(b"")
    args = ["sd-cli.exe", "-m", "w", "-p", "a fox <lora:Ink Style:0.7>", "-o", "o.png",
            "--lora-model-dir", str(folder)]  # fmt: skip
    load, body, _, _ = split(args, folder)
    assert "--lora-model-dir" not in load  # The engine starts with it: no restart for a LoRA.
    assert body["prompt"] == "a fox"
    assert body["lora"] == [{"path": "Ink Style.safetensors", "multiplier": 0.7}]
    missing = args[:4] + ["a fox <lora:Gone:1>"] + args[5:]
    assert split(missing, folder) is None  # sd-cli then says which file is missing.
    assert split(args, root / "elsewhere") is None and split(args) is None


def check_engines(root):
    (root / "Image").mkdir(parents=True)
    (root / "Image/sd-cli.exe").write_bytes(b"")
    assert engine_folder(root, "cuda") == root / "Image" and engine_name(root, "cuda") == "Vulkan"
    (root / "Image/cuda").mkdir()
    (root / "Image/cuda/sd-cli.exe").write_bytes(b"")
    (root / "Image/cuda/sd-server.exe").write_bytes(b"")
    assert engine_folder(root, "cuda") == root / "Image/cuda" and engine_name(root, "cuda") == "CUDA"
    assert engine_name(root, "vulkan") == "Vulkan" and image_server.has_cuda(root)


class Fake(BaseHTTPRequestHandler):
    jobs, bodies, hold = {}, [], threading.Event()

    def log_message(self, *a):
        pass

    def reply(self, code, data):
        raw = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/sdcpp/v1/capabilities":
            return self.reply(200, {"current_mode": "img_gen"})
        job = self.jobs.get(self.path.rsplit("/", 1)[-1])
        if job is None:
            return self.reply(404, {})
        if job["status"] == "queued" and not Fake.hold.is_set():
            count = job["body"].get("batch_count", 1)
            image = {"b64_json": base64.b64encode(PNG).decode()}
            job.update(status="completed", result={"images": [image] * count, "output_format": "png"})
        self.reply(200, job)

    def do_POST(self):
        size = int(self.headers.get("Content-Length") or 0)
        data = json.loads(self.rfile.read(size) or b"{}")
        if self.path.endswith("/cancel"):
            self.jobs[self.path.split("/")[-2]]["status"] = "cancelled"
            return self.reply(200, {})
        Fake.bodies.append(data)
        key = f"job{len(self.jobs)}"
        self.jobs[key] = {"id": key, "status": "queued", "body": data}
        self.reply(202, {"id": key, "status": "queued"})


class Process:
    """Stands in for the sd-server process."""

    started = []

    def __init__(self, args, **kw):
        Process.started.append(args)
        self.pid, self.code = 1, None

    def poll(self):
        return self.code

    def wait(self, timeout=None):
        return 0


def check_painter(root):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    for folder in (root / "Image", root / "Image/cuda"):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "sd-server.exe").write_bytes(b"")  # Never run: Popen is a stand-in.
    painter = Painter(root / "image-server.log")
    cancel = threading.Event()
    folder = root / "Image"
    wai = ["x", "-m", "wai", "-p", "a fox", "-W", "64", "-H", "64", "-s", "1", "--vae-tiling"]
    try:
        with patch.object(image_server, "free_port", lambda: port), \
             patch.object(image_server.sp, "Popen", Process), \
             patch.object(image_server.sp, "run", lambda *a, **k: None):  # fmt: skip
            assert painter.make(folder, wai + ["-o", str(root / "a.png")], cancel)
            assert (root / "a.png").read_bytes() == PNG
            started = Process.started[-1]
            assert started[0] == str(folder / "sd-server.exe") and "--weight-residency-ttl" in started
            assert started[started.index("--weight-residency-ttl") + 1] == "180"
            assert "--lora-model-dir" not in started  # No LoRA folder given here.
            # The same model: no new start, the request only.
            assert painter.make(folder, wai + ["-o", str(root / "b.png")], cancel)
            assert len(Process.started) == 1 and (root / "b.png").is_file()
            # A batch is saved as sd-cli names it.
            assert painter.make(folder, wai + ["-b", "2", "-o", str(root / "c.png")], cancel)
            assert (root / "c_0.png").is_file() and (root / "c_1.png").is_file()
            # A picture to change goes in the request.
            (root / "in.png").write_bytes(PNG)
            assert painter.make(folder, wai + ["-i", str(root / "in.png"), "--strength", "0.5", "-o", str(root / "d.png")], cancel)
            assert base64.b64decode(Fake.bodies[-1]["init_image"]) == PNG
            # Another model starts the engine again.
            other = ["x", "-m", "turbo"] + wai[3:]
            assert painter.make(folder, other + ["-o", str(root / "e.png")], cancel)
            assert len(Process.started) == 2 and Process.started[-1][1:3] == ["-m", "turbo"]
            # The other engine too.
            assert painter.make(root / "Image/cuda", other + ["-o", str(root / "f.png")], cancel)
            assert len(Process.started) == 3
            # Stop asks the engine to cancel and leaves no file.
            Fake.hold.set()
            threading.Timer(0.5, cancel.set).start()
            try:
                painter.make(root / "Image/cuda", other + ["-o", str(root / "g.png")], cancel)
                raise AssertionError("not cancelled")
            except InterruptedError:
                pass
            assert list(Fake.jobs.values())[-1]["status"] == "cancelled"
            assert not (root / "g.png").exists()
            Fake.hold.clear()
            cancel.clear()
            # DGL: the caller runs sd-cli.
            assert painter.make(folder, ["x", "-M", "dgl", "--script", "a"], cancel) is False
            # No server in the engine's folder: sd-cli as before.
            assert painter.make(root / "nowhere", wai + ["-o", str(root / "z.png")], cancel) is False
            # An engine that quits while starting is reported, not waited on.
            painter.stop()
            Process.code_on_start = 1

            class Dead(Process):
                def poll(self):
                    return 1

            with patch.object(image_server.sp, "Popen", Dead):
                try:
                    painter.make(folder, wai + ["-o", str(root / "h.png")], cancel)
                    raise AssertionError("no error")
                except RuntimeError:
                    pass
            assert not painter.running()
    finally:
        server.shutdown()


def check_window(root):
    """The studio: the button shows the engine, chat and videos end it."""
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    import monitor

    app = QApplication.instance() or QApplication([])
    ini = QSettings(str(root / "prefs.ini"), QSettings.IniFormat)
    with patch.object(monitor, "prefs", lambda: ini):
        strata = Path(temp.name)
        (strata / "control").mkdir(exist_ok=True)
        (strata / "control/strata.py").write_text("")
        import studio

        studio.APP = root / "app"
        studio.APP.mkdir()
        with patch.object(studio, "models", lambda: ""):
            w = studio.Studio()
        try:
            assert w.engineButton.text() == "Vulkan" and not w.engineButton.isEnabled()
            for name in ("Image/sd-cli.exe", "Image/cuda/sd-cli.exe", "Image/cuda/sd-server.exe"):
                (strata / name).parent.mkdir(parents=True, exist_ok=True)
                (strata / name).write_bytes(b"")
            w.show_engine()
            assert w.engineButton.isEnabled()
            stops = []
            w.painter.stop = lambda: stops.append(1)
            if True:
                w.switch_engine()
                assert ini.value("image/engine") == "cuda" and w.engineButton.text() == "CUDA"
                assert stops
                w.switch_engine()
                assert w.engineButton.text() == "Vulkan"
            # Videos and the chat model take the card; pictures keep the engine.
            stops.clear()
            w.free_gpu(pictures=True)
            assert not stops
            w.free_gpu()
            assert stops
            stops.clear()
            w.release()
            assert stops
            # paint(): the engine first, sd-cli when it cannot take the request.
            w.painter.make = lambda folder, params, cancel: True
            log = open(root / "paint.log", "wb")
            assert w.paint(["sd-cli.exe", "-m", "x", "-o", "o.png"], log, threading.Event())
            w.painter.make = lambda folder, params, cancel: (_ for _ in ()).throw(RuntimeError("broken"))
            assert w.paint(["sd-cli.exe", "-m", "x", "-o", "o.png"], log, threading.Event()) is False
            log.close()
            assert b"Image engine: broken" in (root / "paint.log").read_bytes()
            # FHD on Krea and Anima: drawn at 1920 x 1088, trimmed to 1920 x 1080.
            from PySide6.QtGui import QColor, QImage

            w.artModel.addItem("Krea 2", {"krea": True, "turbo": False, "name": "Krea 2", "path": "k"})
            w.artModel.setCurrentIndex(w.artModel.count() - 1)
            sizes = [w.sizebox.itemText(i) for i in range(w.sizebox.count())]
            assert "1920 × 1080" in sizes and "1080 × 1920" in sizes
            w.sizebox.setCurrentText("1920 × 1080")
            assert w.dimensions() == (1920, 1080)
            assert studio.drawn_size({"krea": True}, 1920, 1080) == [1920, 1088]
            assert studio.drawn_size({"anima": True}, 1024, 1024) == [1024, 1024]
            assert studio.drawn_size({}, 1920, 1080) == [1920, 1080]
            for scale in (1, 1.5):  # 1.5: hires made it bigger.
                picture = QImage(round(1920 * scale), round(1088 * scale), QImage.Format_RGB32)
                picture.fill(QColor("red"))
                picture.save(str(root / "fhd.png"))
                assert studio.cut_to(root / "fhd.png", [1920, 1080], [1920, 1088])
                made = QImage(str(root / "fhd.png"))
                assert (made.width(), made.height()) == (round(1920 * scale), round(1080 * scale))
        finally:
            w.closing = True
            w.close()
            app.processEvents()


if __name__ == "__main__":
    with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        check_split()
        check_loras(root)
        check_engines(root / "engines")
        check_painter(root)
        check_window(root)
    print("image server ok")
