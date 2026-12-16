"""One settings window. Apply only explicitly saved changes."""

from pathlib import Path

import psutil
from PySide6.QtCore import QSettings, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QListWidget, QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

import monitor
import storage
from interface import Combo, Switch, btn, frame, label, icon
from lang import CODE, LANGUAGES, tr
from library import CONTEXTS, LONG, CACHE_TYPES, cuda_available, gguf_options
from mcp_ui import McpDialog
from memory import (
    AUTO,
    BUDGETS,
    MAX_INSTRUCTIONS,
    REPLIES,
    context_size,
    covered,
    full_context,
    short,
)

TOOL_PAGES = ("files", "images", "programs")


def breakable(path):
    """A long path can wrap after each folder instead of running off the card."""
    return str(path).replace("\\", "\\\u200b").replace("/", "/\u200b")


class SettingsWindow(QDialog):
    def __init__(self, w, page="general"):
        super().__init__(w)
        self.w = w
        self.filling = True
        self.setWindowTitle(tr("kuma-harness · 설정"))
        room = w.screen().availableGeometry()
        self.resize(min(940, room.width() - 60), min(680, room.height() - 80))
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        rail, side = frame("rail", 14, 10)
        rail.setFixedWidth(186)
        side.addWidget(label(tr("설정"), "title"))
        self.nav = QListWidget()
        self.nav.setSpacing(2)
        side.addWidget(self.nav)
        outer.addWidget(rail)
        body = QVBoxLayout()
        body.setContentsMargins(26, 20, 26, 18)
        body.setSpacing(14)
        outer.addLayout(body, 1)
        self.stack = QStackedWidget()
        body.addWidget(self.stack, 1)
        foot = QHBoxLayout()
        self.note=label("")
        self.note.setWordWrap(True)
        foot.addWidget(self.note,1)
        self.closeButton=btn(tr("취소"),self.discard,kind="soft")
        self.saveButton=btn(tr("저장"),self.apply_changes,"save","primary","#231914")
        foot.addWidget(self.closeButton)
        foot.addWidget(self.saveButton)
        body.addLayout(foot)
        self.dropping=False
        self.discarded=False
        self.tools = McpDialog(w, embedded=True)
        self.keys = []
        self.webShow = None
        for key, name, build in (
            ("general", tr("일반"), self.general),
            ("replies", tr("답변"), self.replies),
            ("memory", tr("기억"), self.memory),
            ("tools", tr("도구와 권한"), None),
            ("storage", tr("저장 위치"), self.storage),
            ("web", tr("웹페이지"), self.web),
            ("system", tr("PC 상태"), self.system),
        ):
            if key == "web" and not hasattr(w, "phone"):
                continue
            self.keys.append(key)
            self.nav.addItem(name)
            if build:
                setattr(self, key + "Page", self.page(name, build))
        self.toolsPage = QWidget()
        box = QVBoxLayout(self.toolsPage)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(10)
        header = QHBoxLayout()
        header.addWidget(label(tr("도구와 권한"), "title"))
        header.addStretch()
        self.chatTools = Switch(tr("채팅에서 도구 사용"))
        self.chatTools.setToolTip(tr("입력창 아래의 도구 스위치와 같습니다. 저장하면 다음에 앱을 켤 때도 이 상태로 시작합니다."))
        self.chatTools.setChecked(w.toolsBox.isChecked())
        self.chatTools.clicked.connect(self.toggle_chat_tools)
        header.addWidget(self.chatTools)
        box.addLayout(header)
        self.toolTabs = QTabBar()
        self.toolTabs.setDrawBase(False)
        self.toolTabs.setStyleSheet("""
            QTabBar::tab {padding:10px 12px; border-bottom:3px solid #343946;}
            QTabBar::tab:selected {background:#302a27; color:#ffcc9f; border-bottom-color:#ffb473}
            QTabBar::tab:hover {background:#35333a}
        """)
        for glyph, name in (
            ("folder", tr("파일 접근")),
            ("image", tr("이미지 생성·수정")),
            ("plug", tr("프로그램 연결")),
        ):
            self.toolTabs.addTab(icon(glyph), name)
        box.addWidget(self.toolTabs)
        box.addWidget(self.tools, 1)
        self.stack.addWidget(self.toolsPage)
        initial = page if page in TOOL_PAGES else getattr(w, "last_tool_page", "files")
        if page in TOOL_PAGES:
            page = "tools"
        self.toolTabs.setCurrentIndex(TOOL_PAGES.index(initial))
        self.toolTabs.currentChanged.connect(self.go_tool)
        # A reply that uses the tools keeps them as they are until it ends.
        self.tools.setEnabled(not (w.busy and w.useTools))
        self.tools.changed.connect(self.sync_tools)
        self.sync_tools()
        self.load_chat(w.memory.options)
        self.filling = False
        self.baseline=self.values()
        self.changed()
        self.describe()
        self.nav.currentRowChanged.connect(self.go)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.nav.setCurrentRow(self.keys.index(page))

    # Layout

    def page(self, name, build):
        content = QWidget()
        v = QVBoxLayout(content)
        v.setContentsMargins(0, 0, 8, 0)
        v.setSpacing(12)
        v.addWidget(label(name, "title"))
        build(v)
        v.addStretch()
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setWidget(content)
        self.stack.addWidget(area)
        return area

    def card(self, v, *rows):
        """Rows of a name, a short explanation and the control on the right."""
        box, inner = frame("settings", 16, 16)
        for name, hint, control in rows:
            row = QHBoxLayout()
            row.setSpacing(22)
            words = QVBoxLayout()
            words.setSpacing(3)
            words.addWidget(label(name, "cardtitle"))
            if hint:
                text = hint if isinstance(hint, QWidget) else label(hint)
                text.setWordWrap(True)
                words.addWidget(text)
            row.addLayout(words, 1)
            if not isinstance(control, Switch):
                control.setFixedWidth(230)
            row.addWidget(control, 0, Qt.AlignVCenter)
            inner.addLayout(row)
        v.addWidget(box)
        return inner

    def choice(self, *rows):
        box = Combo()
        for name, value in rows:
            box.addItem(name, value)
        return box

    def number(self, box, low, high, step):
        box.setRange(low, high)
        box.setSingleStep(step)
        box.setButtonSymbols(QAbstractSpinBox.NoButtons)
        return box

    def writing(self, height):
        box = QPlainTextEdit()
        box.setObjectName("negative")
        box.setFixedHeight(height)
        box.setTabChangesFocus(True)
        return box

    def go(self, row):
        key = self.keys[row]
        if key == "tools":
            self.go_tool(self.toolTabs.currentIndex())
            self.stack.setCurrentWidget(self.toolsPage)
        else:
            self.stack.setCurrentWidget(getattr(self, key + "Page"))

    def go_tool(self, index):
        self.w.last_tool_page = TOOL_PAGES[index]
        self.tools.show_part(self.w.last_tool_page)
        self.sync_tools()

    def sync_tools(self):
        available = bool(self.tools.hub.enabled())
        self.chatTools.setEnabled(available and not self.w.busy)
        if not available and not self.w.busy:
            self.chatTools.setChecked(False)
        if not self.tools.isEnabled():
            note = tr("도구를 사용 중입니다. 답변이 끝나면 변경할 수 있습니다.")
        elif not available:
            note = tr("폴더를 열거나 이미지 또는 프로그램을 먼저 켜세요.")
        elif not self.chatTools.isChecked():
            note = tr("채팅에서 도구를 사용하려면 위 스위치를 켜세요.")
        else:
            note = ""
        self.tools.topic.setText(note)
        self.tools.topic.setVisible(bool(note))
        self.changed()

    def toggle_chat_tools(self,on):
        self.sync_tools()

    # General

    def general(self, v):
        w, saved = self.w, monitor.prefs()
        self.language = self.choice(*((name, code) for code, name in LANGUAGES.items()))
        code = saved.value("language", CODE)
        self.language.setCurrentIndex(max(0, self.language.findData(code)))
        self.start = Combo()
        self.start.addItems([w.model.itemText(i) for i in range(w.model.count())])
        preferred=saved.value("default_model","Compact")
        self.start.setCurrentText(preferred)
        if self.start.count() and self.start.findText(preferred)<0 and saved.value("default_model",""):
            self.start.setCurrentIndex(-1)
            self.start.setPlaceholderText(tr("모델 선택"))
        if not self.start.count():
            self.start.setPlaceholderText(tr("등록된 모델 없음"))
            self.start.setEnabled(False)
        self.period = self.choice(*((tr("{0}초마다", n), n) for n in monitor.INTERVALS))
        self.period.setCurrentIndex(monitor.INTERVALS.index(monitor.interval()))
        self.card(
            v,
            (
                monitor.LANGUAGE_LABEL,
                tr("앱을 다시 시작하면 바뀝니다."),
                self.language,
            ),
            (tr("시작 모델"), tr("앱을 켰을 때 선택되어 있을 대화 모델"), self.start),
            (tr("성능 그래프"), tr("사용 통계에서 그래프를 새로 그리는 간격"), self.period),
        )  # fmt: skip
        self.restart = btn(tr("지금 다시 시작"), self.restart_app, kind="primary")
        self.restart.setEnabled(not w.busy)
        self.restart.hide()
        v.addWidget(self.restart, 0, Qt.AlignRight)
        for box in (self.language, self.start, self.period):
            box.currentIndexChanged.connect(self.changed)

    def restart_app(self):
        if self.dirty() and not self.apply_changes():return
        self.w.restart = True
        self.accept()
        self.w.close()

    # Replies and memory

    def replies(self, v):
        self.reply = self.choice(
            (tr("자동"), 0), *((tr("{0} 토큰", short(n)), n) for n in REPLIES)
        )
        self.think = self.choice(
            (tr("자동"), "auto"),
            (tr("끄기"), "off"),
            (tr("짧게"), "low"),
            (tr("깊게"), "high"),
            (tr("아주 깊게"), "xhigh"),
        )
        self.think.setToolTip(
            tr("자동은 도구 사용과 파일 편집 시 생각하기를 켭니다. Gemma 4는 켜기와 끄기만 지원하며, Qwen4는 강도도 조절할 수 있습니다.")
        )
        self.temperature = self.number(QDoubleSpinBox(), 0, 2, 0.1)
        self.top_p = self.number(QDoubleSpinBox(), 0, 1, 0.05)
        self.top_p.setSpecialValueText(tr("자동"))
        self.rounds = self.number(QSpinBox(), 1, 200, 1)
        v.addWidget(label(tr("답변 지침"), "cardtitle"))
        self.instructions = self.writing(84)
        self.instructions.setPlaceholderText(
            tr("예) 존댓말로 짧게 답해 줘. 파이썬 코드에는 타입 힌트를 넣어 줘.")
        )
        v.addWidget(self.instructions)
        self.card(
            v,
            (
                tr("생각하기"),
                tr("답하기 전에 먼저 생각합니다. 코딩이 정확해지지만 느려집니다."),
                self.think,
            ),
            (
                tr("답변 길이"),
                tr("답변이 중간에 끊기면 늘리세요."),
                self.reply,
            ),
            (
                tr("답변 다양성"),
                tr("낮을수록 답변이 일정해집니다."),
                self.temperature,
            ),
            (
                tr("단어 선택 범위"),
                tr("낮출수록 자주 쓰는 단어를 고릅니다."),
                self.top_p,
            ),
            (
                tr("최대 도구 사용 횟수"),
                tr("답변 하나를 쓰는 동안 도구를 쓸 수 있는 최대 횟수"),
                self.rounds,
            ),
        )  # fmt: skip
        v.addWidget(
            btn(tr("처음 값으로 되돌리기"), self.reset_replies, "undo", "tiny"),
            0,
            Qt.AlignLeft,
        )
        self.temperature.setToolTip("Temperature")
        self.top_p.setToolTip("Top P")
        self.reply.currentIndexChanged.connect(self.changed)
        self.think.currentIndexChanged.connect(self.changed)
        for box in (self.temperature, self.top_p, self.rounds):
            box.valueChanged.connect(self.changed)
        self.instructions.textChanged.connect(self.changed)

    def memory(self, v):
        w = self.w
        self.key = w.model.currentData()
        sizes = []
        if self.key:
            own = w.catalog.items.get(self.key, {}).get("kind") == "gguf"
            most = CONTEXTS[-1] if own else full_context(w.catalog, self.key)
            # Less than 8K leaves the large models no room for tools.
            sizes = [x for x in CONTEXTS if x <= most and (own or x >= 8192)]
            sizes = {*sizes, LONG.get(self.key, 0), context_size(w.catalog, self.key)}
            sizes = sorted(sizes - {0})
        self.context = self.choice(*((f"{x // 1024}K", x) for x in sizes))
        if self.key:
            now = self.context.findData(context_size(w.catalog, self.key))
            self.context.setCurrentIndex(now)
            self.context.currentIndexChanged.connect(self.changed)
        self.context.setEnabled(bool(self.key))
        name = w.model.currentText() if self.key else tr("모델 선택")
        self.card(
            v,
            (
                tr("컨텍스트 크기") + " · " + name,
                tr(
                    "모델이 한 번에 읽을 수 있는 양입니다. 크게 하면 메모리를 더 쓰고, 다음 답변 때 모델을 다시 불러옵니다."
                ),
                self.context,
            ),
        )
        self.backend = self.kv_cache = None
        if self.key and own:
            root = w.catalog.root
            backend, cache = gguf_options(root, w.catalog.items[self.key])
            self.backend = self.choice()
            if cuda_available(root):
                self.backend.addItem("llama.cpp · CUDA", "cuda")
            if (root / "llama/llama-server.exe").is_file():
                self.backend.addItem("llama.cpp · Vulkan", "vulkan")
            self.kv_cache = self.choice(*((title, key) for key, title in CACHE_TYPES.items()))
            for control, value in ((self.backend, backend), (self.kv_cache, cache)):
                control.setCurrentIndex(control.findData(value))
                control.currentIndexChanged.connect(self.changed)
            self.card(v,
                (tr("실행 엔진"), tr("저장하면 다음 답변부터 이 모델에 적용됩니다."), self.backend),
                (tr("KV 캐시"), tr("FP8과 INT8은 FP16보다 캐시 메모리를 적게 씁니다. 오류가 나면 FP16을 선택하세요."), self.kv_cache))
        elif self.key:
            self.card(v, (tr("실행 엔진"), tr("이 모델은 Strata 프로필로 실행됩니다. CUDA와 Vulkan 선택은 llama.cpp용 GGUF 모델에서만 가능합니다."), label("Strata · CUDA")))
        self.budget = self.choice(
            (tr("자동 (최대 {0})", short(AUTO)), 0),
            *((tr("{0} 토큰", short(n)), n) for n in BUDGETS),
            (tr("모델이 허용하는 만큼"), -1),
        )
        self.overflow = self.choice(
            (tr("요약해서 기억"), "summarize"), (tr("잊어버리기"), "drop")
        )
        self.log = Switch("")
        self.log.setAccessibleName(tr("도구로 한 일도 기억"))
        self.use = label("")
        self.card(
            v,
            (tr("기억할 분량"), self.use, self.budget),
            (
                tr("분량을 넘긴 옛 대화"),
                tr("화면에 보이는 대화는 지워지지 않습니다."),
                self.overflow,
            ),
            (
                tr("도구로 한 일도 기억"),
                tr("앞에서 어떤 파일을 읽고 고쳤는지 잊지 않습니다."),
                self.log,
            ),
        )
        self.upto, text = covered(w.history)
        self.summaryBox, inner = frame("settings", 16, 10)
        head = QHBoxLayout()
        head.addWidget(label(tr("이 대화의 요약"), "cardtitle"), 1)
        self.forget = btn(tr("요약 지우기"), self.drop_summary, kind="tiny")
        head.addWidget(self.forget)
        inner.addLayout(head)
        hint = label(
            tr("모델은 앞의 메시지 {0}개 대신 이 글을 읽습니다. 틀린 곳은 고치세요.", self.upto)
        )  # fmt: skip
        hint.setWordWrap(True)
        inner.addWidget(hint)
        self.summary = self.writing(150)
        self.summary.setPlainText(text)
        self.summary.setPlaceholderText(tr("요약 없이 앞부분을 잊었습니다."))
        inner.addWidget(self.summary)
        v.addWidget(self.summaryBox)
        self.summaryBox.setVisible(bool(self.upto))
        self.summaryBox.setEnabled(w.talk not in w.engaged())
        self.summary.textChanged.connect(self.changed)
        self.budget.currentIndexChanged.connect(self.changed)
        self.overflow.currentIndexChanged.connect(self.changed)
        self.log.toggled.connect(self.changed)

    def load_chat(self, values):
        for box, key in (
            (self.reply, "reply"),
            (self.think, "think"),
            (self.budget, "budget"),
            (self.overflow, "overflow"),
        ):
            box.setCurrentIndex(max(0, box.findData(values[key])))
        self.temperature.setValue(values["temperature"])
        self.top_p.setValue(values["top_p"])
        self.rounds.setValue(values["rounds"])
        self.instructions.setPlainText(values["instructions"])
        self.log.setChecked(values["log"])

    def reset_replies(self):
        self.reply.setCurrentIndex(0)
        self.think.setCurrentIndex(0)
        self.temperature.setValue(0.3)
        self.top_p.setValue(0)
        self.rounds.setValue(40)

    def values(self):
        return dict(language=self.language.currentData(),default_model=self.start.currentText(),
            interval=self.period.currentData(), budget=self.budget.currentData(),
            overflow=self.overflow.currentData(),log=self.log.isChecked(),
            reply=self.reply.currentData(),think=self.think.currentData(),temperature=round(self.temperature.value(),2),
            top_p=round(self.top_p.value(),2),rounds=self.rounds.value(),
            instructions=self.instructions.toPlainText()[:MAX_INSTRUCTIONS],
            summary=self.summary.toPlainText().strip(),drop=self.dropping,
            tools=self.chatTools.isChecked(),context=self.context.currentData(),
            backend=self.backend.currentData() if self.backend is not None else None,
            kv_cache=self.kv_cache.currentData() if self.kv_cache is not None else None,
            output=self.outputPath)

    def dirty(self):
        return self.values()!=self.baseline or any(self.tools.hub.changes())

    def changed(self):
        if self.filling or not hasattr(self,"baseline"):return
        dirty=self.dirty()
        self.note.setText(tr("저장하지 않은 변경 사항이 있습니다.") if dirty else "")
        self.saveButton.setEnabled(dirty)
        self.closeButton.setText(tr("취소") if dirty else tr("닫기"))

    def apply_changes(self):
        if self.tools.busy:
            self.note.setText(tr("작업이 끝난 뒤 저장하세요."))
            return False
        w=self.w
        values=self.values()
        delta={k:v for k,v in values.items() if v!=self.baseline[k]}
        if ("drop" in delta or "summary" in delta) and w.answering_here():
            self.note.setText(tr("작업이 끝난 뒤 저장하세요."))
            return False
        try:
            if any(self.tools.hub.changes()):
                from mcp_ui import ToolDraft
                self.tools.hub.commit()
                self.tools.hub=ToolDraft(w.hub)
                self.tools.fill()
            if "tools" in delta or (not w.hub.enabled() and w.toolsBox.isChecked()):
                on=values["tools"] and bool(w.hub.enabled())
                w.toolsBox.setChecked(on)
                w.tools_clicked(on)
            general={k:delta[k] for k in ("language","default_model","interval","tools") if k in delta}
            if general:
                config=monitor.prefs()
                for key,value in general.items():
                    if key!="default_model" or value:config.setValue(key,value)
                config.sync()
                if config.status()!=QSettings.NoError:raise OSError("Windows")
                if "language" in general:self.restart.setVisible(self.language.currentData()!=CODE)
                if "interval" in general and w.metrics and w.metrics.timer.isActive():w.metrics.set_rate()
            if "output" in delta:
                storage.save(self.w.store.root, values["output"])
            if "backend" in delta or "kv_cache" in delta:
                entry = w.catalog.items[self.key]
                w.catalog.items[self.key] = dict(entry, backend=values["backend"], kv_cache=values["kv_cache"])
                try:
                    w.catalog.save()
                except OSError:
                    w.catalog.items[self.key] = entry
                    raise
            if "context" in delta:
                w.catalog.set_context(self.key,values["context"])
                w.model_info()
            options={k:v for k,v in delta.items() if k in w.memory.options}
            if options:w.memory.save({**w.memory.options,**options})
            if self.dropping:
                for message in w.history:message.pop("summary",None)
                self.upto=0
                w.save()
                self.dropping=False
            elif self.upto and "summary" in delta:
                w.history[self.upto-1]["summary"]=values["summary"]
                w.save()
        except OSError as error:
            self.saved(str(error))
            return False
        self.baseline=self.values()
        self.changed()
        self.describe()
        self.saved()
        self.show_output()
        return True

    def drop_summary(self):
        if self.w.answering_here():return
        self.dropping=True
        self.summaryBox.hide()
        self.changed()

    def discard(self):
        if not self.tools.busy:self.discarded=True
        self.reject()

    def describe(self):
        w, key = self.w, self.w.model.currentData()
        text = tr("많을수록 앞 이야기를 잘 기억하지만 답이 늦어집니다.")
        if key:
            limit = w.memory.budget(context_size(w.catalog, key))
            used = min(w.memory.used(w.history, key), limit)
            text += "\n" + tr("지금 대화: {0} 중 {1} 사용", short(limit), short(used))
        self.use.setText(text)
        w.show_memory()

    # Where things are kept

    def storage(self, v):
        root = Path(self.w.store.root)
        self.outputPath = storage.configured(root)
        self.outputText = label("")
        self.outputText.setMinimumWidth(1)
        inner = self.card(
            v,
            (
                tr("결과 저장 폴더"),
                self.outputText,
                btn(tr("폴더 바꾸기"), self.pick_output, "folder", "soft"),
            ),
        )
        row = QHBoxLayout()
        row.addStretch()
        self.outputDefault = btn(tr("기본 폴더로 되돌리기"), self.default_output, kind="soft")
        row.addWidget(self.outputDefault)
        row.addWidget(btn(tr("지금 폴더 열기"), lambda: self.open_folder(self.w.outputFolder), "arrow", "soft"))
        inner.addLayout(row)
        self.outputNote = label("", "notice")
        self.outputNote.setWordWrap(True)
        self.outputNote.setMinimumWidth(1)  # Long paths must not widen the page.
        v.addWidget(self.outputNote)
        self.storageRestart = btn(tr("지금 다시 시작"), self.restart_app, kind="primary")
        self.storageRestart.setEnabled(not self.w.busy)
        v.addWidget(self.storageRestart, 0, Qt.AlignRight)
        models = label(
            breakable(root) + "\n" + self.free(root) + "\n"
            + tr("앱에서 받은 모델과 실행 엔진이 여기에 있습니다. 다른 위치의 모델 파일은 '모델 관리'에서 직접 추가해 쓸 수 있습니다.")
        )  # fmt: skip
        models.setToolTip(str(root))  # The shown path has break points; copying it would carry them.
        models.setMinimumWidth(1)
        self.card(v, (tr("모델 폴더"), models, btn(tr("폴더 열기"), lambda: self.open_folder(root), "folder", "soft")))
        self.show_output()

    @staticmethod
    def free(folder):
        room = storage.space(folder)
        return tr("남은 공간 {0}", monitor.memory(room[0], room[1])) if room else ""

    @staticmethod
    def open_folder(folder):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def show_output(self):
        if not hasattr(self, "outputText"):
            return
        root = Path(self.w.store.root)
        chosen = Path(self.outputPath) if self.outputPath else storage.default_output(root)
        now = Path(self.w.outputFolder)
        lines = [breakable(chosen) + ("" if self.outputPath else "  ·  " + tr("기본")), self.free(chosen)]
        self.outputText.setToolTip(str(chosen))
        lines.append(tr("이미지, 영상, 백업 파일이 여기에 저장됩니다."))
        self.outputText.setText("\n".join(x for x in lines if x))
        self.outputDefault.setVisible(bool(self.outputPath))
        waiting = chosen != now
        saved = storage.configured(root)
        note = ""
        if waiting:
            note = tr("앱을 다시 시작하면 새 폴더에 저장합니다. 이전 결과는 지금 폴더에 그대로 남습니다.")
            if self.outputPath != saved:
                note = tr("'저장'을 누른 뒤 앱을 다시 시작하면 새 폴더에 저장합니다. 이전 결과는 지금 폴더에 그대로 남습니다.")
        elif saved and Path(saved) != now:
            note = tr("고른 폴더를 쓸 수 없어 기본 폴더에 저장하고 있습니다.") + "\n" + breakable(saved)
        self.outputNote.setText(note)
        self.outputNote.setVisible(bool(note))
        self.storageRestart.setVisible(waiting and self.outputPath == saved)

    def pick_output(self):
        start = self.outputPath or str(self.w.outputFolder)
        folder = QFileDialog.getExistingDirectory(self, tr("결과 저장 폴더"), start)
        if not folder:
            return
        folder = Path(folder)
        if not storage.usable(folder):
            self.note.setText(tr("이 폴더에는 저장할 수 없습니다. 다른 폴더를 고르세요."))
            return
        default = storage.default_output(self.w.store.root)
        self.outputPath = "" if folder.resolve() == default.resolve() else str(folder)
        self.show_output()
        self.changed()

    def default_output(self):
        self.outputPath = ""
        self.show_output()
        self.changed()

    # This PC

    def system(self, v):
        ram, swap, gpu = (
            psutil.virtual_memory(),
            psutil.swap_memory(),
            monitor.gpu_read(),
        )
        box, f = frame("settings", 16, 14)
        v.addWidget(box)

        def line(name, value):
            row = QHBoxLayout()
            row.addWidget(label(name))
            row.addStretch()
            row.addWidget(label(value, "author"))
            f.addLayout(row)

        line("RAM", monitor.memory(ram.total - ram.available, ram.total))
        if gpu:
            line("VRAM", monitor.memory(gpu["used"], gpu["total"]))
        line(tr("페이지 파일"), monitor.memory(swap.used, swap.total))
        active, planned, changed = monitor.page_files()
        line(tr("페이지 파일 위치"), active or tr("없음"))
        for place in planned:
            line(tr("Windows에 저장된 설정"), place)
        if changed:
            text = label(
                tr("페이지 파일 설정이 바뀌었습니다. PC를 다시 시작하면 적용됩니다."),
                "notice",
            )
            text.setWordWrap(True)
            v.addWidget(text)

    # Web page

    def web(self, v):
        from phone_link import panel

        box, inner = frame("settings", 16, 10)
        _, self.webShow = panel(self.w, inner, "cardtitle")
        v.addWidget(box)
        hint = label(tr("켜고 끄기는 저장을 누르지 않아도 바로 적용됩니다."))
        hint.setWordWrap(True)
        v.addWidget(hint)

    def saved(self, problem=""):
        self.note.setText(
            tr("설정을 저장하지 못했습니다. {0}", problem)
            if problem
            else tr("저장했습니다.")
        )

    def done(self, result):
        if self.tools.busy:
            self.tools.tip.setText(tr("작업이 끝난 뒤 닫을 수 있습니다."))
            return
        if not self.discarded and self.dirty():
            reply=QMessageBox.question(self,tr("설정"),tr("변경한 설정을 저장할까요?"),
                QMessageBox.Save|QMessageBox.Discard|QMessageBox.Cancel,QMessageBox.Cancel)
            if reply not in (QMessageBox.Save,QMessageBox.Discard) or (reply==QMessageBox.Save and not self.apply_changes()):return
        self.tools.probe.stop()
        if self.webShow and self.w.phone.changed is self.webShow:
            self.w.phone.changed = None
        super().done(result)


def settings_window(w, page="general"):
    window = SettingsWindow(w, page)
    w.configuring = True
    try:
        window.exec()
    finally:
        w.configuring = False
    window.deleteLater()
    w.proceed()
