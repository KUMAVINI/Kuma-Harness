"""File access for the chat model, limited to folders and actions the user allows."""

import difflib
import fnmatch
import itertools
import json
import os
import shutil
import tempfile
import time
from pathlib import Path

from analyze import PROGRAMS, analyze, binary, size_of
from lang import tr
from mcp_tools import RESULT_LIMIT, ToolError

SOURCES = set(
    ".py .js .ts .tsx .jsx .cs .html .css .md .txt .json .cpp .c .h .go .java .rs .sql .vue .yaml .toml .ps1".split()
)
SKIPPED = {"node_modules", "build", "dist", "__pycache__", "target", "venv"}
ACTIONS = ("read", "edit", "create")
DEFAULTS = {"read": "allow", "edit": "ask", "create": "ask"}
# Likely to hold passwords or keys; never shown to a model or changed by it.
SECRET = (
    ".env", ".env.*", "*.pem", "*.key", "*.pfx", "*.p12", "*.kdbx", "id_rsa*",
    "id_ed25519*", ".npmrc", ".pypirc", ".netrc", ".git-credentials", "credentials*",
    "secrets.*",
)  # fmt: skip
MAX_READ = 2_000_000
MAX_PARTS = 50_000_000  # Read in parts or searched, never changed.
SEARCH_TIME = 90  # Seconds.
MAX_WRITE = 1_000_000


def decode_text(data):
    """Return text and the encoding needed to write it back unchanged."""
    if b"\0" not in data:
        for encoding in (
            "utf-8-sig" if data.startswith(b"\xef\xbb\xbf") else "utf-8",
            "cp949",
        ):
            try:
                return data.decode(encoding), encoding
            except UnicodeDecodeError:
                pass
    raise ValueError(
        tr(
            "글자를 읽을 수 없는 파일입니다. UTF-8 또는 CP949(EUC-KR)로 저장한 텍스트 파일을 선택하세요."
        )
    )


def outline(folder, limit=80):
    """The first file names in a folder, for a question about the whole of it."""
    found = [str(p) for p in itertools.islice(walk(folder), limit + 1)]
    if len(found) > limit:
        found[limit:] = ["[More files not shown.]"]
    return "\n".join(found) or "(no files)"


def walk(folder, until=None):
    """Yield files below folder, skipping links, hidden and generated folders."""
    for base, dirs, names in os.walk(folder):
        if until and time.monotonic() > until:
            return
        dirs[:] = sorted(
            x
            for x in dirs
            if not x.startswith(".")
            and x not in SKIPPED
            and not (Path(base) / x).is_junction()
        )
        for name in sorted(names):
            p = Path(base) / name
            if not name.startswith(".") and not p.is_symlink() and p.is_file():
                yield p.relative_to(folder)


def source_files(folder, until=None):
    """Yield readable project files as paths relative to folder."""
    return (p for p in walk(folder, until) if p.suffix.lower() in SOURCES)


def replace_file(path, data):
    """Write through a temporary file so a failure cannot leave half a file."""
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
    try:
        if path.exists():
            shutil.copymode(path, tmp.name)
        os.replace(tmp.name, path)
    except OSError:
        Path(tmp.name).unlink(missing_ok=True)
        raise


def tool(name, action, description, required, **fields):
    return dict(
        name=name,
        action=action,
        description=description,
        inputSchema=dict(
            type="object",
            properties={k: dict(type=t, description=d) for k, (t, d) in fields.items()},
            required=required,
        ),
    )


TOOLS = [
    tool(
        "list_files",
        "read",
        "List files under a folder of the project, with their sizes.",
        [],
        path=("string", "Folder, relative to the project. Default: the project."),
        pattern=("string", "Name filter such as *.py"),
    ),
    tool(
        "read_file",
        "read",
        "Read or analyze any file; the right way is chosen by its type. Text and code, Word, Excel, PowerPoint and HWPX: the text. EXE and DLL: functions and texts inside. ZIP and TAR: the file list. SQLite, GGUF, safetensors: the structure. Other binary files: first bytes and readable text. Long results come in parts.",
        ["path"],
        path=("string", "File path"),
        start_line=("integer", "First line to return, from 1"),
        line_count=("integer", "How many lines to return"),
    ),
    tool(
        "search_text",
        "read",
        "Find text inside the project's text files, ignoring case. Use it to find where something is, before reading whole files.",
        ["query"],
        query=("string", "Text to find"),
        path=("string", "Folder to search. Default: the project."),
    ),
    tool(
        "edit_file",
        "edit",
        "Replace one exact passage in an existing text file. Read the file first. old_text must occur exactly once.",
        ["path", "old_text", "new_text"],
        path=("string", "File path"),
        old_text=("string", "Exact current text, with enough context to be unique"),
        new_text=("string", "Replacement text"),
    ),
    tool(
        "create_file",
        "create",
        "Create a new text file. Fails if the file already exists.",
        ["path", "content"],
        path=("string", "File path"),
        content=("string", "Full content"),
    ),
]


