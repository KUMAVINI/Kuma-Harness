"""Code review: what a task added, changed and deleted in each file."""

import difflib
import hashlib
import re
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFontMetrics,
    QPainter,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextCursor,
    QTextFormat,
    QTextOption,
)
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from file_tools import decode_text, replace_file
from interface import btn, label
from lang import tr

WIDE = 1000  # From this width on, both versions are shown side by side.
NEAR = 3  # Unchanged lines shown around a change.
SHOWN = 600  # Lines of one file beside the chat; the window shows the rest.
MOST = 4000  # Lines kept for one file in a saved chat.
BACK = {
    "add": "#173d33", "del": "#4a2631", "old": "#43361f", "new": "#4d4020",
    "gap": "#232733", "none": "#1b1e25",
}  # fmt: skip
STRONG = {"old": "#7d5a1e", "new": "#8f6d1f"}
MARK = {"add": "+", "del": "-", "old": "-", "new": "+", "same": " "}
SIGN = {"add": "#72d9b5", "del": "#ff9a9a", "old": "#f2c572", "new": "#f2c572"}
INK = {"added": "#72d9b5", "changed": "#f2c572", "deleted": "#ff9a9a"}


# Comparing


def alike(a, b):
    a, b = a.strip(), b.strip()
    if not a or not b:
        return False
    test = difflib.SequenceMatcher(None, a[:400], b[:400], False)
    return test.quick_ratio() >= 0.55 and test.ratio() >= 0.55


def pairs(old, new):
    """Match the lines of a replaced part: (old line or None, new line or None)."""
    found, at = [], 0
    for i in range(len(old)):
        near = range(at, min(len(new), at + 8)) if len(old) < 400 else ()
        j = next((j for j in near if alike(old[i], new[j])), None)
        if j is None:
            found.append((i, None))
            continue
        found += [(None, k) for k in range(at, j)] + [(i, j)]
        at = j + 1
    return found + [(None, k) for k in range(at, len(new))]


def compare(before, after):
    """Rows of (kind, old line number, new line number, text), and the counts.

    kind is add, del, same, gap, or old and new for the two sides of a changed line.
    """
    a, b = before.splitlines(), after.splitlines()
    start, most = 0, min(len(a), len(b))
    while start < most and a[start] == b[start]:
        start += 1
    end = 0
    while end < most - start and a[-1 - end] == b[-1 - end]:
        end += 1
    middle = difflib.SequenceMatcher(
        None, a[start : len(a) - end], b[start : len(b) - end], len(a) + len(b) > 8000
    )
    rows = [["same", i + 1, i + 1, a[i]] for i in range(start)]
    counts = dict(added=0, changed=0, deleted=0)
    for tag, i1, i2, j1, j2 in middle.get_opcodes():
        i1, i2, j1, j2 = i1 + start, i2 + start, j1 + start, j2 + start
        if tag == "equal":
            rows += [["same", i + 1, i - i1 + j1 + 1, a[i]] for i in range(i1, i2)]
            continue
        for i, j in pairs(a[i1:i2], b[j1:j2]):
            if j is None:
                rows.append(["del", i1 + i + 1, None, a[i1 + i]])
                counts["deleted"] += 1
            elif i is None:
                rows.append(["add", None, j1 + j + 1, b[j1 + j]])
                counts["added"] += 1
            else:
                rows.append(["old", i1 + i + 1, None, a[i1 + i]])
                rows.append(["new", None, j1 + j + 1, b[j1 + j]])
                counts["changed"] += 1
    rows += [
        ["same", len(a) - k, len(b) - k, a[len(a) - 1 - k]]
        for k in range(end - 1, -1, -1)
    ]
    return near_changes(rows), counts


def near_changes(rows):
    """Leave out unchanged lines far from any change."""
    keep = set()
    for i, row in enumerate(rows):
        if row[0] != "same":
            keep.update(range(i - NEAR, i + NEAR + 1))
    found, last = [], -1
    for i in sorted(k for k in keep if 0 <= k < len(rows)):
        if i > last + 1:
            found.append(["gap", None, None, i - last - 1])
        found.append(rows[i])
        last = i
    if found and last < len(rows) - 1:
        found.append(["gap", None, None, len(rows) - 1 - last])
    return found


