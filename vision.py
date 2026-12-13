"""Qwen4 visual attachments. Retain encoded images only until the request ends."""

import base64, json
from pathlib import Path
from lang import tr
from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QImageReader, QPixmap, QImage, QPainter
from PySide6.QtWidgets import QPlainTextEdit, QFileDialog
from interface import btn, label, frame


def visual_profile(cfg, root, app, key):
    data = json.loads(cfg.read_text("utf-8-sig"))
    args = data["args"]
    if "--vision" in args:
        return cfg
    if "--native" in args:
        reader = root / "strata-vision.exe"
        proj = root / "mmproj-Qwen4-35B-A3B-Vision.gguf"
        if not reader.exists() or not proj.exists():
            raise ValueError(
                tr("GGUF용 strata-vision.exe와 Qwen4 mmproj 파일이 필요합니다.")
            )
        data["vision"] = dict(
            exe=str(reader),
            model=args[args.index("--native") + 1],
            mmproj=str(proj),
            gpu=False,
            max_tokens=2048,
        )
        args.append("--vision")
    else:
        vision = root / "Qwen4-35B-A3B-Vision.strata"
        if not vision.exists():
            raise ValueError(
                tr("런타임 폴더에 Qwen4-35B-A3B-Vision.strata가 필요합니다.")
            )
        args.extend(["--vision", str(vision), "--vision-device", "cpu"])
    options = root / "vision-options.json"
    if options.is_file() and "--model" in args and "--ram-reserve-mib" in args:
        reserve = (
            json.loads(options.read_text("utf-8-sig"))
            .get(key, {})
            .get("ram_reserve_mib")
        )
        if isinstance(reserve, int) and reserve > 0:
            args[args.index("--ram-reserve-mib") + 1] = str(reserve)
    if "--native" in args and options.is_file():
        settings = json.loads(options.read_text("utf-8-sig")).get(key, {})
        for flag, name in (
            ("--vram-reserve-mib", "vram_reserve_mib"),
            ("--prefill", "prefill"),
        ):
            if (
                flag in args
                and isinstance(settings.get(name), int)
                and settings[name] > 0
            ):
                args[args.index(flag) + 1] = str(settings[name])
    dst = app / ("vision-" + key + ".json")
    dst.write_text(json.dumps(data, ensure_ascii=False), "utf8")
    return dst


def parts(text, images):
    if not images:
        return text
    return [
        {
            "type": "image_url",
            "image_url": {
                "url": "data:image/png;base64," + base64.b64encode(raw).decode("ascii")
            },
        }
        for raw in images
    ] + [{"type": "text", "text": text}]


def read_image(source, limit):
    """Load a file or clipboard image as opaque RGB, no side longer than limit."""
    if isinstance(source, (QImage, QPixmap)):
        img = source.toImage() if isinstance(source, QPixmap) else source
    else:
        path = Path(source)
        if (
            path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
            or not path.is_file()
        ):
            raise ValueError(tr("PNG, JPG, BMP, WebP 파일을 선택하세요."))
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        dims = reader.size()
        if not dims.isValid() or dims.width() * dims.height() > 50000000:
            raise ValueError(tr("이미지 크기나 형식을 확인하세요."))
        img = reader.read()
    if img.isNull():
        raise ValueError(tr("이미지 파일을 열 수 없습니다."))
    if max(img.width(), img.height()) > limit:
        img = img.scaled(limit, limit, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    clean = QImage(img.size(), QImage.Format_RGB32)
    clean.fill(Qt.white)
    painter = QPainter(clean)
    painter.drawImage(clean.rect(), img)
    painter.end()
    return clean


class VisionInput(QPlainTextEdit):
    def __init__(self, window):
        super().__init__()
        self.w = window
        self.images = []
        self.tray, self.row = frame("", 0, 6, True)
        self.tray.hide()
        self.attach = btn(tr(" 이미지"), self.choose, "image", "soft")
        self.attach.setToolTip(tr("이미지 첨부 · Ctrl+V 또는 파일을 입력창에 놓으세요"))
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)

    def supported(self):
        key = self.w.model.currentData()
        return bool(
            key
            and (
                key in self.w.catalog.base.values()
                or self.w.catalog.items.get(key, {}).get("kind") == "strata"
            )
        )

    def allowed(self):
        if self.w.busy or self.w.pages.currentIndex():
            return False
        if not self.supported():
            self.w.status.setText(
                tr("이미지 입력은 Vision이 설치된 Qwen4 Strata 모델을 선택하세요.")
            )
            return False
        return True

    def choose(self):
        if not self.allowed():
            return
        paths, _ = QFileDialog.getOpenFileNames(
            self.w,
            tr("이미지 첨부"),
            "",
            tr("이미지 (*.png *.jpg *.jpeg *.webp *.bmp)"),
        )
        for p in paths:
            if not self.add(p):
                break
        self.setFocus()

    def add(self, source):
        if self.w.pages.currentIndex():
            self.w.set_base(source)
            return False  # One source image per edit; ignore the rest of a drop.
        if not self.allowed():
            return False
        try:
            if len(self.images) >= 4:
                raise ValueError(tr("한 번에 최대 4장까지 첨부할 수 있습니다."))
            clean = read_image(source, 1280)
            buffer = QBuffer()
            buffer.open(QIODevice.WriteOnly)
            if not clean.save(buffer, "PNG"):
                raise ValueError(tr("이미지 변환 실패"))
            self.images.append(bytes(buffer.data()))
            self.refresh()
            self.w.status.setText(
                tr("이미지 {0}장 첨부 · 이번 질문에만 전송", len(self.images))
            )
            return True
        except (ValueError, OSError) as ex:
            self.w.status.setText(str(ex))
            return False

    def remove(self, index):
        self.images.pop(index)
        self.refresh()
        self.w.status.setText(
            tr("이미지 {0}장 첨부", len(self.images))
            if self.images
            else tr("이미지 첨부 해제")
        )

    def clear_images(self):
        self.images.clear()
        self.refresh()

    def refresh(self):
        while self.row.count():
            item = self.row.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        for i, raw in enumerate(self.images):
            img = QPixmap()
            img.loadFromData(raw)
            thumbnail = label("")
            thumbnail.setPixmap(
                img.scaled(66, 50, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            )
            thumbnail.setToolTip(f"{img.width()} × {img.height()}")
            self.row.addWidget(thumbnail)
            x = btn("×", lambda i=i: self.remove(i), kind="tiny")
            x.setToolTip(tr("첨부 해제"))
            self.row.addWidget(x)
        self.row.addStretch()
        self.tray.setVisible(bool(self.images) and self.w.pages.currentIndex() == 0)

    def canInsertFromMimeData(self, data):
        return data.hasImage() or data.hasUrls() or super().canInsertFromMimeData(data)

    def insertFromMimeData(self, data):
        if data.hasUrls() and any(u.isLocalFile() for u in data.urls()):
            for u in data.urls():
                if u.isLocalFile() and not self.add(u.toLocalFile()):
                    break
        elif data.hasImage():
            self.add(data.imageData())
        else:
            super().insertFromMimeData(data)

    def dragEnterEvent(self, event):
        if event.mimeData().hasImage() or event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasImage() or event.mimeData().hasUrls():
            self.insertFromMimeData(event.mimeData())
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            super().dropEvent(event)
