"""Write down why the app failed. The file stays on this PC; nothing is sent."""

import faulthandler
import platform
import re
import sys
import threading
import time
import traceback
from pathlib import Path

NAME = "crash.log"
MARK = "running.mark"  # There while the app runs, so a start can tell how the last run ended.
MOST = 1_000_000


def private(text):
    """The same text without the name of the Windows user."""
    home = str(Path.home())
    for form in {home, home.replace("\\", "/"), home.replace("\\", "\\\\")}:
        text = re.sub(re.escape(form), "~", text, flags=re.I)
    return text


class CrashLog:
    def __init__(self, folder):
        self.path = Path(folder) / NAME
        self.mark = Path(folder) / MARK
        self.file = None
        self.unclean = False  # The last run did not end by closing the window.
        self.last = ("", 0)

    def start(self, version):
        self.unclean = self.mark.exists()
        try:
            if self.path.is_file() and self.path.stat().st_size > MOST:
                self.path.replace(self.path.with_suffix(".old.log"))
            self.file = self.path.open("a", encoding="utf8", buffering=1)
            self.mark.write_text("", "utf8")
        except OSError:
            return  # Without a log the app still has to start.
        if self.unclean:
            self.write("The run before this one did not close normally.")
        self.file.write(
            f"--- {time.strftime('%Y-%m-%d %H:%M:%S')}  kuma-harness {version}  "
            f"Python {platform.python_version()}  {platform.platform()}\n"
        )
        faulthandler.enable(self.file)  # Crashes inside Qt or a driver.
        sys.excepthook = self.caught
        threading.excepthook = lambda a: self.caught(a.exc_type, a.exc_value, a.exc_traceback, a.thread)

    def write(self, text):
        if self.file:
            try:
                self.file.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {private(text)}\n")
            except (OSError, ValueError):
                pass

    def caught(self, kind, value, trace, thread=None):
        if issubclass(kind, (KeyboardInterrupt, SystemExit)):
            return
        text = "".join(traceback.format_exception(kind, value, trace)).rstrip()
        # The same mistake in a timer would otherwise fill the file.
        seen, count = self.last
        self.last = (text, count + 1 if text == seen else 1)
        if self.last[1] <= 3:
            self.write((f"In thread {thread.name}\n" if thread else "") + text)
        if sys.stderr:
            print(text, file=sys.stderr)

    def end(self):
        self.mark.unlink(missing_ok=True)

    def text(self):
        """The end of the log, fit for showing to someone else."""
        try:
            return private(self.path.read_text("utf8", "replace")[-20_000:])
        except OSError:
            return ""