def sides(rows):
    """Put the rows next to each other: [(old row or None, new row or None)]."""
    found, left, right = [], [], []

    def flush():
        for i in range(max(len(left), len(right))):
            found.append(
                (left[i] if i < len(left) else None, right[i] if i < len(right) else None)
            )
        left.clear()
        right.clear()

    for row in rows:
        kind = row[0]
        if kind == "del":
            left.append(row)
        elif kind == "add":
            right.append(row)
        elif kind == "new" and found and found[-1][1] is None and found[-1][0][0] == "old":
            found[-1] = (found[-1][0], row)
        else:
            flush()
            found.append((row, None) if kind == "old" else (row, row))
    flush()
    return found


def change(path, before, after, backup="", folder=None):
    """What happened to one file, in a form that can be saved with the chat."""
    rows, counts = compare(decode_text(before)[0] if before else "", decode_text(after)[0])
    inside = folder and path.is_relative_to(folder)
    return dict(
        path=str(path),
        name=str(path.relative_to(folder)) if inside else path.name,
        created=before is None,
        rows=rows[:MOST],
        cut=len(rows) > MOST,
        backup=str(backup or ""),
        after=hashlib.sha256(after).hexdigest(),
        **counts,
    )


def counted(c):
    """The counts of one file or a sum, as (words, color)."""
    words = {
        "added": tr("추가 {0}줄", c["added"]),
        "changed": tr("변경 {0}줄", c["changed"]),
        "deleted": tr("삭제 {0}줄", c["deleted"]),
    }
    return [(words[k], INK[k]) for k in words if c[k]]


def total(changes):
    return {k: sum(c[k] for c in changes) for k in ("added", "changed", "deleted")}


def count_labels(c, row):
    for words, color in counted(c):
        shown = label(words)
        shown.setStyleSheet(f"color:{color}")
        row.addWidget(shown)


def valid(changes):
    """Saved chats can be edited by hand, so check before showing one."""
    try:
        return [
            c
            for c in changes
            if isinstance(c["name"], str)
            and isinstance(c["path"], str)
            and all(isinstance(c[k], int) for k in ("added", "changed", "deleted"))
            and all(len(r) == 4 and (r[0] in BACK or r[0] == "same") for r in c["rows"])
        ]
    except (KeyError, TypeError):
        return []


# Showing


def shown_name(c):
    """With /, as Korean fonts draw a backslash as a won sign."""
    return c["name"].replace("\\", "/")


HASH = set(".py .sh .ps1 .yaml .yml .toml .rb .r .cfg .ini".split())
SLASH = set(".js .ts .tsx .jsx .cs .cpp .c .h .hpp .go .java .rs .kt .swift .php .vue .gml".split())
WORDS = set(
    "and as assert async await break case catch class const continue def default del do elif else enum except "
    "export extends false False final finally fn for foreach from func function global if impl import in interface "
    "is lambda let match namespace new None nonlocal not null or package pass private protected public raise return "
    "self static struct super switch this throw true True try type typeof using var void while with yield".split()
)
COLORS = {"comment": "#8b93a5", "string": "#a8d8a0", "number": "#f0b98a", "word": "#c8aaff"}


