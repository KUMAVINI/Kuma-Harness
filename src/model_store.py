"""Download the models this app was tested with, straight from their publishers."""

import errno
import hashlib
import http.client
import shutil
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urljoin
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QMessageBox,
    QProgressBar,
    QScrollArea,
    QFrame,
    QVBoxLayout,
)

from interface import btn, frame, label
from lang import tr
from library import inspect_model
import strata_setup

HOST = "https://huggingface.co/"
ENGINE = "Strata"
STRATA = (
    "strata-engine/Qwen4-35B-A3B-Strata",
    "7075570aadec5c33168c9295521d032bc2b83c48",
)
HERETIC = (
    "OS-Software/Qwen4-35B-A3B-Uncensored-Heretic-v3-GGUF",
    "a31d2884817f3a887bf3df014d9ac4106a287b18",
)
QWEN_VL = (
    "Qwen/Qwen3-VL-4B-Instruct-GGUF",
    "1cd86afb9a95c410a6038ab3b40d8b578c892266",
)
LORA = ("conradlocke/krea2-identity-edit", "f33b26291c640e8ec50b0da420bfee3c9a660daa")


def item(source, remote, folder, size, sha256, name=""):
    """One file: pinned to a revision, so the hash always matches."""
    return dict(
        url=f"{HOST}{source[0]}/resolve/{source[1]}/{remote}",
        dest=f"{folder}/{name or Path(remote).name}".lstrip("/"),
        size=size,
        sha256=sha256,
    )


