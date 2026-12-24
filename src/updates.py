"""Ask GitHub once a day whether a newer release is out. Nothing is downloaded or installed."""

import json
import re
import time
import urllib.request

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices

from lang import tr

VERSION = "1.3"  # Raise it before each release.
PAGE = "https://github.com/KUMAVINI/Kuma-Harness/releases"
LATEST = "https://api.github.com/repos/KUMAVINI/Kuma-Harness/releases/latest"
DAY = 86400


def number(tag):
    """V1.2 -> (1, 2). Empty when it is not a version."""
    found = re.fullmatch(r"\s*[vV]?(\d+(?:\.\d+){0,3})\s*", str(tag or ""))
    parts = [int(x) for x in found[1].split(".")] if found else []
    while parts and not parts[-1]:
        parts.pop()  # 1.3.0 is 1.3.
    return tuple(parts)


def newer(tag):
    return number(tag) > number(VERSION)


def latest():
    request = urllib.request.Request(LATEST, headers={"User-Agent": "kuma-harness"})
    with urllib.request.urlopen(request, timeout=15) as answer:
        tag = json.loads(answer.read(1_000_000)).get("tag_name")
    if not number(tag):
        raise ValueError("no version")
    return str(tag).strip()


def enabled():
    from monitor import prefs

    return str(prefs().value("update/check", True)).lower() != "false"


def show(w, tag):
    """The button above the settings, only while there is something newer."""
    w.updateButton.setVisible(newer(tag))
    if newer(tag):
        name = ".".join(map(str, number(tag)))
        w.updateButton.setText(tr("  새 버전 {0}", name))
        w.updateButton.setToolTip(tr("지금 버전 {0} · 누르면 받는 페이지를 엽니다.", VERSION))


def open_page():
    QDesktopServices.openUrl(QUrl(PAGE + "/latest"))


def check(w, done=None):
    """Ask now, off the interface thread. done(tag, error) runs on it."""
    from mcp_ui import Job
    from monitor import prefs

    def finished(tag, error):
        if not error:
            prefs().setValue("update/latest", tag)
            prefs().setValue("update/time", int(time.time()))
            show(w, tag)
        if done:
            done(tag, error)

    w.updateJob = Job(w)  # Kept until the answer arrives.
    w.updateJob.done.connect(finished)
    w.updateJob.run(lambda _: latest())


def at_start(w):
    """Show what is known, and ask again after a day."""
    from monitor import prefs

    if not enabled():
        return
    show(w, prefs().value("update/latest", ""))
    try:
        last = int(prefs().value("update/time", 0))
    except (TypeError, ValueError):
        last = 0
    if not 0 <= time.time() - last < DAY:
        check(w)