class Colors(QSyntaxHighlighter):
    """Light coloring of code, and Korean letters that keep the line height even."""

    def __init__(self, view):
        super().__init__(view.document())
        self.view, self.pattern = view, None

    def use(self, name):
        kind = Path(name).suffix.lower()
        note = r"\#.*" if kind in HASH else r"//.*|/\*.*?(?:\*/|$)" if kind in SLASH else None
        if kind == ".sql":
            note = "--.*"
        self.pattern = note and re.compile(
            rf"""(?P<comment>{note})|(?P<string>"(?:\\.|[^"\\])*"?|'(?:\\.|[^'\\])*'?)"""
            r"""|(?P<number>\b\d[\w.]*)|(?P<word>[A-Za-z_]\w*)"""
        )

    def highlightBlock(self, text):
        at = self.currentBlock().blockNumber()
        lines = self.view.lines
        if at >= len(lines) or lines[at][0] == "gap":
            quiet = QTextCharFormat()
            quiet.setForeground(QColor("#98a1b5"))
            quiet.setProperty(QTextFormat.FontPixelSize, 12)
            self.setFormat(0, len(text), quiet)
            return
        if any(ord(x) > 0xFFFF for x in text):
            return  # Qt counts these letters twice.
        for m in self.pattern.finditer(text[:2000]) if self.pattern else ():
            if m.lastgroup == "word" and m[0] not in WORDS:
                continue
            ink = QTextCharFormat()
            ink.setForeground(QColor(COLORS[m.lastgroup]))
            self.setFormat(m.start(), len(m[0]), ink)
        for m in re.finditer(r"[^\x00-\x7f\u2028]", text):
            smaller = self.format(m.start())
            smaller.setProperty(QTextFormat.FontPixelSize, 12)
            self.setFormat(m.start(), 1, smaller)


class Gutter(QWidget):
    """Line numbers and marks, apart from the code so that copying takes only code."""

    def paintEvent(self, event):
        self.parent().paint_gutter(self)