PLE = item(
    STRATA,
    "Qwen4-35B-A3B-PLE-Q4.gguf",
    "",
    11520226288,
    "2d98fe1c307fa80497dfc5e10ac47afddee0154a210f420431fe51831cda2c60",
)
TOKENIZER = [
    item(STRATA, "tokenizer/" + name, "data/models/qwen4-35b-a3b/tokenizer", size, sha)
    for name, size, sha in (
        (
            "tokenizer.json",
            13305274,
            "acfb8b5f1aefe5b6705cb33f4bd82e0525efcd6c26658f26a15397696983262e",
        ),
        (
            "tokenizer_config.json",
            8645,
            "316eca8075beddb07a7b31357de252d0a208b9e550d44ec723459e46c8dafda9",
        ),
        (
            "chat_template.jinja",
            11897,
            "33d8fe1cbc49b3320af4afe54b00b9cb14dbf26745e2284fa601bbf46eb958e0",
        ),
        (
            "generation_config.json",
            201,
            "fd7aeda4b1c5c23c80381ab32a06bde66a1da9a0266a3ae75eff7395c83a09fc",
        ),
    )
]
# kind: "strata" runs on the Strata engine and is prepared after the download,
# "gguf" is registered after it. "extra" is the space the preparation needs.
MODELS = {
    ENGINE: dict(
        kind="engine",
        about=tr("Qwen4 모델을 실행하는 엔진 · 모델을 받으면 함께 설치됩니다"),
        page="https://github.com/Niko1221/Strata",
        license=tr("MIT · NVIDIA CUDA와 Microsoft 런타임 포함"),
        files=[],
        extra=400_000_000,
    ),
    "Qwen2.5 0.5B": dict(
        kind="gguf",
        about=tr("작은 대화 모델 · 설치 확인용"),
        page="Qwen/Qwen2.5-0.5B-Instruct-GGUF",
        license="Apache-2.0",
        files=[
            item(
                (
                    "Qwen/Qwen2.5-0.5B-Instruct-GGUF",
                    "9217f5db79a29953eb74d5343926648285ec7e67",
                ),
                "qwen2.5-0.5b-instruct-q4_k_m.gguf",
                "Models",
                491400032,
                "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db",
            )
        ],
    ),
    "Compact": dict(
        kind="strata",
        about=tr("Qwen4 대화 · 코딩 · 가벼운 쪽"),
        page=STRATA[0],
        license="Apache-2.0",
        files=[
            item(
                STRATA,
                "Qwen4-35B-A3B-Compact.strata",
                "",
                11489329152,
                "57bd0ebba1813cbbc0677803fe63ea35a09bb6131273da765a8a2dde979a4829",
            ),
            PLE,
            *TOKENIZER,
        ],
    ),
    "Balanced": dict(
        kind="strata",
        about=tr("Qwen4 대화 · 코딩 · RAM을 많이 사용"),
        page=STRATA[0],
        license="Apache-2.0",
        files=[
            item(
                STRATA,
                "Qwen4-35B-A3B-Balanced.strata",
                "",
                22636199936,
                "8f2ee55fe78b42653909e2d21caa8a120e7e9cf055b4af30506b2beca1340be7",
            ),
            PLE,
            *TOKENIZER,
        ],
    ),
    "Qwen4 Vision": dict(
        kind="strata",
        about=tr("Qwen4 모델의 이미지 보기 기능"),
        page=STRATA[0],
        license="Apache-2.0",
        files=[
            item(
                STRATA,
                "Qwen4-35B-A3B-Vision.strata",
                "",
                893190144,
                "950cf1924f70cc7022d77a8608e2530441c877c4668095571392ded39f2005b0",
            )
        ],
    ),
    "Heretic v3": dict(
        kind="strata",
        about=tr("거절을 줄인 Qwen4 변형 · 변환에 21 GB가 더 필요"),
        page=HERETIC[0],
        license="Apache-2.0",
        extra=21_000_000_000,
        files=[
            item(
                HERETIC,
                "Qwen4-35B-A3B-Uncensored-Heretic-v3-UD-IQ4_XS-00001-of-00002.gguf",
                "Heretic",
                20516282464,
                "40c7bdd2fd62becb73f69e1a2b921892047deff976376091ceba6419f8064e01",
            ),
            item(
                HERETIC,
                "Qwen4-35B-A3B-Uncensored-Heretic-v3-UD-IQ4_XS-00002-of-00002.gguf",
                "Heretic",
                11520258240,
                "419b93856e79a6f2338160d98d3b6b75042c57786af92c3010405b7b808dc4b4",
            ),
        ],
    ),
    "WAI Illustrious v17": dict(
        kind="image",
        about=tr("애니 이미지 만들기와 수정"),
        page="LyliaEngine/waiIllustriousSDXL_v170",
        license=tr("CDLA-Permissive-2.0 · 기반 모델 조건도 확인"),
        files=[
            item(
                (
                    "LyliaEngine/waiIllustriousSDXL_v170",
                    "5ef4e2da7173a160ad04aebcaa2fdcd6d20ed792",
                ),
                "waiIllustriousSDXL_v170.safetensors",
                "Image",
                6938040682,
                "f116b0c78ff441467b0cdc8f1936e1ed18ea31e9997c7b132b1b8db533f0bd04",
            )
        ],
    ),
    "SDXL Turbo": dict(
        kind="image",
        about=tr("이미지를 빠르게 만들기"),
        page="stabilityai/sdxl-turbo",
        license=tr("Stability AI Community · 상업적 이용은 조건 있음"),
        files=[
            item(
                (
                    "stabilityai/sdxl-turbo",
                    "71153311d3dbb46851df1931d3ca6e939de83304",
                ),
                "sd_xl_turbo_1.0_fp16.safetensors",
                "Image",
                6938081905,
                "e869ac7d6942cb327d68d5ed83a40447aadf20e0c3358d98b2cc9e270db0da26",
            )
        ],
    ),
    "Krea 2": dict(
        kind="image",
        about=tr("이미지 만들기와 말로 수정하기"),
        page=LORA[0],
        license=tr("비상업용만 가능 · Krea 2 Community 및 LoRA 라이선스"),
        files=[
            item(
                (
                    "vantagewithai/Krea-2-Turbo-GGUF",
                    "390847e2835c16bdf82303731e3d35b874760d89",
                ),
                "krea2_turbo-Q4_K_M.gguf",
                "Image/krea2",
                7486289184,
                "bc12f539de7a7a6ddf9bac17ec6e5bfecd42c3517190f491131d8464a1034b40",
            ),
            item(
                LORA,
                "krea2_general_edit_v2_r64.safetensors",
                "Image/krea2",
                457140008,
                "9d784bd3669388c9ae0069ad42fadac1302740fbab4cfe27b62a5565478a6aa4",
            ),
            item(
                QWEN_VL,
                "Qwen3VL-4B-Instruct-Q4_K_M.gguf",
                "Image/krea2",
                2497281664,
                "66358cb18bb6b3b1b6675aa412c7a88ef01d228f481184d13668e5201c730a0a",
            ),
            item(
                QWEN_VL,
                "mmproj-Qwen3VL-4B-Instruct-F16.gguf",
                "Image/krea2",
                836180256,
                "256f3a43bd4205ffef48d6b92715e1e70b5b0e9aef06522584967513a9985331",
            ),
            item(
                (
                    "Comfy-Org/Wan_2.1_ComfyUI_repackaged",
                    "d6258323e18f14c60d37899da97ca555f3118259",
                ),
                "split_files/vae/wan_2.1_vae.safetensors",
                "Image/krea2",
                253815318,
                "2fc39d31359a4b0a64f55876d8ff7fa8d780956ae2cb13463b0223e15148976b",
            ),
        ],
    ),
}

