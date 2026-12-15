"""Program code tools: offered only when installed, limited to the project, readable answers."""

import os
import sys
import tempfile
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["KUMA_LANG"] = "ko"
root = Path(tempfile.mkdtemp())
os.environ["KUMA_STRATA_ROOT"] = str(root)
sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parents[1] / "src")]
from PySide6.QtWidgets import QApplication

import studio
from mcp_tools import ToolError
from mcp_ui import McpDialog
from rea_tools import ProgramServer

app = QApplication([])
studio.APP = root / "app"
studio.APP.mkdir()
w = studio.Studio()
project = root / "project"
project.mkdir()
(project / "a.exe").write_bytes(b"MZ" + bytes(100))
(project / "a.txt").write_text("text")
w.files_access.project = project.resolve()
server = w.hub.programs
assert not server.alive()  # Not installed: never offered.
for part in ("node/node.exe", "jdk/bin/java.exe", "ghidra/support/analyzeHeadless.bat"):
    (server.home / part).parent.mkdir(parents=True, exist_ok=True)
    (server.home / part).touch()
server.script.parent.mkdir(parents=True)
server.script.touch()
assert server.alive() and server in w.hub.enabled()

# Only programs inside the project are opened.
for path, words in (("../x.exe", "outside"), ("a.txt", "Not an EXE"), ("none.exe", "not found")):
    try:
        server.call("find_in_program", {"path": path})
        raise SystemExit(path)
    except ToolError as e:
        assert words in str(e), e

answers = {
    "open_binary": {},
    "binary_overview": {"procedure_count": 2, "string_count": 1},
    "search_procedures": [
        {"address": "0x1", "value": "entry", "procedure": {"external": False}},
        {"address": "EXTERNAL:1", "value": "K.DLL::Sleep", "procedure": {"external": True}},
    ],
    "search_strings": [{"address": "0x9", "value": "hello"}],
    "xrefs": ["0x5"],
    "resolve_containing_procedure": {"procedure": {"address": "0x1", "name": "entry"}},
    "procedure_pseudo_code": "void entry(void)\r\n" + "\r\n".join(f"line{i:05};" for i in range(3000)),
    "procedure_callers": [],
    "procedure_callees": ["0x5"],
}
server.connect = lambda cancel: None
server.ask = lambda operation, cancel, **a: answers[operation]
found = server.call("find_in_program", {"path": "a.exe"})[0]
assert "Uses from other DLLs: K.DLL::Sleep" in found and "0x1  entry" in found
assert "used in entry" in server.call("find_in_program", {"path": "a.exe", "text": "hel"})[0]
code = server.call("read_program_code", {"path": "a.exe", "function": "entry"})[0]
assert "Calls: entry" in code and "Next: start_line=" in code
at = int(code.rsplit("start_line=", 1)[1].rstrip("]"))
more = server.call("read_program_code", {"path": "a.exe", "function": "entry", "start_line": at})[0]
last = code.split("\n")[-2]
assert more.startswith(f"line{int(last[4:9]) + 1:05}")  # Nothing lost between parts.

# The guide tells the tools apart, and the setting can turn this one off.
routes = w.hub.functions()[1]
guide = studio.tool_map(routes)
assert "Programs__read_program_code" in guide and "no tool" in guide
d = McpDialog(w)
row = d.items.item(d.items.count() - 1)
assert row.text() == "REA\n●  사용 가능"
server.working = "a.exe"
d.show_rea()
assert "분석 중" in row.text() and "a.exe" in d.reaState.text()
server.working = ""
d.show_part("programs")
assert not d.reaPane.isHidden() and d.access.isHidden() and d.empty.isHidden()
d.reaOn.setChecked(False)
assert server.on and "꺼짐" in d.items.item(d.items.count() - 1).text()
d.hub.commit()
assert not server.on and not server.alive()
assert ProgramServer(studio.APP, root, w.files_access).on is False
w.close()
print("rea OK")