class View(QPlainTextEdit):
    def __init__(self):
        super().__init__()
        self.lines, self.pads, self.places, self.cut = [], [], [], False
        self.setReadOnly(True)
        self.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)  # Never cut a line off.
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # The window's style sheet would win over setFont.
        self.setStyleSheet(
            'QPlainTextEdit{font-family:Consolas,"Malgun Gothic","Microsoft YaHei UI";'
            "font-size:14px;background:#14161b;border:1px solid #2a2e38;border-radius:9px;padding:0}"
        )
        self.setAccessibleName(tr("코드 변경 내용"))
        self.gutter = Gutter(self)
        self.colors = Colors(self)
        self.updateRequest.connect(lambda *_: self.gutter.update())

    def show_rows(self, c, slim=False):
        """Both versions in one column."""
        rows, lines = c["rows"], []
        for i, (kind, old, new, text) in enumerate(rows):
            if kind == "gap":
                lines.append(("gap", (), tr("같은 내용 {0}줄", text), None))
                continue
            other = None
            if kind == "old" and i + 1 < len(rows) and rows[i + 1][0] == "new":
                other = rows[i + 1][3]
            elif kind == "new" and i and rows[i - 1][0] == "old":
                other = rows[i - 1][3]
            lines.append((kind, (new or old,) if slim else (old, new), text, other))
        self.lay(c, lines)

    def show_side(self, c, side):
        """One version; the same line numbers of both views belong together."""
        lines = []
        for both in sides(c["rows"]):
            row, other = both[side], both[1 - side]
            if row is None:
                lines.append(("none", (), "", None))
            elif row[0] == "gap":
                lines.append(("gap", (), tr("같은 내용 {0}줄", row[3]), None))
            else:
                partner = other[3] if row[0] in STRONG and other else None
                lines.append((row[0], (row[1 + side],), row[3], partner))
        self.lay(c, lines)

    def lay(self, c, lines):
        self.lines, self.cut = lines, bool(c.get("cut"))
        self.colors.use(c["name"])
        self.places, inside = [], False
        for i, (kind, *_) in enumerate(lines):
            changed = kind not in ("same", "gap")
            if changed and not inside:
                self.places.append(i)
            inside = changed
        self.ensurePolished()
        columns = max((len(n) for _, n, _, _ in lines), default=1)
        digits = max((len(str(x or "")) for _, n, _, _ in lines for x in n), default=1)
        self.digit = QFontMetrics(self.font()).horizontalAdvance("0")
        self.column = (max(digits, 2) + 1) * self.digit
        self.setViewportMargins(columns * self.column + 4 * self.digit, 0, 0, 0)
        self.place_gutter()
        self.fill([0] * len(lines))
        self.moveCursor(QTextCursor.Start)

    def fill(self, pads):
        """Write the text. Pads are empty lines that keep two views level."""
        self.pads = pads
        shown = [x[2] + "\u2028" * n for x, n in zip(self.lines, pads)]
        if self.cut:
            shown.append(tr("변경이 많아 앞부분만 보여 줍니다."))
        self.setPlainText("\n".join(shown) or tr("달라진 줄이 없습니다."))
        marks = []
        for i, (kind, _, text, other) in enumerate(self.lines):
            if other is not None:
                marks += self.inner(i, text, other, kind)
        self.setExtraSelections(marks)

    def heights(self):
        """How many lines each row takes at the present width."""
        block, found = self.document().firstBlock(), []
        for _ in self.lines:
            self.blockBoundingRect(block)  # Lays it out.
            found.append(block.layout().lineCount())
            block = block.next()
        return found

    def place_gutter(self):
        inner = self.contentsRect()
        self.gutter.setGeometry(
            inner.left(), inner.top(), self.viewportMargins().left(), inner.height()
        )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.place_gutter()

    def visible_rows(self):
        block = self.firstVisibleBlock()
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        while block.isValid() and top <= self.viewport().height():
            tall = self.blockBoundingRect(block).height()
            if block.blockNumber() < len(self.lines):
                yield self.lines[block.blockNumber()], QRectF(0, top, self.viewport().width(), tall)
            top += tall
            block = block.next()

    def paintEvent(self, event):
        p = QPainter(self.viewport())
        for (kind, *_), box in self.visible_rows():
            if kind in BACK:
                p.fillRect(box, QColor(BACK[kind]))
        p.end()
        super().paintEvent(event)

    def paint_gutter(self, area):
        p = QPainter(area)
        p.setFont(self.font())
        line = QFontMetrics(self.font()).height()
        for (kind, numbers, *_), box in self.visible_rows():
            box = QRectF(0, box.top(), area.width(), box.height())
            if kind in BACK:
                p.fillRect(box, QColor(BACK[kind]).lighter(112 if kind in SIGN else 100))
            for i, n in enumerate(numbers):
                if n:
                    p.setPen(QColor("#8b93a5" if kind == "same" else "#d5d9e3"))
                    place = QRectF(self.digit / 2 + i * self.column, box.top(), self.column - self.digit / 2, line)
                    p.drawText(place, Qt.AlignRight | Qt.AlignVCenter, str(n))
            mark = "⋯" if kind == "gap" else MARK.get(kind, "").strip()
            if mark:
                p.setPen(QColor(SIGN.get(kind, "#98a1b5")))
                place = QRectF(area.width() - 3 * self.digit, box.top(), 2 * self.digit, line)
                p.drawText(place, Qt.AlignCenter, mark)
        p.end()

    def inner(self, at, text, other, kind):
        """Point out the part of a changed line that differs."""
        if max(len(text), len(other)) > 400:
            return []
        old, new = (text, other) if kind == "old" else (other, text)
        units = lambda s: len(s.encode("utf-16-le", "surrogatepass")) // 2
        start = self.document().findBlockByNumber(at).position()
        found = []
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(
            None, old, new, False
        ).get_opcodes():
            a, b = (i1, i2) if kind == "old" else (j1, j2)
            if tag == "equal" or a == b:
                continue
            mark = QTextEdit.ExtraSelection()
            mark.cursor = QTextCursor(self.document())
            mark.cursor.setPosition(start + units(text[:a]))
            mark.cursor.setPosition(start + units(text[:b]), QTextCursor.KeepAnchor)
            mark.format.setBackground(QColor(STRONG[kind]))
            found.append(mark)
        return found

    def at_change(self):
        """Which change the cursor is at or after, from 1; 0 before the first."""
        return sum(p <= self.textCursor().blockNumber() for p in self.places)

    def go(self, step):
        """Move to the next or previous change. False when it starts over."""
        if not self.places:
            return False
        now = self.textCursor().blockNumber()
        ahead = [p for p in self.places if (p > now if step > 0 else p < now)]
        self.go_to((ahead[0] if step > 0 else ahead[-1]) if ahead else self.places[-(step < 0)])
        return bool(ahead)

    def go_to(self, row):
        self.setTextCursor(QTextCursor(self.document().findBlockByNumber(row)))
        self.centerCursor()


