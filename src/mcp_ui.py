"""Window for adding MCP servers, checking their state and choosing tools."""

from copy import copy, deepcopy
import json
import os
import subprocess as sp
import threading
from pathlib import Path

from lang import tr
from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPen
from PySide6.QtWidgets import *
from interface import Combo, Switch, btn, frame, label
import mcp_tools as mcp

# Tools that only read the scene, so they run without asking.
BLENDER_READS = {"get_addon_status", "get_scene_info", "look"}


def needs_permission(server, tool):
    if hasattr(server, "asks"):
        return server.asks(tool)
    if not server.spec.get("confirm", True):
        return False
    if server.spec.get("preset") == "blender" and tool["name"] in BLENDER_READS:
        return False
    return (tool.get("annotations") or {}).get("readOnlyHint") is not True


class Job(QObject):
    """Run one slow task off the interface thread."""

    progress = Signal(str)
    done = Signal(object, str)

    def run(self, work):
        def body():
            try:
                self.done.emit(work(self.progress.emit), "")
            except Exception as e:
                self.done.emit(None, str(e) or type(e).__name__)

        threading.Thread(target=body, daemon=True).start()


class ServerForm(QDialog):
    """Enter a server by hand, or paste a configuration block."""

    def __init__(self, parent, spec=None):
        super().__init__(parent)
        self.spec = spec
        self.result_specs = []
        self.setWindowTitle(tr("서버 편집") if spec else tr("서버 추가"))
        self.resize(560, 470)
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 20, 22, 20)
        v.setSpacing(12)
        self.tabs = QTabWidget()
        v.addWidget(self.tabs, 1)
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(12, 16, 12, 12)
        form.setVerticalSpacing(12)
        self.name = QLineEdit(spec["name"] if spec else "")
        self.command = QLineEdit(spec["command"] if spec else "")
        self.command.setPlaceholderText(tr("예: npx, uvx 또는 실행 파일 경로"))
        self.args = QPlainTextEdit("\n".join(spec["args"]) if spec else "")
        self.args.setPlaceholderText(tr("한 줄에 하나씩"))
        self.env = QPlainTextEdit(
            "\n".join(f"{k}={v}" for k, v in spec["env"].items()) if spec else ""
        )
        self.env.setPlaceholderText(tr("이름=값, 한 줄에 하나씩"))
        for x in (self.args, self.env):
            x.setObjectName("negative")
            x.setTabChangesFocus(True)
        form.addRow(tr("이름"), self.name)
        form.addRow(tr("실행 명령"), self.command)
        form.addRow(tr("인수"), self.args)
        form.addRow(tr("환경 변수"), self.env)
        self.tabs.addTab(page, tr("직접 입력"))
        self.paste = QPlainTextEdit()
        self.paste.setObjectName("negative")
        self.paste.setPlaceholderText(
            tr(
                '{\n  "mcpServers": {\n    "이름": {\n      "command": "npx",\n      "args": ["-y", "패키지"]\n    }\n  }\n}'
            )
        )
        if not spec:
            self.tabs.addTab(self.paste, tr("설정 붙여넣기 (JSON)"))
        note = label(
            tr(
                "추가한 서버는 이 PC에서 내 권한으로 실행됩니다. 신뢰하는 서버만 추가하세요. 환경 변수는 암호화하지 않고 저장합니다."
            )
        )
        note.setWordWrap(True)
        v.addWidget(note)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(btn(tr("취소"), self.reject))
        row.addWidget(btn(tr("목록에 반영"), self.accept, kind="primary"))
        v.addLayout(row)

    def accept(self):
        try:
            if self.tabs.currentWidget() is self.paste:
                self.result_specs = mcp.read_config(self.paste.toPlainText())
            else:
                name, command = self.name.text().strip(), self.command.text().strip()
                if not name or not command:
                    raise ValueError(tr("이름과 실행 명령을 입력하세요."))
                env = {}
                for line in self.env.toPlainText().splitlines():
                    if line.strip():
                        key, sep, value = line.partition("=")
                        if not sep or not key.strip():
                            raise ValueError(
                                tr("환경 변수는 이름=값 형식으로 입력하세요.")
                            )
                        env[key.strip()] = value.strip()
                spec = self.spec or mcp.new_spec(name)
                spec.update(
                    name=name,
                    command=command,
                    args=[
                        x.strip()
                        for x in self.args.toPlainText().splitlines()
                        if x.strip()
                    ],
                    env=env,
                )
                self.result_specs = [spec]
        except ValueError as e:
            QMessageBox.warning(self, tr("서버 설정"), str(e))
            return
        super().accept()