UPSCALERS = "https://github.com/xinntao/Real-ESRGAN/releases/download/"
MODELS["Real-ESRGAN"] = dict(
    kind="upscaler",
    about=tr("완성된 이미지를 2배, 4배로 확대"),
    page="https://github.com/xinntao/Real-ESRGAN",
    license="BSD-3-Clause",
    files=[
        dict(
            url=UPSCALERS + "v0.1.0/RealESRGAN_x4plus.pth",
            dest="Image/upscalers/RealESRGAN_x4plus.pth",
            size=67040989,
            sha256="4fa0d38905f75ac06eb49a7951b426670021be3018265fd191d2125df9d682f1",
        ),
        dict(
            url=UPSCALERS + "v0.2.2.4/RealESRGAN_x4plus_anime_6B.pth",
            dest="Image/upscalers/RealESRGAN_x4plus_anime_6B.pth",
            size=17938799,
            sha256="f872d837d3c90ed2e05227bed711af5671a6fd1c9f7d7e91c911a61f155e99da",
        ),
    ],
)


class Stopped(Exception):
    pass


def gigabytes(n):
    return f"{n / 1e9:.1f} GB" if n >= 5e7 or not n else f"{max(1, n / 1e6):.0f} MB"


def partial(dest):
    return dest.with_name(dest.name + ".part")


def ready(path, size):
    return path.is_file() and path.stat().st_size == size


def fetch(file, dest, cancel, report):
    """Download one file, resuming a partial one, and keep it only if it is intact."""
    part, size = partial(dest), file["size"]
    dest.parent.mkdir(parents=True, exist_ok=True)
    digest, have, failures = hashlib.sha256(), 0, 0
    if part.exists() and part.stat().st_size <= size:
        with part.open("rb") as f:
            while chunk := f.read(1 << 22):
                if cancel.is_set():
                    raise Stopped
                digest.update(chunk)
                have += len(chunk)
                report(have, True)
    while have < size:
        before = have
        try:
            request = urllib.request.Request(
                file["url"], headers={"Range": f"bytes={have}-"} if have else {}
            )
            with urllib.request.urlopen(request, timeout=30) as r:
                if have and r.status != 206:
                    digest, have = hashlib.sha256(), 0  # The server starts over.
                with part.open("ab" if have else "wb") as f:
                    while chunk := r.read(1 << 20):
                        if cancel.is_set():
                            raise Stopped
                        f.write(chunk)
                        digest.update(chunk)
                        have += len(chunk)
                        report(have, False)
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code not in (408, 429):
                raise RuntimeError(
                    tr("배포처에서 파일을 받을 수 없습니다 (HTTP {0}).", e.code)
                ) from e
        except (OSError, http.client.HTTPException) as e:
            if getattr(e, "errno", None) == errno.ENOSPC:
                raise RuntimeError(tr("디스크 공간이 부족합니다.")) from e
        failures = 0 if have > before else failures + 1
        if failures > 5:
            raise RuntimeError(
                tr("연결이 계속 끊깁니다. 인터넷을 확인하고 이어받기를 누르세요.")
            )
        if have < size and cancel.wait(min(2**failures, 20)):
            raise Stopped
    if have != size or digest.hexdigest() != file["sha256"]:
        part.unlink()
        raise RuntimeError(tr("받은 파일이 손상되어 지웠습니다. 다시 받아 주세요."))
    part.replace(dest)


