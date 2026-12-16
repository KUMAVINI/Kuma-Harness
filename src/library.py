"""User-selected model paths. Only local data files are accepted."""

import json, re, struct, time, uuid
from pathlib import Path
from compression import zstd
from lang import tr
from PySide6.QtWidgets import *
from PySide6.QtCore import Qt, QTimer
from interface import Combo, btn, frame, label


# Krea 2 needs all of these in Image/krea2.
KREA = "Krea 2"
KREA_FILES = {
    "model_path": "krea2_turbo-Q4_K_M.gguf",
    "text_path": "Qwen3VL-4B-Instruct-Q4_K_M.gguf",
    "vision_path": "mmproj-Qwen3VL-4B-Instruct-F16.gguf",
    "vae_path": "wan_2.1_vae.safetensors",
    "lora_path": "krea2_general_edit_v2_r64.safetensors",
}

# Anima models share a text encoder and a VAE in Image/anima.
ANIMA_SHARED = {
    "text_path": "qwen_3_06b_base.safetensors",
    "vae_path": "qwen_image_vae.safetensors",
}
ANIMA = {
    "Anima": "anima-aesthetic-v1.1.safetensors",
    "Anima Turbo": "anima-turbo-v1.2.safetensors",
    "WAI-ANIMA": "WAI-ANIMA1.safetensors",
}


def builtin(name, path):
    """How a model from the download list is run."""
    entry = dict(path=path, name=name, turbo=name == "SDXL Turbo", krea=name == KREA)
    if name in ANIMA:
        entry.update(anima=True, fast=name == "Anima Turbo")
    return entry


def gguf(p):
    with p.open("rb") as f:
        if f.read(4) != b"GGUF":
            raise ValueError(tr("GGUF 헤더가 없습니다."))
        version, tensors, fields = struct.unpack("<IQQ", f.read(20))
        if (
            version not in (2, 3)
            or not tensors
            or not fields
            or fields > 100000
            or p.stat().st_size < 1024
        ):
            raise ValueError(tr("GGUF 버전이나 파일 크기를 확인하세요."))
    m = re.fullmatch(r"(.+)-(\d{5})-of-(\d{5})\.gguf", p.name, re.I)
    if m:
        n = int(m[3])
        if n > 999 or not n:
            raise ValueError(tr("분할 파일 수를 확인하세요."))
        for i in range(1, n + 1):
            q = p.with_name(f"{m[1]}-{i:05d}-of-{n:05d}.gguf")
            if not q.exists():
                raise ValueError(tr("분할 파일이 필요합니다. {0}", q.name))
        p = p.with_name(f"{m[1]}-00001-of-{n:05d}.gguf")
    return p


CACHE_TYPES = {"f16": "FP16", "q8_0": "INT8 (Q8_0)", "f8_e4m3": "FP8 (E4M3)"}


def cuda_available(root):
    return all((root / "llama-cuda" / f).is_file()
               for f in ("llama-server.exe", "ggml-cuda.dll", "cublas64_13.dll",
                         "cublasLt64_13.dll", "cudart64_13.dll"))


def gemma4(entry):
    return entry.get("kind")=="gguf" and bool(re.search(r"gemma[-_ ]?4",Path(entry["path"]).name,re.I))


def gguf_options(root, entry):
    if entry.get("kind") != "gguf":
        return None
    gemma = gemma4(entry)
    cuda = entry.get("backend", "cuda" if gemma else "vulkan") == "cuda" and cuda_available(root)
    cache = entry.get("kv_cache", "f8_e4m3" if cuda and gemma else "f16")
    return ("cuda" if cuda else "vulkan", cache if cache in CACHE_TYPES else "f16")