def level(one, other):
    """Give both views the same number of lines per row, so they scroll as one."""
    for view in (one, other):
        if any(view.pads):
            view.fill([0] * len(view.lines))
    a, b = one.heights(), other.heights()
    for view, pads in (
        (one, [max(0, y - x) for x, y in zip(a, b)]),
        (other, [max(0, x - y) for x, y in zip(a, b)]),
    ):
        if any(pads):
            view.fill(pads)


def original(c, backups):
    """The saved original, only from the app's own backups."""
    path = Path(c.get("backup") or "")
    if c["created"] or not backups or path.parent != Path(backups):
        return None
    try:
        return path.read_bytes()
    except OSError:
        return None


def standing(c, backups):
    """(has an original, can be restored now, what happened to the file since)"""
    old, text = original(c, backups), ""
    try:
        now = Path(c["path"]).read_bytes()
    except OSError:
        now = None
    same = now is not None and hashlib.sha256(now).hexdigest() == c.get("after")
    if now is None:
        text = tr("지금은 이 파일이 없습니다.")
    elif old is not None and now == old:
        text = tr("원래 내용으로 되돌린 파일입니다.")
    elif not same:
        text = tr("이 작업 뒤에 파일이 또 바뀌었습니다.")
    return old is not None, same and old is not None and now != old, text


def restore(parent, c, backups):
    """Ask, then bring back the earlier content. Returns a problem or nothing."""
    path = Path(c["path"])
    if (
        QMessageBox.question(
            parent,
            tr("이 파일 되돌리기"),
            tr("{0}을(를) 이 작업 전의 내용으로 되돌릴까요?", c["path"]),
        )
        != QMessageBox.Yes
    ):
        return ""
    # It may have changed while the question was open.
    if not standing(c, backups)[1] or path.is_symlink():
        return ""
    try:
        replace_file(path, original(c, backups))
    except OSError as e:
        return str(e)
    return ""


