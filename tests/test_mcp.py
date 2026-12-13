"""Check MCP connections and the tool loop with a fake server and a fake model."""

import app_path
import os

os.environ["KUMA_LANG"] = "ko"  # These checks look for the Korean text.

import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

FAKE = r"""
import json, sys, time
def send(x): print(json.dumps(x), flush=True)
print("starting up", flush=True)
tools = [
    {"name": "read", "description": "r", "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": True}},
    {"name": "write", "description": "w", "inputSchema": {"type": "object"}},
    {"name": "slow", "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": True}},
    {"name": "hidden", "_meta": {"ui": {"visibility": ["app"]}}},
]
for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m: continue
    r = {}
    if m["method"] == "initialize": r = {"instructions": "be careful"}
    if m["method"] == "tools/list":
        r = {"tools": tools[2:]} if m["params"].get("cursor") else {"tools": tools[:2], "nextCursor": "2"}
    if m["method"] == "tools/call":
        n, a = m["params"]["name"], m["params"]["arguments"]
        if n == "slow": time.sleep(60)
        if a.get("die"): sys.exit(3)
        r = {"content": [{"type": "text", "text": n + " " + json.dumps(a)}], "isError": bool(a.get("bad"))}
        if n == "read": r["content"].append({"type": "image", "mimeType": "image/png", "data": "AAAA"})
    send({"jsonrpc": "2.0", "id": m["id"], "result": r})
"""

script = []
requests = []