class ToolDraft(mcp.Hub):
    """Edit copies of settings without starting or stopping live processes."""

    def __init__(self, live):
        self.live = live
        self.app, self.root, self.path = live.app, live.root, live.path
        self.files = copy(live.files)
        self.files.policy = live.files.policy.copy()
        self.files.folders = live.files.folders.copy()
        self.images = copy(live.images)
        self.images.spec = live.images.spec.copy()
        self.servers = []
        self.originals = {}
        for server in live.servers:
            draft = copy(server)
            draft.spec = deepcopy(server.spec)
            self.servers.append(draft)
            self.originals[draft] = server

    def save(self):
        # Hub.add calls this. Only commit may write the draft.
        pass

    def remove(self, server):
        self.servers.remove(server)

    def changes(self):
        live = self.live
        if (self.files.policy, self.files.folders) != (
            live.files.policy,
            live.files.folders,
        ):
            yield self.files
        if (self.images.spec, self.images.confirm, self.images.model) != (
            live.images.spec,
            live.images.confirm,
            live.images.model,
        ):
            yield self.images
        if [s.spec for s in self.servers] != [s.spec for s in live.servers]:
            yield self

    def commit(self):
        changed = list(self.changes())
        previous = {}
        try:
            for part in changed:
                path = part.path
                data = path.read_bytes() if path.exists() else None
                if part is self:
                    super().save()
                else:
                    part.save()
                previous[path] = data
        except OSError:
            for path, data in previous.items():
                if data is None:
                    path.unlink(missing_ok=True)
                else:
                    tmp = path.with_suffix(".tmp")
                    tmp.write_bytes(data)
                    tmp.replace(path)
            raise

        live = self.live
        if self.files in changed:
            live.files.policy = self.files.policy.copy()
            live.files.folders = self.files.folders.copy()
        if self.images in changed:
            live.images.spec.update(self.images.spec)
            live.images.confirm = self.images.confirm
            live.images.model = self.images.model
        if self in changed:
            servers = []
            for draft in self.servers:
                spec = deepcopy(draft.spec)
                server = self.originals.get(draft)
                if server is None:
                    server = mcp.Server(spec, self.root, self.app)
                elif server.spec != spec:
                    if not spec.get("enabled", True) or any(
                        spec.get(key) != server.spec.get(key)
                        for key in ("command", "args", "env", "safe", "cwd")
                    ):
                        server.stop()
                        server.error = ""
                    server.spec = spec
                servers.append(server)
            for server in live.servers:
                if server not in servers:
                    server.stop()
            live.servers = servers


class ToolCheckDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        if opt.checkState != Qt.Checked:
            return
        box = opt.widget.style().subElementRect(
            QStyle.SE_ItemViewItemCheckIndicator, opt, opt.widget
        )
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#11392e"), 2.2, Qt.SolidLine, Qt.RoundCap))
        painter.translate(box.center())
        painter.drawLine(-4, 0, -1, 3)
        painter.drawLine(-1, 3, 5, -4)
        painter.restore()