class Review(QDialog):
    """Every file of one answer, or one proposal that can still be applied."""

    def __init__(self, parent, changes, backups=None, apply=False):
        super().__init__(parent)
        self.changes, self.backups = changes, backups
        self.setWindowTitle(tr("코드 검토"))
        room = (parent.screen() if parent else self.screen()).availableGeometry()
        self.resize(min(1800, int(room.width() * 0.92)), min(1100, int(room.height() * 0.88)))
        self.setMinimumSize(780, 460)
        self.setWindowFlag(Qt.WindowMaximizeButtonHint)
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 14, 18, 14)
        v.setSpacing(10)
        top = QHBoxLayout()
        top.setSpacing(12)
        self.title = label("", "cardtitle")
        top.addWidget(self.title)
        self.counts = QHBoxLayout()
        self.counts.setSpacing(10)
        top.addLayout(self.counts)
        top.addStretch()
        self.where = label("")
        top.addWidget(self.where)
        for text, step in ((tr("이전 변경"), -1), (tr("다음 변경"), 1)):
            top.addWidget(btn(text, lambda s=step: self.go(s), kind="soft"))
        v.addLayout(top)
        middle = QHBoxLayout()
        middle.setSpacing(12)
        self.files = QListWidget()
        self.files.setFixedWidth(240)
        self.files.setAccessibleName(tr("바뀐 파일"))
        for c in changes:
            words = "  ".join(w for w, _ in counted(c))
            if c["created"]:
                words = tr("새 파일") + "  " + words
            self.files.ensurePolished()
            name = self.files.fontMetrics().elidedText(shown_name(c), Qt.ElideMiddle, 205)
            item = QListWidgetItem(f"{name}\n{words}")
            item.setToolTip(c["path"])
            item.setSizeHint(QSize(0, 50))
            self.files.addItem(item)
        self.files.setVisible(len(changes) > 1)
        middle.addWidget(self.files)
        self.view, self.after = View(), View()
        self.names = label(tr("변경 전")), label(tr("변경 후"))
        self.wide = self.moving = False
        self.columns = []
        for name, view in zip(self.names, (self.view, self.after)):
            # A widget, since a hidden layout would still take its half of the window.
            column = QWidget()
            inside = QVBoxLayout(column)
            inside.setContentsMargins(0, 0, 0, 0)
            inside.setSpacing(6)
            inside.addWidget(name)
            inside.addWidget(view, 1)
            middle.addWidget(column, 1)
            self.columns.append(column)
        self.columns[1].hide()
        for one, other in ((self.view, self.after), (self.after, self.view)):
            one.verticalScrollBar().valueChanged.connect(
                lambda value, to=other.verticalScrollBar(): self.follow(to, value)
            )
        self.settle = QTimer(self)
        self.settle.setSingleShot(True)
        self.settle.setInterval(15)
        self.settle.timeout.connect(self.align)
        v.addLayout(middle, 1)
        foot = QHBoxLayout()
        foot.setSpacing(14)
        for text, kind in (
            ("■ " + tr("추가"), "added"),
            ("■ " + tr("변경"), "changed"),
            ("■ " + tr("삭제"), "deleted"),
        ):
            shown = label(text)
            shown.setStyleSheet(f"color:{INK[kind]}")
            foot.addWidget(shown)
        self.state = label("")
        self.state.setWordWrap(True)
        foot.addWidget(self.state, 1)
        if apply:
            self.ok = btn(tr("원본 백업 후 적용"), self.accept, kind="primary")
            foot.addWidget(btn(tr("닫기"), self.reject, kind="soft"))
            foot.addWidget(self.ok)
            self.back = None
        else:
            self.back = btn(tr("이 파일 되돌리기"), self.revert, "undo", "soft")
            foot.addWidget(self.back)
            foot.addWidget(btn(tr("닫기"), self.reject, kind="soft"))
        v.addLayout(foot)
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        self.files.currentRowChanged.connect(self.show_file)
        self.files.setCurrentRow(0)

    def follow(self, bar, value):
        """Scroll both versions together."""
        if self.wide and not self.moving:
            self.moving = True
            bar.setValue(value)
            self.moving = False

    def go(self, step):
        """Walk through the changes, on into the next file."""
        before = self.view.textCursor().blockNumber()
        if not self.view.go(step) and len(self.changes) > 1:
            self.view.setTextCursor(QTextCursor(self.view.document().findBlockByNumber(before)))
            self.files.setCurrentRow((self.files.currentRow() + step) % len(self.changes))
            if self.view.places:
                self.view.go_to(self.view.places[0 if step > 0 else -1])
        self.pair()

    def pair(self):
        """Bring the right side to where the left is, and say which change it is."""
        if self.wide:
            self.after.setTextCursor(
                QTextCursor(
                    self.after.document().findBlockByNumber(self.view.textCursor().blockNumber())
                )
            )
            self.follow(self.after.verticalScrollBar(), self.view.verticalScrollBar().value())
        count = len(self.view.places)
        self.where.setText(tr("변경 {0} / {1}", max(1, self.view.at_change()), count) if count else "")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.files.currentRow() >= 0:
            self.arrange()
            self.settle.start()

    def showEvent(self, event):
        super().showEvent(event)
        self.settle.start()

    def align(self):
        """Rows wrap differently on each side, so even them out for this width."""
        if not self.wide:
            return
        row = self.view.textCursor().blockNumber()
        top = self.view.firstVisibleBlock().blockNumber()
        self.moving = True
        level(self.view, self.after)
        for view in (self.view, self.after):
            view.setTextCursor(QTextCursor(view.document().findBlockByNumber(row)))
            first = view.document().findBlockByNumber(top).firstLineNumber()
            view.verticalScrollBar().setValue(first)
        self.moving = False

    def arrange(self, fresh=False):
        """Use the room there is: two columns when wide, one when narrow."""
        c = self.changes[self.files.currentRow()]
        list_width = 0 if self.files.isHidden() else self.files.width()
        # A new file has nothing to show on the left.
        wide = self.width() - list_width >= WIDE and not c["created"]
        if wide == self.wide and not fresh:
            return
        at = self.view.at_change()
        self.wide = wide
        self.moving = True
        for x in (self.columns[1], self.after, *self.names):
            x.setVisible(wide)
        self.view.setVerticalScrollBarPolicy(
            Qt.ScrollBarAlwaysOff if wide else Qt.ScrollBarAsNeeded
        )
        if wide:
            self.view.show_side(c, 0)
            self.after.show_side(c, 1)
        else:
            self.view.show_rows(c)
        self.moving = False
        if not fresh and at:  # Stay at the change that was shown.
            self.view.go_to(self.view.places[min(at, len(self.view.places)) - 1])
        self.pair()
        self.settle.start()

    def show_file(self, i):
        if not 0 <= i < len(self.changes):
            return
        c = self.changes[i]
        self.title.setText(shown_name(c))
        self.title.setToolTip(c["path"])
        while self.counts.count():
            old = self.counts.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        count_labels(c, self.counts)
        self.arrange(fresh=True)
        self.refresh()

    def refresh(self):
        if not self.back:
            return
        seen, can, text = standing(self.changes[self.files.currentRow()], self.backups)
        self.state.setText(text)
        self.back.setVisible(seen)
        self.back.setEnabled(can)

    def revert(self):
        problem = restore(self, self.changes[self.files.currentRow()], self.backups)
        self.refresh()
        if problem:
            self.state.setText(problem)


