"""User-selected model paths. Only local data files are accepted."""

import json, re, struct, time, uuid
from pathlib import Path
from compression import zstd
from lang import tr
from PySide6.QtWidgets import *
from PySide6.QtCore import Qt
from interface import Combo, btn, label


# Krea 2 needs all of these in Image/krea2.
KREA = "Krea 2"
KREA_FILES = {
    "model_path": "krea2_turbo-Q4_K_M.gguf",
    "text_path": "Qwen3VL-4B-Instruct-Q4_K_M.gguf",
    "vision_path": "mmproj-Qwen3VL-4B-Instruct-F16.gguf",
    "vae_path": "wan_2.1_vae.safetensors",
    "lora_path": "krea2_general_edit_v2_r64.safetensors",
}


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


def inspect_model(p, root):
    p = p.resolve(strict=True)
    ext = p.suffix.lower()
    record = {"path": str(p), "kind": "", "id": uuid.uuid4().hex}
    if ext == ".gguf":
        if re.search(r"(^mmproj|[-_]ple[-_]|projector|^adapter)", p.name, re.I):
            raise ValueError(tr("보조 파일 대신 텍스트 모델을 선택하세요."))
        p = gguf(p)
        if not (root / "llama/llama-server.exe").exists():
            raise ValueError(
                tr("llama.cpp 실행 엔진이 없습니다. 설치 안내를 확인하세요.")
            )
        record.update(kind="gguf", path=str(p), context=8192)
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
                tr("모델 받기에서 Compact 또는 Balanced를 먼저 받아 주세요.")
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
            if not krea and not required.issubset(tensors):
                raise ValueError(
                    tr(
                        "SDXL 전체 체크포인트나 Krea 2 모델을 선택하세요. LoRA, VAE 단독 파일은 지원하지 않습니다."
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
                    raise ValueError(tr("모델 받기에서 Krea 2를 먼저 받아 주세요."))
            record.update(kind="image", turbo=False, krea=True)
        else:
            record.update(kind="image", turbo="turbo" in p.name.lower())
    else:
        raise ValueError(
            tr("GGUF, .strata 또는 SDXL · Krea 2 .safetensors 파일을 선택하세요.")
        )
    record["name"] = p.stem
    return record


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
        self.base = {
            k: v
            for k, v in self.models.items()
            if (root / (v + ".json")).is_file()
            and (root / "control/strata.py").exists()
        }
        self.images = {
            k: str(root / "Image" / file)
            for k, file in [
                ("WAI Illustrious v17", "waiIllustriousSDXL_v170.safetensors"),
                ("SDXL Turbo", "sd_xl_turbo_1.0_fp16.safetensors"),
            ]
            if (root / "Image" / file).is_file()
        }
        krea = root / "Image/krea2"
        self.krea_missing = [f for f in KREA_FILES.values() if not (krea / f).is_file()]
        if not self.krea_missing:
            self.images[KREA] = str(krea / KREA_FILES["model_path"])
        elif len(self.krea_missing) == len(KREA_FILES):
            self.krea_missing = []  # Not set up at all, so there is nothing to report.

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

        old = w.model.currentText() or prefs().value("default_model", "Compact")
        image = w.artModel.currentText()
        w.model.clear()
        w.artModel.clear()
        for k, v in self.base.items():
            w.model.addItem(k, v)
        for k, v in self.images.items():
            w.artModel.addItem(
                k,
                {
                    "path": v,
                    "turbo": k == "SDXL Turbo",
                    "krea": k == KREA,
                    "name": k,
                },
            )
        for e in self.items.values():
            if e["kind"] == "image":
                w.artModel.addItem(e["name"], e)
            else:
                w.model.addItem(e["name"], e["id"])
        w.model.setCurrentText(old)
        w.artModel.setCurrentText(image)
        w.model.setPlaceholderText(tr("＋ 모델 추가"))
        w.artModel.setPlaceholderText(tr("＋ 모델 추가"))
        w.artOptions(w.artModel.currentIndex())
        w.model_info()

    def command(self, key):
        e = self.items.get(key)
        if e and not Path(e["path"]).is_file():
            raise FileNotFoundError(tr("모델 경로를 확인하세요. ") + e["path"])
        if e and e["kind"] == "gguf":
            return [
                str(self.root / "llama/llama-server.exe"),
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
            ], self.root / "llama"
        if e:
            cfg = profile(e, self.root, self.app)
        elif key in self.base.values():
            cfg = self.root / (key + ".json")
        else:
            raise ValueError(tr("로컬 언어 모델을 먼저 추가하세요."))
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


def manage(w):
    if w.busy:
        return
    catalog = w.catalog
    dlg = QDialog(w)
    dlg.setWindowTitle(tr("로컬 모델 관리"))
    dlg.resize(640, 465)
    v = QVBoxLayout(dlg)
    v.setContentsMargins(22, 22, 22, 22)
    v.setSpacing(12)
    v.addWidget(label(tr("내 모델"), "title"))
    v.addWidget(
        label(tr("GGUF 텍스트 모델  ·  Qwen4 .strata  ·  SDXL · Krea 2 .safetensors"))
    )
    items = QListWidget()
    v.addWidget(items)
    for name, key in catalog.base.items():
        detail = {
            "compact": "Strata Compact",
            "balanced": "Strata Balanced",
            "heretic": tr("Heretic v3 · 별도 UD-IQ4_XS GGUF"),
        }[key]
        items.addItem(name + "    /    " + detail + tr("    ·    기본"))
    for name in catalog.images:
        items.addItem(
            name
            + (
                tr("    /    말로 이미지 수정    ·    기본")
                if name == KREA
                else tr("    /    SDXL    ·    기본")
            )
        )
    if catalog.krea_missing:
        items.addItem(
            tr("{0} · 파일이 더 필요합니다: {1}", KREA, ", ".join(catalog.krea_missing))
        )
    for e in catalog.items.values():
        it = QListWidgetItem(e["name"] + "    /    " + e["kind"])
        it.setData(Qt.UserRole, e)
        it.setToolTip(e["path"])
        items.addItem(it)
    if items.count() == 0:
        items.addItem(tr("모델 받기로 내려받거나, 파일 추가로 가진 파일을 등록하세요."))
    v.addWidget(
        label(
            tr("원본 파일은 이동하거나 복사하지 않습니다. 신뢰하는 모델만 추가하세요.")
        )
    )
    controls = QHBoxLayout()
    v.addLayout(controls)

    def remove():
        item = items.currentItem()
        e = item.data(Qt.UserRole) if item else None
        if not e:
            return
        if (
            QMessageBox.question(
                dlg,
                tr("등록 해제"),
                e["name"] + tr(" 등록을 해제할까요? 원본은 유지됩니다."),
            )
            != QMessageBox.Yes
        ):
            return
        if w.active == e["id"]:
            w.release()
        del catalog.items[e["id"]]
        catalog.save()
        catalog.fill(w)
        items.takeItem(items.currentRow())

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
            form.setWindowTitle(tr("모델 추가"))
            form.setMinimumWidth(455)
            layout = QFormLayout(form)
            layout.setContentsMargins(20, 20, 20, 20)
            layout.setSpacing(14)
            name = QLineEdit(e["name"])
            layout.addRow(tr("표시 이름"), name)
            engine = {
                "gguf": "llama.cpp · Vulkan",
                "image": "Krea 2 · Vulkan" if e.get("krea") else "SDXL · Vulkan",
                "strata": "Strata · Qwen4",
            }[e["kind"]]
            layout.addRow(tr("실행 엔진"), label(engine))
            layout.addRow(
                tr("파일 크기"),
                label(f"{Path(e['path']).stat().st_size / 1024**3:.2f} GiB"),
            )
            combo = Combo()
            if e["kind"] == "gguf":
                combo.addItems(
                    ["4096", "8192", "16384", "32768", "65536", "131072", "262144"]
                )
                combo.setCurrentIndex(1)
                layout.addRow(tr("컨텍스트"), combo)
            elif e.get("krea"):
                layout.addRow(tr("생성 방식"), label("Krea 2  ·  8 steps"))
            elif e["kind"] == "image":
                combo.addItems(["SDXL  ·  24 steps", "Turbo  ·  4 steps"])
                combo.setCurrentIndex(int(e["turbo"]))
                layout.addRow(tr("생성 방식"), combo)
            else:
                layout.addRow("PLE", label(Path(e["ple"]).name))
            layout.addRow(btn(tr("등록하고 선택"), form.accept, kind="primary"))
            if not form.exec():
                return
            e["name"] = name.text().strip()
            if not e["name"] or e["name"] in set(catalog.base) | set(catalog.images) | {
                x["name"] for x in catalog.items.values()
            }:
                raise ValueError(tr("다른 표시 이름을 입력하세요."))
            if e["kind"] == "gguf":
                e["context"] = int(combo.currentText())
            if e["kind"] == "image" and not e.get("krea"):
                e["turbo"] = bool(combo.currentIndex())
            catalog.items[e["id"]] = e
            catalog.save()
            catalog.fill(w)
            art = e["kind"] == "image"
            w.mode(int(art))
            (w.artModel if art else w.model).setCurrentText(e["name"])
            w.status.setText(tr("등록 완료 · 처음 요청할 때 모델을 불러옵니다."))
            dlg.accept()
        except Exception as ex:
            QMessageBox.warning(dlg, tr("등록 실패"), str(ex))

    def download():
        dlg.accept()
        w.store.show()

    controls.addWidget(btn(tr("등록 해제"), remove))
    controls.addStretch()
    controls.addWidget(btn(tr("모델 받기"), download, "arrow", "soft"))
    controls.addWidget(btn(tr("파일 추가"), add, "plus", "primary", "#281809"))
    dlg.exec()
