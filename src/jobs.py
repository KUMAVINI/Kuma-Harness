"""Requests that wait their turn, and the conversations they belong to.

Everything a request needs is read when it is sent, so the window stays free to
open other chats, change settings or queue more while the model works.
"""

from PySide6.QtCore import Qt

from interface import btn, frame, label
from lang import tr

SHOWN = 3  # Waiting requests listed above the input.


class Talk:
    """One conversation: its file name, once it has one, and its messages."""

    def __init__(self, key=None, messages=None):
        self.key = key
        self.discarded = False
        self.guide = None  # Chosen instructions; None: as saved with the chat.
        self.messages = [] if messages is None else messages


class Jobs:
    """The part of the main window that runs one request after another."""

    def set_up_jobs(self):
        self.running = None  # The request being worked on.
        self.waiting = []
        self.held = False  # A failure stops the queue until the user goes on.
        self.configuring = False  # The settings window is open.
        self.live = ""  # What the running reply shows so far.
        self.livePictures = []
        self.asking = None  # A tool call waiting for permission: title, text.

    def engaged(self):
        """Conversations with a request running or waiting."""
        found = []
        for job in [self.running, *self.waiting]:
            if job and job["talk"] and not job["talk"].discarded and job["talk"] not in found:
                found.append(job["talk"])
        return found

    def at_work(self, key):
        return bool(key) and any(t.key == key for t in self.engaged())

    def here(self):
        """Whether the running reply belongs to the chat on screen."""
        return not self.running or self.running["talk"] is self.talk

    def answering_here(self):
        return bool(self.running) and self.running["talk"] is self.talk

    def talk_title(self, talk):
        for job in [self.running, *self.waiting]:
            if job and job["talk"] is talk:
                return " ".join(job["shown"].split())[:72]
        return tr("새 대화")

    def submit(self, job):
        """Run a request now, or after the ones before it."""
        if not self.busy and not self.waiting:
            self.launch(job)
            self.refresh_recent()
            return
        self.waiting.append(job)
        self.status.setText(tr("앞의 작업이 끝나면 이어서 처리합니다."))
        if self.busy:
            self.show_waiting()
            self.refresh_recent()
        else:
            self.go_on()

    def go_on(self):
        self.held = False
        self.proceed()

    def proceed(self, failed=False):
        """Start the next waiting request, unless something went wrong."""
        self.held = bool(self.waiting) and (self.held or failed)
        if (
            self.waiting
            and not (self.busy or self.held or self.closing)
            # The user may be changing the very tools it would use.
            and not (self.configuring and self.waiting[0]["tools"])
        ):
            self.launch(self.waiting.pop(0), queued=True)
        self.show_waiting()
        self.refresh_recent()

    def drop(self, job):
        """Take a request out of the queue, back into an empty input."""
        if job not in self.waiting:  # It started while the click was under way.
            return
        self.waiting.remove(job)
        self.give_back(job)
        self.held = self.held and bool(self.waiting)
        self.show_waiting()
        self.refresh_recent()

    def give_back(self, job):
        """Return an unsent message to its input. False if there is no room."""
        if job["art"] or job["resume"]:
            return True
        if job["talk"] is not self.talk:
            key = job["talk"].key
            if not key or self.book.drafts.get(key, "").strip() or job["images"]:
                return False
            self.book.drafts[key] = job["typed"]
            return True
        art = self.pages.currentIndex()
        typed = self.drafts[0] if art else self.input.toPlainText()
        if typed.strip() or self.input.images:
            return False
        if art:
            self.drafts[0] = job["typed"]
        else:
            self.input.setPlainText(job["typed"])
        self.input.images = list(job["images"])
        self.input.refresh()
        return True

    def show_waiting(self):
        """List what waits, with a way to take each request back."""
        while self.waitList.count():
            w = self.waitList.takeAt(0).widget()
            w.hide()
            w.deleteLater()
        self.waitBox.setVisible(bool(self.waiting))
        if self.held:
            row, r = frame("", 0, 8, True)
            r.addWidget(label(tr("앞의 작업이 실패해 멈췄습니다.")), 1)
            r.addWidget(btn(tr("이어서 처리"), self.go_on, "arrow", "soft"))
            self.waitList.addWidget(row)
        for job in self.waiting[:SHOWN]:
            row, r = frame("", 0, 8, True)
            where = (
                tr("이미지")
                if job["art"]
                else tr("대기")
                if job["talk"] is self.talk
                else tr("다른 대화")
            )
            text = " ".join(job["shown"].split())
            line = label("")
            line.setText(
                line.fontMetrics().elidedText(
                    f"{where}  ·  {text}", Qt.ElideRight, max(200, self.width() // 2)
                )
            )
            line.setToolTip(job["shown"][:600])
            r.addWidget(line, 1)
            x = btn("×", lambda job=job: self.drop(job), kind="tiny")
            x.setToolTip(tr("보내지 않기"))
            x.setAccessibleName(x.toolTip())
            r.addWidget(x)
            self.waitList.addWidget(row)
        if len(self.waiting) > SHOWN:
            self.waitList.addWidget(
                label(tr("외 {0}개 대기 중", len(self.waiting) - SHOWN))
            )