class Flat(View):
    """As tall as its text, so that several files scroll as one page."""

    def __init__(self):
        super().__init__()
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ShiftModifier or event.angleDelta().x():
            super().wheelEvent(event)
        else:
            event.ignore()  # The page scrolls, not the file.

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.fit()

    def fit(self):
        block, tall = self.document().firstBlock(), 0
        while block.isValid():
            tall += self.blockBoundingRect(block).height()
            block = block.next()
        self.setFixedHeight(int(tall) + 14)


class Panel(QFrame):
    """The changes of one answer beside the chat, file under file."""

    def __init__(self, backups, enlarge, close):
        super().__init__()
        self.backups, self.changes, self.sections = backups, [], []
        self.setObjectName("main")
        v = QVBoxLayout(self)
        v.setContentsMargins(4, 0, 0, 0)
        v.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(10)
        self.title = label("", "cardtitle")
        top.addWidget(self.title)
        self.counts = QHBoxLayout()
        self.counts.setSpacing(10)
        top.addLayout(self.counts)
        top.addStretch()
        top.addWidget(btn(tr("크게 보기"), lambda: enlarge(self.changes), kind="soft"))
        shut = btn("×", close, kind="soft")
        shut.setToolTip(tr("닫기"))
        shut.setAccessibleName(tr("닫기"))
        top.addWidget(shut)
        v.addLayout(top)
        self.page = QScrollArea()
        self.page.setWidgetResizable(True)
        self.page.setFrameShape(QFrame.NoFrame)
        self.page.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        v.addWidget(self.page, 1)

    def load(self, changes):
        same = [c["path"] for c in changes[: len(self.changes)]] == [
            c["path"] for c in self.changes
        ]
        at = self.page.verticalScrollBar().value() if same else 0
        folded = {c["path"] for c, s in zip(self.changes, self.sections) if s[1].isHidden()}
        self.changes, self.sections = changes, []
        self.title.setText(tr("바뀐 파일 {0}개", len(changes)))
        while self.counts.count():
            old = self.counts.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        count_labels(total(changes), self.counts)
        inside = QWidget()
        flow = QVBoxLayout(inside)
        flow.setContentsMargins(0, 0, 6, 0)
        flow.setSpacing(6)
        for c in changes:
            flow.addWidget(self.section(c, c["path"] in folded))
        flow.addStretch()
        self.page.setWidget(inside)
        for _, view, _ in self.sections:
            view.fit()
        inside.adjustSize()
        self.page.verticalScrollBar().setValue(at)

    def section(self, c, folded):
        from interface import frame

        box, v = frame("snippet", 10, 6)
        head = QHBoxLayout()
        head.setSpacing(8)
        name = btn(("▸  " if folded else "▾  ") + shown_name(c), lambda: fold(), kind="flat")
        name.setToolTip(c["path"])
        name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        name.setStyleSheet("text-align:left")
        head.addWidget(name, 1)
        if c["created"]:
            head.addWidget(label(tr("새 파일")))
        count_labels(c, head)
        back = btn("", lambda: self.revert(c), "undo", "soft")
        back.setToolTip(tr("이 파일 되돌리기"))
        back.setAccessibleName(tr("이 파일 되돌리기") + " · " + c["name"])
        head.addWidget(back)
        v.addLayout(head)
        view = Flat()
        view.show_rows(dict(c, rows=c["rows"][:SHOWN], cut=len(c["rows"]) > SHOWN), slim=True)
        view.setVisible(not folded)
        v.addWidget(view)

        def fold():
            hide = not view.isHidden()
            view.setVisible(not hide)
            name.setText(("▸  " if hide else "▾  ") + shown_name(c))

        self.sections.append((name, view, back))
        self.state(c, back)
        return box

    def state(self, c, back):
        seen, can, text = standing(c, self.backups)
        back.setVisible(seen)
        back.setEnabled(can)
        back.setToolTip(text or tr("이 파일 되돌리기"))

    def refresh(self):
        for c, (_, _, back) in zip(self.changes, self.sections):
            self.state(c, back)

    def revert(self, c):
        problem = restore(self, c, self.backups)
        self.refresh()
        if problem:
            QMessageBox.warning(self, tr("이 파일 되돌리기"), problem)


