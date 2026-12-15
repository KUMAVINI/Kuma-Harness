"""Thinking: asked for only where it helps, kept between tool calls, never shown as the answer."""

import io
import json
import os
import tempfile
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["KUMA_LANG"] = "ko"
root = Path(tempfile.mkdtemp())
os.environ["KUMA_STRATA_ROOT"] = str(root)
import app_path  # noqa: F401
from memory import DEFAULTS, Memory, thinks
from PySide6.QtWidgets import QApplication

(root / "control").mkdir()
(root / "control/strata.py").touch()
(root / "compact.json").write_text(json.dumps({"arch": "qwen4exp_q4_lite", "args": ["--max-context", "65536"]}))
(root / "heretic.json").write_text(json.dumps({"arch": "other", "args": ["--max-context", "65536"]}))
m = Memory(root)
assert m.sampling(65536) == {"temperature": 0.3} and m.reply_limit(65536) == 8192
m.level = "high"
asked = m.sampling(65536)
assert asked["reasoning_effort"] == "high" and asked["reasoning_budget_tokens"] == 8192
assert asked["temperature"] == 0.6 and m.reply_limit(65536) == 16384
assert m.sampling(8192)["reasoning_budget_tokens"] == 1024 and m.reply_limit(8192) == 4096
m.options = dict(DEFAULTS, temperature=0.1, top_p=0.5)
assert m.sampling(65536)["temperature"] == 0.1 and m.sampling(65536)["top_p"] == 0.5

import studio

app = QApplication([])
studio.APP = root / "app"
studio.APP.mkdir()
w = studio.Studio()
assert thinks(w.catalog, "compact") and not thinks(w.catalog, "heretic")
project = root / "project"
project.mkdir()
(project / "a.txt").write_text("hello")
w.files_access.project = project.resolve()


def boot(key, vision=False):
    w.has_vision = False
    w.usage_model = "Test"


def lines(*deltas):
    data = [{"choices": [{"delta": d}]} for d in deltas] + [{"choices": [{"delta": {}, "finish_reason": "stop"}]}]
    return io.BytesIO(b"".join(b"data: " + json.dumps(x).encode() + b"\n" for x in data) + b"data: [DONE]\n")


sent, answers = [], []
w.boot = boot
w.finish = lambda *_: None  # Only the requests matter here.
w.post = lambda payload, wait: sent.append(json.loads(json.dumps(payload))) or answers.pop(0)
shown = []
w.bus.event.connect(lambda kind, s: shown.append((kind, s)))


def ask(key, tools, *replies):
    sent.clear(), shown.clear()
    answers[:] = replies
    w.useTools, w.pictures, w.docs, w.notes = tools, (), [], []
    w.cancel.clear()
    w.pending = None, None, False, "NEW", False
    w.work(key, None, None)
    app.processEvents()
    assert sent, (studio.APP / "error.log").read_text("utf8")


call = {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "Files__read_file", "arguments": '{"path": "a.txt"}'}}]}
ask("compact", True, lines({"reasoning_content": "PLAN"}, call), lines({"content": "done"}))
assert len(sent) == 2 and sent[0]["reasoning_effort"] == "low"
assert sent[1]["messages"][-2]["reasoning_content"] == "PLAN"
assert "hello" in sent[1]["messages"][-1]["content"]
assert not any("PLAN" in s for _, s in shown) and ("stage", "생각하는 중") in shown

ask("compact", False, lines({"content": "hi"}))
assert "reasoning_effort" not in sent[0] and sent[0]["temperature"] == 0.3
ask("heretic", True, lines({"content": "hi"}))
assert "reasoning_effort" not in sent[0]  # An engine that may not know it.
w.memory.save(dict(DEFAULTS, think="xhigh"))
ask("compact", False, lines({"content": "hi"}))
assert sent[0]["reasoning_effort"] == "xhigh"

key = "d"*32
w.catalog.items[key] = dict(kind="gguf",id=key,name="Gemma",context=8192,path=str(project / "gemma-4-31B-it.gguf"))
ask(key, False, lines({"content":"hi"}))
assert sent[0]["chat_template_kwargs"]["enable_thinking"] is True
assert "reasoning_effort" not in sent[0]
w.memory.save(dict(DEFAULTS, think="off"))
ask(key, True, lines({"reasoning_content":"PLAN"},call),lines({"content":"done"}))
assert len(sent)==2 and all(x["chat_template_kwargs"]["enable_thinking"] is False for x in sent)
assert ("stage","생각하는 중") not in shown
assert "reasoning_content" not in sent[1]["messages"][-2]
ask("compact", False, lines({"content":"hello"}))
assert sent[0]["reasoning_effort"]=="none"
w.memory.save(dict(DEFAULTS, think="xhigh"))

from settings_ui import SettingsWindow

d = SettingsWindow(w, "replies")
assert d.think.currentData() == "xhigh"
d.think.setCurrentIndex(d.think.findData("high"))
d.apply_changes()
assert w.memory.options["think"] == "high"
w.close()
print("thinking OK")
