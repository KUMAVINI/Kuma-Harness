"""Edit long-video image guides and render draft stills using the local workflow queue."""
import copy
import json
import uuid
from pathlib import Path

from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QPlainTextEdit, QPushButton, QVBoxLayout,
)
from interface import Combo, Spin
from lang import tr
from long_video import scenes_in
from model_store import supports_ref2va
from scene_guides import clean
from workflows import SCENES_MAX, NODES, incoming, inputs, node, problem, link

FILTER = tr("이미지") + " (*.png *.jpg *.jpeg *.webp *.bmp)"


def edit_guides(page, target, count, checkpoint):
    dialog = GuideDialog(page, target, count, checkpoint)
    try:
        if dialog.exec():
            result = clean(dialog.guides, SCENES_MAX)
            if result != target.get("guides", {}):
                page.mark()
                target.update(guides=result, redo=0)
                page.redraw(target["id"])
                page.schedule_text_save()
    finally:
        page.w.bus.event.disconnect(dialog.progress)
        dialog.deleteLater()


class GuideDialog(QDialog):
    def __init__(self, page, target, count, checkpoint):
        super().__init__(page)
        self.page, self.target = page, target
        self.guides = copy.deepcopy(target.get("guides", {}))
        self.slots = self.guides.setdefault("slots", {})
        self.pending = {}
        self.writer = None
        self.job = None
        self.ref = supports_ref2va(target["model"])
        self.setWindowTitle(tr("장면별 기준 이미지"))
        self.resize(900, 660)
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        layout.addLayout(top)
        self.common = {}
        for k, title in (("character", tr("인물")), ("style", tr("화풍"))):
            button = QPushButton()
            button.clicked.connect(lambda checked=False, key=k: self.pick_common(key))
            self.common[k] = button, title
            top.addWidget(button, 1)
            clear = QPushButton("×")
            clear.setToolTip(tr("{0} 참조 해제", title))
            clear.setAccessibleName(clear.toolTip())
            clear.clicked.connect(lambda checked=False, key=k: self.set_common(key, ""))
            top.addWidget(clear)
            self.set_common(k, self.guides.get(k, ""))
        if self.ref:
            top.addWidget(QLabel(tr("참조 강도")))
            strength = Spin()
            strength.setRange(1, 100)
            strength.setSuffix(" %")
            strength.setValue(self.guides.get("strength", 100))
            strength.setToolTip(tr("참조 이미지의 잠재 표현에 섞는 노이즈를 조절합니다. 첫 프레임은 고정됩니다."))
            strength.valueChanged.connect(lambda value: self.guides.update(strength=value))
            top.addWidget(strength)
        note = QLabel(
            tr("Ref2VA · 이어 찍기는 직전 움직임과 장면 이미지를 함께 참조합니다. 새 구도는 해당 이미지에서 시작합니다.")
            if self.ref else
            tr("이 모델은 장면 이미지가 있으면 새 구도로 시작합니다. 공통 이미지는 첫 장면과 이미지 편집에 사용합니다.")
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        body = QHBoxLayout()
        layout.addLayout(body, 1)
        self.list = QListWidget()
        self.list.setIconSize(QSize(88, 52))
        self.list.setAccessibleName(tr("장면별 기준 이미지"))
        body.addWidget(self.list, 2)
        right = QVBoxLayout()
        body.addLayout(right, 3)
        self.preview = QLabel()
        self.preview.setMinimumSize(330, 180)
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setStyleSheet("background:#101219;border-radius:10px;color:#adb6c8")
        right.addWidget(self.preview, 1)
        self.mode = Combo()
        self.mode.addItem(tr("자동"), "auto")
        if self.ref:
            self.mode.addItem(tr("이전 동작 이어 찍기"), "continue")
        self.mode.addItem(tr("새 구도로 시작"), "cut")
        self.mode.setAccessibleName(tr("장면 시작 방식"))
        self.mode.activated.connect(self.set_mode)
        right.addWidget(self.mode)
        files = QHBoxLayout()
        right.addLayout(files)
        for title, action in ((tr("선택 장면부터 파일 넣기"), self.pick), (tr("이미지 해제"), self.remove)):
            b = QPushButton(title)
            b.clicked.connect(action)
            files.addWidget(b)
        right.addWidget(QLabel(tr("기준 이미지 생성용 설명")))
        self.prompt = QPlainTextEdit()
        self.prompt.setMaximumHeight(94)
        self.prompt.setTabChangesFocus(True)
        self.prompt.setStyleSheet(
            "QPlainTextEdit{background:#1b1d25;border:1px solid #3a3e4b;border-radius:9px;padding:6px}"
            "QPlainTextEdit:focus{border-color:#e0a774}"
        )
        self.prompt.setAccessibleName(tr("기준 이미지 생성용 설명"))
        self.prompt.setPlaceholderText(tr("장면의 인물, 배경, 구도를 적으세요."))
        right.addWidget(self.prompt)
        writers = inputs(page.flow, target, "text")
        if len(writers) == 1 and writers[0].get("task") == "scenes":
            self.writer = writers[0]["id"]
            draft = QPushButton(tr("연결된 글쓰기에서 장면 설명 먼저 생성"))
            draft.clicked.connect(self.prepare_text)
            right.addWidget(draft)
        self.model = Combo()
        self.model.addItems(list(page.w.image_access.entries()))
        self.model.setCurrentText(page.w.artModel.currentText())
        self.model.setAccessibleName(tr("이미지 모델"))
        right.addWidget(self.model)
        row = QHBoxLayout()
        right.addLayout(row)
        self.generate = QPushButton(tr("이 장면 생성"))
        self.batch = QPushButton(tr("빈 장면 일괄 생성"))
        self.generate.clicked.connect(lambda: self.render(False))
        self.batch.clicked.connect(lambda: self.render(True))
        row.addWidget(self.generate)
        row.addWidget(self.batch)
        self.status = QLabel(tr("여러 파일을 선택하면 파일명 순으로 배치합니다. 생성된 이미지를 확인한 뒤 적용하세요."))
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        bottom = QHBoxLayout()
        layout.addLayout(bottom)
        self.add = QPushButton(tr("＋ 장면 슬롯"))
        self.add.clicked.connect(self.append)
        bottom.addWidget(self.add)
        bottom.addStretch()
        self.cancel = QPushButton(tr("취소"))
        self.cancel.clicked.connect(self.reject)
        self.apply = QPushButton(tr("적용"))
        self.apply.clicked.connect(self.accept)
        bottom.addWidget(self.cancel)
        bottom.addWidget(self.apply)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
            button.setObjectName("primary" if button is self.apply else "soft")
            button.setMinimumHeight(36)
        self.texts = {}
        lines = scenes_in(incoming(page.flow, target, page.prompt.text()))
        if any(a["type"] in ("write", "novel") for a in inputs(page.flow, target, "text")):
            lines = []
        length = max(count or len(lines), max(map(int, self.slots), default=0), 1)
        for i in range(min(length, SCENES_MAX)):
            path = Path(checkpoint) / str(i) / "prompt.txt" if checkpoint else None
            self.texts[i] = lines[i] if i < len(lines) else (
                path.read_text("utf8") if path and path.is_file() else "")
            self.append()
        self.list.currentRowChanged.connect(self.select)
        self.list.setCurrentRow(0)
        self.prompt.textChanged.connect(self.remember)
        page.w.bus.event.connect(self.progress)

    def append(self):
        if self.list.count() < SCENES_MAX:
            item = QListWidgetItem(self.list)
            item.setSizeHint(QSize(210, 60))
            self.refresh_row(self.list.count()-1)

    def refresh_row(self, i):
        item = self.list.item(i)
        slot = self.slots.get(str(i+1), {})
        path = slot.get("path", "")
        item.setIcon(QIcon(path) if path else QIcon())
        item.setToolTip(path)
        label = Path(path).name if path else tr("이미지 없음")
        item.setText(f"{i+1:02d}   {label}")

    def remember(self):
        self.texts[self.list.currentRow()] = self.prompt.toPlainText()

    def select(self, i):
        slot = self.slots.get(str(i+1), {})
        path = slot.get("path", "")
        self.preview.clear()
        picture = QPixmap(path) if path else QPixmap()
        if picture.isNull():
            self.preview.setText(tr("파일을 찾을 수 없습니다") if path else tr("기준 이미지 없음"))
        else:
            self.preview.setPixmap(picture.scaled(430, 244, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self.prompt.setPlainText(self.texts.get(i, ""))
        self.mode.setCurrentIndex(max(0, self.mode.findData(slot.get("mode"))))
        self.mode.setEnabled(i > 0)

    def set_mode(self):
        self.slots.setdefault(str(self.list.currentRow()+1), {})["mode"] = self.mode.currentData()

    def set_common(self, key, path):
        self.guides[key] = path
        button, title = self.common[key]
        button.setText(title + " · " + Path(path).stem[:14] if path else tr("{0} 이미지 선택", title))
        button.setToolTip(path)
        button.setIcon(QIcon(path) if path else QIcon())
        button.setIconSize(QSize(40, 40))

    def pick_common(self, key):
        path, _ = QFileDialog.getOpenFileName(self, tr("공통 이미지"), self.guides.get(key, ""), FILTER)
        if path:
            self.set_common(key, path)

    def assign(self, i, path):
        self.slots.setdefault(str(i+1), {})["path"] = path
        self.refresh_row(i)
        if self.list.currentRow() == i:
            self.select(i)

    def pick(self):
        i = self.list.currentRow()
        paths, _ = QFileDialog.getOpenFileNames(self, tr("장면 이미지"), self.slots.get(str(i+1), {}).get("path",""), FILTER)
        if i+len(paths) > SCENES_MAX:
            self.status.setText(tr("최대 {0}장면까지 배치할 수 있습니다.", SCENES_MAX))
            return
        import re
        def order(path):
            return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", Path(path).name)]
        for j, path in enumerate(sorted(paths, key=order), i):
            if j == self.list.count():
                self.append()
            self.assign(j, path)

    def remove(self):
        self.assign(self.list.currentRow(), "")

    def prepare_text(self):
        from workflows import leads_to, png
        page, w = self.page, self.page.w
        if w.busy or w.waiting:
            self.status.setText(tr("진행 중인 작업이 끝난 뒤 생성하세요."))
            return
        flow = copy.deepcopy(page.flow)
        upstream = {n["id"] for n in flow["nodes"] if leads_to(flow, n["id"], self.writer)}
        flow["nodes"] = [n for n in flow["nodes"] if n["id"] in upstream]
        flow["links"] = [x for x in flow["links"] if x["to"] in upstream]
        prompt = page.prompt.text().strip()
        base = page.source_image()
        path = w.lastimg or w.preview
        wrong = problem(w, flow, prompt, base is not None or bool(path and path.is_file()))
        if wrong:
            self.status.setText(wrong[0])
            return
        flow["nodes"].append(copy.deepcopy(self.target))
        flow["links"].append(dict(to=self.target["id"], **{"from": self.writer}, port="text"))
        flow["_draft_for"] = flow["id"]
        flow["id"] = uuid.uuid4().hex
        flow["name"] = tr("장면 설명 미리 작성")
        self.job = flow["id"]
        self.toggle(True)
        self.status.setText(tr("글쓰기 모델로 장면 설명을 준비하고 있습니다."))
        w.submit_flow(flow, prompt, (None, png(base)) if base is not None else (path, None))

    def render(self, batch):
        from workflows import can_change
        w = self.page.w
        model = self.model.currentText()
        entry = w.image_access.entries().get(model)
        if not entry or w.busy or w.waiting:
            self.status.setText(tr("이미지 모델을 선택하고 진행 중인 작업이 끝난 뒤 생성하세요."))
            return
        width, height = map(int, self.target["size"].split("x"))
        shape = "landscape" if width > height else "portrait" if height > width else "square"
        refs = [self.guides[k] for k in ("character", "style") if self.guides.get(k)]
        if refs and not can_change(entry):
            self.status.setText(tr("공통 이미지를 반영하려면 이미지 편집 모델을 선택하세요."))
            return
        sources = [node("open", y=i*150, path=p) for i, p in enumerate(refs)]
        flow = dict(id=uuid.uuid4().hex, name=tr("장면 기준 이미지"), nodes=sources.copy(), links=[])
        targets = range(self.list.count()) if batch else [self.list.currentRow()]
        pending = {}
        for i in targets:
            if batch and self.slots.get(str(i+1), {}).get("path"):
                continue
            prompt = self.texts.get(i, "").strip()
            if not prompt:
                continue
            prompt = (prompt + " " + self.target["words"]).strip()
            step = node("edit", model=model, words=prompt) if sources else node("make", model=model, words=prompt, shape=shape)
            flow["nodes"].append(step)
            flow["links"].extend(link(source, step, "image") for source in sources)
            pending[step["id"]] = i
            if len(flow["nodes"]) >= NODES:
                break
        if not pending:
            self.status.setText(tr("생성할 장면에 설명을 입력하세요. 일괄 생성은 설명이 있는 빈 슬롯만 채웁니다."))
            return
        wrong = problem(w, flow, "")
        if wrong:
            self.status.setText(wrong[0])
            return
        self.pending = pending
        self.job = flow["id"]
        self.status.setText(tr("기준 이미지 {0}장 생성 중 · 취소하려면 중지를 누르세요.", len(pending)))
        self.toggle(True)
        w.submit_flow(flow, "", (None, None))

    def toggle(self, busy):
        for control in self.findChildren(QPushButton):
            control.setEnabled(not busy)
        self.cancel.setEnabled(True)
        self.cancel.setText(tr("중지") if busy else tr("취소"))

    def reject(self):
        if self.job:
            self.page.w.interrupt()
            return
        super().reject()

    def progress(self, event, raw):
        if not self.job or event != "flow":
            return
        data = json.loads(raw)
        if data["flow"] != self.job:
            return
        if data["state"] == "done" and data["node"] == self.writer:
            self.texts = dict(enumerate(scenes_in([data["text"]])))
            self.select(self.list.currentRow())
        if data["state"] == "done" and data["node"] in self.pending:
            self.assign(self.pending.pop(data["node"]), data["path"])
            self.status.setText(tr("남은 이미지 {0}장", len(self.pending)))
        if data["state"] in ("failed", "end"):
            self.job = None
            self.toggle(False)
            self.status.setText(data.get("text") or tr("생성 완료 · 남은 빈 슬롯은 일괄 생성을 다시 눌러 채울 수 있습니다."))
