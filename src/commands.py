"""Commands the chat model runs in the open project: installing, building, testing."""

import json
import os
import re
import shutil
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path

from lang import tr
from mcp_tools import ToolError, end_tree

MODES = ("allow", "ask", "off")
WAIT, LONGEST = 600, 3600  # Seconds.
FIRST, LAST = 2000, 8000  # Characters kept of a long output.

# Asked about every time, whatever the setting: hard to undo, or reaches outside the
# project. This catches plain mistakes; it is not a sandbox.
RISKY = re.compile(
    r"""(?ix)
    (?<![\w.-])(?:
        remove-item|ri|rm|del|erase|rd|rmdir|clear-content|clear-disk|format(?:-volume)?
        |diskpart|bcdedit|cipher|takeown|icacls|attrib|robocopy|move-item|mi|mv|move
        |reg|regedit|set-itemproperty|new-itemproperty|remove-itemproperty|setx
        |shutdown|restart-computer|stop-computer|logoff|stop-process|taskkill|kill|spps
        |sc|net|netsh|schtasks|register-scheduledtask|set-service|stop-service|new-service
        |start-process|saps|start|runas|cmd|powershell|pwsh|wsl|bash|mshta|rundll32|wmic
        |set-executionpolicy|set-mppreference|add-mppreference
        |invoke-expression|iex|invoke-webrequest|iwr|invoke-restmethod|irm|curl|wget
        |start-bitstransfer|bitsadmin|certutil|ssh|scp|sftp|ftp|send-mailmessage
        |winget|choco|scoop|msiexec|twine
    )(?:\.exe)?(?![\w-])
    |\bgit\s+(?:\S+\s+)*?(?:push|reset|clean|checkout|restore|rebase|filter-branch|stash|config)\b
    |\bnpm\s+(?:publish|login|adduser|unpublish)\b
    |\b(?:npm|pnpm|yarn)\b.*(?:\s-g\b|\s--global\b|\bglobal\b)
    |\bpip[\d.]*\s.*(?:--user|--target|--prefix|--break-system-packages|--index-url|--extra-index-url|\s-i\s|\s-t\s)
    |\brmtree\b|\bos\.(?:remove|unlink|rmdir|system)\b|\bunlink\(|frombase64|downloadstring|downloadfile
    |\[(?:system\.)?(?:io|net|reflection|diagnostics)\.
    """
)
PIP = re.compile(r"(?i)(?<![\w.-])(?:pip[\d.]*(?:\.exe)?|(?:python[\d.]*|py)(?:\.exe)?\s+(?:-\S+\s+)*-m\s+pip)\s")

TOOL = dict(
    name="run_command",
    action="run",
    description=(
        "Run one Windows PowerShell 5.1 command in the project folder and return its output and exit code. "
        "Use it to install packages (pip install, npm install), run scripts, build and test. "
        "Not for reading, searching or editing files; use the file tools."
    ),
    inputSchema=dict(
        type="object",
        properties={
            "command": dict(
                type="string",
                description="The command. Join steps with ; because && does not work.",
            ),
            "timeout": dict(
                type="integer",
                description=f"Seconds before it is stopped. Default {WAIT}, at most {LONGEST}.",
            ),
        },
        required=["command"],
    ),
)


# Errors are captured anyway, and PowerShell 5.1 turns "2>&1" into false failures.
MERGE = re.compile(r"\s*2>&1(?=\s*(?:;|$))", re.M)
MISSING = re.compile(r"(?i)no matching distribution found|could not find a version that satisfies")
MISSING_HINT = (
    "\n[PyPI has no such package for this Python version. Do not guess another name: use a package you are "
    "sure exists, or the standard library, or ask the user.]"
)


CHECK = dict(
    name="check_code", action="run",
    description="Check one project file without running its body. Python compilation + Ruff errors, or JS syntax. Fix the reported line and recheck.",
    inputSchema=dict(type="object", properties={"path": dict(type="string")}, required=["path"]),
)
DEV = dict(
    name="dev_tools", action="run",
    description="Locate the project interpreter, compilers, build and test tools before choosing a command.",
    inputSchema=dict(type="object", properties={}),
)