class Store(QObject):
    """Downloads one model at a time in the background, the rest in a queue."""

    finished = Signal(str, str)

    def __init__(self, window):
        super().__init__(window)
        self.w = window
        self.root = window.catalog.root
        self.queue = []
        self.current = ""
        self.errors = {}
        self.cancel = threading.Event()
        self.done = self.total = self.speed = 0
        self.checking = self.preparing = False
        self.dialog = None
        self.mark = (0, 0)
        self.finished.connect(self.complete)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)

    def path(self, file):
        return self.root / file["dest"]

    def files(self, name):
        if MODELS[name]["kind"] != "engine":
            return MODELS[name]["files"]
        try:
            return strata_setup.files(self.root)
        except RuntimeError:
            return []  # No package fits this PC. run() and the window say why.

    def missing(self, name):
        files = [f for f in self.files(name) if not ready(self.path(f), f["size"])]
        if MODELS[name]["kind"] == "strata" and strata_setup.prepared(self.root, name):
            files = [f for f in files if f not in TOKENIZER]  # Already converted.
        return files

    def prepared(self, name):
        """Whether nothing is left to do after the download."""
        kind = MODELS[name]["kind"]
        if kind == "engine":
            return strata_setup.installed(self.root)
        return kind != "strata" or strata_setup.prepared(self.root, name)

    def saved(self, name):
        """Bytes of unfinished files already on disk."""
        parts = [partial(self.path(f)) for f in self.missing(name)]
        return sum(p.stat().st_size for p in parts if p.exists())

    def start(self, name):
        if name == self.current or name in self.queue:
            return
        if not self.missing(name) and self.prepared(name):
            return
        self.errors.pop(name, None)
        if MODELS[name]["kind"] == "strata":
            self.start(ENGINE)
        self.queue.append(name)
        self.advance()

    def stop(self, name):
        if name in self.queue:
            self.queue.remove(name)
        elif name == self.current:
            self.cancel.set()
        self.refresh()

    def discard(self, name):
        """Delete unfinished downloads of a model that is not in progress."""
        if name == self.current or name in self.queue:
            return
        busy = {f["dest"] for f in self.files(self.current)} if self.current else ()
        for f in self.missing(name):
            if f["dest"] not in busy:
                partial(self.path(f)).unlink(missing_ok=True)
        self.errors.pop(name, None)
        self.refresh()

    def advance(self):
        if not self.current and self.queue:
            self.current = self.queue.pop(0)
            self.cancel.clear()
            self.done = self.speed = 0
            self.preparing = False
            self.mark = (time.monotonic(), 0)
            self.total = sum(f["size"] for f in self.missing(self.current))
            self.timer.start(500)
            threading.Thread(target=self.run, args=(self.current,), daemon=True).start()
        self.refresh()

    def run(self, name):
        try:
            kind = MODELS[name]["kind"]
            if kind == "engine":
                strata_setup.files(self.root)  # Says so if no engine fits this PC.
            files = self.missing(name)
            need = sum(f["size"] for f in files) - self.saved(name)
            if not self.prepared(name):
                need += MODELS[name].get("extra", 0)
            free = shutil.disk_usage(self.root).free
            if need + 2e9 > free:
                raise RuntimeError(
                    tr(
                        "디스크 공간이 부족합니다. {0}가 더 필요합니다.",
                        gigabytes(need + 2e9 - free),
                    )
                )
            before = 0
            for f in files:
                dest = self.path(f)
                if dest.exists():
                    raise RuntimeError(
                        tr(
                            "같은 이름의 다른 파일이 있습니다. 옮긴 뒤 다시 시도하세요: {0}",
                            dest,
                        )
                    )

                def report(have, checking, before=before):
                    self.done, self.checking = before + have, checking

                fetch(f, dest, self.cancel, report)
                before += f["size"]
            if not self.prepared(name):
                self.preparing = True
                if kind == "engine":
                    strata_setup.install(self.root, self.cancel)
                else:
                    strata_setup.prepare(self.root, name, self.cancel)
            self.finished.emit(name, "")
        except (Stopped, strata_setup.Cancelled):
            self.finished.emit(name, "stopped")
        except Exception as e:
            self.finished.emit(name, str(e)[:300])

    def complete(self, name, problem):
        self.current = ""
        self.preparing = self.checking = False
        self.timer.stop()
        if problem and name == ENGINE:  # Don't fetch models that can't run.
            for x in [x for x in self.queue if MODELS[x]["kind"] == "strata"]:
                self.queue.remove(x)
                self.errors[x] = tr("Strata를 먼저 설치해 주세요.")
        if problem and problem != "stopped":
            self.errors[name] = problem
            self.w.status.setText(tr("{0} 받기 실패 · {1}", name, problem))
        elif not problem:
            self.use(name)
        self.advance()

    def use(self, name):
        """Put a finished model in the lists, once the window is idle."""
        if self.w.busy:
            QTimer.singleShot(1000, self, lambda: self.use(name))
            return
        catalog, note = self.w.catalog, ""
        if MODELS[name]["kind"] == "gguf":
            try:
                path = self.path(MODELS[name]["files"][0])
                entry = inspect_model(path, self.root)
                taken = {x["name"] for x in catalog.items.values()}
                if all(Path(x["path"]) != path for x in catalog.items.values()):
                    entry["name"] = name if name not in taken else path.stem
                    catalog.items[entry["id"]] = entry
                    catalog.save()
            except (ValueError, OSError) as e:
                note = str(e)
        model, size = self.w.artModel.currentText(), self.w.sizebox.currentText()
        catalog.scan()
        catalog.fill(self.w)
        if self.w.artModel.currentText() == model and size:
            self.w.sizebox.setCurrentText(size)
        self.w.status.setText(note or tr("{0} 받기 완료", name))
        self.refresh()

    def describe(self):
        if self.preparing:
            return tr("설치와 변환 중 · 몇 분 걸릴 수 있습니다")
        if self.checking:
            return tr("이미 받은 부분 확인 중")
        left = ""
        if self.speed > 1e4:
            minutes = round((self.total - self.done) / self.speed / 60)
            left = tr(" · 약 {0}분 남음", max(1, minutes))
        return (
            f"{gigabytes(self.done)} / {gigabytes(self.total)}"
            f" · {self.speed / 1e6:.1f} MB/s" + left
        )

    def percent(self):
        return int(100 * self.done / self.total) if self.total else 0

    def refresh(self):
        now, (then, done) = time.monotonic(), self.mark
        if self.current and now - then >= 1:
            rate = max(0, self.done - done) / (now - then)
            self.speed = rate if not self.speed else 0.7 * self.speed + 0.3 * rate
            self.mark = (now, self.done)
            if self.checking:
                self.speed = 0
        self.w.downloadButton.setVisible(bool(self.current))
        if self.current:
            self.w.downloadButton.setText(
                tr("{0} 준비 중", self.current)
                if self.preparing
                else tr("{0} 받는 중 {1}%", self.current, self.percent())
            )
        if self.dialog and self.dialog.isVisible():
            self.dialog.refresh()

    def show(self):
        if not self.dialog:
            self.dialog = StoreDialog(self)
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()
        self.dialog.refresh()

    def shutdown(self):
        """Stop, keeping partial files so the next start can resume."""
        self.queue.clear()
        self.cancel.set()
        if self.dialog:
            self.dialog.close()