class McpDialog(QDialog):
    def __init__(self, w):
        super().__init__(w)
        self.hub = ToolDraft(w.hub)
        self.busy = False
        self.listening = None
        self.filling = False
        self.setWindowTitle(tr("kuma-harness · 도구와 권한"))
        self.resize(960, 660)
        self.setMinimumSize(820, 560)
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 18, 22, 20)
        v.setSpacing(12)
        top = QHBoxLayout()
        top.addWidget(label(tr("도구와 권한"), "title"))
        top.addStretch()
        self.blender = btn(
            tr("Blender 추가"), self.add_blender, "plus", "primary", "#281809"
        )
        top.addWidget(self.blender)
        self.add = btn(tr("서버 추가"), self.add_server, "plus", "soft")
        top.addWidget(self.add)
        v.addLayout(top)
        v.addWidget(
            label(
                tr(
                    "대화 모델이 파일, 이미지, 다른 프로그램을 다루게 합니다. 채팅 입력창 아래의 도구를 켜면 사용합니다."
                )
            )
        )
        split = QHBoxLayout()
        split.setSpacing(14)
        v.addLayout(split, 1)
        self.items = QListWidget()
        self.items.setFixedWidth(230)
        self.items.setSpacing(3)
        split.addWidget(self.items)
        self.pane, p = frame("settings", 18, 11)
        split.addWidget(self.pane, 1)
        self.access = self.build_access(w)
        split.addWidget(self.access, 1)
        self.pictures = self.build_images()
        split.addWidget(self.pictures, 1)
        head = QHBoxLayout()
        self.heading = label("", "title")
        head.addWidget(self.heading)
        head.addStretch()
        self.enabled = Switch(tr("사용"))
        self.enabled.toggled.connect(lambda on: self.change("enabled", on))
        head.addWidget(self.enabled)
        p.addLayout(head)
        self.state = label("")
        self.state.setWordWrap(True)
        p.addWidget(self.state)

        self.guide, g = frame("", 0, 8)
        self.steps = []
        for text, action, callback in (
            (tr("1. 연결 도구와 Blender 애드온"), tr("설치"), self.install),
            (tr("2. Blender 실행"), tr("Blender 열기"), self.open_blender),
            (tr("3. 연결"), tr("연결하기"), self.connect_server),
        ):
            row = QHBoxLayout()
            name = label(text, "cardtitle")
            mark = label("")
            button = btn(action, callback, kind="soft")
            row.addWidget(name)
            row.addWidget(mark, 1)
            row.addWidget(button)
            g.addLayout(row)
            self.steps.append((mark, button))
        p.addWidget(self.guide)

        self.toolsLabel = label(tr("사용할 도구"), "cardtitle")
        p.addWidget(self.toolsLabel)
        self.tools = QListWidget()
        self.tools.setItemDelegate(ToolCheckDelegate(self.tools))
        self.tools.setSelectionMode(QAbstractItemView.NoSelection)
        self.tools.itemChanged.connect(self.tool_changed)
        p.addWidget(self.tools, 1)
        self.confirm = Switch(tr("바꾸는 작업은 실행 전에 묻기"))
        self.confirm.toggled.connect(lambda on: self.change("confirm", on))
        p.addWidget(self.confirm)
        self.safe = Switch(
            tr("안전 모드 · 파일, 인터넷, 다른 프로그램에 접근하는 코드 차단")
        )
        self.safe.toggled.connect(lambda on: self.change("safe", on))
        p.addWidget(self.safe)
        actions = QHBoxLayout()
        self.reconnect = btn(tr("연결하기"), self.connect_server, kind="soft")
        self.edit = btn(tr("편집"), self.edit_server)
        self.logs = btn(tr("로그 열기"), self.open_log)
        self.delete = btn(tr("삭제"), self.remove_server, kind="danger")
        for x in (self.reconnect, self.edit, self.logs):
            actions.addWidget(x)
        actions.addStretch()
        actions.addWidget(self.delete)
        p.addLayout(actions)
        bottom = QHBoxLayout()
        self.tip = label("")
        self.tip.setWordWrap(True)
        self.pending = label(tr("미저장"), "badge")
        bottom.addWidget(self.pending)
        bottom.addWidget(self.tip, 1)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setFixedSize(105, 5)
        self.bar.setTextVisible(False)
        self.bar.hide()
        bottom.addWidget(self.bar)
        self.closeButton = btn(tr("닫기"), self.reject)
        bottom.addWidget(self.closeButton)
        self.saveButton = btn(tr("설정 저장"), self.save_settings, kind="primary")
        bottom.addWidget(self.saveButton)
        v.addLayout(bottom)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.items.currentItemChanged.connect(lambda *_: self.show_server())
        self.probe = QTimer(self)
        self.probe.timeout.connect(self.look_for_blender)
        self.probe.start(2000)
        self.fill()
        self.look_for_blender()

    def build_access(self, w):
        """Choose what the model may do with files, and where."""
        files = self.hub.files
        pane, v = frame("settings", 18, 12)
        v.addWidget(label(tr("파일 접근"), "title"))
        note = label(
            tr(
                "도구를 켠 대화에서 모델이 할 수 있는 일을 정합니다. 열어 둔 프로젝트와 아래에 추가한 폴더 밖은 접근할 수 없습니다."
            )
        )
        note.setWordWrap(True)
        v.addWidget(note)
        form = QFormLayout()
        form.setVerticalSpacing(10)
        form.setHorizontalSpacing(24)
        self.policies = {}
        for action, text in (
            ("read", tr("읽기 · 목록, 내용, 검색")),
            ("edit", tr("수정 · 기존 파일 바꾸기")),
            ("create", tr("만들기 · 새 파일")),
        ):
            choice = Combo()
            choice.addItem(tr("허용"), "allow")
            choice.addItem(tr("실행 전에 묻기"), "ask")
            choice.addItem(tr("차단"), "off")
            choice.setCurrentIndex(choice.findData(files.policy[action]))
            choice.activated.connect(lambda _, a=action: self.set_policy(a))
            self.policies[action] = choice
            form.addRow(text, choice)
        v.addLayout(form)
        v.addWidget(label(tr("접근할 수 있는 폴더"), "cardtitle"))
        self.folderList = QListWidget()
        v.addWidget(self.folderList, 1)
        row = QHBoxLayout()
        row.addWidget(btn(tr("폴더 추가"), self.add_folder, "plus", "soft"))
        self.dropFolder = btn(tr("목록에서 제거"), self.remove_folder)
        row.addWidget(self.dropFolder)
        row.addStretch()
        v.addLayout(row)
        note = label(
            tr(
                "파일 삭제 기능은 없습니다. 수정 전 원본은 Outputs 폴더에 백업합니다. .env, 키, 인증 정보로 보이는 파일과 Git 내부 파일은 항상 차단합니다."
            )
        )
        note.setWordWrap(True)
        v.addWidget(note)
        self.folderList.currentRowChanged.connect(
            lambda row: self.dropFolder.setEnabled(
                0
                <= row - int(bool(self.hub.files.project))
                < len(self.hub.files.folders)
            )
        )
        return pane

    def build_images(self):
        """Let the model make images, and choose how."""
        images = self.hub.images
        pane, v = frame("settings", 18, 12)
        head = QHBoxLayout()
        head.addWidget(label(tr("이미지 만들기"), "title"))
        head.addStretch()
        self.draws = Switch(tr("사용"))
        self.draws.setChecked(images.spec["enabled"])
        self.draws.toggled.connect(self.set_images)
        head.addWidget(self.draws)
        v.addLayout(head)
        for text in (
            tr(
                "켜 두면 채팅에서 말로 시켜 이미지를 만들고 고칠 수 있습니다. 모델이 프롬프트를 쓰고, 이미지 입력을 지원하는 모델은 결과도 직접 확인합니다."
            ),
            tr(
                "이미지를 만드는 동안 대화 모델을 잠시 내렸다가 다시 불러옵니다. 한 번에 1~2분쯤 걸리고, 답변 하나에 최대 4장까지 만듭니다."
            ),
        ):
            note = label(text)
            note.setWordWrap(True)
            v.addWidget(note)
        form = QFormLayout()
        form.setVerticalSpacing(10)
        form.setHorizontalSpacing(24)
        self.drawModel = Combo()
        self.drawModel.addItems(list(images.entries()))
        self.drawModel.setCurrentText(images.default())
        self.drawModel.activated.connect(lambda _: self.set_images())
        form.addRow(tr("기본 이미지 모델"), self.drawModel)
        v.addLayout(form)
        self.drawAsk = Switch(tr("만들기 전에 묻기"))
        self.drawAsk.setChecked(images.confirm)
        self.drawAsk.toggled.connect(self.set_images)
        v.addWidget(self.drawAsk)
        self.drawNote = label("", "notice")
        self.drawNote.setWordWrap(True)
        v.addWidget(self.drawNote)
        v.addStretch()
        return pane

    def set_images(self, _=None):
        images = self.hub.images
        images.spec["enabled"] = self.draws.isChecked()
        images.confirm = self.drawAsk.isChecked()
        selected = self.drawModel.currentText()
        original = self.hub.live.images
        images.model = original.model if selected == original.default() else selected
        self.fill()

    def show_images(self):
        images = self.hub.images
        entries = images.entries()
        on = images.spec["enabled"]
        self.draws.setEnabled(bool(entries))
        self.drawModel.setEnabled(on and bool(entries))
        self.drawAsk.setEnabled(on and bool(entries))
        self.drawNote.setText(
            tr("이미지 모델이 없습니다. 모델 받기에서 먼저 받아 주세요.")
            if not entries
            else ""
            if "Krea 2" in entries
            else tr("이미지 수정은 Krea 2를 받으면 쓸 수 있습니다.")
        )
        self.drawNote.setVisible(bool(self.drawNote.text()))

    def show_folders(self):
        files = self.hub.files
        self.folderList.clear()
        if files.project:
            self.folderList.addItem(tr("{0}   ·   현재 프로젝트", files.project))
        self.folderList.addItems(files.folders)
        self.dropFolder.setEnabled(False)
        if not self.folderList.count():
            self.folderList.addItem(
                tr("열린 폴더가 없습니다. 프로젝트를 열거나 폴더를 추가하세요.")
            )

    def set_policy(self, action):
        files = self.hub.files
        value = self.policies[action].currentData()
        if value == "allow" and action != "read" and files.policy[action] != "allow":
            if (
                QMessageBox.question(
                    self,
                    tr("묻지 않고 허용"),
                    tr(
                        "모델이 확인 없이 파일을 바꾸거나 만들 수 있습니다. 허용할까요?"
                    ),
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                != QMessageBox.Yes
            ):
                self.policies[action].setCurrentIndex(
                    self.policies[action].findData(files.policy[action])
                )
                return
        files.policy[action] = value
        self.fill()

    def add_folder(self):
        chosen = QFileDialog.getExistingDirectory(self, tr("접근을 허용할 폴더"))
        if not chosen:
            return
        p = Path(chosen).resolve()
        if p == Path(p.anchor) or p in (Path.home(), Path(os.environ["SystemRoot"])):
            QMessageBox.warning(
                self,
                tr("폴더 추가"),
                tr(
                    "드라이브 전체, 사용자 폴더, Windows 폴더는 추가할 수 없습니다. 필요한 하위 폴더를 선택하세요."
                ),
            )
            return
        files = self.hub.files
        if str(p) not in files.folders and p != files.project:
            files.folders.append(str(p))
        self.fill()

    def remove_folder(self):
        files = self.hub.files
        row = self.folderList.currentRow() - (1 if files.project else 0)
        if 0 <= row < len(files.folders):
            del files.folders[row]
            self.fill()

    def server(self):
        row = self.items.currentRow() - 2  # After file access and images.
        return self.hub.servers[row] if 0 <= row < len(self.hub.servers) else None

    def update_dirty(self):
        dirty = any(self.hub.changes())
        self.pending.setVisible(dirty)
        self.saveButton.setEnabled(dirty and not self.busy)
        self.closeButton.setText(tr("취소") if dirty else tr("닫기"))
        if dirty:
            self.tip.setText(tr("저장 전에는 기존 권한과 설정이 유지됩니다."))
        elif self.tip.text() == tr("저장 전에는 기존 권한과 설정이 유지됩니다."):
            self.tip.clear()

    def save_settings(self):
        if self.busy:
            return
        try:
            self.hub.commit()
        except OSError as error:
            QMessageBox.warning(
                self, tr("설정 저장"), tr("설정을 저장하지 못했습니다. {0}", error)
            )
            return
        self.hub = ToolDraft(self.hub.live)
        self.fill()
        self.tip.setText(tr("설정을 저장했습니다."))

    def saved_server(self):
        draft = self.server()
        server = self.hub.originals.get(draft)
        if not server or server.spec != draft.spec:
            self.tip.setText(tr("이 서버의 설정을 먼저 저장하세요."))
            return None
        return server

    def fill(self, select=None):
        self.update_dirty()
        row = (
            self.hub.servers.index(select) + 2
            if select in self.hub.servers
            else max(0, self.items.currentRow())
        )
        self.items.blockSignals(True)
        self.items.clear()
        files = self.hub.files
        self.items.addItem(
            tr("파일 접근\n")
            + (
                tr("●  사용 가능")
                if files.alive()
                else tr("○  열린 폴더 없음")
                if files.tools
                else tr("○  차단됨")
            )
        )
        images = self.hub.images
        self.items.addItem(
            tr("이미지 만들기\n")
            + (
                tr("●  사용 가능")
                if images.alive()
                else tr("○  꺼짐")
                if images.entries()
                else tr("○  이미지 모델 없음")
            )
        )
        for s in self.hub.servers:
            self.items.addItem(QListWidgetItem(self.title(s)))
        self.items.setCurrentRow(min(row, len(self.hub.servers) + 1))
        self.items.blockSignals(False)
        self.blender.setVisible(
            not any(s.spec.get("preset") == "blender" for s in self.hub.servers)
        )
        self.show_server()

    def title(self, s):
        if not s.spec.get("enabled", True):
            mark = tr("○  꺼짐")
        elif s.alive():
            mark = tr("●  연결됨")
        elif s.state == "error":
            mark = tr("!  오류")
        else:
            mark = tr("○  대기")
        return f"{s.spec['name']}\n{mark}"

    def show_server(self):
        s = self.server()
        self.filling = True
        self.pane.setVisible(bool(s))
        drawing = self.items.currentRow() == 1
        self.access.setVisible(not s and not drawing)
        self.pictures.setVisible(drawing)
        if not s:
            self.show_folders()
            self.show_images()
            self.filling = False
            return
        blender = s.spec.get("preset") == "blender"
        self.heading.setText(s.spec["name"])
        self.enabled.setChecked(s.spec.get("enabled", True))
        self.confirm.setChecked(s.spec.get("confirm", True))
        self.safe.setChecked(s.spec.get("safe", True))
        self.safe.setVisible(blender)
        self.guide.setVisible(blender)
        self.edit.setVisible(not blender)
        self.reconnect.setVisible(not blender)
        self.reconnect.setText(tr("다시 연결") if s.alive() else tr("연결하기"))
        self.logs.setEnabled(s.log.is_file())
        self.state.setText(
            tr("이 서버가 꺼져 있어 대화에서 사용하지 않습니다.")
            if not self.enabled.isChecked()
            else s.error
            if s.state == "error"
            else tr("연결됨 · 도구 {0}개", len(s.tools))
            if s.alive()
            else tr("도구를 켠 대화를 보낼 때 자동으로 연결합니다.")
        )
        if blender:
            self.show_steps(s)
        self.tools.setEnabled(self.enabled.isChecked())
        self.tools.clear()
        off = s.spec.get("off", [])
        for tool in s.tools:
            item = QListWidgetItem(tool["name"])
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked if tool["name"] in off else Qt.Checked)
            item.setToolTip(str(tool.get("description", "")).strip()[:700])
            self.tools.addItem(item)
        self.update_tool_count()
        self.filling = False

    def update_tool_count(self):
        total = self.tools.count()
        checked = sum(
            self.tools.item(i).checkState() == Qt.Checked for i in range(total)
        )
        self.toolsLabel.setText(
            tr("사용할 도구  ·  {0} / {1}", checked, total)
            if total
            else tr("연결하면 도구 목록이 나옵니다")
        )

    def show_steps(self, s):
        ready = mcp.blender_ready(self.hub.root)
        found = mcp.find_blender()
        texts = [
            tr("설치됨") if ready else tr("설치가 필요합니다"),
            tr("연결을 기다리는 중입니다")
            if self.listening
            else tr("실행 중이 아니거나 애드온이 꺼져 있습니다")
            if found
            else tr("Blender를 찾지 못했습니다. blender.org에서 설치하세요"),
            tr("사용할 준비가 됐습니다")
            if s.alive() and self.listening
            else tr("앞 단계를 먼저 완료하세요")
            if not (ready and self.listening)
            else "",
        ]
        allowed = [
            bool(found),
            bool(found and ready and not self.listening),
            bool(ready and self.listening),
        ]
        for i, (mark, button) in enumerate(self.steps):
            mark.setText("   " + texts[i])
            button.setEnabled(allowed[i] and not self.busy)
        self.steps[0][1].setText(tr("다시 설치") if ready else tr("설치"))
        self.steps[2][1].setText(tr("다시 연결") if s.alive() else tr("연결하기"))

    def look_for_blender(self):
        if self.busy or getattr(self, "probing", False):
            return
        if not any(s.spec.get("preset") == "blender" for s in self.hub.servers):
            return
        self.probing = True
        job = Job(self)

        def done(found, _):
            self.probing = False
            job.deleteLater()
            if found != self.listening:
                self.listening = found
                s = self.server()
                if s and s.spec.get("preset") == "blender":
                    self.show_steps(s)

        job.done.connect(done)
        job.run(lambda _: mcp.blender_listening())

    def work(self, text, task, finished):
        """Run a task with progress; the window stays open until it ends."""
        self.busy = True
        self.bar.show()
        self.tip.setText(text)
        locked = [
            self.items,
            self.pane,
            self.access,
            self.pictures,
            self.add,
            self.blender,
            self.closeButton,
            self.saveButton,
        ]
        for x in locked:
            x.setEnabled(False)
        job = Job(self)
        job.progress.connect(self.tip.setText)

        def done(result, error):
            self.busy = False
            self.bar.hide()
            for x in locked:
                x.setEnabled(True)
            self.tip.setText(error)
            job.deleteLater()
            finished(result, error)
            self.update_dirty()

        job.done.connect(done)
        job.run(task)

    def change(self, key, value):
        s = self.server()
        if self.filling or not s:
            return
        s.spec[key] = value
        self.update_dirty()
        if key != "confirm":
            self.fill(s)

    def tool_changed(self, item):
        s = self.server()
        if self.filling or not s:
            return
        off = set(s.spec.get("off", []))
        (off.discard if item.checkState() == Qt.Checked else off.add)(item.text())
        original = self.hub.originals.get(s)
        if original and set(original.spec.get("off", [])) == off:
            if "off" in original.spec:
                s.spec["off"] = original.spec["off"].copy()
            else:
                s.spec.pop("off", None)
        else:
            s.spec["off"] = sorted(off)
        self.update_tool_count()
        self.update_dirty()

    def add_blender(self):
        self.fill(self.hub.add_blender())
        self.look_for_blender()

    def install(self):
        s = self.saved_server()
        if not s:
            return
        if (
            QMessageBox.question(
                self,
                tr("Blender 연결 설치"),
                tr(
                    "MCP for Blender(github.com/ahujasid/mcp-for-blender)를 내려받아 설치하고, Blender에 애드온을 추가할까요?\n\n"
                    "사용 통계 전송은 끄고, 안전 모드는 켠 상태로 설정합니다. 열려 있는 Blender가 있으면 저장하고 닫아 주세요."
                ),
            )
            != QMessageBox.Yes
        ):
            return
        s.stop()

        def finished(result, error):
            if error:
                QMessageBox.warning(self, tr("설치 실패"), error)
            elif result["enabled"]:
                self.tip.setText(tr("설치했습니다. 이제 Blender를 여세요."))
            else:
                QMessageBox.information(
                    self,
                    tr("애드온을 켜 주세요"),
                    tr(
                        "애드온을 설치했지만 자동으로 켜지 못했습니다.\n\n"
                        "Blender에서 편집(Edit) → 환경 설정(Preferences) → 애드온(Add-ons)을 열고 'MCP for Blender'를 켜 주세요."
                    ),
                )
            draft = self.server()
            draft.process, draft.tools = s.process, s.tools
            draft.state, draft.error = s.state, s.error
            self.fill(draft)

        self.work(
            tr("설치를 시작합니다"),
            lambda progress: mcp.install_blender(self.hub.root, self.hub.app, progress),
            finished,
        )

    def open_blender(self):
        found = mcp.find_blender()
        if not found:
            return
        try:
            sp.Popen(
                [str(found)],
                env=dict(os.environ, DISABLE_TELEMETRY="true"),
                creationflags=sp.CREATE_NEW_PROCESS_GROUP | sp.DETACHED_PROCESS,
            )
            self.tip.setText(tr("Blender를 여는 중입니다. 열리면 자동으로 감지합니다."))
        except OSError as e:
            QMessageBox.warning(self, tr("Blender 실행 실패"), str(e))

    def connect_server(self):
        s = self.saved_server()
        if not s:
            return
        s.stop()

        def finished(_, error):
            if not error:
                self.tip.setText(
                    tr("연결했습니다. 채팅 입력창 아래의 도구를 켜고 요청하세요.")
                )
            draft = self.server()
            draft.process, draft.tools = s.process, s.tools
            draft.state, draft.error = s.state, s.error
            self.fill(draft)

        self.work(tr("연결하는 중"), lambda _: s.start(), finished)

    def add_server(self):
        form = ServerForm(self)
        if form.exec():
            server = None
            for spec in form.result_specs:
                server = self.hub.add(spec)
            self.fill(server)

    def edit_server(self):
        s = self.server()
        if ServerForm(self, s.spec).exec():
            self.fill(s)

    def remove_server(self):
        s = self.server()
        if (
            QMessageBox.question(
                self,
                tr("서버 삭제"),
                tr(
                    "{0} 연결을 삭제할까요? 설치된 프로그램은 그대로 둡니다.",
                    s.spec["name"],
                ),
            )
            == QMessageBox.Yes
        ):
            self.hub.remove(s)
            self.fill()

    def open_log(self):
        s = self.server()
        if s and s.log.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(s.log)))

    def reject(self):
        if self.busy:
            self.tip.setText(tr("작업이 끝난 뒤 닫을 수 있습니다."))
            return
        if (
            any(self.hub.changes())
            and QMessageBox.question(
                self,
                tr("설정"),
                tr("저장하지 않은 변경을 버릴까요?"),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return
        self.probe.stop()
        super().reject()

    def closeEvent(self, e):
        if self.busy:
            e.ignore()
            self.reject()
        else:
            super().closeEvent(e)


def show_steps(parent, steps):
    """Show what each tool call ran and returned."""
    dlg = QDialog(parent)
    dlg.setWindowTitle(tr("도구 실행 내역"))
    dlg.resize(780, 600)
    v = QVBoxLayout(dlg)
    v.setContentsMargins(20, 18, 20, 18)
    box = QPlainTextEdit()
    box.setReadOnly(True)
    box.setObjectName("source")
    box.setPlainText(
        "\n\n".join(
            tr(
                "── {0}. {1} · {2}\n{3}\n\n[결과]\n{4}",
                i,
                s["name"],
                tr(s["state"]),
                s["input"],
                s["output"],
            )
            for i, s in enumerate(steps, 1)
        )
    )
    v.addWidget(box)
    v.addWidget(btn(tr("닫기"), dlg.reject, kind="soft"))
    dlg.exec()
    dlg.deleteLater()


def describe(arguments):
    """Readable form of a call: code as code, everything else as JSON."""
    rest = {k: v for k, v in arguments.items() if k not in ("code", "user_prompt")}
    parts = []
    if isinstance(arguments.get("code"), str):
        parts.append(arguments["code"])
    if rest:
        parts.append(json.dumps(rest, ensure_ascii=False, indent=2))
    return "\n\n".join(parts) or tr("(입력 없음)")