def inspect_model(p, root):
    p = p.resolve(strict=True)
    ext = p.suffix.lower()
    record = {"path": str(p), "kind": "", "id": uuid.uuid4().hex}
    if ext == ".gguf":
        if re.search(r"(^mmproj|[-_]ple[-_]|projector|^adapter)", p.name, re.I):
            raise ValueError(tr("보조 파일 대신 텍스트 모델을 선택하세요."))
        p = gguf(p)
        if not (root / "llama/llama-server.exe").exists() and not cuda_available(root):
            raise ValueError(
                tr("llama.cpp 실행 엔진이 없습니다. 설치 안내를 확인하세요.")
            )
        record.update(kind="gguf", path=str(p), context=8192)
        if not (root / "llama/llama-server.exe").is_file():
            record["backend"] = "cuda"
    elif ext == ".strata":
        with p.open("rb") as f:
            header = f.read(4096)
            if not header.startswith(b"STRATA\0"):
                raise ValueError(tr("Strata 파일이 아닙니다."))
            offset = 32 if struct.unpack_from("<Q", header, 16)[0] < 4096 else 16
            pos, length = struct.unpack_from("<QQ", header, offset)
            if length > 16777216 or pos + length > p.stat().st_size:
                raise ValueError(tr("모델 파일이 불완전합니다."))
            f.seek(pos)
            data = json.loads(
                zstd.ZstdDecompressor().decompress(f.read(length), 16777216)
            )
            if (
                data.get("geometry") != "q4_lite"
                or data.get("config", {}).get("model_type") != "qwen4_moe"
                or data.get("tier") not in ("compact", "balanced", "ultra")
            ):
                raise ValueError(
                    tr("Qwen4-35B-A3B Compact, Balanced, Ultra 팩만 지원합니다.")
                )
        if not base_profile(root).exists() or not (root / "control/strata.py").exists():
            raise ValueError(
                tr("모델 관리에서 Compact 또는 Balanced를 먼저 받아 주세요.")
            )
        ple = next(
            (
                file
                for folder in (p.parent, root)
                for file in folder.glob("*PLE-Q4.gguf")
            ),
            None,
        )
        if not ple:
            raise ValueError(tr("같은 폴더에 Qwen4-35B-A3B-PLE-Q4.gguf를 넣어 주세요."))
        record.update(kind="strata", ple=str(gguf(ple)), tier=data["tier"])
    elif ext == ".safetensors":
        with p.open("rb") as f:
            n = struct.unpack("<Q", f.read(8))[0]
            if n > 32 * 1024 * 1024:
                raise ValueError(tr("지원하지 않는 모델 헤더입니다."))
            tensors = json.loads(f.read(n))
            krea = {
                "blocks.0.attn.wq.weight",
                "blocks.0.attn.qknorm.qnorm.scale",
            }.issubset(x.removeprefix("model.diffusion_model.") for x in tensors)
            required = {
                "model.diffusion_model.input_blocks.0.0.weight",
                "first_stage_model.decoder.conv_out.weight",
                "conditioner.embedders.1.model.token_embedding.weight",
            }
            anima = any(
                k.endswith("llm_adapter.blocks.0.cross_attn.q_proj.weight")
                for k in tensors
            )
            if not krea and not anima and not required.issubset(tensors):
                raise ValueError(
                    tr(
                        "SDXL 전체 체크포인트나 Krea 2, Anima 모델을 선택하세요. LoRA, VAE 단독 파일은 지원하지 않습니다."
                    )
                )
            if (
                max(
                    v["data_offsets"][1]
                    for k, v in tensors.items()
                    if k != "__metadata__"
                )
                + 8
                + n
                != p.stat().st_size
            ):
                raise ValueError(
                    tr("파일 크기가 헤더와 다릅니다. 다운로드를 확인하세요.")
                )
        if not (root / "Image/sd-cli.exe").exists():
            raise ValueError(tr("이미지 엔진이 없습니다."))
        if krea:
            folder = root / "Image/krea2"
            for key in ("text_path", "vae_path"):  # Shared with Krea 2.
                if not (folder / KREA_FILES[key]).is_file():
                    raise ValueError(tr("모델 관리에서 Krea 2를 먼저 받아 주세요."))
            record.update(kind="image", turbo=False, krea=True)
        elif anima:
            if not all(
                (root / "Image/anima" / f).is_file() for f in ANIMA_SHARED.values()
            ):
                raise ValueError(tr("모델 관리에서 Anima를 먼저 받아 주세요."))
            fast = "turbo" in p.name.lower()
            record.update(kind="image", turbo=False, anima=True, fast=fast)
        else:
            record.update(kind="image", turbo="turbo" in p.name.lower())
    else:
        raise ValueError(
            tr(
                "GGUF, .strata 또는 SDXL · Krea 2 · Anima .safetensors 파일을 선택하세요."
            )
        )
    record["name"] = p.stem
    return record


