"""Check what is sent to the chat model, summaries, and the chat options."""

import json
import os
import tempfile
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["KUMA_LANG"] = "ko"
import app_path  # noqa: F401
from memory import DEFAULTS, REMOVED, Memory, checked, covered, estimate, measure


def talk(n, size=400):
    out = []
    for i in range(n):
        out.append(dict(role="user", content=f"question {i} " + "a" * size))
        out.append(dict(role="assistant", content=f"answer {i} " + "b" * size))
    return out


def fail(text):
    raise AssertionError("a short chat must not be summarized")


with tempfile.TemporaryDirectory() as t:
    root = Path(t)
    m = Memory(root)
    assert m.options == DEFAULTS

    # More than eight exchanges are sent when they fit.
    chat = talk(30)
    summary, sent, record = m.prepare(chat, "k", 262144, 500, fail)
    assert not summary and len(sent) == 60 and not record

    # A long chat is summarized once; the stored history stays whole.
    asked = []

    def sum_up(text):
        asked.append(text)
        return "SUMMARY"

    chat = talk(30, 4000)
    m.save(dict(DEFAULTS, budget=16384))
    summary, sent, _ = m.prepare(chat, "k", 32768, 500, sum_up)
    assert summary == "SUMMARY" and len(asked) == 1 and "question 0" in asked[0]
    assert 0 < len(sent) < 60 and sent[0]["role"] == "user"
    assert sent[-1]["content"] == chat[-1]["content"] and len(chat) == 60
    assert measure(sent) * 1.1 <= 16384
    start, text = covered(chat)
    assert text == "SUMMARY" and start + len(sent) == 60
    again = m.prepare(chat, "k", 32768, 500, fail)
    assert again[0] == "SUMMARY" and again[1] == sent

    # The next summary includes the one before it.
    chat += talk(12, 4000)
    m.prepare(chat, "k", 32768, 500, sum_up)
    assert len(asked) == 2 and "SUMMARY" in asked[1]

    # A failed summary and "leave out" both still let the chat go on.
    chat = talk(30, 4000)
    summary, sent, _ = m.prepare(chat, "k", 32768, 500, lambda text: "")
    assert summary == "" and 0 < len(sent) < 60
    m.save(dict(DEFAULTS, budget=4096, overflow="drop"))
    chat = talk(30, 4000)
    summary, sent, _ = m.prepare(chat, "k", 8192, 500, fail)
    assert summary == "" and len(sent) < 60

    # One huge old message in a small model: the request for a summary still fits.
    m.save(DEFAULTS)
    chat = [
        dict(role="user", content="가" * 60000),
        dict(role="assistant", content="ok"),
    ]
    asked.clear()
    summary, sent, _ = m.prepare(chat, "k", 8192, 500, sum_up)
    assert summary == "SUMMARY" and not sent and estimate(asked[0]) * 1.1 < 8192

    # Tool work is passed on with the next request, without file contents.
    chat = talk(1)
    chat[1]["steps"] = [
        dict(name="read_file", input="a.py", output="SECRET BODY", state="완료"),
        dict(name="edit_file", input="a.py", output="Edited", state="완료"),
    ]
    _, sent, record = m.prepare(chat, "k", 32768, 0, fail)
    assert "edit_file" in record and "Edited" in record and "SECRET BODY" not in record
    chat += talk(1)
    _, sent, record = m.prepare(chat, "k", 32768, 0, fail)
    assert "edit_file" in sent[2]["content"] and not record
    assert "edit_file" not in chat[2]["content"]
    m.save(dict(DEFAULTS, log=False))
    assert "edit_file" not in m.prepare(chat, "k", 32768, 0, fail)[1][2]["content"]

    # Old tool results go first; the newest one is always kept.
    m.save(DEFAULTS)
    work = [dict(role="system", content="s")]
    work += [
        dict(role="tool", tool_call_id=str(i), content="x" * 12000) for i in range(9)
    ]
    assert m.trim(work, (), "k", 16384) > 0
    assert work[1]["content"] == REMOVED and work[-1]["content"] == "x" * 12000
    assert measure(work) * 1.1 <= 16384

    # Token counts are corrected by what the server reports.
    m.learn("k", 1000, 1500)
    assert m.scale("k") == 1.5
    m.learn("k", 1000, None)
    assert m.scale("k") == 1.5

    # Broken settings fall back one by one.
    assert checked(dict(budget=5, rounds=True, temperature=9, reply=2048)) == dict(
        DEFAULTS, reply=2048
    )
    (root / "chat-options.json").write_text("{broken", "utf8")
    assert Memory(root).options == DEFAULTS

    # The window: options reach the request, are saved, and a summary can be undone.
    import studio
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(studio.STYLE)
    studio.APP = root
    w = studio.Studio()
    if not w.model.count():  # No model on this PC.
        w.model.addItem("Compact", "compact")
        w.model.setCurrentIndex(0)
    w.resize(1280, 800)
    w.show()
    w.memory.save(
        dict(DEFAULTS, temperature=0.7, top_p=0.9, reply=2048, instructions="BE BRIEF")
    )
    w.history = talk(12)
    w.history[3]["summary"] = "EARLIER"
    w.render_chat()
    assert not w.memoryButton.isHidden() and "기억" in w.memoryButton.text()
    sent = []

    def boot(key, vision=False):
        w.has_vision = False

    def reply(payload, editing):
        sent.append(payload)
        return "ok", studio.Calls()

    w.boot, w.stream_reply = boot, reply
    w.useTools, w.pictures, w.docs, w.notes = False, (), [], []
    w.contextSize = 0
    w.cancel.clear()
    w.pending = None, None, False, "NEW", False
    w.work(w.model.currentData(), None, None)
    assert sent, (root / "error.log").read_text("utf8")
    body = sent[0]
    assert body["temperature"] == 0.7 and body["top_p"] == 0.9
    assert body["max_tokens"] == 2048
    assert "BE BRIEF" in body["messages"][0]["content"]
    assert "EARLIER" in body["messages"][0]["content"]
    assert len(body["messages"]) == 1 + 20 + 1
    assert body["messages"][-1]["content"] == "NEW"

    from settings_ui import SettingsWindow

    d = SettingsWindow(w, "memory")
    d.show()
    assert d.instructions.toPlainText() == "BE BRIEF" and d.reply.currentData() == 2048
    assert d.summary.toPlainText() == "EARLIER"
    d.summary.setPlainText("CORRECTED")
    d.instructions.setPlainText("NEW RULE")
    d.budget.setCurrentIndex(d.budget.findData(8192))
    saved = json.loads((root / "chat-options.json").read_text("utf8"))
    assert saved["budget"] == 8192 and saved["reply"] == 2048
    assert covered(w.history) == (4, "CORRECTED")
    d.forget.click()
    assert covered(w.history) == (0, "") and d.summaryBox.isHidden()

    # Text still waiting to be saved is not lost when the window closes.
    d.instructions.setPlainText("LAST RULE")
    d.reject()
    assert Memory(root).options["instructions"] == "LAST RULE"

    # Permissions and programs on the same window save at once too.
    d = SettingsWindow(w, "files")
    d.show()
    box = d.tools.policies["create"]
    box.setCurrentIndex(box.findData("off"))
    d.tools.set_policy("create")
    assert w.files_access.policy["create"] == "off"
    assert d.keys.count("tools") == 1 and d.toolTabs.count() == 3
    d.toolTabs.setCurrentIndex(2)
    assert d.tools.empty.isVisible() and not d.tools.items.isVisible()
    d.resize(940, 680)
    app.processEvents()
    width = d.width()
    d.tools.add_blender()
    app.processEvents()
    assert len(w.hub.servers) == 1 and d.tools.pane.isVisible() and d.width() == width
    assert d.chatTools.isEnabled()
    d.chatTools.click()
    assert w.toolsBox.isChecked() == d.chatTools.isChecked()
    d.toolTabs.setCurrentIndex(1)
    assert d.tools.pictures.isVisible() and not d.tools.pane.isVisible()
    d.reject()
    w.close()
print("memory OK")
