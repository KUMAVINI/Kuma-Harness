"""Window for adding MCP servers, checking their state and choosing tools."""

import json
import os
import subprocess as sp
import threading
from pathlib import Path

from lang import tr
from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import *
from interface import Combo, btn, frame, label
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
        row.addWidget(btn(tr("저장"), self.accept, kind="primary"))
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


class McpDialog(QDialog):
    def __init__(self, w):
        super().__init__(w)
        self.hub = w.hub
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
                    "대화 모델이 파일과 다른 프로그램을 다루게 합니다. 채팅 입력창 아래의 도구를 켜면 사용합니다."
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
        head = QHBoxLayout()
        self.heading = label("", "title")
        head.addWidget(self.heading)
        head.addStretch()
        self.enabled = QCheckBox(tr("사용"))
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
        self.tools.setSelectionMode(QAbstractItemView.NoSelection)
        self.tools.itemChanged.connect(self.tool_changed)
        p.addWidget(self.tools, 1)
        self.confirm = QCheckBox(tr("바꾸는 작업은 실행 전에 묻기"))
        self.confirm.toggled.connect(lambda on: self.change("confirm", on))
        p.addWidget(self.confirm)
        self.safe = QCheckBox(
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
        bottom.addWidget(self.tip, 1)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setFixedSize(105, 5)
        self.bar.setTextVisible(False)
        self.bar.hide()
        bottom.addWidget(self.bar)
        self.closeButton = btn(tr("닫기"), self.reject)
        bottom.addWidget(self.closeButton)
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
                row >= (1 if self.hub.files.project else 0)
            )
        )
        return pane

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
        files.save()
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
            files.save()
        self.fill()

    def remove_folder(self):
        files = self.hub.files
        row = self.folderList.currentRow() - (1 if files.project else 0)
        if 0 <= row < len(files.folders):
            del files.folders[row]
            files.save()
            self.fill()

    def server(self):
        row = self.items.currentRow() - 1  # The first row is file access.
        return self.hub.servers[row] if 0 <= row < len(self.hub.servers) else None

    def fill(self, select=None):
        row = (
            self.hub.servers.index(select) + 1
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
        for s in self.hub.servers:
            self.items.addItem(QListWidgetItem(self.title(s)))
        self.items.setCurrentRow(min(row, len(self.hub.servers)))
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
        self.access.setVisible(not s)
        if not s:
            self.show_folders()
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
            s.error
            if s.state == "error"
            else tr("연결됨 · 도구 {0}개", len(s.tools))
            if s.alive()
            else tr("도구를 켠 대화를 보낼 때 자동으로 연결합니다.")
        )
        if blender:
            self.show_steps(s)
        self.tools.clear()
        off = s.spec.get("off", [])
        for tool in s.tools:
            item = QListWidgetItem(tool["name"])
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked if tool["name"] in off else Qt.Checked)
            item.setToolTip(str(tool.get("description", "")).strip()[:700])
            self.tools.addItem(item)
        self.toolsLabel.setText(
            tr("사용할 도구") if s.tools else tr("연결하면 도구 목록이 나옵니다")
        )
        self.filling = False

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
            self.add,
            self.blender,
            self.closeButton,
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

        job.done.connect(done)
        job.run(task)

    def change(self, key, value):
        s = self.server()
        if self.filling or not s:
            return
        s.spec[key] = value
        self.hub.save()
        if key == "safe" or (key == "enabled" and not value):
            s.stop()  # Applied the next time the server starts.
        if key != "confirm":
            self.fill(s)

    def tool_changed(self, item):
        s = self.server()
        if self.filling or not s:
            return
        off = set(s.spec.get("off", []))
        (off.discard if item.checkState() == Qt.Checked else off.add)(item.text())
        s.spec["off"] = sorted(off)
        self.hub.save()

    def add_blender(self):
        self.fill(self.hub.add_blender())
        self.look_for_blender()

    def install(self):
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
        s = self.server()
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
            self.fill(s)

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
        s = self.server()
        s.stop()

        def finished(_, error):
            if not error:
                self.tip.setText(
                    tr("연결했습니다. 채팅 입력창 아래의 도구를 켜고 요청하세요.")
                )
            self.fill(s)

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
            s.stop()
            s.error = ""
            self.hub.save()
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
        self.probe.stop()
        super().reject()

    def closeEvent(self, e):
        if self.busy:
            e.ignore()
            self.reject()
        else:
            self.probe.stop()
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
