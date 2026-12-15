"""Chat attachments: images for one question, text files until they are removed."""

import base64, json
from pathlib import Path
from lang import tr
from PySide6.QtCore import QBuffer, QFileInfo, QIODevice, Qt
from PySide6.QtGui import QImageReader, QPixmap, QImage, QPainter
from PySide6.QtWidgets import QFileDialog, QFrame, QPlainTextEdit, QScrollArea
from analyze import PROGRAMS, analyze, binary
from file_tools import decode_text
from interface import btn, label, frame

PICTURES = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
DOCUMENTS = set(".pdf .doc .xls .ppt .hwp".split())
MAX_TEXT = 400_000


def visual_profile(cfg, root, app, key):
    data = json.loads(cfg.read_text("utf-8-sig"))
    args = data["args"]
    if "--vision" in args:
        return cfg
    if "--native" in args:
        reader = root / "strata-vision.exe"
        proj = root / "mmproj-Qwen4-35B-A3B-Vision.gguf"
        if not reader.exists() or not proj.exists():
            raise ValueError(tr("모델 관리에서 Qwen4 Vision을 받아 주세요."))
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
            raise ValueError(tr("모델 관리에서 Qwen4 Vision을 받아 주세요."))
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
        if path.suffix.lower() not in PICTURES or not path.is_file():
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
        self.docs = []  # (path, text) of files outside the project list
        self.folders = []  # The open project, when questions are about it.
        self.tray, column = frame("", 0, 4)
        strip, self.row = frame("", 0, 6, True)
        self.strip = QScrollArea()
        self.strip.setWidgetResizable(True)
        self.strip.setFrameShape(QFrame.NoFrame)
        self.strip.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.strip.setFixedHeight(56)
        self.strip.setWidget(strip)
        column.addWidget(self.strip)
        self.notice = label("", "notice")
        self.notice.setWordWrap(True)
        column.addWidget(self.notice)
        self.tray.hide()
        self.attach = btn(tr(" 첨부"), self.choose, "plus", "soft")
        self.attach.setToolTip(
            tr("이미지나 텍스트 파일 첨부 · 창에 끌어 놓거나 Ctrl+V로도 됩니다")
        )
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)

    def keyPressEvent(self, event):
        """Enter sends, Shift+Enter starts a new line."""
        enter = event.key() in (Qt.Key_Return, Qt.Key_Enter)
        if enter and not event.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier | Qt.AltModifier):
            go = self.w.go
            if go.isEnabled() and go.isVisible():
                go.click()
            return
        super().keyPressEvent(event)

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
        """Whether images can be sent now; says why not."""
        if self.w.pages.currentIndex():
            return False
        if not self.supported():
            self.refresh(
                tr("이미지 입력은 Vision이 설치된 Qwen4 Strata 모델을 선택하세요.")
            )
            return False
        return True

    def choose(self):
        if self.w.pages.currentIndex():
            self.w.choose_base()
            return
        paths, _ = QFileDialog.getOpenFileNames(
            self.w,
            tr("파일 첨부"),
            "",
            tr("모든 파일 (*)") + ";;" + tr("이미지 (*.png *.jpg *.jpeg *.webp *.bmp)"),
        )
        self.add_paths(paths)
        self.setFocus()

    def add_paths(self, paths):
        """Attach each file it can, and say what was left out."""
        paths = [Path(p) for p in paths]
        for i, p in enumerate(paths):  # A shortcut stands for what it opens.
            if p.suffix.lower() == ".lnk":
                paths[i] = Path(QFileInfo(str(p)).symLinkTarget() or p)
        if not paths:
            return
        if self.w.pages.currentIndex():
            picture = next((p for p in paths if p.suffix.lower() in PICTURES), None)
            if picture:
                self.refresh()
                self.w.set_base(picture)  # One source image per edit.
            else:
                self.refresh(
                    tr(
                        "이미지 스튜디오에는 PNG, JPG, BMP, WebP 이미지만 놓을 수 있습니다."
                    )
                )
            return
        problems = []
        folders = [p for p in paths if p.is_dir()]
        if folders and self.w.open_project(folders[0]):
            self.add_folder()
            if not self.w.files_access.reads():
                problems.append(
                    tr(
                        "파일 읽기가 꺼져 있어 폴더 안을 볼 수 없습니다. 도구와 권한에서 켜세요."
                    )
                )
        for p in paths:
            if p in folders:
                if p != folders[0]:
                    problems.append(
                        tr("{0} · 폴더는 한 번에 하나만 열 수 있습니다.", p.name)
                    )
            elif p.suffix.lower() in PICTURES:
                if not self.add(p):
                    problems.append(p.name + " · " + self.notice.text())
            else:
                try:
                    self.add_file(p)
                except (ValueError, OSError) as e:
                    problems.append(f"{p.name} · {e}")
        self.refresh("\n".join(dict.fromkeys(problems)))

    def add_folder(self):
        """Ask about the open project, until it is closed or the chat changes."""
        self.folders = [(self.w.folder, "")]
        self.refresh()
        if self.w.listCut:
            return  # Opening it said that the list is not complete.
        self.w.status.setText(
            tr("폴더를 열었습니다. 모델이 안의 파일을 찾아 읽으며 답합니다.")
        )

    def add_file(self, path):
        """Select a project file in the list; keep any other file as a reference."""
        path = path.resolve(strict=True)
        if self.w.select_file(path):
            return
        if path.suffix.lower() in DOCUMENTS:
            raise ValueError(
                tr(
                    "PDF와 옛 문서 형식(doc, xls, ppt, hwp)은 읽을 수 없습니다. docx, xlsx, pptx, hwpx로 저장하거나 화면을 캡처해 첨부하세요."
                )
            )
        others = [d for d in self.docs if d[0] != path]
        if path.suffix.lower() in PROGRAMS:
            self.docs = others + [(path, "\n".join(analyze(path, brief=True)))]
            self.w.status.setText(
                tr("프로그램 안에서 읽을 수 있는 내용을 첨부했습니다. 실행하지는 않습니다.")
            )
            return
        if binary(path):
            lines = analyze(path, brief=True)
            if lines[3].startswith(("Type: unknown", "Type: damaged")):
                decode_text(b"\0")  # Says it has no text.
            text = "\n".join(lines)
            if len(text.encode()) + sum(len(x.encode()) for _, x in others) > MAX_TEXT:
                raise ValueError(tr("첨부 파일은 합계 400KB까지입니다."))
            self.docs = others + [(path, text)]
            self.w.status.setText(tr("파일에서 읽을 수 있는 내용을 첨부했습니다."))
            return
        if path.stat().st_size + sum(len(x.encode()) for _, x in others) > MAX_TEXT:
            raise ValueError(tr("첨부 파일은 합계 400KB까지입니다."))
        text = decode_text(path.read_bytes())[0].replace("\r\n", "\n")
        self.docs = others + [(path, text)]
        self.w.status.setText(
            tr("파일 첨부됨 · ×를 누를 때까지 질문마다 함께 보냅니다.")
        )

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
            self.refresh(str(ex))
            return False

    def remove(self, items, index):
        if items is self.folders:
            self.w.close_project()
            return
        items.pop(index)
        self.refresh()
        self.w.status.setText(tr("첨부를 해제했습니다."))

    def clear_images(self):
        self.images.clear()
        self.refresh()

    def detach_all(self):
        self.docs.clear()
        self.folders.clear()
        self.clear_images()

    def chip(self, shown, items, index, *buttons):
        card, r = frame("chip", 5, 3, True)
        r.addWidget(shown)
        for button in buttons:
            r.addWidget(button)
        x = btn("×", lambda: self.remove(items, index), kind="tiny")
        x.setToolTip(tr("첨부 해제"))
        x.setAccessibleName(tr("첨부 해제"))
        r.addWidget(x)
        self.row.addWidget(card)

    def refresh(self, problem=""):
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
                img.scaled(62, 40, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            )
            thumbnail.setToolTip(f"{img.width()} × {img.height()}")
            self.chip(thumbnail, self.images, i)
        for i, (path, _) in enumerate(self.folders):
            shown = label(tr("폴더 · {0}", path.name[:24] or str(path)))
            shown.setToolTip(str(path))
            self.chip(shown, self.folders, i)
        for i, (path, _) in enumerate(self.docs):
            name = path.name
            shown = label(name if len(name) < 25 else name[:13] + "…" + name[-9:])
            shown.setToolTip(str(path))
            if path.suffix.lower() in PROGRAMS:
                shown.setToolTip(f"{path}\n" + tr("사용하는 기능과 안에 든 문구를 보냅니다. 전체를 보려면 폴더째 놓으세요."))
                self.chip(shown, self.docs, i)
                continue
            edit = btn(
                tr("수정"), lambda path=path: self.w.edit_attached(path), kind="tiny"
            )
            edit.setToolTip(tr("이 파일의 폴더를 프로젝트로 열어 수정안 만들기"))
            self.chip(shown, self.docs, i, edit)
        self.row.addStretch()
        filled = bool(self.images or self.docs or self.folders) and not self.w.pages.currentIndex()
        self.strip.setVisible(filled)
        self.notice.setText(problem)
        self.notice.setVisible(bool(problem))
        self.tray.setVisible(filled or bool(problem))

    @staticmethod
    def droppable(data):
        return data.hasImage() or any(u.isLocalFile() for u in data.urls())

    def canInsertFromMimeData(self, data):
        return data.hasImage() or data.hasUrls() or super().canInsertFromMimeData(data)

    def insertFromMimeData(self, data):
        paths = [u.toLocalFile() for u in data.urls() if u.isLocalFile()]
        if paths:
            self.add_paths(paths)
        elif data.hasImage():
            self.add(data.imageData())
        else:
            super().insertFromMimeData(data)

    def dragEnterEvent(self, event):
        if self.droppable(event.mimeData()):
            event.acceptProposedAction()
            self.w.mark_drop(True)
        else:
            super().dragEnterEvent(event)

    def dragLeaveEvent(self, event):
        self.w.mark_drop(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self.w.mark_drop(False)
        if self.droppable(event.mimeData()):
            self.insertFromMimeData(event.mimeData())
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            super().dropEvent(event)
