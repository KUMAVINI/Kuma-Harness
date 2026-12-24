"""Advanced Image Studio options: sampling, LoRA, masks, highres fix and upscaling."""

import json
import os
import re
import shutil
import struct
import subprocess as sp
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QVBoxLayout,
)

import pid_image
from image_tools import UPSCALERS
from interface import Combo, btn, frame, label
from lang import tr

SAMPLERS = (
    "euler", "euler_a", "heun", "dpm2", "dpm++2s_a", "dpm++2m", "dpm++2mv2",
    "lcm", "ddim_trailing", "res_multistep", "er_sde",
)  # fmt: skip
SCHEDULERS = (
    "discrete", "karras", "exponential", "ays", "sgm_uniform", "simple", "beta",
)  # fmt: skip
UPSCALE_STORE = "Real-ESRGAN"
MAX_PIXELS = 40_000_000
LORA_ROWS = 3


def lora_family(path):
    """Tell which models a LoRA is for from its tensor names, or "" if unclear."""
    try:
        with open(path, "rb") as f:
            n = struct.unpack("<Q", f.read(8))[0]
            if not 2 <= n <= 32 * 1024 * 1024:
                return None
            names = [k for k in json.loads(f.read(n)) if k != "__metadata__"]
    except (OSError, ValueError, struct.error):
        return None
    # ".diff" only at the end: whole models have "model.diffusion_model." names.
    if not any(re.search(r"lora|lokr|hada|\.diff(_b)?$", k, re.I) for k in names):
        return None  # Not a LoRA at all.
    text = "\n".join(names)
    if re.search(r"\bllm_adapter|blocks[._]\d+[._](cross|self)_attn[._]q_proj", text):
        return "anima"
    if re.search(r"txtfusion|text_fusion|\bblocks[._]\d+[._](attn|mlp)[._]", text):
        return "krea"
    if re.search(
        r"lora_te2_|text_encoder_2|input_blocks_[78]_|down_blocks[._]2[._]", text
    ):
        return "sdxl"
    return ""


def set_option(args, name, value):
    """Replace an option already on the command line, or add it."""
    if name in args:
        args[args.index(name) + 1] = str(value)
    else:
        args += [name, str(value)]