CONTEXTS = (4096, 8192, 16384, 32768, 65536, 131072, 262144)
# Longer than the run profile: found five of five facts spread over 374K tokens.
LONG = {"heretic": 524288}


def resized(cfg, size, target):
    """A copy of a run profile with another context."""
    config = json.loads(cfg.read_text("utf-8-sig"))
    for group in ("args", "args_written"):
        args = config.get(group, [])
        for flag in ("--max-ctx", "--max-context"):
            if flag in args:
                at = args.index(flag) + 1
                args[at] = str(size)
        # The engine's own setup keeps all of a short context on the GPU.
        if "--kv-resident" in args and size < 32768:
            at = args.index("--kv-resident")
            del args[at : at + 2]
    target.write_text(json.dumps(config, ensure_ascii=False), "utf8")
    return target


def base_profile(root):
    """The run profile that added .strata packs are based on."""
    balanced = root / "balanced.json"
    return balanced if balanced.exists() else root / "compact.json"


def profile(entry, root, app):
    config = json.loads(base_profile(root).read_text("utf-8-sig"))
    for group in ("args", "args_written", "args_derived"):
        args = config.get(group, [])
        for flag, key in (("--model", "path"), ("--ple-gguf", "ple")):
            if flag in args:
                args[args.index(flag) + 1] = entry[key]
    config["model_name"] = "kuma-" + entry["id"]
    config["log"] = str(app / "strata-import.log")
    target = app / "local-profile.json"
    target.write_text(json.dumps(config, ensure_ascii=False), "utf8")
    return target


