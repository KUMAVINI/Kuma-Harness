"""One settings window. Apply only explicitly saved changes."""

from pathlib import Path

import psutil
from PySide6.QtCore import QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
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
from library import CONTEXTS, LONG, CACHE_TYPES, cuda_available, found_loras, gguf_options, lora_args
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
MOVED = {"memory": "replies", "lora": "model"}  # Pages that are now part of another.


class Whole(QSpinBox):
    """Scrolling the page over a number never changes it."""

    def wheelEvent(self, event):
        event.ignore()


class Decimal(QDoubleSpinBox):
    def wheelEvent(self, event):
        event.ignore()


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
        self.resize(min(980, room.width() - 60), min(780, room.height() - 80))
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        rail, side = frame("rail", 14, 10)
        rail.setFixedWidth(214)
        side.addWidget(label(tr("설정"), "title"))
        self.nav = QListWidget()
        self.nav.setSpacing(2)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.nav.setAccessibleName(tr("설정"))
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
        for key, name, glyph, build in (
            ("general", tr("일반"), "settings", self.general),
            ("replies", tr("답변과 기억"), "chat", self.replies),
            ("model", tr("대화 모델"), "cpu", self.model),
            ("tools", tr("도구와 권한"), "plug", None),
            ("storage", tr("저장 위치"), "folder", self.storage),
            ("web", tr("웹페이지"), "phone", self.web),
            ("system", tr("PC 상태"), "chart", self.system),
        ):
            if key == "web" and not hasattr(w, "phone"):
                continue
            self.keys.append(key)
            self.nav.addItem(QListWidgetItem(icon(glyph), name))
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
        self.nav.setCurrentRow(self.keys.index(MOVED.get(page, page)))
        if page == "memory":  # From the chat's memory button, once the page has its size.
            QTimer.singleShot(0, self, lambda: self.repliesPage.verticalScrollBar().setValue(self.memoryTitle.y()))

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

    def fold(self, v, title):
        """Settings few need, closed until the line above them is pressed."""
        body, inside = frame("", 0, 0)
        body.hide()
        head = btn("▸  " + title, lambda: None, kind="soft")
        head.setStyleSheet("QPushButton{text-align:left}")
        head.setCheckable(True)
        head.setAccessibleName(title)

        def show(on):
            head.setText(("▾  " if on else "▸  ") + title)
            body.setVisible(on)

        head.toggled.connect(show)
        v.addWidget(head)
        v.addWidget(body)
        return head, inside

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
        self.chatTools.setEnabled(not self.w.busy)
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
        import updates

        self.updates = Switch("")
        self.updates.setChecked(updates.enabled())
        self.updates.setAccessibleName(tr("새 버전 알림"))
        self.updates.toggled.connect(self.changed)
        self.updateNote = label(tr("지금 버전 {0} · 하루 한 번 GitHub에서 확인합니다. 자동으로 설치하지 않습니다.", updates.VERSION))
        inner = self.card(v, (tr("새 버전 알림"), self.updateNote, self.updates))
        row = QHBoxLayout()
        row.addStretch()
        self.updateNow = btn(tr("지금 확인"), self.check_update, "arrow", "soft")
        row.addWidget(self.updateNow)
        inner.addLayout(row)
        import theme
        from theme_picker import ThemePicker

        box, inner = frame("settings", 16, 16)
        inner.addWidget(label(tr("테마"), "cardtitle"))
        inner.addWidget(label(tr("앱을 다시 시작하면 바뀝니다.")))
        self.theme = ThemePicker(saved.value("theme", theme.CURRENT))
        self.theme.picked.connect(lambda _key: self.changed())
        inner.addWidget(self.theme)
        v.addWidget(box)
        self.restart = btn(tr("지금 다시 시작"), self.restart_app, kind="primary")
        self.restart.setEnabled(not w.busy)
        self.restart.hide()
        v.addWidget(self.restart, 0, Qt.AlignRight)
        for box in (self.language, self.start, self.period):
            box.currentIndexChanged.connect(self.changed)

    def check_update(self):
        import updates

        def done(tag, error):
            self.updateNow.setEnabled(True)
            self.updateNote.setText(
                tr("확인하지 못했습니다. 인터넷 연결을 확인하세요.") if error
                else tr("새 버전 {0}이 나왔습니다. 왼쪽 아래 버튼으로 받는 페이지를 엽니다.", tag) if updates.newer(tag)
                else tr("지금 버전 {0}이 최신입니다.", updates.VERSION)
            )

        self.updateNow.setEnabled(False)
        self.updateNote.setText(tr("확인하는 중…"))
        updates.check(self.w, done)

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
        self.temperature = self.number(Decimal(), 0, 2, 0.1)
        self.top_p = self.number(Decimal(), 0, 1, 0.05)
        self.top_p.setSpecialValueText(tr("자동"))
        self.rounds = self.number(Whole(), 1, 200, 1)
        self.antirepeat = Switch("")
        self.antirepeat.setAccessibleName(tr("반복 억제"))
        self.collapse = Switch("")
        self.collapse.setAccessibleName(tr("반복 붕괴 감지"))
        v.addWidget(label(tr("답변 지침"), "cardtitle"))
        self.instructions = self.writing(72)
        self.instructions.setPlaceholderText(
            tr("예) 존댓말로 짧게 답해 줘. 파이썬 코드에는 타입 힌트를 넣어 줘.")
        )
        self.instructions.setAccessibleName(tr("답변 지침"))
        v.addWidget(self.instructions)
        v.addWidget(label(tr("답변"), "cardtitle"))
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
        )  # fmt: skip
        self.replyFold, more = self.fold(v, tr("답변 세부 설정"))
        self.card(
            more,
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
                tr("반복 억제"),
                tr("GGUF 모델이 앞에 쓴 말을 그대로 되풀이하지 않게 합니다. 대화와 워크플로 글쓰기에 함께 쓰입니다."),
                self.antirepeat,
            ),
            (
                tr("반복 붕괴 감지"),
                tr("같은 말이 끝없이 반복되면 멈춥니다. 워크플로 글쓰기는 한 번 다시 씁니다."),
                self.collapse,
            ),
            (
                tr("최대 도구 사용 횟수"),
                tr("답변 하나를 쓰는 동안 도구를 쓸 수 있는 최대 횟수"),
                self.rounds,
            ),
        )  # fmt: skip
        back = btn(tr("답변 설정을 처음 값으로"), self.reset_replies, "undo", "tiny")
        back.setToolTip(tr("답변 지침과 기억 설정은 그대로 둡니다."))
        v.addWidget(back, 0, Qt.AlignLeft)
        self.temperature.setToolTip("Temperature")
        self.top_p.setToolTip("Top P")
        self.reply.currentIndexChanged.connect(self.changed)
        self.think.currentIndexChanged.connect(self.changed)
        for box in (self.temperature, self.top_p, self.rounds):
            box.valueChanged.connect(self.changed)
        self.antirepeat.toggled.connect(self.changed)
        self.collapse.toggled.connect(self.changed)
        self.instructions.textChanged.connect(self.changed)
        self.memoryTitle = label(tr("기억"), "cardtitle")
        v.addWidget(self.memoryTitle)
        self.memory(v)

    def lora(self, v):
        """The LoRA of the model picked above. Only GGUF models take one."""
        self.loraDraft = {
            key: (entry.get("llm_lora", ""), entry.get("llm_lora_scale", 1.0))
            for key, entry in self.w.catalog.items.items() if entry["kind"] == "gguf"
        }  # fmt: skip
        self.loraBox, inside = frame("", 0, 12)
        self.loraFile = self.choice()
        self.loraStrength = self.number(Decimal(), 0.05, 2.0, 0.05)
        self.loraStrength.setKeyboardTracking(False)
        self.loraPath = label("")
        self.loraPath.setTextFormat(Qt.PlainText)
        self.loraPath.setWordWrap(True)
        self.loraPath.setTextInteractionFlags(Qt.TextSelectableByMouse)
        inside.addWidget(label("LoRA", "cardtitle"))
        layout = self.card(inside,
            (tr("LoRA 선택"), tr("원래 모델로 돌아가려면 사용 안 함을 선택하세요."), self.loraFile),
            (tr("적용 강도"), tr("기본값은 1.00입니다. 문체가 너무 강하면 값을 낮춰 보세요."), self.loraStrength),
            (tr("어댑터 파일"), tr("학습에 사용한 기본 모델과 일치하는 GGUF LoRA를 선택하세요."),
             btn(tr("파일 찾아보기"), self.browse_lora, "folder", "soft")))
        layout.addWidget(self.loraPath)
        v.addWidget(self.loraBox)
        self.loraFile.currentIndexChanged.connect(self.change_lora)
        self.loraStrength.valueChanged.connect(self.change_lora)

    def show_lora(self):
        key = self.memModel.currentData()
        entry = self.w.catalog.items[key]
        path, scale = self.loraDraft[key]
        box = self.loraFile
        box.blockSignals(True)
        self.loraStrength.blockSignals(True)
        box.clear()
        box.addItem(tr("사용 안 함"), "")
        for file in found_loras(self.w.catalog.root, entry):
            box.addItem(file.name, str(file))
        if path and box.findData(path) < 0:
            box.addItem(Path(path).name, path)
        box.setCurrentIndex(box.findData(path))
        self.loraStrength.setValue(scale)
        self.loraStrength.blockSignals(False)
        box.blockSignals(False)
        self.change_lora()

    def change_lora(self):
        path = self.loraFile.currentData() or ""
        self.loraDraft[self.memModel.currentData()] = (path, self.loraStrength.value())
        self.loraStrength.setEnabled(bool(path))
        self.loraPath.setText(path or tr("선택된 어댑터가 없습니다."))
        self.changed()

    def browse_lora(self):
        key = self.memModel.currentData()
        old, scale = self.loraDraft[key]
        path, _ = QFileDialog.getOpenFileName(self, tr("LoRA 파일 선택"),
            str(Path(old).parent if old else self.w.catalog.root), "GGUF LoRA (*.gguf)")
        if path:
            self.loraDraft[key] = (str(Path(path)), scale)
            self.show_lora()

    def model(self, v):
        """How each chat model is loaded: its size, engine, cache and LoRA."""
        w = self.w
        catalog, root = w.catalog, w.catalog.root
        self.key = w.model.currentData()
        # Each model keeps its own size, engine and cache; pick one here instead of in the chat.
        self.memModel = self.choice()
        self.modelDraft = {}
        for i in range(w.model.count()):
            key = w.model.itemData(i)
            if not key:
                continue
            self.memModel.addItem(w.model.itemText(i), key)
            own = self.own_model(key)
            backend, cache = gguf_options(root, catalog.items[key]) if own else (None, None)
            self.modelDraft[key] = dict(context=context_size(catalog, key), backend=backend, kv_cache=cache,
                                       basalt_kv=catalog.items.get(key, {}).get("basalt_kv", ""))
        self.memModel.setCurrentIndex(max(0, self.memModel.findData(self.key)))
        self.memModel.setEnabled(bool(self.modelDraft))
        self.context = self.choice()
        self.backend = self.choice()
        if cuda_available(root):
            self.backend.addItem("llama.cpp · CUDA", "cuda")
        if (root / "llama/llama-server.exe").is_file():
            self.backend.addItem("llama.cpp · Vulkan", "vulkan")
        self.kv_cache = self.choice(*((title, key) for key, title in CACHE_TYPES.items()))
        self.card(
            v,
            (tr("대화 모델"), tr("모델마다 따로 저장됩니다. 대화에서 쓰는 모델은 바뀌지 않습니다."), self.memModel),
            (
                tr("컨텍스트 크기"),
                tr(
                    "모델이 한 번에 읽을 수 있는 양입니다. 크게 하면 메모리를 더 쓰고, 다음 답변 때 모델을 다시 불러옵니다."
                ),
                self.context,
            ),
        )
        self.ggufCard = self.card(v,
            (tr("실행 엔진"), tr("저장하면 다음 답변부터 이 모델에 적용됩니다."), self.backend),
            (tr("KV 캐시"), tr("FP8과 INT8은 FP16보다 캐시 메모리를 적게 씁니다. INT4는 절반을 더 줄여 그래픽카드에 모델을 더 올리지만, 긴 글에서 앞 내용을 조금 덜 정확히 기억할 수 있습니다. 오류가 나면 FP16을 선택하세요."), self.kv_cache)).parentWidget()
        self.basaltCache = self.choice((tr("자동"), ""), ("FP8", "fp8"), ("FP16", "fp16"))
        self.basaltCard = self.card(v,
            (tr("실행 엔진"), "BASALT · CUDA", label("BASALT")),
            (tr("KV 캐시"), tr("저장하면 다음 답변부터 이 모델에 적용됩니다."), self.basaltCache),
        ).parentWidget()
        self.strataCard = self.card(v, (tr("실행 엔진"), tr("이 모델은 Strata 프로필로 실행됩니다. CUDA와 Vulkan 선택은 llama.cpp용 GGUF 모델에서만 가능합니다."), label("Strata · CUDA"))).parentWidget()
        self.lora(v)
        note = label(tr("바꾼 내용은 저장한 뒤 다음 답변부터 적용됩니다. 그때 모델을 다시 불러옵니다."))
        note.setWordWrap(True)
        v.addWidget(note)
        self.show_model()
        self.memModel.currentIndexChanged.connect(self.show_model)
        for control in (self.context, self.backend, self.kv_cache, self.basaltCache):
            control.currentIndexChanged.connect(self.change_model)

    def memory(self, v):
        """How much of the talk the model still reads, in any chat."""
        w = self.w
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

    def own_model(self, key):
        return self.w.catalog.items.get(key, {}).get("kind") == "gguf"

    def show_model(self):
        """Fill the size, engine and cache for the model picked on the model page."""
        key = self.memModel.currentData()
        draft = self.modelDraft.get(key)
        own = bool(key) and self.own_model(key)
        sizes = []
        if draft:
            most = CONTEXTS[-1] if own else full_context(self.w.catalog, key)
            # Less than 8K leaves the large models no room for tools.
            sizes = [x for x in CONTEXTS if x <= most and (own or x >= 8192)]
            sizes = sorted({*sizes, LONG.get(key, 0), draft["context"]} - {0})
        controls = (self.context, self.backend, self.kv_cache, self.basaltCache)
        for control in controls:
            control.blockSignals(True)
        self.context.clear()
        for x in sizes:
            self.context.addItem(f"{x // 1024}K", x)
        if draft:
            self.context.setCurrentIndex(self.context.findData(draft["context"]))
            if own:
                self.backend.setCurrentIndex(self.backend.findData(draft["backend"]))
                self.kv_cache.setCurrentIndex(self.kv_cache.findData(draft["kv_cache"]))
        self.basaltCache.setCurrentIndex(max(0, self.basaltCache.findData(draft["basalt_kv"] if draft else "")))
        for control in controls:
            control.blockSignals(False)
        self.context.setEnabled(bool(draft))
        self.ggufCard.setVisible(own)
        basalt = self.w.catalog.items.get(key, {}).get("kind") == "basalt"
        self.basaltCard.setVisible(basalt)
        self.strataCard.setVisible(bool(draft) and not own and not basalt)
        self.loraBox.setVisible(key in self.loraDraft)
        if key in self.loraDraft:
            self.show_lora()

    def change_model(self):
        key = self.memModel.currentData()
        if key not in self.modelDraft:
            return
        own = self.own_model(key)
        self.modelDraft[key] = dict(
            context=self.context.currentData(),
            backend=self.backend.currentData() if own else None,
            kv_cache=self.kv_cache.currentData() if own else None,
            basalt_kv=self.basaltCache.currentData(),
        )
        self.changed()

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
        self.antirepeat.setChecked(values["antirepeat"])
        self.collapse.setChecked(values["collapse"])

    def reset_replies(self):
        self.reply.setCurrentIndex(0)
        self.think.setCurrentIndex(0)
        self.temperature.setValue(0.3)
        self.top_p.setValue(0)
        self.rounds.setValue(40)
        self.antirepeat.setChecked(True)
        self.collapse.setChecked(True)

    def values(self):
        return dict(language=self.language.currentData(),theme=self.theme.value(),default_model=self.start.currentText(),
            interval=self.period.currentData(), budget=self.budget.currentData(),
            overflow=self.overflow.currentData(),log=self.log.isChecked(),
            reply=self.reply.currentData(),think=self.think.currentData(),temperature=round(self.temperature.value(),2),
            top_p=round(self.top_p.value(),2),rounds=self.rounds.value(),
            antirepeat=self.antirepeat.isChecked(),collapse=self.collapse.isChecked(),
            instructions=self.instructions.toPlainText()[:MAX_INSTRUCTIONS],
            summary=self.summary.toPlainText().strip(),drop=self.dropping,
            tools=self.chatTools.isChecked(), updates=self.updates.isChecked(),
            models={key: dict(draft) for key, draft in self.modelDraft.items()},
            loras=dict(self.loraDraft), output=self.outputPath)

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
        updates, sizes = {}, {}
        for key, now in values["models"].items():
            old = self.baseline["models"][key]
            if now["context"] != old["context"]:
                sizes[key] = now["context"]
            if now["backend"] is not None and (now["backend"], now["kv_cache"]) != (old["backend"], old["kv_cache"]):
                updates[key] = dict(w.catalog.items[key], backend=now["backend"], kv_cache=now["kv_cache"])
            if w.catalog.items.get(key, {}).get("kind") == "basalt" and now["basalt_kv"] != old["basalt_kv"]:
                updates[key] = dict(w.catalog.items[key], basalt_kv=now["basalt_kv"])
        if "loras" in delta:
            for key, (path, scale) in values["loras"].items():
                if self.baseline["loras"][key] == (path, scale):
                    continue
                entry = dict(updates.get(key, w.catalog.items[key]), llm_lora=path, llm_lora_scale=scale)
                try:
                    backend, _ = gguf_options(w.catalog.root, entry)
                    lora_args(w.catalog.root / ("llama-cuda" if backend == "cuda" else "llama"), entry)
                except (ValueError, OSError) as error:
                    self.memModel.setCurrentIndex(self.memModel.findData(key))
                    self.nav.setCurrentRow(self.keys.index("model"))
                    self.note.setText(str(error))
                    return False
                updates[key] = entry
        try:
            if any(self.tools.hub.changes()):
                from mcp_ui import ToolDraft
                self.tools.hub.commit()
                self.tools.hub=ToolDraft(w.hub)
                self.tools.fill()
            if "tools" in delta:
                w.toolsBox.setChecked(values["tools"])
                w.tools_clicked(values["tools"], from_settings=True)
            w.refresh_tool_label()
            general={k:delta[k] for k in ("language","theme","default_model","interval","tools") if k in delta}
            if "updates" in delta:general["update/check"]=values["updates"]
            if general:
                config=monitor.prefs()
                for key,value in general.items():
                    if key!="default_model" or value:config.setValue(key,value)
                config.sync()
                if config.status()!=QSettings.NoError:raise OSError("Windows")
                if "language" in general or "theme" in general:
                    import theme
                    self.restart.setVisible(self.language.currentData()!=CODE or self.theme.value()!=theme.CURRENT)
                if "updates" in delta and not values["updates"]:w.updateButton.hide()
                if "interval" in general and w.metrics and w.metrics.timer.isActive():w.metrics.set_rate()
            if "output" in delta:
                storage.save(self.w.store.root, values["output"])
            if updates:
                previous = {key: w.catalog.items[key] for key in updates}
                w.catalog.items.update(updates)
                try:
                    w.catalog.save()
                except OSError:
                    w.catalog.items.update(previous)
                    raise
            for key, size in sizes.items():
                w.catalog.set_context(key, size)
            if sizes:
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
        from leftovers import Leftovers

        box, inner = frame("settings", 16, 10)
        self.leftovers = Leftovers(self, inner)
        v.addWidget(box)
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
        from crashlog import CrashLog

        self.crashes = getattr(self.w, "crashes", None) or CrashLog(self.w.saved.parent)
        box, inner = frame("settings", 16, 10)
        inner.addWidget(label(tr("오류 기록"), "cardtitle"))
        hint = label(tr("앱이 갑자기 꺼지거나 오류가 나면 원인을 이 PC에만 적어 둡니다. 문제를 알릴 때 복사해 붙이세요. 복사할 때 Windows 사용자 이름은 가립니다."))
        hint.setWordWrap(True)
        inner.addWidget(hint)
        row = QHBoxLayout()
        self.crashOpen = btn(tr("기록 열기"), lambda: self.open_folder(self.crashes.path), "folder", "soft")
        self.crashCopy = btn(tr("기록 복사"), self.copy_crashes, "copy", "soft")
        for button in (self.crashOpen, self.crashCopy):
            button.setEnabled(self.crashes.path.is_file())
            row.addWidget(button)
        row.addStretch()
        inner.addLayout(row)
        v.addWidget(box)

    def copy_crashes(self):
        QApplication.clipboard().setText(self.crashes.text())
        self.note.setText(tr("오류 기록을 복사했습니다. 붙이기 전에 내용을 확인하세요."))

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
