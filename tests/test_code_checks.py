"""Exercise real compiler diagnostics through the chat tool dispatcher, offline."""

import json
import os
import tempfile
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["KUMA_LANG"] = "ko"
temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
base = Path(temp.name).resolve()
os.environ["KUMA_STRATA_ROOT"] = str(base)
import app_path
from PySide6.QtWidgets import QApplication
import studio
from image_tools import unverified_image_reply

app = QApplication([])
studio.APP = base / "app"
studio.APP.mkdir()
w = studio.Studio()
project = base / "한글 project"
project.mkdir()
w.files_access.policy.update(read="allow", edit="allow", create="allow")
shell = w.command_access
shell.mode = "allow"
w.files_access.folders = [str(project)]
assert not shell.alive()
w.open_project(project)
shell.root = app_path.ROOT.parent
w.hub.programs.home = shell.root / "rea"
_, routes = w.hub.functions()
if w.hub.programs.ready():
    assert "Programs__find_in_program" in routes
print(sorted(routes))


def invoke(name, **args):
    call = dict(id="1", name=name, arguments=json.dumps(args))
    result = w.run_call(call, routes, set())[0]
    print(result[:600])
    return result


invoke("Terminal__dev_tools")
bad = "print(6 * )"
report = invoke("Files__create_file", path="a.py", content=bad)
assert "SyntaxError" in report and "한글 project" in report
for _ in range(2):
    assert "SyntaxError" in invoke("Terminal__check_code", path="a.py")
assert "failed twice" in invoke("Terminal__check_code", path="a.py")
assert "syntax OK" in invoke("Files__edit_file", path="a.py", old_text=bad, new_text="print(6 * 7)")
assert "passed" in invoke("Terminal__check_code", path="a.py")
assert invoke("Terminal__run_command", command="python a.py").endswith("42")
assert "outside" in invoke("Terminal__check_code", path="../other.py")
if (shell.root / "rea/node/node.exe").exists():
    (project / "demo.js").write_text("let x = ;")
    assert "SyntaxError" in invoke("Terminal__check_code", path="demo.js")
    (project / "demo.js").write_text("console.log(42)")
    assert "passed" in invoke("Terminal__check_code", path="demo.js")
if (shell.root / "rea/jdk/bin/javac.exe").exists():
    java = project / "Main.java"
    java.write_text("class Main { bad }")
    assert "Exit code: 1" in invoke("Terminal__run_command", command="javac Main.java")
    java.write_text("class Main { public static void main(String[] args) { System.out.println(42); } }")
    assert "Exit code: 0" in invoke("Terminal__run_command", command="javac Main.java")
    assert invoke("Terminal__run_command", command="java Main").endswith("42")
assert not unverified_image_reply("이미지 추출 스크립트를 생성했습니다.", [])
assert not unverified_image_reply("파일을 저장했습니다. 이미지 0개입니다.", [])
assert unverified_image_reply("코드를 고쳤습니다. 이미지를 생성했습니다.", [])
w.close()
print("code checks OK")