class CommandServer:
    """Looks like an MCP server to the rest of the app."""

    instructions = (
        "Install what the work needs yourself instead of asking the user to do it. Python packages go into the "
        "project's own .venv, which is created and used automatically, so just run pip install and python. "
        "Each command starts fresh in the project folder. Nothing can be typed while it runs, so pass options "
        "such as --yes. Do not start programs that keep running, such as servers; tell the user how to start them. "
        "Install only packages you are sure exist, by their exact name on PyPI or npm; a guessed name can be missing "
        "or be malware. After a change, check_code for Python/JS and run the relevant test or build with run_command. "
        "Read the last error, edit that same file and rerun the failed check. Do not create numbered copies. "
        "Exit 0 alone does not prove success: verify expected output, counts and contents. Report remaining failures. "
        "Run one command per call. Use npm.cmd on Windows."
    )
    error = ""

    def __init__(self, app, files, root=None):
        self.root = root or app.parent
        self.files = files
        self.path = app / "command-access.json"
        self.spec = {"id": "terminal", "name": "Terminal", "enabled": True}
        self.mode = "ask"
        try:
            saved = json.loads(self.path.read_text("utf-8-sig")).get("run")
            if saved in MODES:
                self.mode = saved
        except (OSError, ValueError, AttributeError):
            pass  # Asking is the safe choice.

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"run": self.mode}), "utf8")
        tmp.replace(self.path)

    @property
    def tools(self):
        return [TOOL, DEV] + ([CHECK] if self.files.reads() else [])

    def alive(self):
        return bool(self.files.project) and self.mode != "off"

    def start(self, cancel=None):
        pass

    def stop(self):
        pass

    def asks(self, item):
        return self.mode != "allow"

    def risky(self, arguments):
        """Whether to ask about this command even when commands are allowed."""
        command = str(arguments.get("command") or "")
        if RISKY.search(command) or "`" in command or "\\\\" in command:
            return True
        if re.search(r"\.\.(?:[\\/]|\s|$)|~[\\/]|\$(?:env:|home\b)|%\w+%|\bhk(?:lm|cu):", command, re.I):
            return True
        inside = str(self.files.project).casefold()
        found = re.findall(
            r"""(?i)"([a-z]:[^"]*)"|'([a-z]:[^']*)'|(?<![a-z])([a-z]:[^\s"';|]*)""", command
        )
        for path in map("".join, found):
            path = path.casefold().replace("/", "\\")
            if path != inside and not path.startswith(inside + "\\"):
                return True
        return False

    def preview(self, item, arguments):
        detail = arguments.get("command") if item["name"] == "run_command" else (
            item["name"] + " " + str(arguments.get("path", ""))
        )
        return tr("폴더: {0}", self.files.project) + "\n\n" + str(detail)

    def environment(self):
        """The user's environment without this app's own Python, plus the project's."""
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper() not in ("VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH", "__PYVENV_LAUNCHER__")
            and not k.upper().startswith(("KUMA_", "QT_"))
        }
        own = Path(sys.prefix).resolve()
        paths = [
            x
            for x in env.get("PATH", "").split(os.pathsep)
            if x and not Path(x).resolve().is_relative_to(own)
        ]
        # Keep project and user tools first. Only expose bundled binaries to child processes.
        for folder in ("git/cmd", "rea/node", "rea/jdk/bin"):
            if (self.root / folder).is_dir():
                paths.append(str(self.root / folder))
        venv = self.venv()
        if venv:
            paths.insert(0, str(venv / "Scripts"))
            env["VIRTUAL_ENV"] = str(venv)
        env.update(
            PATH=os.pathsep.join(paths),
            PYTHONUTF8="1",
            PIP_NO_INPUT="1",
            PIP_DISABLE_PIP_VERSION_CHECK="1",
            PIP_PROGRESS_BAR="off",
            GIT_TERMINAL_PROMPT="0",
        )
        return env

    def venv(self):
        for name in (".venv", "venv"):
            if (self.files.project / name / "Scripts/python.exe").is_file():
                return self.files.project / name
        return None

    def call(self, name, arguments, cancel=None):
        if not self.alive():
            raise ToolError("Running commands is turned off, or no project is open.")
        if name == "dev_tools":
            path = self.environment()["PATH"]
            names = "python.exe git.exe node.exe npm.cmd javac.exe java.exe gcc.exe clang.exe cl.exe cmake.exe dotnet.exe cargo.exe go.exe pytest.exe"
            lines = [f"{n}: {shutil.which(n, path=path) or 'missing'}" for n in names.split()]
            lines.append(f"Ruff: {self.ruff() or 'missing'}")
            return "\n".join(lines), [], True
        if name == "check_code":
            return self.check_code(arguments, cancel)
        if name != "run_command":
            raise ToolError("Unknown command tool.")
        command = str(arguments.get("command") or "").strip()
        if not command:
            raise ToolError("command is empty.")
        try:
            wait = min(LONGEST, max(1, int(arguments.get("timeout") or WAIT)))
        except (TypeError, ValueError):
            wait = WAIT
        note = ""
        if PIP.search(command + " ") and not self.venv():
            python = Path(sys.base_prefix) / "python.exe"
            code, output = self.run(
                [str(python), "-m", "venv", str(self.files.project / ".venv")], 300, cancel
            )
            if code:
                raise ToolError("The project's .venv could not be created.\n" + output)
            note = "[Created .venv for this project's packages.]\n"
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
            # A file, as a long or quoted command line would be changed on the way.
            script = Path(temp) / "command.ps1"
            script.write_text(
                "$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)\n"
                "$ProgressPreference = 'SilentlyContinue'\n"
                + MERGE.sub("", command)
                + "\n$ok = $?\nif ($LASTEXITCODE) { exit $LASTEXITCODE }\nif (-not $ok"
                # With 2>&1 left in a pipe, a mere warning makes $? false.
                + (" -and $LASTEXITCODE -ne 0" if "2>&1" in MERGE.sub("", command) else "")
                + ") { exit 1 }\n",
                "utf-8-sig",
            )
            shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
            code, output = self.run(
                [str(shell), "-NoLogo", "-NoProfile", "-NonInteractive",
                 "-ExecutionPolicy", "RemoteSigned", "-File", str(script)],
                wait,
                cancel,
            )  # fmt: skip
        if code and MISSING.search(output):
            output += MISSING_HINT
        if code is None:
            return f"{note}Stopped after {wait} seconds.\n{output}", [], False
        if code and not MISSING.search(output):
            output += "\n[Use the diagnostic above to fix the cause, then retry the same check after the change.]"
        return f"{note}Exit code: {code}\n{output or '(no output)'}", [], code == 0

    def ruff(self):
        bundled = Path(sys.prefix) / "Scripts/ruff.exe"
        return str(bundled) if bundled.is_file() else shutil.which("ruff.exe", path=self.environment()["PATH"])

    def check_code(self, arguments, cancel, *, automatic=False):
        if not self.files.reads():
            raise ToolError("File reading is disabled.")
        p, _ = self.files.locate(arguments.get("path"))
        if not p.is_relative_to(self.files.project) or not p.is_file():
            raise ToolError("Choose a source file in the open project.")
        suffix = p.suffix.lower()
        if suffix == ".py":
            venv = None if automatic else self.venv()
            python = (venv / "Scripts" if venv else Path(sys.base_prefix)) / "python.exe"
            checks = [[str(python), "-I", "-X", "utf8", "-S", "-c",
                       "import sys; p=sys.argv[1]; compile(open(p,'rb').read(),p,'exec')", str(p)]]
            if not automatic and (lint := self.ruff()):
                checks.append([lint, "check", "--isolated", "--no-cache", "--select", "E9,F63,F7,F82", str(p)])
        elif suffix in (".js", ".mjs", ".cjs"):
            node = shutil.which("node.exe", path=self.environment()["PATH"])
            if not node:
                raise ToolError("Node.js is unavailable.")
            checks = [[node, "--check", str(p)]]
        else:
            raise ToolError("Use run_command for this language's build or tests.")
        for argv in checks:
            code, output = self.run(argv, 30, cancel)
            if code != 0:
                status = "Timeout" if code is None else f"Exit code: {code}"
                return f"{status} ({Path(argv[0]).name})\n{output}\nFix this file and recheck.", [], False
        if automatic:
            return "Python syntax OK (Harness interpreter). Check behavior with a project test.", [], True
        return f"{p.name}: static checks passed. Run the relevant tests to verify behavior.", [], True

    def run(self, command, wait, cancel):
        """Return (exit code or None when stopped for time, output)."""
        with tempfile.TemporaryFile() as out:
            try:
                process = sp.Popen(
                    command,
                    cwd=self.files.project,
                    env=self.environment(),
                    stdin=sp.DEVNULL,
                    stdout=out,
                    stderr=sp.STDOUT,
                    creationflags=sp.CREATE_NO_WINDOW,
                )
            except OSError as e:
                raise ToolError(f"The command could not be started: {e}") from e
            until = time.monotonic() + wait
            code = None
            try:
                while code is None and time.monotonic() < until:
                    if cancel is not None and cancel.is_set():
                        raise InterruptedError(tr("중지됨"))
                    try:
                        code = process.wait(0.2)
                    except sp.TimeoutExpired:
                        pass
            finally:
                end_tree(process)
            size = out.seek(0, os.SEEK_END)
            out.seek(0)
            data = out.read(FIRST * 4)
            if size > (FIRST + LAST) * 4:
                out.seek(size - LAST * 4)
                data += b"\n[...]\n"
            data += out.read()
        text = data.decode("utf8", "replace").replace("\r\n", "\n").strip()
        if len(text) > FIRST + LAST:
            text = text[:FIRST] + "\n[...]\n" + text[-LAST:]
        return code, text