def card(changes, open_review):
    """The summary under an answer that changed files."""
    from interface import frame

    box, v = frame("snippet", 14, 6)
    top = QHBoxLayout()
    top.setSpacing(10)
    top.addWidget(label(tr("바뀐 파일 {0}개", len(changes)), "cardtitle"))
    count_labels(total(changes), top)
    top.addStretch()
    top.addWidget(btn(tr("코드 검토"), open_review, "code", "soft"))
    v.addLayout(top)
    for c in changes[:6]:
        row = QHBoxLayout()
        row.setSpacing(10)
        name = label(shown_name(c))
        name.ensurePolished()
        name.setText(name.fontMetrics().elidedText(shown_name(c), Qt.ElideMiddle, 330))
        name.setToolTip(c["path"])
        row.addWidget(name)
        if c["created"]:
            row.addWidget(label(tr("새 파일")))
        if len(changes) > 1:
            count_labels(c, row)
        row.addStretch()
        v.addLayout(row)
    if len(changes) > 6:
        v.addWidget(label(tr("외 {0}개", len(changes) - 6)))
    return box


def tint(edit):
    """Color the + and - lines of a short comparison."""
    marks, block = [], edit.document().firstBlock()
    while block.isValid():
        text = block.text()
        kind = {"+": "add", "-": "del"}.get(text[:1])
        if kind and not text.startswith(("+++ ", "--- ")):
            mark = QTextEdit.ExtraSelection()
            mark.cursor = QTextCursor(block)
            mark.format.setBackground(QColor(BACK[kind]))
            mark.format.setProperty(QTextFormat.FullWidthSelection, True)
            marks.append(mark)
        block = block.next()
    edit.setExtraSelections(marks)