class Model(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        requests.append(
            json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        )
        self.send_response(200)
        self.end_headers()
        turn = script.pop(0)
        if isinstance(turn, str):
            self.chunk({"content": turn}, "stop")
        else:
            name, arguments = turn
            raw = json.dumps(arguments)
            first = {
                "index": 0,
                "id": "c1",
                "function": {"name": name, "arguments": raw[:3]},
            }
            self.chunk({"content": "작업합니다.", "tool_calls": [first]})
            rest = {"index": 0, "function": {"arguments": raw[3:]}}
            self.chunk({"tool_calls": [rest]}, "tool_calls")
        self.wfile.write(b"data: [DONE]\n")

    def chunk(self, delta, finish=None):
        choice = {"delta": delta, "finish_reason": finish}
        self.wfile.write(b"data: " + json.dumps({"choices": [choice]}).encode() + b"\n")


import studio
import mcp_tools as mcp
from mcp_ui import McpDialog
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

server = ThreadingHTTPServer(("127.0.0.1", 0), Model)
threading.Thread(target=server.serve_forever, daemon=True).start()
studio.BASE = f"http://127.0.0.1:{server.server_port}"
studio.models = lambda: "fake"
app = QApplication([])
app.setStyleSheet(studio.STYLE)


def until(test, seconds=20):
    end = time.monotonic() + seconds
    while not test():
        assert time.monotonic() < end, "timed out"
        QTest.qWait(20)


def card(w, text):
    return next(
        (
            b
            for b in w.text.findChildren(QPushButton)
            if b.text() == text and b.isVisible() and b.isEnabled()
        ),
        None,
    )


# Pasted configuration
block = {
    "mcpServers": {"files": {"command": "npx", "args": ["-y", "x"], "env": {"A": 1}}}
}
spec = mcp.read_config(json.dumps(block))[0]
assert spec["args"] == ["-y", "x"] and spec["env"] == {"A": "1"} and spec["confirm"]
for bad in ("{", "[]", "{}", '{"a":{"url":"https://x"}}', '{"a":{}}'):
    try:
        mcp.read_config(bad)
    except ValueError:
        continue
    raise AssertionError(bad)

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
    root = Path(temp).resolve()
    studio.APP = studio.OUT = studio.ROOT = root
    (root / "fake.py").write_text(FAKE, "utf8")
    w = studio.Studio()
    w.model.addItem("test", "test")
    w.model.setCurrentText("test")
    booted = []

    def boot(key, vision=False):
        booted.append(vision)
        w.has_vision = vision

    w.boot = boot
    ended = []
    w.release = lambda: ended.append(1)
    w.show()
    spec = mcp.new_spec("My tool", sys.executable)
    spec["args"] = ["-X", "utf8", str(root / "fake.py")]
    s = w.hub.add(spec)
    assert mcp.Hub(root, root).servers[0].spec == spec

    # Connect, page through tools, hide interface-only ones, honour the off list.
    assert w.hub.connect() == []
    tools, routes = w.hub.functions()
    assert list(routes) == ["My_tool__read", "My_tool__write", "My_tool__slow"]
    assert "be careful" in w.hub.guidance()
    spec["off"] = ["slow"]
    assert len(w.hub.functions()[0]) == 2
    spec["off"] = []

    w.toolsBox.setChecked(True)

    # Reads run at once; a change waits for the user.
    script[:] = [("My_tool__read", {"q": 1}), ("My_tool__write", {"code": "x=1"}), "끝"]
    w.input.setPlainText("do it")
    w.start()
    until(lambda: card(w, "실행"))
    assert len(requests) == 2 and w.busy and len(w.steps) == 1
    card(w, "실행").click()
    until(lambda: not w.busy)
    answer = w.history[-1]
    assert answer["content"].endswith("끝") and booted == [True]
    assert [x["state"] for x in answer["steps"]] == ["완료", "완료"]
    sent = requests[-1]["messages"]
    assert sent[-1]["role"] == "tool" and 'write {"code": "x=1"}' in sent[-1]["content"]
    shot = next(m for m in sent if isinstance(m["content"], list))
    assert shot["content"][0]["image_url"]["url"] == "data:image/png;base64,AAAA"
    calls = [m for m in sent if m.get("tool_calls")]
    assert json.loads(calls[0]["tool_calls"][0]["function"]["arguments"]) == {"q": 1}

    # Declining reaches the model and nothing runs; "allow all" asks only once.
    script[:] = [("My_tool__write", {"n": 1}), "알겠습니다"]
    w.input.setPlainText("again")
    w.start()
    until(lambda: card(w, "거부"))
    card(w, "거부").click()
    until(lambda: not w.busy)
    assert w.history[-1]["steps"][0]["state"] == "거부"
    assert "declined" in requests[-1]["messages"][-1]["content"]
    script[:] = [("My_tool__write", {"n": 1}), ("My_tool__write", {"bad": 1}), "끝"]
    w.input.setPlainText("again")
    w.start()
    until(lambda: card(w, "이번 답변은 모두 허용"))
    card(w, "이번 답변은 모두 허용").click()
    until(lambda: not w.busy)
    assert [x["state"] for x in w.history[-1]["steps"]] == ["완료", "오류"]

    # A crashed server is an error for the model, and reconnects next time.
    script[:] = [("My_tool__read", {"die": 1}), ("nope", {}), "끝"]
    w.input.setPlainText("crash")
    w.start()
    until(lambda: not w.busy)
    assert [x["state"] for x in w.history[-1]["steps"]] == ["오류", "오류"]
    assert not s.alive()

    # Stopping during a tool or an approval keeps the model loaded.
    for call, ready in (
        (("My_tool__slow", {}), lambda: "도구 실행" in w.stage),
        (("My_tool__write", {}), lambda: card(w, "실행")),
    ):
        script[:] = [call]
        w.input.setPlainText("stop")
        w.start()
        until(ready)
        w.interrupt()
        until(lambda: not w.busy)
        assert w.history[-1]["note"].startswith("중지") and not ended
        assert not card(w, "실행")

    # Without the switch, no tools are sent.
    w.toolsBox.setChecked(False)
    script[:] = ["plain"]
    w.input.setPlainText("hi")
    w.start()
    until(lambda: not w.busy)
    assert "tools" not in requests[-1] and "steps" not in w.history[-1]
    assert all(set(m) == {"role", "content"} for m in requests[-1]["messages"])

    # The window lists servers and saves choices.
    d = McpDialog(w)
    d.show()
    assert d.access.isVisible() and not d.pane.isVisible()
    d.items.setCurrentRow(2)
    d.connect_server()
    until(lambda: not d.busy)
    assert s.alive() and d.tools.count() == 3 and "연결됨" in d.state.text()
    d.tools.item(1).setCheckState(studio.Qt.Unchecked)
    assert "2 / 3" in d.toolsLabel.text() and d.pending.isVisible()
    d.confirm.setChecked(False)
    assert s.spec.get("confirm", True) and not s.spec.get("off")
    d.saveButton.click()
    saved = json.loads((root / "mcp.json").read_text("utf8"))[0]
    assert saved["off"] == ["write"] and saved["confirm"] is False
    d.add_blender()
    assert len(w.hub.servers) == 1
    d.saveButton.click()
    blender = w.hub.servers[1]
    assert blender.spec["safe"] and "generate_3d" in blender.spec["off"]
    d.connect_server()
    until(lambda: not d.busy)
    assert "설치" in blender.error and d.isVisible()
    d.reject()
    process = s.process
    w.close()
    assert process.wait(5) is not None
print("mcp OK")
