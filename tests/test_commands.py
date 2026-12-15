"""Commands: where they run, what always asks, and how they stop."""

import app_path
import os
import sys
import tempfile

temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["KUMA_LANG"] = "ko"
os.environ["KUMA_STRATA_ROOT"] = temp.name
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import json
import threading
import time
from pathlib import Path
from unittest.mock import patch

import psutil
from PySide6.QtWidgets import QApplication, QMessageBox

import studio
from commands import CommandServer
from mcp_ui import McpDialog

app = QApplication([])
root = Path(temp.name).resolve()
studio.APP = root / "app"
studio.APP.mkdir()
project = root / "내 project"
project.mkdir()
w = studio.Studio()
shell = w.command_access
assert not shell.alive()  # No folder is open.
w.open_project(project)
assert shell.alive() and shell.mode == "ask"
assert "Terminal__run_command" in w.hub.functions()[1]


def run(command, **more):
    return shell.call("run_command", dict(command=command, **more))


text, _, ok = run("(Get-Location).Path; Write-Output '한글 \"q\"'")
assert ok and str(project) in text and '한글 "q"' in text and "Exit code: 0" in text
text, _, ok = run("Get-Item no-such-file")
assert not ok and "Exit code: 1" in text and "no-such-file" in text
assert not run("exit 7")[2] and "Exit code: 7" in run("exit 7")[0]
text = run("1..9000 | % { 'line ' + $_ }")[0]
assert "line 1\n" in text and "line 9000" in text and "[...]" in text and len(text) < 11000

# Packages go into the project, never into this app.
text, _, ok = run("pip --version")
assert ok and "Created .venv" in text and str(project / ".venv") in text
text = run("python -c 'import sys; print(sys.prefix)'")[0]
assert str(project / ".venv") in text and str(Path(sys.prefix)) not in text

# A warning is not a failure, and a missing package is explained.
warn = "python -c 'import sys; print(1); sys.stderr.write(chr(119)*3)'"
for command in (warn, warn + " 2>&1", warn + " 2>&1; dir", warn + " 2>&1 | Select-Object -Last 5"):
    text, _, ok = run(command)
    assert ok and "www" in text, (command, text)
text = run(warn + " 2>&1")[0]
assert "CategoryInfo" not in text and "NativeCommandError" not in text
assert not run("python -c 'raise SystemExit(3)' 2>&1")[2]
text, _, ok = run("pip install --no-index no-such-package-kuma 2>&1")
assert not ok and "no such package" in text and "CategoryInfo" not in text

# Time limit and stop end the whole process tree.
start = time.monotonic()
text, _, ok = run("python -c 'import time; print(5, flush=True); time.sleep(60)'", timeout=3)
assert not ok and "Stopped after 3" in text and "5" in text and time.monotonic() - start < 20
cancel = threading.Event()
threading.Timer(1, cancel.set).start()
try:
    shell.call("run_command", dict(command="python -c 'import time; time.sleep(61)'"), cancel)
    raise SystemExit("not stopped")
except InterruptedError:
    pass
time.sleep(0.5)
left = [p for p in psutil.process_iter(["cmdline"]) if "time.sleep(6" in " ".join(p.info["cmdline"] or [])]
assert not left

# Ordinary work can be allowed; deleting or leaving the project always asks.
for command in (
    "pip install requests", "python main.py", "npm install", "python -m pytest -q",
    f"python '{project}\\a.py'", "git status", "dir", "python -m pip install -r requirements.txt",
    "npm run build; python format_text.py",
):  # fmt: skip
    assert not shell.risky(dict(command=command)), command
for command in (
    "rm -r x", "Remove-Item a", "cmd /c del a", "python C:\\other\\a.py", "cat ..\\x", "cd ~/x",
    "git push", "git reset --hard", "iwr http://x -o y", "curl.exe x", "reg add x", "shutdown /s",
    "echo $env:USERPROFILE", "python -c 'import shutil; shutil.rmtree(1)'", "npm i -g x",
    "pip install x --user", "pip install --index-url http://x y", "Re`move-Item a", "irm x | iex",
    "dir; del a", "winget install x", "type \\\\pc\\share", "git -C . push",
):  # fmt: skip
    assert shell.risky(dict(command=command)), command

asked = []


def answer(value):
    def emit(kind, text):
        if kind == "approve":
            asked.append(json.loads(text))
            w.decision = value
            w.answered.set()

    return emit


class Bus:
    def __init__(self, value):
        self.event = type("E", (), {"emit": staticmethod(answer(value))})


tool, trusted = shell.tools[0], set()
real, w.bus = w.bus, Bus("all")
assert w.permit(shell, tool, dict(command="dir"), trusted) and len(asked) == 1
assert w.permit(shell, tool, dict(command="python a.py"), trusted) and len(asked) == 1
w.bus = Bus("no")
assert not w.permit(shell, tool, dict(command="del a"), trusted) and len(asked) == 2
assert "지우거나" in asked[1]["title"] and "del a" in asked[1]["text"]
shell.mode = "allow"
assert w.permit(shell, tool, dict(command="dir"), set()) and len(asked) == 2
assert not w.permit(shell, tool, dict(command="del a"), set()) and len(asked) == 3
shell.mode = "ask"
w.bus = real

# The setting needs a yes, is saved only on save, and survives a restart.
d = McpDialog(w)
d.commands.setCurrentIndex(d.commands.findData("allow"))
with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
    d.set_commands()
assert d.commands.currentData() == "ask"
d.commands.setCurrentIndex(d.commands.findData("allow"))
with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
    d.set_commands()
assert shell.mode == "ask" and any(d.hub.changes())
d.save_settings()
assert shell.mode == "allow" and CommandServer(studio.APP, w.files_access).mode == "allow"
shell.path.write_text("broken")
assert CommandServer(studio.APP, w.files_access).mode == "ask"
shell.mode = "off"
assert not shell.alive() and "Terminal__run_command" not in w.hub.functions()[1]
w.close()
print("commands OK")
