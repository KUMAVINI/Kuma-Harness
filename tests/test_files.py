"""Check that file tools stay inside allowed folders and permissions."""

import app_path
import os

os.environ["KUMA_LANG"] = "ko"  # These checks look for the Korean text.

import json
import os
import subprocess
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import studio
from file_tools import FileServer
from mcp_tools import ToolError
from mcp_ui import McpDialog
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

app = QApplication([])


def refused(files, name, **arguments):
    try:
        files.call(name, arguments)
    except ToolError as e:
        return str(e)
    raise AssertionError(f"allowed {name} {arguments}")


with tempfile.TemporaryDirectory() as temp:
    root = Path(temp).resolve()
    home, project, outside = root / "app", root / "project", root / "outside"
    for p in (home, project / "src", project / ".git", outside):
        p.mkdir(parents=True)
    (outside / "private.txt").write_text("secret", "utf8")
    (project / "src" / "a.py").write_bytes("# 한글\r\nx = 1\r\n".encode("cp949"))
    (project / ".env").write_text("TOKEN=1", "utf8")
    (project / ".git" / "config").write_text("[core]", "utf8")
    files = FileServer(home, home)
    assert files.policy == {"read": "allow", "edit": "ask", "create": "ask"}
    assert not files.alive()
    files.project = project
    assert files.alive()

    # Reading works; nothing outside the project does, however it is written.
    assert "a.py" in files.call("list_files", {})[0]
    assert "한글" in files.call("read_file", {"path": "src/a.py"})[0]
    assert "a.py:2" in files.call("search_text", {"query": "X ="})[0]
    link = project / "link"
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(outside)],
        capture_output=True,
        check=True,
    )
    for path in (
        "../outside/private.txt",
        str(outside / "private.txt"),
        "link/private.txt",
        "src/../../outside/private.txt",
        "\\Windows\\win.ini",
        "C:win.ini",
        "\\\\localhost\\c$\\Windows\\win.ini",
        ".env",
        ".git/config",
        "src/a.py:stream",
    ):
        refused(files, "read_file", path=path)
        refused(files, "create_file", path=path + ".new", content="x")
    assert "private" not in files.call("list_files", {})[0]
    assert "TOKEN" not in files.call("search_text", {"query": "token"})[0]
    assert os.listdir(outside) == ["private.txt"]

    # Edits are exact, keep encoding and line endings, and leave a backup.
    edit = {"path": "src/a.py", "old_text": "x = 1\n", "new_text": "x = 2\n"}
    item = next(t for t in files.tools if t["name"] == "edit_file")
    shown = files.preview(item, edit)
    assert "-x = 1" in shown and "+x = 2" in shown and files.asks(item)
    files.call("edit_file", edit)
    target = project / "src" / "a.py"
    assert target.read_bytes() == "# 한글\r\nx = 2\r\n".encode("cp949")
    assert len(list(home.glob("*-a.py.bak"))) == 1
    assert "0 times" in refused(files, "edit_file", **edit)

    # A file that changed after the preview is not overwritten.
    edit = {"path": "src/a.py", "old_text": "x = 2", "new_text": "x = 3"}
    files.preview(item, edit)
    target.write_bytes(target.read_bytes() + b"y = 1\r\n")
    assert "changed" in refused(files, "edit_file", **edit)
    assert b"x = 2" in target.read_bytes()

    files.call("create_file", {"path": "docs/new.md", "content": "안녕"})
    assert (project / "docs" / "new.md").read_text("utf8") == "안녕"
    assert "exists" in refused(files, "create_file", path="docs/new.md", content="")

    # The model cannot widen its own permissions.
    files.project = home
    refused(files, "create_file", path="file-access.json", content="{}")
    refused(files, "create_file", path="mcp.json", content="[]")
    files.project = project

    # Blocked actions are neither offered nor run, and settings survive.
    files.policy["edit"] = "off"
    files.save()
    again = FileServer(home, home)
    again.project = project
    assert "edit_file" not in [t["name"] for t in again.tools]
    assert "turned off" in refused(again, "edit_file", **edit)
    (home / "file-access.json").write_text("{broken", "utf8")
    assert set(FileServer(home, home).policy.values()) == {"ask"}
    (home / "file-access.json").unlink()

    # In the app: opening a project is enough, and the window saves choices.
    studio.APP = studio.OUT = studio.ROOT = home
    w = studio.Studio()
    assert not w.hub.enabled()
    with patch.object(QFileDialog, "getExistingDirectory", return_value=str(project)):
        w.choose()
    assert [s.spec["name"] for s in w.hub.enabled()] == ["Files", "Terminal"]
    trusted, asked = set(), []

    def answer(kind, text):
        if kind == "approve":
            asked.append(json.loads(text))
            w.decide("all")

    w.bus.event.disconnect()
    w.permit_reply = None
    w.bus.event.connect(answer, studio.Qt.DirectConnection)
    routes = w.hub.functions()[1]
    for old, new in (("x = 2", "x = 3"), ("x = 3", "x = 4")):
        call = dict(
            id="1",
            name="Files__edit_file",
            arguments=json.dumps(
                {"path": "src/a.py", "old_text": old, "new_text": new}
            ),
        )
        assert w.run_call(call, routes, trusted)[0].startswith("Saved")
    assert (
        len(asked) == 1 and "수정" in asked[0]["title"] and "+x = 3" in asked[0]["text"]
    )
    call = dict(
        id="2", name="Files__create_file", arguments='{"path":"z.txt","content":"z"}'
    )
    w.run_call(call, routes, trusted)
    assert len(asked) == 2  # Allowing edits does not allow new files.
    w.undo_edit()
    assert b"x = 3" in target.read_bytes()

    d = McpDialog(w)
    d.show()
    d.items.setCurrentRow(0)
    box = d.policies["edit"]
    box.setCurrentIndex(0)
    with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
        d.set_policy("edit")
    assert box.currentData() == "ask" and w.files_access.policy["edit"] == "ask"
    box.setCurrentIndex(2)
    d.set_policy("edit")
    with (
        patch.object(QFileDialog, "getExistingDirectory", return_value=root.anchor),
        patch.object(QMessageBox, "warning") as warning,
    ):
        d.add_folder()
        assert warning.called and not w.files_access.folders
    with patch.object(QFileDialog, "getExistingDirectory", return_value=str(outside)):
        d.add_folder()
    assert not w.files_access.folders and w.files_access.policy["edit"] == "ask"
    assert d.saveButton.isEnabled()
    before = w.files_access.path.read_bytes() if w.files_access.path.exists() else None
    d.hub.images.confirm = False
    with (
        patch.object(d.hub.images, "save", side_effect=PermissionError("locked")),
        patch.object(QMessageBox, "warning") as warning,
    ):
        d.saveButton.click()
        assert warning.called and d.saveButton.isEnabled()
    assert not w.files_access.folders and w.files_access.policy["edit"] == "ask"
    assert (
        w.files_access.path.read_bytes() if w.files_access.path.exists() else None
    ) == before
    d.hub.images.confirm = True
    d.saveButton.click()
    assert not d.saveButton.isEnabled()
    saved = json.loads((home / "file-access.json").read_text("utf8"))
    assert saved["edit"] == "off" and saved["folders"] == [str(outside)]
    assert (
        "secret"
        in w.files_access.call("read_file", {"path": str(outside / "private.txt")})[0]
    )
    d.folderList.setCurrentRow(1)
    d.remove_folder()
    assert w.files_access.folders
    with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
        d.close()
    assert d.isVisible()
    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
        d.close()
    assert not d.isVisible() and w.files_access.folders
    d = McpDialog(w)
    d.folderList.setCurrentRow(1)
    d.remove_folder()
    d.saveButton.click()
    assert not w.files_access.folders
    d.reject()
    w.close()
    link.rmdir()
print("files OK")