class StoreDialog(QDialog):
    def __init__(self, store):
        super().__init__(store.w)
        self.store = store
        self.setWindowTitle(tr("모델 받기"))
        self.resize(690, 600)
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 22, 22, 18)
        v.setSpacing(10)
        v.addWidget(label(tr("모델 받기"), "title"))
        self.head = label("")
        self.head.setWordWrap(True)
        v.addWidget(self.head)
        body, rows = frame("", 0, 8)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        v.addWidget(scroll, 1)
        self.rows = {name: self.row(name, rows) for name in MODELS}
        rows.addStretch()
        foot = label(
            tr(
                "이 창을 닫아도 계속 받습니다. 앱을 끄면 멈추고, 다음에 이어서 받습니다."
            )
        )
        foot.setWordWrap(True)
        v.addWidget(foot)

    def row(self, name, rows):
        info = MODELS[name]
        card, v = frame("settings", 13, 5)
        line = QHBoxLayout()
        line.addWidget(label(name, "cardtitle"))
        line.addStretch()
        page = btn(
            tr("배포처"),
            lambda: QDesktopServices.openUrl(QUrl(urljoin(HOST, info["page"]))),
            kind="tiny",
        )
        discard = btn(
            tr("받던 파일 삭제"), lambda: self.store.discard(name), kind="tiny"
        )
        action = btn(tr("받기"), lambda: self.act(name), kind="soft")
        for x in (page, discard, action):
            x.setAccessibleName(f"{name} · {x.text()}")
            line.addWidget(x)
        v.addLayout(line)
        v.addWidget(label(info["about"]))
        v.addWidget(label(tr("라이선스: {0}", info["license"])))
        state = label("")
        state.setWordWrap(True)
        v.addWidget(state)
        bar = QProgressBar()
        bar.setFixedHeight(5)
        bar.setTextVisible(False)
        v.addWidget(bar)
        rows.addWidget(card)
        return dict(action=action, discard=discard, state=state, bar=bar)

    def act(self, name):
        store, info = self.store, MODELS[name]
        if name == store.current or name in store.queue:
            store.stop(name)
            return
        size = sum(f["size"] for f in store.missing(name)) - store.saved(name)
        if info["kind"] in ("engine", "strata") and not store.prepared(ENGINE):
            try:
                strata_setup.files(store.root)
            except RuntimeError as e:
                QMessageBox.warning(self, tr("모델 받기"), str(e))
                return
        if not store.missing(name) and (
            info["kind"] == "engine" or store.prepared(ENGINE)
        ):
            store.start(name)  # Downloaded before, only the preparation is left.
            return
        text = tr(
            "{0}을(를) 받을까요?\n\n크기: {1}\n저장 위치: {2}\n라이선스: {3}\n\n받기 전에 배포처에서 이용 조건을 확인하세요.",
            name,
            gigabytes(size),
            store.path(store.files(name)[0]).parent,
            info["license"],
        )
        if info["kind"] == "strata" and not store.prepared(ENGINE):
            text += "\n\n" + tr(
                "이 모델에 필요한 Strata 엔진도 먼저 설치합니다 ({0}, {1}).",
                gigabytes(sum(f["size"] for f in store.missing(ENGINE))),
                MODELS[ENGINE]["license"],
            )
        if QMessageBox.question(self, tr("모델 받기"), text) == QMessageBox.Yes:
            store.start(name)

    def refresh(self):
        store = self.store
        try:
            free = gigabytes(shutil.disk_usage(store.root).free)
        except OSError:
            free = "?"
        self.head.setText(
            tr("각 모델의 배포처에서 바로 받습니다. 남은 디스크 공간 {0}", free)
        )
        for name, row in self.rows.items():
            missing, prepared = store.missing(name), store.prepared(name)
            saved = store.saved(name) if missing else 0
            active, waiting = name == store.current, name in store.queue
            row["bar"].setVisible(active)
            row["bar"].setRange(0, 0 if active and store.preparing else 100)
            row["bar"].setValue(store.percent() if active else 0)
            row["discard"].setVisible(bool(saved) and not active and not waiting)
            row["action"].setEnabled(bool(missing) or not prepared)
            row["action"].setText(
                tr("중지")
                if active
                else tr("대기 취소")
                if waiting
                else tr("받음")
                if not missing and prepared
                else tr("준비하기")
                if not missing and name != ENGINE
                else tr("이어받기")
                if saved
                else tr("받기")
            )
            size = gigabytes(sum(f["size"] for f in missing))
            if active:
                state = store.describe()
            elif waiting:
                state = tr("앞의 모델을 다 받으면 시작합니다.")
            elif name in store.errors:
                state = store.errors[name]
            elif not missing:
                state = (
                    tr("준비됨")
                    if prepared
                    else tr("파일은 받음 · 준비하기를 누르면 쓸 수 있습니다.")
                    if name != ENGINE
                    else tr("설치 안 됨")
                )
            elif saved:
                state = tr("{0} 중 {1} 받음", size, gigabytes(saved))
            else:
                state = tr("받을 크기 {0}", size)
            row["state"].setText(state)