class Catalog:
    def __init__(self, app, root, models):
        self.app = app
        self.root = root
        self.path = app / "models.json"
        self.models = models
        self.scan()
        self.items = {}
        self.problem = ""
        self.contexts = {}  # Chosen for models that come with a run profile.
        try:
            saved = json.loads((app / "contexts.json").read_text("utf-8-sig"))
            self.contexts = {k: v for k, v in saved.items() if v in CONTEXTS or v == LONG.get(k)}
        except (OSError, ValueError, AttributeError, TypeError):
            pass
        if self.path.exists():
            try:
                entries = json.loads(self.path.read_text("utf-8-sig"))
                if not isinstance(entries, list):
                    raise ValueError
            except ValueError:
                entries = []
                self.set_aside(tr("모델 목록이 손상되어"))
            for entry in entries:
                if self.usable(entry):
                    self.items[entry["id"]] = entry
            if len(self.items) < len(entries):
                self.set_aside(tr("모델 목록 일부를 읽지 못해"))

    def scan(self):
        """Find the models whose files are in their expected places."""
        root = self.root
        images = {}
        self.base = {
            k: v
            for k, v in self.models.items()
            if (root / (v + ".json")).is_file()
            and (root / "control/strata.py").exists()
        }
        images = {
            k: str(root / "Image" / file)
            for k, file in [
                ("WAI Illustrious v17", "waiIllustriousSDXL_v170.safetensors"),
                ("SDXL Turbo", "sd_xl_turbo_1.0_fp16.safetensors"),
            ]
            if (root / "Image" / file).is_file()
        }
        anima = root / "Image/anima"
        if all((anima / f).is_file() for f in ANIMA_SHARED.values()):
            for name, file in ANIMA.items():
                if (anima / file).is_file():
                    images[name] = str(anima / file)
        krea = root / "Image/krea2"
        self.krea_missing = [f for f in KREA_FILES.values() if not (krea / f).is_file()]
        if not self.krea_missing:
            images[KREA] = str(krea / KREA_FILES["model_path"])
        elif {KREA_FILES[k] for k in ("model_path", "vision_path", "lora_path")} <= set(
            self.krea_missing
        ):
            # Not set up, apart from what an added Krea 2 model shares with it.
            self.krea_missing = []

        self.images = images  # In one step, as a reply may be reading it.

    @staticmethod
    def usable(e):
        return (
            isinstance(e, dict)
            and all(isinstance(e.get(k), str) for k in ("id", "kind", "path", "name"))
            and re.fullmatch("[a-f0-9]{32}", e["id"]) is not None
            and (
                (e["kind"] == "gguf" and isinstance(e.get("context"), int))
                or (e["kind"] == "strata" and isinstance(e.get("ple"), str))
                or (e["kind"] == "image" and isinstance(e.get("turbo"), bool))
            )
        )

    def set_aside(self, reason):
        """Keep a copy of an unreadable list before anything overwrites it."""
        backup = self.path.with_name(f"models-{time.time_ns()}.bak")
        try:
            backup.write_bytes(self.path.read_bytes())
            self.save()
            self.problem = tr(
                "{0} {1}으로 보관했습니다. 빠진 모델은 다시 추가하세요.",
                reason,
                backup.name,
            )
        except OSError:
            self.problem = tr("{0} 일부 모델이 보이지 않을 수 있습니다.", reason)

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(list(self.items.values()), ensure_ascii=False, indent=2), "utf8"
        )
        tmp.replace(self.path)

    def fill(self, w):
        from monitor import prefs

        previous=w.model.currentText()
        old=previous or prefs().value("default_model","Compact")
        image = w.artModel.currentText()
        size=w.sizebox.currentText()
        w.model.blockSignals(True)
        w.artModel.blockSignals(True)
        w.model.clear()
        w.artModel.clear()
        for k, v in self.base.items():
            w.model.addItem(k, v)
        for k, v in self.images.items():
            w.artModel.addItem(k, builtin(k, v))
        for e in self.items.values():
            if e["kind"] == "image":
                w.artModel.addItem(e["name"], e)
            else:
                w.model.addItem(e["name"], e["id"])
        w.model.setCurrentText(old)
        w.artModel.setCurrentText(image)
        for box in (w.model, w.artModel):
            if box.currentIndex() < 0 and box.count():  # First one, or the old is gone.
                box.setCurrentIndex(0)
        for box,chosen in ((w.model,previous),(w.artModel,image)):
            if chosen and box.findText(chosen)<0:box.setCurrentIndex(-1)
        w.model.blockSignals(False)
        w.artModel.blockSignals(False)
        if hasattr(w, "translator"):
            chosen = w.translator.currentData() or prefs().value("translator", "")
            w.translator.blockSignals(True)
            w.translator.clear()
            w.translator.addItem(tr("번역 모델: 자동"), "")
            for i in range(w.model.count()):
                w.translator.addItem(tr("번역 모델: {0}", w.model.itemText(i)), w.model.itemData(i))
            w.translator.setCurrentIndex(max(0, w.translator.findData(chosen)))
            w.translator.blockSignals(False)
        w.model.setPlaceholderText(tr("모델 선택") if w.model.count() else tr("등록된 모델 없음"))
        w.artModel.setPlaceholderText(tr("모델 선택") if w.artModel.count() else tr("등록된 모델 없음"))
        w.artOptions(w.artModel.currentIndex())
        if size and image:w.sizebox.setCurrentText(size)
        w.model_info()
        if hasattr(w,"book"):
            w.refresh_workspace()

    def set_context(self, key, size):
        """Used from the next time the model is started."""
        e = self.items.get(key)
        if e and e["kind"] == "gguf":
            e["context"] = size
            return self.save()
        self.contexts[key] = size
        path = self.app / "contexts.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.contexts), "utf8")
        tmp.replace(path)

    def command(self, key, full=False):
        e = self.items.get(key)
        if e and not Path(e["path"]).is_file():
            raise FileNotFoundError(tr("모델 경로를 확인하세요. ") + e["path"])
        if e and e["kind"] == "gguf":
            backend, cache = gguf_options(self.root, e)
            folder = self.root / ("llama-cuda" if backend == "cuda" else "llama")
            flags = ["-ngl", "auto", "--fit", "on"] if backend == "cuda" else []
            if cache != "f16":
                flags.extend(["-fa", "on", "-ctk", cache, "-ctv", cache])
            return [
                str(folder / "llama-server.exe"),
                *flags,
                "-m",
                e["path"],
                "-c",
                str(e["context"]),
                "-np",
                "1",
                "--offline",
                "--no-webui",
                "--no-mmproj",
                "--host",
                "127.0.0.1",
                "--port",
                "8080",
            ], folder
        if e:
            cfg = profile(e, self.root, self.app)
        elif key in self.base.values():
            cfg = self.root / (key + ".json")
        else:
            raise ValueError(tr("로컬 언어 모델을 먼저 추가하세요."))
        if key in self.contexts and not full:
            from memory import context_size

            size = context_size(self, key)
            cfg = resized(cfg, size, self.app / f"context-{key}.json")
        return [
            str(self.root / "control/python/python.exe"),
            "strata.py",
            "serve",
            "--profile",
            str(cfg),
            "--host",
            "127.0.0.1",
            "--port",
            "8080",
        ], self.root / "control"