class MaskCanvas(QLabel):
    """Paint over the part of an image that should be drawn again."""

    def __init__(self, image, mask=None):
        super().__init__()
        self.image = image
        self.scale = min(1.0, 900 / image.width(), 620 / image.height())
        size = image.size() * self.scale
        self.setFixedSize(size)
        self.view = QPixmap.fromImage(
            image.scaled(size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        )
        self.mask = QImage(image.size(), QImage.Format_ARGB32)
        self.mask.fill(Qt.transparent)
        if mask is not None:
            self.mask = mask.copy()
        self.brush = 60
        self.erase = False
        self.last = None
        self.setCursor(Qt.CrossCursor)

    def paintEvent(self, _):
        p = QPainter(self)
        p.drawPixmap(0, 0, self.view)
        p.setOpacity(0.55)
        p.drawImage(self.rect(), self.mask)

    def mousePressEvent(self, e):
        self.last = None
        self.stroke(e)

    def mouseMoveEvent(self, e):
        self.stroke(e)

    def stroke(self, e):
        erase = self.erase or bool(e.buttons() & Qt.RightButton)
        at = QPointF(e.position() / self.scale)
        p = QPainter(self.mask)
        p.setRenderHint(QPainter.Antialiasing)
        if erase:
            p.setCompositionMode(QPainter.CompositionMode_Clear)
        pen = QPen(QColor("#ff8a3d"), self.brush / self.scale)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        if self.last is None:
            p.drawPoint(at)
        else:
            p.drawLine(self.last, at)
        p.end()
        self.last = at
        self.update()

    def clear(self):
        self.mask.fill(Qt.transparent)
        self.update()


def painted(mask):
    """Whether anything was painted, judged on a small copy."""
    small = mask.scaled(64, 64, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return any(
        small.pixelColor(x, y).alpha() > 4
        for x in range(small.width())
        for y in range(small.height())
    )


def black_and_white(mask, width, height):
    """The engine's mask: white is drawn again. Framed the same way as the source."""
    img = mask.scaled(
        width, height, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation
    )
    img = img.copy(
        (img.width() - width) // 2, (img.height() - height) // 2, width, height
    )
    shape = QImage(width, height, QImage.Format_ARGB32)
    shape.fill(Qt.white)
    p = QPainter(shape)
    p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
    p.drawImage(0, 0, img)
    p.end()
    out = QImage(width, height, QImage.Format_RGB32)
    out.fill(Qt.black)
    p = QPainter(out)
    p.drawImage(0, 0, shape)
    p.end()
    return out


class Extras:
    """The panel under the basic settings, and what it adds to a run."""

    def __init__(self, window, root):
        self.w = window
        self.loras = root / "Image/loras"
        self.upscalers = root / "Image/upscalers"
        self.engine = root / "Image/sd-cli.exe"
        self.mask = None
        self.upscaleKind = ""  # "" picks by the model that drew the image.
        self.panel, v = frame("", 0, 7)
        self.toggle = btn(tr("고급 설정  ▸"), self.fold, kind="soft")
        v.addWidget(self.toggle)
        self.body, b = frame("", 0, 7)
        v.addWidget(self.body)
        self.body.hide()

        self.steps = QSpinBox()
        self.steps.setRange(0, 100)
        self.cfg = QDoubleSpinBox()
        self.cfg.setRange(0, 20)
        self.cfg.setSingleStep(0.5)
        self.cfg.setDecimals(1)
        self.count = QSpinBox()
        self.count.setRange(1, 4)
        for x in (self.steps, self.cfg, self.count):
            x.setButtonSymbols(QAbstractSpinBox.NoButtons)
        for x in (self.steps, self.cfg):
            x.setSpecialValueText(tr("자동"))
        self.cfg.setToolTip(
            tr("높이면 설명을 더 엄격하게 따르고, 낮추면 자유롭습니다.")
        )
        self.sampler = self.choice(SAMPLERS)
        self.scheduler = self.choice(SCHEDULERS)
        self.stepsRow = self.pair(b, (tr("스텝"), self.steps), ("CFG", self.cfg))
        self.samplerRow = self.pair(
            b, (tr("샘플러"), self.sampler), (tr("스케줄러"), self.scheduler)
        )
        self.countRow = self.pair(b, (tr("만들 장수"), self.count))

        self.loraBox, lb = frame("", 0, 5)
        head = QHBoxLayout()
        head.addWidget(label("LoRA"), 1)
        head.addWidget(btn(tr("추가"), self.add_lora, "plus", "tiny"))
        library = btn(tr("저장소"), self.open_library, "folder", "tiny")
        library.setToolTip(tr("가진 LoRA를 미리보기, 트리거 단어, 메모와 함께 보고 관리합니다."))
        head.addWidget(library)
        lb.addLayout(head)
        self.loraRows = []
        for _ in range(LORA_ROWS):
            row = QHBoxLayout()
            pick, weight = self.choice(()), QDoubleSpinBox()
            weight.setRange(-2, 2)
            weight.setSingleStep(0.1)
            weight.setDecimals(2)
            weight.setValue(0.8)
            weight.setFixedWidth(62)
            weight.setButtonSymbols(QAbstractSpinBox.NoButtons)
            weight.setToolTip(tr("LoRA 강도"))
            row.addWidget(pick, 1)
            row.addWidget(weight)
            lb.addLayout(row)
            pick.currentIndexChanged.connect(lambda _: self.show_loras())
            pick.activated.connect(lambda at, p=pick: self.default_weight(p, p.itemData(at)))
            self.loraRows.append((pick, weight))
        b.addWidget(self.loraBox)

        self.hires = Combo()
        self.upscale = Combo()
        for x, rows in (
            (self.hires, (1.25, 1.5, 2.0)),
            (self.upscale, (2, 4)),
        ):
            x.addItem(tr("끔"), 0)
            for n in rows:
                x.addItem(tr("{0}배", f"{n:g}"), n)
        self.hires.setToolTip(
            tr("크게 다시 그리며 세부를 살립니다. 시간과 VRAM을 더 씁니다.")
        )
        self.upscale.setToolTip(
            tr("선택한 확대 모델로 이미지를 키웁니다. 원본도 남습니다.")
        )
        self.sizeRow = self.pair(
            b, (tr("고해상도 보정"), self.hires), (tr("완성 후 확대"), self.upscale)
        )
        self.enlarge = btn(
            tr("보이는 이미지 2배 확대"), self.enlarge_shown, "image", "soft"
        )
        b.addWidget(self.enlarge)

        self.maskBox, mb = frame("", 0, 4)
        row = QHBoxLayout()
        self.maskButton = btn(tr("바꿀 부분 칠하기"), self.paint, "image", "soft")
        row.addWidget(self.maskButton, 1)
        self.dropMask = btn("×", self.clear_mask, kind="tiny")
        self.dropMask.setToolTip(tr("칠한 영역 지우기"))
        row.addWidget(self.dropMask)
        mb.addLayout(row)
        self.upscale.activated.connect(
            lambda _: self.upscale.currentData() and self.need_upscaler()
        )
        self.show_mask()

    def choice(self, values):
        box = Combo()
        box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        box.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        box.addItem(tr("자동") if values else tr("없음"), "")
        for x in values:
            box.addItem(x, x)
        return box

    def pair(self, parent, *fields):
        row, h = frame("", 0, 7, True)
        for text, widget in fields:
            cell, v = frame("", 0, 3)
            v.addWidget(label(text))
            v.addWidget(widget)
            h.addWidget(cell, 1)
        parent.addWidget(row)
        return row

    def fold(self):
        self.body.setVisible(self.body.isHidden())
        self.toggle.setText(
            tr("고급 설정  ▸") if self.body.isHidden() else tr("고급 설정  ▾")
        )

    # Which options apply to the model and task that are selected.

    def family(self, entry=None):
        entry = entry or self.w.artModel.currentData() or {}
        for name in ("krea", "anima", "turbo"):
            if entry.get(name):
                return name
        return "sdxl"

    def guided(self):
        """Models made for few steps ignore CFG and the negative prompt."""
        entry = self.w.artModel.currentData() or {}
        return self.family() in ("sdxl", "anima") and not entry.get("fast")

    def instructing(self):
        """Krea edits run their own script, which takes none of these options."""
        return self.family() == "krea" and self.w.editing_image()

    def refresh(self):
        family, plain = self.family(), not self.instructing()
        for row in (self.stepsRow, self.samplerRow, self.countRow, self.loraBox):
            row.setVisible(plain)
        self.hires.setEnabled(plain)
        self.cfg.setEnabled(self.guided())
        self.maskBox.setVisible(family in ("sdxl", "anima") and self.w.editing_image())
        self.show_mask()
        self.list_loras()

    # LoRA

    def usable_loras(self, entry=None):
        """Names of the LoRAs that fit the model (the selected one by default)."""
        family = self.family(entry)
        wanted = family if family != "turbo" else "sdxl"
        files = sorted(self.loras.glob("*.safetensors")) if self.loras.is_dir() else []
        return [f.stem for f in files if lora_family(f) in (wanted, "") and self.plain(f.stem)]

    def set_loras(self, pairs):
        """Put these (name, strength) pairs in the rows, the rest empty."""
        pairs = list(pairs)[: len(self.loraRows)]
        for i, (pick, weight) in enumerate(self.loraRows):
            name, value = pairs[i] if i < len(pairs) else ("", 0.8)
            pick.blockSignals(True)
            pick.setCurrentIndex(max(0, pick.findData(name)))
            pick.blockSignals(False)
            weight.setValue(value)
        self.show_loras()

    def list_loras(self):
        usable = self.usable_loras()
        for pick, _ in self.loraRows:
            kept = pick.currentData()
            pick.blockSignals(True)
            pick.clear()
            pick.addItem(tr("없음"), "")
            for name in usable:
                pick.addItem(name, name)
            pick.setCurrentIndex(max(0, pick.findData(kept)))
            pick.blockSignals(False)
        self.show_loras()

    @staticmethod
    def plain(name):
        """Names go into the prompt as <lora:name:weight>."""
        return not re.search(r"[<>:]", name)

    def show_loras(self):
        """Close up the rows: no gaps, no LoRA twice. Then one empty row after them."""
        chosen, seen = [], set()
        for pick, weight in self.loraRows:
            name = pick.currentData()
            if name and name not in seen:
                seen.add(name)
                chosen.append((name, weight.value()))
        for i, (pick, weight) in enumerate(self.loraRows):
            name, value = chosen[i] if i < len(chosen) else ("", 0.8)
            if pick.currentData() != name:
                pick.blockSignals(True)
                pick.setCurrentIndex(max(0, pick.findData(name)))
                pick.blockSignals(False)
                weight.setValue(value)
        ahead = True
        for pick, weight in self.loraRows:
            pick.setVisible(ahead)
            weight.setVisible(ahead and bool(pick.currentData()))
            ahead = ahead and bool(pick.currentData())

    def open_library(self):
        from lora_library import open_library

        open_library(self.w)

    def default_weight(self, pick, name):
        """A LoRA picked by hand starts at the strength kept in the library.

        Not when it was already in another row: that row keeps its strength."""
        row = next((r for r in self.loraRows if r[0] is pick), None)
        if row and name and pick.currentData() == name:
            from lora_library import Library

            row[1].setValue(Library(self.loras).note(name)["weight"])

    def add_lora(self):
        path, _ = QFileDialog.getOpenFileName(
            self.w, tr("LoRA 파일 선택"), "", "LoRA (*.safetensors)"
        )
        if path:
            self.take_lora(Path(path))

    def take_lora(self, path):
        family = lora_family(path)
        if family is None:
            self.w.status.setText(tr("LoRA 파일이 아닙니다."))
            return False
        target = self.loras / path.name
        if not target.exists():
            try:
                self.loras.mkdir(parents=True, exist_ok=True)
                try:
                    os.link(path, target)  # No second copy on the same drive.
                except OSError:
                    shutil.copyfile(path, target)
            except OSError as e:
                self.w.status.setText(str(e))
                return False
        self.list_loras()
        for pick, _ in self.loraRows:
            at = pick.findData(target.stem)
            if at < 0:
                self.w.status.setText(
                    tr(
                        "추가했습니다. 이 LoRA는 다른 종류의 이미지 모델에서 쓸 수 있습니다."
                    )
                )
                return True
            if pick.currentIndex() == at:
                break
            if not pick.currentData():
                pick.setCurrentIndex(at)
                break
        self.w.status.setText(tr("LoRA를 추가했습니다 · {0}", target.stem))
        return True

    # Masks

    def show_mask(self):
        self.maskButton.setText(
            tr("칠한 부분만 수정 ✓")
            if self.mask is not None
            else tr("바꿀 부분 칠하기")
        )
        self.dropMask.setVisible(self.mask is not None)

    def clear_mask(self):
        self.mask = None
        self.show_mask()

    def paint(self):
        if self.w.base is None:
            return
        dlg = QDialog(self.w)
        dlg.setWindowTitle(tr("바꿀 부분 칠하기"))
        v = QVBoxLayout(dlg)
        v.setContentsMargins(18, 16, 18, 16)
        v.addWidget(
            label(
                tr(
                    "다시 그릴 곳을 칠하세요. 오른쪽 버튼으로 지웁니다. 나머지는 그대로 둡니다."
                )
            )
        )
        canvas = MaskCanvas(self.w.base, self.mask)
        v.addWidget(canvas, 0, Qt.AlignCenter)
        row = QHBoxLayout()
        row.addWidget(label(tr("붓 크기")))
        size = QSlider(Qt.Horizontal)
        size.setRange(8, 200)
        size.setValue(canvas.brush)
        size.valueChanged.connect(lambda n: setattr(canvas, "brush", n))
        row.addWidget(size, 1)
        row.addWidget(btn(tr("모두 지우기"), canvas.clear))
        row.addWidget(btn(tr("취소"), dlg.reject))
        row.addWidget(btn(tr("적용"), dlg.accept, kind="primary"))
        v.addLayout(row)
        if dlg.exec():
            self.mask = canvas.mask if painted(canvas.mask) else None
            self.show_mask()
        dlg.deleteLater()

    # Running

    def upscaler(self, entry, kind=None):
        if kind is None:
            kind = self.upscaleKind
        if kind == "pid":
            return self.upscalers.parent / "PiD" / pid_image.WEIGHTS
        kind = kind or (
            "anime" if self.family(entry) in ("sdxl", "anima") else "photo"
        )
        return self.upscalers / UPSCALERS[kind]

    def upscale_menu(self, button):
        """Upscale the image on screen, or one from the PC, 2 or 4 times."""
        from PySide6.QtGui import QAction, QActionGroup
        from PySide6.QtWidgets import QMenu

        menu = QMenu(button)
        path = self.w.lastimg or self.w.preview
        shown = bool(path and Path(path).is_file())
        for n in (2, 4):
            act = menu.addAction(tr("보이는 이미지 {0}배로", n))
            act.setEnabled(shown)
            act.triggered.connect(lambda _=False, n=n: self.enlarge_shown(n))
        other = menu.addMenu(tr("PC의 이미지 키우기"))
        for n in (2, 4):
            other.addAction(tr("{0}배로…", n)).triggered.connect(
                lambda _=False, n=n: self.enlarge_picked(n)
            )
        menu.addSeparator()
        kinds = menu.addMenu(tr("확대 모델"))
        group = QActionGroup(kinds)
        for kind, text in (
            ("", tr("자동 (만든 모델에 맞춤)")),
            ("photo", tr("사진용")),
            ("anime", tr("그림 · 애니용")),
            ("pid", pid_image.LABEL),
        ):
            act = QAction(text, kinds, checkable=True)
            act.setChecked(self.upscaleKind == kind)
            act.triggered.connect(lambda _=False, k=kind: setattr(self, "upscaleKind", k))
            group.addAction(act)
            kinds.addAction(act)
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(button.mapToGlobal(button.rect().bottomLeft()))
        return menu

    def enlarge_picked(self, factor):
        path, _ = QFileDialog.getOpenFileName(
            self.w,
            tr("키울 이미지 선택"),
            "",
            tr("이미지 (*.png *.jpg *.jpeg *.webp *.bmp)"),
        )
        if path:
            self.enlarge_shown(factor, Path(path))

    def need_upscaler(self, kind=None):
        """Offer the download if an upscaler is missing. True if ready."""
        if (self.upscaleKind if kind is None else kind) == "pid":
            try:
                pid_image.command(self.upscalers.parent / "PiD", ".", ".", 2)
                return True
            except RuntimeError as error:
                self.w.status.setText(str(error))
                self.upscale.setCurrentIndex(0)
                return False
        if all((self.upscalers / f).is_file() for f in UPSCALERS.values()):
            return True
        self.upscale.setCurrentIndex(0)
        if (
            QMessageBox.question(
                self.w,
                tr("확대 모델 받기"),
                tr(
                    "이미지 확대에는 Real-ESRGAN 모델(85 MB)이 필요합니다. 지금 받을까요?"
                ),
            )
            == QMessageBox.Yes
        ):
            self.w.store.start(UPSCALE_STORE)
            self.w.status.setText(
                tr("확대 모델을 받는 중입니다. 끝나면 다시 선택하세요.")
            )
        return False

    def snapshot(self, entry):
        """Read the panel on the interface thread, before the work starts."""
        plain = not self.instructing()
        job = dict(entry=entry, upscale=self.upscale.currentData(), upscale_kind=self.upscaleKind, count=1)
        if job["upscale"] and not self.upscaler(entry).is_file():
            job["upscale"] = 0
        if not plain:
            return job
        job.update(
            count=self.count.value(),
            steps=self.steps.value(),
            cfg=self.cfg.value() if self.guided() else 0,
            sampler=self.sampler.currentData(),
            scheduler=self.scheduler.currentData(),
            hires=self.hires.currentData(),
            loras=[
                [pick.currentData(), round(weight.value(), 2)]
                for pick, weight in self.loraRows
                if pick.currentData()
            ],
            mask=self.mask
            if self.family() in ("sdxl", "anima") and self.w.editing_image()
            else None,
        )
        return job

    def apply(self, args, job, size, mask_file):
        """Add the chosen options to an sd-cli command line."""
        if "dgl" in args:
            return args
        args = list(args)
        for option, key in (
            ("--steps", "steps"),
            ("--cfg-scale", "cfg"),
            ("--sampling-method", "sampler"),
            ("--scheduler", "scheduler"),
        ):
            if job.get(key):
                set_option(args, option, job[key])
        if job.get("count", 1) > 1:
            args += ["-b", str(job["count"])]
        if job.get("hires"):
            args += ["--hires", "--hires-scale", str(job["hires"])]
            args += ["--hires-denoising-strength", "0.4"]
        if job.get("loras"):
            args += ["--lora-model-dir", str(self.loras)]
            tags = "".join(f" <lora:{name}:{weight}>" for name, weight in job["loras"])
            args[args.index("-p") + 1] += tags
        if job.get("mask") is not None:
            mask = black_and_white(job["mask"], *map(int, size))
            if not mask.save(str(mask_file), "PNG"):
                raise OSError(tr("칠한 영역을 준비하지 못했습니다."))
            args += ["--mask", str(mask_file)]
        return args

    @staticmethod
    def collect(out, seed, job):
        """Give a batch the usual file names. Returns (file, seed) pairs."""
        if job.get("count", 1) < 2:
            return [(out, seed)] if out.is_file() else []
        found = []
        for i in range(job["count"]):
            made = out.with_name(f"{out.stem}_{i}.png")
            if not made.is_file():
                continue
            name = f"{out.stem.rsplit('-', 1)[0]}-{seed + i}.png"
            found.append((made.replace(out.with_name(name)), seed + i))
        return found

    @staticmethod
    def describe(out, job):
        """Keep the options next to the image, so they can be loaded again."""
        keys = ("steps", "cfg", "sampler", "scheduler", "hires", "loras")
        data = {k: job[k] for k in keys if job.get(k)}
        if job.get("mask") is not None:
            data["masked"] = True
        if data:
            out.with_suffix(".more").write_text(
                json.dumps(data, ensure_ascii=False), "utf8"
            )

    def restore(self, image):
        """Load the options saved with an image. Returns a problem, if any."""
        data = {}
        try:
            data = json.loads(image.with_suffix(".more").read_text("utf8"))
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            return tr("고급 설정을 읽지 못했습니다.")
        if not isinstance(data, dict):
            data = {}
        missing = []
        try:
            self.steps.setValue(int(data.get("steps", 0)))
            self.cfg.setValue(float(data.get("cfg", 0)))
            self.count.setValue(1)
            for box, key in ((self.sampler, "sampler"), (self.scheduler, "scheduler")):
                box.setCurrentIndex(max(0, box.findData(data.get(key, ""))))
            self.hires.setCurrentIndex(
                max(0, self.hires.findData(data.get("hires", 0)))
            )
            self.upscale.setCurrentIndex(0)
            loras = list(data.get("loras", []))[:LORA_ROWS]
            for i, (pick, weight) in enumerate(self.loraRows):
                name, value = loras[i] if i < len(loras) else ("", 0.8)
                at = pick.findData(name)
                if at < 0:
                    missing.append(str(name))
                pick.blockSignals(True)  # All rows first, then close them up.
                pick.setCurrentIndex(max(0, at))
                pick.blockSignals(False)
                weight.setValue(float(value))
            self.show_loras()
        except (TypeError, ValueError):
            return tr("고급 설정을 읽지 못했습니다.")
        if data and self.body.isHidden():
            self.fold()
        if missing:
            return tr("{0} · 파일이 더 필요합니다: {1}", "LoRA", ", ".join(missing))
        if data.get("masked"):
            return tr("설정을 불러왔습니다. 칠한 영역은 저장되지 않으니 다시 칠하세요.")
        return ""

    def enlarge_file(self, source, factor, model, folder=None):
        """Upscale with the engine's own mode and keep the original.

        With a folder, the result goes there under a name not yet used."""
        img = QImage(str(source))
        if img.isNull():
            raise RuntimeError(tr("이미지 파일을 열 수 없습니다."))
        width, height = img.width() * factor, img.height() * factor
        pid = model.name == pid_image.WEIGHTS
        if (width * height if pid else img.width() * img.height() * 16) > MAX_PIXELS:
            raise RuntimeError(tr("이미지가 너무 커서 확대할 수 없습니다."))
        out = source.with_name(f"{source.stem}-x{factor}.png")
        if pid or (folder is not None and Path(folder) != source.parent):
            out = Path(folder or source.parent) / out.name
            n = 1
            while out.exists():
                out = out.with_name(f"{source.stem}-x{factor}-{n}.png")
                n += 1
        w = self.w
        if pid:
            cmd = pid_image.command(model.parent, source, out, factor)
            w.free_gpu()
        else:
            cmd = [str(self.engine), "-M", "upscale", "--upscale-model", str(model),
                   "-i", str(source), "-o", str(out)]
        w.bus.event.emit("stage", getattr(w, "stepMark", "") + (pid_image.LABEL if pid else tr("이미지 확대")))
        with open(w.errorLog, "ab") as log:
            w.task = sp.Popen(
                cmd,
                cwd=self.engine.parent,
                stdout=log,
                stderr=sp.STDOUT,
                creationflags=sp.CREATE_NO_WINDOW,
            )
            while w.task.poll() is None:
                if w.cancel.wait(0.35):
                    studio = sys.modules[type(w).__module__]

                    studio.stop(w.task)
                    w.check()
        w.check()
        if w.task.returncode or not out.is_file():
            raise RuntimeError(
                tr("이미지를 확대하지 못했습니다. 로그에서 원인을 확인하세요.")
            )
        big = QImage(str(out))
        if pid and (big.width(), big.height()) != (width, height):
            raise RuntimeError(tr("NVIDIA PiD 출력 크기가 잘못되었습니다."))
        if big.width() != width:  # The models always enlarge four times.
            big = big.scaled(
                width, height, Qt.IgnoreAspectRatio, Qt.SmoothTransformation
            )
            if not big.save(str(out), "PNG"):
                raise OSError(tr("이미지를 저장하지 못했습니다."))
        for suffix in (".txt", ".model", ".more", ".edit"):
            if source.with_suffix(suffix).is_file():
                shutil.copyfile(source.with_suffix(suffix), out.with_suffix(suffix))
        if not out.with_suffix(".txt").exists():  # The recent list wants one.
            out.with_suffix(".txt").write_text("", "utf8")
        return out

    def enlarge_shown(self, factor=2, path=None):
        """Upscale the image on screen, or a picked one, without making a new one."""
        w = self.w
        outside = path is not None
        path = path or w.lastimg or w.preview
        if w.busy:
            w.status.setText(tr("지금 하는 작업이 끝난 뒤 다시 눌러 주세요."))
            return
        if not path or not Path(path).is_file():
            w.status.setText(tr("먼저 이미지를 만들거나 최근 이미지에서 선택하세요."))
            return
        if not self.need_upscaler():
            return
        path = Path(path)
        try:
            name = path.with_suffix(".model").read_text("utf8")
        except OSError:
            name = ""
        at = w.artModel.findText(name)
        entry = w.artModel.itemData(at) if at >= 0 else {"krea": True}
        model = self.upscaler(entry)
        studio = sys.modules[type(w).__module__]

        w.errorLog = studio.APP / "image.log"
        w.errorLog.write_bytes(b"")
        w.pending = (None, None, False, "", 1)
        w.soft = False
        w.logButton.hide()
        w.cancel.clear()
        w.lock(True)

        def work():
            try:
                w.bus.event.emit("stage", tr("GPU 정리 · 이미지 모델 준비"))
                studio.stop(w.server)
                w.server = None
                w.active = ""
                made = self.enlarge_file(
                    path, factor, model, studio.OUT if outside else None
                )
                w.bus.event.emit("image", str(made))
            except InterruptedError:
                w.bus.event.emit("error", tr("중지됨"))
            except Exception as e:
                w.bus.event.emit("error", str(e)[:200])

        w.job = threading.Thread(target=work, daemon=True)
        w.job.start()
