"""Check model downloads against a local server: resume, checks, queue and lists."""

import app_path
import os

os.environ["KUMA_LANG"] = "ko"  # These checks look for the Korean text.

import hashlib
import json
import tarfile
import tempfile
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import model_store
import strata_setup
import studio
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

DATA = {name: os.urandom(3_000_000 + i) for i, name in enumerate("abc")}
ranges, mode = [], "ok"


class Files(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        data = DATA.get(self.path.strip("/"))
        ranges.append(self.headers.get("Range"))
        if data is None:
            self.send_error(404)
            return
        start = int((self.headers.get("Range") or "bytes=0-")[6:-1])
        resumed = bool(self.headers.get("Range")) and mode != "norange"
        body = data[start:] if resumed else data
        self.send_response(206 if resumed else 200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            if mode == "drop" and len(ranges) < 3:
                self.wfile.write(body[:1_200_000])
            elif mode == "slow":
                for i in range(0, len(body), 50_000):
                    self.wfile.write(body[i : i + 50_000])
                    time.sleep(0.05)
            else:
                self.wfile.write(body)
        except OSError:
            pass


def package(name, files):
    """A small stand-in for a Strata package, served like the real one."""
    with tempfile.TemporaryDirectory() as t:
        p = Path(t) / name
        if name.endswith(".zip"):
            with zipfile.ZipFile(p, "w") as z:
                for f in files:
                    z.writestr(f, "x")
        else:
            (Path(t) / "x").write_text("x")
            with tarfile.open(p, "w:gz") as z:
                for f in files:
                    z.add(Path(t) / "x", f)
        data = DATA[name] = p.read_bytes()
    return dict(
        dest="Downloads/" + name,
        size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        unpacked=10,
    )


server = ThreadingHTTPServer(("127.0.0.1", 0), Files)
threading.Thread(target=server.serve_forever, daemon=True).start()


def model(letter, kind="image", sha="", path=""):
    data = DATA[letter]
    return dict(
        kind=kind,
        about="about",
        page="page",
        license="license",
        files=[
            dict(
                url=f"http://127.0.0.1:{server.server_port}/{path or letter}",
                dest=f"Image/{letter}.bin",
                size=len(data),
                sha256=sha or hashlib.sha256(data).hexdigest(),
            )
        ],
    )


def until(check):
    end = time.monotonic() + 30
    while not check():
        assert time.monotonic() < end, "timed out"
        QTest.qWait(20)


def idle():
    return not store.current and not store.queue


# The real list is complete, pinned and points only at the publishers' site.
for name, info in model_store.MODELS.items():
    for f in info["files"]:
        if info["kind"] == "upscaler":
            assert f["url"].startswith(model_store.UPSCALERS + "v0."), name
        elif not f["url"]:  # The user fetches this one from the page.
            assert info["page"].startswith("https://civitai.com/"), name
        else:
            assert f["url"].startswith("https://huggingface.co/"), name
            assert len(f["url"].split("/resolve/")[1].split("/")[0]) == 40, name
        assert len(f["sha256"]) == 64 and f["size"] > 0, name
        assert not Path(f["dest"]).is_absolute() and ".." not in f["dest"]
for f in (strata_setup.CONTROL, *strata_setup.ENGINES):
    assert f["url"].startswith("https://github.com/Niko1221/Strata/releases/download/v")
    assert len(f["sha256"]) == 64 and f["size"] > 1e7
for card, cuda in (((610.88, 12.0), 13), ((580.0, 8.6), 12), ((600.0, 6.1), 12)):
    with patch.object(strata_setup, "gpu", return_value=card):
        assert f"cuda{cuda}" in strata_setup.engine()["dest"]
for card in (None, (560.0, 8.9), (610.0, 5.2)):
    with patch.object(strata_setup, "gpu", return_value=card):
        try:
            strata_setup.engine()
            raise SystemExit("an unsupported card was accepted")
        except RuntimeError as e:
            assert "NVIDIA" in str(e)
krea = {Path(f["dest"]).name for f in model_store.MODELS["Krea 2"]["files"]}
assert krea == set(studio.KREA_FILES.values())

app = QApplication([])
app.setStyleSheet(studio.STYLE)
with tempfile.TemporaryDirectory() as temp:
    root = Path(temp).resolve()
    studio.APP = studio.OUT = studio.ROOT = root
    models = {"A": model("a"), "B": model("b"), "C": model("c")}
    with patch.object(model_store, "MODELS", models):
        w = studio.Studio()
        store = w.store
        w.show()
        store.show()
        row = store.dialog.rows["A"]
        dest = root / "Image/a.bin"
        part = root / "Image/a.bin.part"
        assert row["action"].text() == "받기"

        # Declining downloads nothing; the question shows size and license.
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No) as ask:
            row["action"].click()
        assert "license" in ask.call_args[0][2] and not ranges

        # Dropped connections resume where they stopped.
        mode = "drop"
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            row["action"].click()
        until(idle)
        assert dest.read_bytes() == DATA["a"] and not part.exists()
        assert len(ranges) == 3 and ranges[1] and ranges[0] is None
        assert row["action"].text() == "받음" and not row["action"].isEnabled()

        # Stop keeps the part, the next start resumes, the queue waits its turn.
        mode = "slow"
        store.start("B")
        store.start("C")
        until(lambda: store.done > 200_000)
        assert store.queue == ["C"] and w.downloadButton.isVisible()
        assert store.dialog.rows["C"]["action"].text() == "대기 취소"
        store.stop("C")
        store.stop("B")
        until(idle)
        half = root / "Image/b.bin.part"
        assert 0 < half.stat().st_size < len(DATA["b"])
        assert store.dialog.rows["B"]["action"].text() == "이어받기"
        assert not w.downloadButton.isVisible() and not store.errors
        mode = "ok"
        store.start("B")
        until(idle)
        assert (root / "Image/b.bin").read_bytes() == DATA["b"]
        assert ranges[-1].startswith("bytes=") and ranges[-1] != "bytes=0-"

        # A server without resume support starts over instead of corrupting.
        (root / "Image/c.bin.part").write_bytes(DATA["c"][:1000])
        mode = "norange"
        store.start("C")
        until(idle)
        assert (root / "Image/c.bin").read_bytes() == DATA["c"]
        mode = "ok"

        # Damaged data is never kept, missing files are explained.
        dest.unlink()
        models["A"] = model("a", sha="0" * 64)
        store.start("A")
        until(idle)
        assert not dest.exists() and not part.exists()
        assert "손상" in row["state"].text() and "손상" in w.status.text()
        models["A"] = model("a", path="gone")
        store.start("A")
        until(idle)
        assert "404" in row["state"].text()

        # A file fetched in a browser is checked the same way and copied in.
        models["A"] = model("a")
        models["A"]["files"][0]["url"] = ""
        store.start("A")
        until(idle)
        assert not dest.exists() and "선택" in row["state"].text()
        given = root / "given.bin"
        for body in (b"x" * len(DATA["a"]), DATA["a"]):
            given.write_bytes(body)
            store.picked["Image/a.bin"] = given.as_uri()
            store.start("A")
            until(idle)
            assert given.read_bytes() == body
            assert dest.exists() == (body == DATA["a"])
        dest.unlink()

        # Someone else's file with the same name is left alone.
        dest.write_bytes(b"mine")
        models["A"] = model("a")
        store.start("A")
        until(idle)
        assert dest.read_bytes() == b"mine" and "같은 이름" in row["state"].text()
        dest.unlink()

        # Deleting the partial file frees the space.
        part.write_bytes(b"x")
        store.refresh()
        store.dialog.refresh()
        assert row["discard"].isVisible()
        row["discard"].click()
        assert not part.exists()

        # A full disk is noticed before downloading.
        usage = type("Usage", (), {"free": 10})
        with patch.object(model_store.shutil, "disk_usage", return_value=usage):
            store.start("A")
            until(idle)
        assert "디스크" in store.errors["A"]

        # Finished models join the lists, after a running task if there is one.
        folder = root / "Image"
        (folder / "waiIllustriousSDXL_v170.safetensors").touch()
        w.busy = True
        store.use("B")
        assert w.artModel.findText("WAI Illustrious v17") < 0
        w.busy = False
        until(lambda: w.artModel.findText("WAI Illustrious v17") >= 0)
        models["G"] = model("b", kind="gguf")
        entry = dict(id="b" * 32, kind="gguf", path="", context=8192, name="b")
        entry["path"] = str(root / "Image/b.bin")
        with patch.object(model_store, "inspect_model", return_value=entry):
            store.use("G")
            store.use("G")
        saved = json.loads((root / "models.json").read_text("utf8"))
        assert [x["name"] for x in saved] == ["G"] and w.model.findText("G") >= 0

        # A Strata model brings the engine along and gets a run profile.
        mode = "ok"
        os.environ["STRATA_COMPONENTS_DIR"] = str(root / "components")
        control = package("control.zip", ["strata.py"])
        engine = package("engine.tar.gz", ["engine-component.json"])
        for f in (control, engine):
            f["url"] = f"http://127.0.0.1:{server.server_port}/{f['dest'][10:]}"
        models["Strata"] = dict(model("a", kind="engine"), files=[], extra=10)
        models["Compact"] = model("c", kind="strata")
        calls = []

        def setup(folder, args, cancel):
            calls.append(args)
            made = folder / "data/install/strata-qwen4-35b-a3b-compact.json"
            made.parent.mkdir(parents=True, exist_ok=True)
            made.write_text('{"args": ["--model", "m"], "effort": "high"}')

        with (
            patch.object(strata_setup, "CONTROL", control),
            patch.object(strata_setup, "ENGINES", [engine]),
            patch.object(strata_setup, "run", setup),
        ):
            with patch.object(strata_setup, "engine", side_effect=RuntimeError("no")):
                store.start("Compact")
                until(idle)
            assert store.errors["Strata"] == "no" and "먼저" in store.errors["Compact"]
            assert not calls and not (root / "control").exists()
            with patch.object(strata_setup, "engine", return_value=engine):
                store.start("Compact")
                assert store.current == "Strata" and store.queue == ["Compact"]
                until(idle)
            assert not {"Strata", "Compact"} & set(store.errors), store.errors
            assert (root / "control/strata.py").is_file()
            assert (root / "components/shapes/q4_lite/engine/engine").is_dir()
            assert not (root / "Downloads").exists() and len(calls) == 1
            made = json.loads((root / "compact.json").read_text("utf8"))
            assert made["effort"] == "off" and "--ram-reserve-mib" in made["args"]
            assert w.model.findText("Compact") >= 0

            # Nothing is done twice, and existing profiles are never replaced.
            (root / "compact.json").write_text('{"mine": 1}')
            store.start("Compact")
            assert not store.current and len(calls) == 1
        del os.environ["STRATA_COMPONENTS_DIR"]

        # Closing asks, keeps the part and stops.
        mode = "slow"
        store.start("A")
        until(lambda: store.done > 100_000)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No) as ask:
            w.close()
        assert "받고 있습니다" in ask.call_args[0][2] and w.isVisible()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            w.close()
        assert store.cancel.is_set()
        until(idle)
        assert part.exists() and not dest.exists()
print("store OK")
