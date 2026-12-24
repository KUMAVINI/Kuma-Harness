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

# A workflow's writing: streamed, so the step says how far it got and not "loading" all along.
w.writerKey, w.active, w.stepMark = "compact", "compact", "[2/3] "
sent.clear(), shown.clear()
answers[:] = [lines({"reasoning_content": "plan"}, {"content": "제1장 "}, {"content": "끝"})]
w.cancel.clear()
got = w.complete([{"role": "user", "content": "write"}], 100, "장편소설 · 1/12장")
assert got == "제1장 끝" and sent[0]["stream"] and sent[0]["max_tokens"] == 100
assert sent[0]["stream_options"]["include_usage"] and sent[0]["reasoning_effort"] == "none"
stages = [s for k, s in shown if k == "stage"]
assert "[2/3] 장편소설 · 1/12장" in stages and "[2/3] 장편소설 · 1/12장 · 생각하는 중 · 1토큰" in stages, stages
assert not any("plan" in s for _, s in shown)
answers[:] = [io.BytesIO(b'data: {"choices":[{"delta":{"content":"half"}}]}\n')]
try:
    w.complete([{"role": "user", "content": "write"}], 100, "장편소설 · 2/12장")
    raise AssertionError("a reply cut off midway was taken")
except RuntimeError as e:
    assert "끊겼" in str(e)

# Repeats: llama.cpp models get the repeat guard; a loop is stopped, and a workflow writes once more.
from memory import REPEAT_FIELDS, collapsed, repeat_fields

loop = "그는 말했다. " + "own " * 30
assert collapsed(loop) and collapsed("x" * 10 + "같은 문장이 또 나온다. " * 12)
for prose in ("그는 외쳤다. " + "아" * 30, "'Help! Help! Help! Help! Help! Help!", "같은 문장이 또 나온다. " * 4):
    assert not collapsed("앞 이야기가 길게 이어진다. " * 10 + prose), prose  # A scream is not a loop.
assert collapsed(" ".join(["a", "b", "c"] * 40))  # 80 words from three.
normal = " ".join(f"단어{i}" for i in range(300))
for fine in ("", "ㅋㅋ", normal, "|---" * 12, "." * 60, "0 " * 50, "하하하 " * 3, "가나다라마바사 " * 4):
    assert not collapsed(fine), fine
assert repeat_fields(w.catalog, key, True) == REPEAT_FIELDS and not repeat_fields(w.catalog, key, False)
assert not repeat_fields(w.catalog, "compact", True)  # Strata: its own sampler.
w.memory.save(dict(DEFAULTS))
ask(key, False, lines({"content": "hi"}))
assert sent[0]["dry_multiplier"] == REPEAT_FIELDS["dry_multiplier"] and sent[0]["repeat_penalty"] == 1.05
w.memory.save(dict(DEFAULTS, antirepeat=False))
ask(key, False, lines({"content": "hi"}))
assert "dry_multiplier" not in sent[0] and "repeat_penalty" not in sent[0]
w.memory.save(dict(DEFAULTS))
ask(key, False, lines(*[{"content": "own "}] * 400))
said = "".join(s for k, s in shown if k == "token")
assert "반복되어 여기서 멈췄습니다" in said and said.count("own") < 120, said.count("own")
w.memory.save(dict(DEFAULTS, collapse=False))
ask(key, False, lines(*[{"content": "own "}] * 400))
assert "반복되어" not in "".join(s for k, s in shown if k == "token")
w.memory.save(dict(DEFAULTS))
w.writerKey, w.active = key, key
sent.clear(), shown.clear()
answers[:] = [lines(*[{"content": "own "}] * 400), lines({"content": "제1장 "}, {"content": "끝"})]
assert w.complete([{"role": "user", "content": "write"}], 100, "장편소설 · 1/12장") == "제1장 끝"
assert len(sent) == 2 and sent[1]["dry_multiplier"] > sent[0]["dry_multiplier"] and sent[1]["temperature"] > sent[0]["temperature"]
assert any("반복이 감지되어" in s for k, s in shown if k == "stage")
sent.clear()
answers[:] = [lines(*[{"content": "own "}] * 400) for _ in range(2)]
try:
    w.complete([{"role": "user", "content": "write"}], 100, "장편소설 · 2/12장")
    raise AssertionError("a loop was taken as a chapter")
except RuntimeError as e:
    assert "무너져" in str(e) and len(sent) == 2
w.memory.save(dict(DEFAULTS, collapse=False))
answers[:] = [lines(*[{"content": "own "}] * 400)]
assert w.complete([{"role": "user", "content": "write"}], 100, "x").count("own") == 400  # Off: taken as written.
# A novel keeps the engine its outline started with pictures; other writing does not.
booted = []
w.boot = lambda key, vision=False: booted.append(vision)
w.memory.save(dict(DEFAULTS))
w.has_vision, w.active = True, key
for keep, want in ((True, True), (False, False)):
    w.keepVision = keep
    answers[:] = [lines({"content": "끝"})]
    w.complete([{"role": "user", "content": "write"}], 100, "x")
    assert booted[-1] is want, (keep, booted)
w.keepVision, w.has_vision, w.active = True, True, "other"
answers[:] = [lines({"content": "끝"})]
w.complete([{"role": "user", "content": "write"}], 100, "x")
assert booted[-1] is False  # Another model's engine is not kept.
w.keepVision, w.has_vision, w.boot = False, False, boot
w.writerKey, w.stepMark = None, ""
w.memory.save(dict(DEFAULTS, think="xhigh"))

from settings_ui import SettingsWindow

d = SettingsWindow(w, "replies")
assert d.think.currentData() == "xhigh"
assert d.antirepeat.isChecked() and d.collapse.isChecked()
d.think.setCurrentIndex(d.think.findData("high"))
d.antirepeat.setChecked(False)
d.apply_changes()
assert w.memory.options["think"] == "high" and w.memory.options["antirepeat"] is False and w.memory.options["collapse"] is True
d = SettingsWindow(w, "replies")
assert not d.antirepeat.isChecked()
d.reset_replies()
assert d.antirepeat.isChecked()

# Replies and memory share a page; the rarely used settings wait under a fold.
d = SettingsWindow(w, "memory")
page = d.stack.currentWidget()
assert page is d.repliesPage and page.isAncestorOf(d.budget) and page.isAncestorOf(d.think)
assert d.temperature.isHidden() is False and not d.temperature.isVisibleTo(page)
d.replyFold.click()
assert d.temperature.isVisibleTo(page) and not d.dirty()
w.close()
print("thinking OK")