def in_use(w):
    """Names of the models that run now."""
    found = set()
    if w.server and w.server.poll() is None and w.active:
        at = w.model.findData(w.active)
        if at >= 0:
            found.add(w.model.itemText(at))
    if w.busy and w.running and w.running["art"]:
        found.add(w.running["entry"]["name"])
    if w.videos.process is not None:
        found.add(w.videos.model.currentText())
    return found


def manage(w):
    w.store.show(0)

def library_panel(w, dlg):
    """My models as cards under Chat, Images and Video, each with its own buttons."""
    from removal import erase, listed_name, shards

    catalog = w.catalog
    panel = QWidget()
    v = QVBoxLayout(panel)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(10)
    body, cards = frame("", 0, 8)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    scroll.setWidget(body)
    v.addWidget(scroll, 1)
    note = label(
        tr("원본 파일은 이동하거나 복사하지 않습니다. 신뢰하는 모델만 추가하세요.")
    )
    note.setWordWrap(True)
    v.addWidget(note)

    def describe(name, entry):
        """What the model is for and its size. False when its file is gone."""
        from model_store import MODELS, gigabytes

        listed = listed_name(w.store, entry) if entry else name
        if entry:
            try:
                size = sum(f.stat().st_size for f in shards(entry["path"]))
            except OSError:
                return tr("파일을 찾을 수 없습니다. 파일을 옮겼다면 다시 불러오세요."), False
        else:
            size = sum(f["size"] for f in MODELS.get(listed, {}).get("files", ()))
        about = MODELS[listed]["about"] if listed in MODELS else tr("직접 추가한 모델")
        if entry and entry["kind"] == "gguf":
            backend, cache = gguf_options(catalog.root, entry)
            about = f"llama.cpp · {backend.upper()} · KV {CACHE_TYPES[cache]}"
        return about + (f" · {gigabytes(size)}" if size else ""), True

    def add_card(name, entry=None, problem="", tip=""):
        card, line = frame("settings", 13, 6, True)
        words = QVBoxLayout()
        words.setSpacing(4)
        # Long file names have no spaces, so let them wrap after "_" too.
        from model_store import title as full_name

        shown = name if entry else full_name(name)
        title = label(shown.replace("_", "_\u200b"), "cardtitle")
        title.setWordWrap(True)
        words.addWidget(title)
        text, usable = (problem, False) if problem else describe(name, entry)
        about = label(text)
        about.setWordWrap(True)
        about.setToolTip(tip or (entry["path"] if entry else ""))
        words.addWidget(about)
        line.addLayout(words, 1)
        chosen = [w.model.currentText(), w.artModel.currentText(), w.videos.model.currentText()]  # fmt: skip
        if name in in_use(w):
            line.addWidget(label(tr("사용 중"), "running"), 0, Qt.AlignVCenter)
        elif name in chosen and usable:
            line.addWidget(label(tr("선택됨"), "chosen"), 0, Qt.AlignVCenter)
        buttons = []
        if entry:
            drop = btn(tr("목록에서 빼기"), lambda: remove(entry), kind="tiny")
            drop.setToolTip(tr("파일은 지우지 않습니다."))
            buttons.append(drop)
        erase_button = btn(tr("삭제"), lambda: delete(entry or name), kind="danger")
        erase_button.setToolTip(tr("이 PC에서 모델 파일을 지웁니다."))
        buttons.append(erase_button)
        if usable:
            buttons.append(btn(tr("사용하기"), lambda: use(name), kind="soft"))
        for x in buttons:
            x.setAutoDefault(False)
            x.setAccessibleName(f"{name} · {x.text()}")
            line.addWidget(x)
        cards.addWidget(card)

    def reload_items():
        from model_store import MODELS

        bar = scroll.verticalScrollBar()
        at = bar.value()
        while cards.count():
            old = cards.takeAt(0).widget()
            if old:
                old.hide()
                old.deleteLater()
        added = list(catalog.items.values())
        chats = [(x,) for x in catalog.base]
        chats += [(e["name"], e) for e in added if e["kind"] != "image"]
        images = [(x,) for x in catalog.images]
        if catalog.krea_missing:
            images.append(
                (
                    KREA,
                    None,
                    tr("필요한 파일이 빠졌습니다. 이미지 탭에서 받아 주세요."),
                    "\n".join(catalog.krea_missing),
                )
            )
        images += [(e["name"], e) for e in added if e["kind"] == "image"]
        videos = [
            (x,)
            for x, info in MODELS.items()
            if info["kind"] == "video" and not w.store.missing(x)
        ]
        for title, models in (
            (tr("대화"), chats),
            (tr("이미지"), images),
            (tr("영상"), videos),
        ):
            if models:
                cards.addWidget(label(title, "section"))
            for model in models:
                add_card(*model)
        if not cards.count():
            empty = label(
                tr("대화, 이미지, 영상 탭에서 모델을 받거나 내 모델을 불러오세요.")
            )
            empty.setWordWrap(True)
            cards.addWidget(empty)
        cards.addStretch()
        QTimer.singleShot(0, scroll, lambda: bar.setValue(at))

    def remove(e):
        if w.busy or w.waiting or w.videos.process is not None:
            QMessageBox.information(
                dlg,
                tr("목록에서 빼기"),
                tr("지금 하는 작업이 끝난 뒤 뺄 수 있습니다."),
            )
            return
        if (
            QMessageBox.question(
                dlg,
                tr("목록에서 빼기"),
                tr("{0}을(를) 목록에서 뺄까요? 파일은 그대로 둡니다.", e["name"]),
            )
            != QMessageBox.Yes
        ):
            return
        if w.active == e["id"]:
            w.release()
        del catalog.items[e["id"]]
        catalog.save()
        catalog.fill(w)
        reload_items()

    def delete(target):
        added = isinstance(target, dict)
        if erase(w.store, dlg, "" if added else target, target if added else None):
            dlg.accept()

    def add():
        path, _ = QFileDialog.getOpenFileName(
            dlg, tr("모델 파일 선택"), "", tr("모델 (*.gguf *.strata *.safetensors)")
        )
        if not path:
            return
        try:
            e = inspect_model(Path(path), catalog.root)
            if any(
                Path(e["path"]) == Path(x["path"]) for x in catalog.items.values()
            ) or any(Path(e["path"]) == Path(x) for x in catalog.images.values()):
                raise ValueError(tr("이미 등록한 파일입니다."))
            form = QDialog(dlg)
            form.setWindowTitle(tr("내 모델 불러오기"))
            form.setMinimumWidth(455)
            layout = QFormLayout(form)
            layout.setContentsMargins(20, 20, 20, 20)
            layout.setSpacing(14)
            name = QLineEdit(e["name"])
            layout.addRow(tr("표시 이름"), name)
            engine = {
                "gguf": "llama.cpp",
                "image": "Krea 2 · Vulkan"
                if e.get("krea")
                else "Anima · Vulkan"
                if e.get("anima")
                else "SDXL · Vulkan",
                "strata": "Strata · Qwen4",
            }[e["kind"]]
            if e["kind"] == "gguf":
                backend, cache = gguf_options(catalog.root, e)
                engine += f" · {backend.upper()} · KV {CACHE_TYPES[cache]}"
            layout.addRow(tr("실행 엔진"), label(engine))
            layout.addRow(
                tr("파일 크기"),
                label(f"{Path(e['path']).stat().st_size / 1024**3:.2f} GiB"),
            )
            combo = Combo()
            if e["kind"] == "gguf":
                combo.addItems([str(x) for x in CONTEXTS])
                combo.setCurrentIndex(1)
                layout.addRow(tr("컨텍스트"), combo)
            elif e.get("krea"):
                layout.addRow(tr("생성 방식"), label("Krea 2  ·  8 steps"))
            elif e.get("anima"):
                combo.addItems(["Anima  ·  30 steps", "Anima Turbo  ·  10 steps"])
                combo.setCurrentIndex(int(e["fast"]))
                layout.addRow(tr("생성 방식"), combo)
            elif e["kind"] == "image":
                combo.addItems(["SDXL  ·  24 steps", "Turbo  ·  4 steps"])
                combo.setCurrentIndex(int(e["turbo"]))
                layout.addRow(tr("생성 방식"), combo)
            else:
                layout.addRow("PLE", label(Path(e["ple"]).name))
            layout.addRow(btn(tr("등록"), form.accept, kind="primary"))
            if not form.exec():
                return
            e["name"] = name.text().strip()
            if not e["name"] or e["name"] in set(catalog.base) | set(catalog.images) | {
                x["name"] for x in catalog.items.values()
            }:
                raise ValueError(tr("다른 표시 이름을 입력하세요."))
            if e["kind"] == "gguf":
                e["context"] = int(combo.currentText())
            if e.get("anima"):
                e["fast"] = bool(combo.currentIndex())
            elif e["kind"] == "image" and not e.get("krea"):
                e["turbo"] = bool(combo.currentIndex())
            catalog.items[e["id"]] = e
            catalog.save()
            catalog.fill(w)
            art = e["kind"] == "image"
            box=w.artModel if art else w.model
            if box.count()==1:
                w.mode(int(art))
                box.setCurrentText(e["name"])
            w.status.setText(tr("등록 완료 · 처음 요청할 때 모델을 불러옵니다."))
            dlg.accept()
        except Exception as ex:
            QMessageBox.warning(dlg, tr("등록 실패"), str(ex))

    def use(name):
        for index,box in enumerate((w.model,w.artModel,w.videos.model)):
            if box.findText(name)>=0:
                if index==2 and w.videos.process is not None:return
                box.setCurrentText(name)
                w.mode(index)
                dlg.accept()
                return
        QMessageBox.information(dlg,tr("모델 관리"),tr("필요한 파일을 먼저 받아 주세요."))

    return panel, reload_items, add