class FileServer:
    """Built-in tools that look like an MCP server to the rest of the app."""

    instructions = (
        "File tools work only inside folders the user opened. Paths are relative to the project. "
        "To understand a file of any kind, use read_file. "
        "Read a file before editing it, and make small edits. There is no delete tool."
    )
    error = ""

    def __init__(self, app, backups):
        self.app = app
        self.backups = backups
        self.path = app / "file-access.json"
        self.project = None
        self.spec = {"id": "files", "name": "Files", "enabled": True}
        self.plans = {}
        self.last_edit = None
        self.changes = {}  # path: (first bytes, last bytes, backup), for review.
        self.policy = dict(DEFAULTS)
        self.folders = []
        try:
            saved = json.loads(self.path.read_text("utf-8-sig"))
            for action in ACTIONS:
                if saved.get(action) in ("allow", "ask", "off"):
                    self.policy[action] = saved[action]
            self.folders = [x for x in saved.get("folders", []) if isinstance(x, str)]
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError):
            # Unreadable permissions must not turn into wider ones.
            self.policy = dict.fromkeys(ACTIONS, "ask")

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({**self.policy, "folders": self.folders}, ensure_ascii=False),
            "utf8",
        )
        tmp.replace(self.path)

    @property
    def tools(self):
        return [t for t in TOOLS if self.policy[t["action"]] != "off"]

    def roots(self):
        found = [self.project] if self.project else []
        for folder in self.folders:
            p = Path(folder)
            if p.is_dir() and p.resolve() not in found:
                found.append(p.resolve())
        return found

    def reads(self):
        return self.policy["read"] != "off"

    def alive(self):
        return bool(self.roots() and self.tools)

    def start(self, cancel=None):
        self.plans.clear()
        self.last_edit = None

    def stop(self):
        pass

    def asks(self, item):
        return self.policy[item["action"]] != "allow"

    def locate(self, name, write=False):
        """Resolve a requested path, refusing anything outside allowed folders."""
        roots = self.roots()
        if not roots:
            raise ToolError("No folder is open.")
        text = str(name or ".").strip()
        p = Path(text)
        if not p.is_absolute():
            if p.drive or p.root:
                raise ToolError("Use a path inside the project.")
            p = next((r / p for r in roots if (r / p).exists()), roots[0] / p)
        p = p.resolve()
        root = next((r for r in roots if p.is_relative_to(r)), None)
        if not root:
            raise ToolError(
                "Not allowed: the path is outside the folders the user opened."
            )
        self.allow(p.relative_to(root).parts)
        if write and p.parent == self.app and p.suffix.lower() in (".json", ".lock"):
            raise ToolError("Not allowed: this app's own settings.")
        return p, root

    @staticmethod
    def allow(inside):
        """Refuse names that are never shown to a model."""
        if any(":" in part for part in inside):
            raise ToolError("Not allowed: invalid file name.")
        if any(
            fnmatch.fnmatch(part.lower(), pattern)
            for part in inside
            for pattern in SECRET
        ):
            raise ToolError("Not allowed: this file may contain passwords or keys.")
        if ".git" in [part.lower() for part in inside]:
            raise ToolError("Not allowed: Git's internal files.")

    def text(self, p, most=MAX_READ):
        if not p.is_file():
            raise ToolError("File not found.")
        if p.stat().st_size > most:
            raise ToolError("The file is too large.")
        data = p.read_bytes()
        try:
            content, encoding = decode_text(data)
        except ValueError as e:
            raise ToolError("Not a readable text file.") from e
        return data, content, encoding

    def plan(self, name, arguments):
        """Work out a change without making it: (path, old bytes, new bytes)."""
        p, _ = self.locate(arguments.get("path"), write=True)
        if name == "create_file":
            if p.exists():
                raise ToolError("The file already exists. Use edit_file.")
            data = str(arguments.get("content", "")).encode("utf8")
            if len(data) > MAX_WRITE:
                raise ToolError("The content is too large.")
            return p, None, data
        old, content, encoding = self.text(p)
        crlf = "\r\n" in content
        content = content.replace("\r\n", "\n")
        before = str(arguments.get("old_text", "")).replace("\r\n", "\n")
        after = str(arguments.get("new_text", "")).replace("\r\n", "\n")
        count = content.count(before) if before else 0
        if count != 1:
            raise ToolError(
                f"old_text occurs {count} times; it must occur exactly once. Read the file again."
            )
        content = content.replace(before, after)
        if crlf:
            content = content.replace("\n", "\r\n")
        try:
            return p, old, content.encode(encoding)
        except UnicodeEncodeError as e:
            raise ToolError(
                "new_text has characters this CP949 file cannot store."
            ) from e

    def preview(self, item, arguments):
        """Describe a call for the user, and remember exactly what was shown."""
        if item["action"] == "read":
            return json.dumps(arguments, ensure_ascii=False, indent=2)
        p, old, new = self.plan(item["name"], arguments)
        self.plans[json.dumps(arguments, sort_keys=True)] = (p, old, new)
        if old is None:
            return tr("새 파일: {0}\n\n{1}", p, new.decode("utf8"))
        lines = difflib.unified_diff(
            decode_text(old)[0].splitlines(),
            decode_text(new)[0].splitlines(),
            tr("현재"),
            tr("변경 후"),
            lineterm="",
        )
        return tr("수정할 파일: {0}\n\n", p) + "\n".join(lines)

    def call(self, name, arguments, cancel=None):
        item = next((t for t in self.tools if t["name"] == name), None)
        if not item:
            raise ToolError("This action is turned off.")
        try:
            return getattr(self, name)(arguments, cancel), [], True
        except OSError as e:
            raise ToolError(f"File error: {e.strerror or e}") from e

    def list_files(self, a, cancel):
        p, root = self.locate(a.get("path"))
        if not p.is_dir():
            raise ToolError("Folder not found.")
        pattern = str(a.get("pattern") or "*").lower()
        found = (x for x in walk(p) if fnmatch.fnmatch(x.name.lower(), pattern))
        found = list(itertools.islice(found, 401))
        lines = []
        for x in found[:400]:
            f = p / x
            lines.append(f"{f.relative_to(root)}\t{size_of(f.stat().st_size)}")
        if len(found) > 400:
            lines.append("[More files not shown. Narrow the path or pattern.]")
        return f"Folder: {p}\n" + ("\n".join(lines) or "(no files)")

    def read_file(self, a, cancel):
        p, _ = self.locate(a.get("path"))
        if p.is_file() and (p.suffix.lower() in PROGRAMS or binary(p)):
            try:
                lines = analyze(p)
            except ValueError as e:
                raise ToolError("Not a readable program.") from e
        else:
            lines = self.text(p, MAX_PARTS)[1].splitlines()
        try:
            start = max(1, int(a.get("start_line") or 1))
            count = max(1, int(a.get("line_count") or 2000))
        except (TypeError, ValueError) as e:
            raise ToolError("start_line and line_count must be numbers.") from e
        shown, size = [], 0
        for line in lines[start - 1 : start - 1 + count]:
            size += len(line) + 1
            if size > RESULT_LIMIT - 300:
                if not shown:
                    shown.append(line[: RESULT_LIMIT - 300])
                break
            shown.append(line)
        end = start - 1 + len(shown)
        more = f" Continue with start_line={end + 1}." if end < len(lines) else ""
        return f"[Lines {start}-{end} of {len(lines)}.{more}]\n" + "\n".join(shown)

    def search_text(self, a, cancel):
        query = str(a.get("query") or "").casefold()
        if not query:
            raise ToolError("query is empty.")
        p, root = self.locate(a.get("path"))
        hits, seen, large = [], 0, 0
        until = time.monotonic() + SEARCH_TIME
        for x in source_files(p, until):
            if cancel is not None and cancel.is_set():
                raise InterruptedError(tr("중지됨"))
            try:
                f = p / x  # walk() follows no links, so this stays inside.
                self.allow(f.relative_to(root).parts)
                if f.stat().st_size > MAX_PARTS:
                    large += 1
                    continue
                content = self.text(f, MAX_PARTS)[1]
            except (ToolError, OSError):
                continue
            seen += 1
            if query not in content.casefold():
                continue
            for n, line in enumerate(content.splitlines(), 1):
                if query in line.casefold():
                    hits.append(f"{f.relative_to(root)}:{n}: {line.strip()[:200]}")
                    if len(hits) >= 100:
                        return "\n".join(hits) + "\n[More matches not shown.]"
        result = "\n".join(hits) or f"No matches in {seen:,} files."
        if time.monotonic() > until:
            result += (
                f"\n[Stopped after {seen:,} files; the rest was not searched. "
                "Search a subfolder with path.]"
            )
        if large:
            result += f"\n[{large} very large files were not searched.]"
        return result

    def settle(self, name, a):
        """Return the change the user saw, refusing if the file moved on since."""
        planned = self.plans.pop(json.dumps(a, sort_keys=True), None)
        now = self.plan(name, a)
        if planned and planned != now:
            raise ToolError("The file changed after the preview. Read it again.")
        return now

    def edit_file(self, a, cancel):
        p, old, new = self.settle("edit_file", a)
        backup = self.backups / f"{time.time_ns()}-{p.name}.bak"
        backup.write_bytes(old)
        replace_file(p, new)
        self.last_edit = (p, old, new)
        self.note_change(p, old, new, backup)
        return f"Saved {p.name}."

    def create_file(self, a, cancel):
        p, _, new = self.settle("create_file", a)
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "xb") as f:
            f.write(new)
        self.note_change(p, None, new, "")
        return f"Created {p.name}."

    def note_change(self, p, old, new, backup):
        """Keep the first state of a file, so several edits show as one change."""
        first, last, saved = self.changes.get(p, (old, old, backup))
        if last != old:  # Someone else wrote in between; start over from there.
            first, saved = old, backup
        self.changes[p] = first, new, saved
