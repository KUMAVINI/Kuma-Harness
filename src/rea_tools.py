"""Program code for the chat model, through REA and Ghidra. Programs are never run."""

import json
import re
import shutil
import threading
import time
import uuid

from lang import tr
from mcp_tools import RESULT_LIMIT, Server, ToolError, new_spec

LONGEST = 3600  # Seconds for the first look at a large program.
IDLE = 900  # Seconds before the analyzer gives its memory back.
MOST = 60  # Rows of one kind in an answer.


def tool(name, description, required, **fields):
    return dict(
        name=name,
        action="read",
        description=description,
        inputSchema=dict(
            type="object",
            properties={k: dict(type=t, description=d) for k, (t, d) in fields.items()},
            required=required,
        ),
    )


TOOLS = [
    tool(
        "find_in_program",
        "Look inside the code of one EXE or DLL: find functions by name, and texts with the functions that use them. "
        "Without text: an overview. The first look at a program can take minutes.",
        ["path"],
        path=("string", "EXE or DLL file"),
        text=("string", "Part of a function name or of a text in the program"),
    ),
    tool(
        "read_program_code",
        "Read one function of an EXE or DLL as C-like code (.NET: its calls, fields and constants in order), with what it calls and what calls it.",
        ["path", "function"],
        path=("string", "EXE or DLL file"),
        function=("string", "Function name or address from find_in_program. 'entry' is the start of a native program."),
        start_line=("integer", "First line to return, from 1"),
    ),
]


class ProgramServer:
    """Looks like an MCP server to the rest of the app. REA starts on first use."""

    instructions = (
        "read_file is enough to learn what a program is. Use the program code tools only when the question is how it "
        "works inside: find a function or text first, then read that function. Recovered code is a reconstruction with "
        "invented names such as FUN_00401000, not the original source; say so, and do not claim more than it shows."
    )
    error = ""

    def __init__(self, app, root, files):
        self.files = files
        self.app = app
        self.home = root / "rea"
        self.path = app / "rea-access.json"
        self.spec = {"id": "programs", "name": "Programs", "enabled": True}
        self.on = True
        try:
            self.on = json.loads(self.path.read_text("utf-8-sig")).get("on") is not False
        except (OSError, ValueError, AttributeError):
            pass
        self.server = self.temp = self.timer = None
        self.opened = self.managed = None
        self.working = ""  # The program being looked into, for the settings window.
        self.lock = threading.RLock()

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"on": self.on}), "utf8")
        tmp.replace(self.path)

    @property
    def script(self):
        return self.home / "app/node_modules/rea-agents/scripts/rea.mjs"

    def ready(self):
        return all(
            p.is_file()
            for p in (
                self.home / "node/node.exe",
                self.home / "jdk/bin/java.exe",
                self.home / "ghidra/support/analyzeHeadless.bat",
                self.script,
            )
        )

    @property
    def tools(self):
        return TOOLS

    def alive(self):
        return bool(self.on and self.files.roots() and self.files.reads() and self.ready())

    def asks(self, item):
        return self.files.policy["read"] != "allow"

    def preview(self, item, arguments):
        return str(arguments.get("path") or "")

    def start(self, cancel=None):
        pass  # A conversation that never looks into a program costs nothing.

    def stop(self):
        if self.timer:
            self.timer.cancel()
        server, self.server, self.opened = self.server, None, None
        if server:
            process = server.process
            server.stop()
            if process:
                try:
                    process.wait(10)
                except Exception:
                    pass
        if self.temp:
            for _ in range(10):  # Windows lets go of the files a moment later.
                shutil.rmtree(self.temp, ignore_errors=True)
                if not self.temp.exists():
                    break
                time.sleep(0.2)
            self.temp = None

    def idle(self):
        if self.lock.acquire(blocking=False):  # Otherwise it is in use.
            try:
                self.stop()
            finally:
                self.lock.release()

    def versions(self):
        """Read from the installed files, so nothing has to start."""
        found = []
        try:
            package = json.loads((self.script.parents[1] / "package.json").read_text("utf8"))
            found.append("REA " + package["version"])
            text = (self.home / "ghidra/Ghidra/application.properties").read_text("utf8")
            found.append("Ghidra " + re.search(r"application\.version=(\S+)", text)[1])
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return "  ·  ".join(found)

    def check(self):
        """Start REA once to see that it answers."""
        if not self.lock.acquire(timeout=1):
            return  # It is at work, so it answers.
        try:
            running = bool(self.server and self.server.alive())
            self.connect(None)
            if not running:
                self.stop()
        finally:
            self.lock.release()

    def connect(self, cancel):
        if self.server and self.server.alive():
            return
        self.stop()
        place = self.home / "temp"
        place.mkdir(parents=True, exist_ok=True)
        for old in place.iterdir():  # Left by a crash.
            if time.time() - old.stat().st_mtime > 86400:
                shutil.rmtree(old, ignore_errors=True)
        self.temp = place / uuid.uuid4().hex
        self.temp.mkdir()
        spec = new_spec("REA", str(self.home / "node/node.exe"))
        spec["id"] = "rea"
        spec["args"] = [str(self.script), "mcp"]
        spec["env"] = dict(
            REA_ANALYSIS_PROVIDER="ghidra",
            REA_GHIDRA_STARTUP_TIMEOUT_MS=str(LONGEST * 1000),
            GHIDRA_INSTALL_DIR=str(self.home / "ghidra"),
            JAVA_HOME=str(self.home / "jdk"),
            TEMP=str(self.temp),
            TMP=str(self.temp),
        )
        self.server = Server(spec, self.home, self.app)
        self.server.start(cancel)

    def ask(self, operation, cancel, **arguments):
        """The bare answer of one REA operation, without its record keeping."""
        result = self.server.request(
            "tools/call", {"name": operation, "arguments": arguments}, LONGEST, cancel
        )
        text = "\n".join(
            p.get("text", "") for p in result.get("content", []) if p.get("type") == "text"
        )
        try:
            data = json.loads(text)
        except ValueError:
            raise ToolError(text[:500] or "The program could not be analyzed.") from None
        if result.get("isError") or "error" in data:
            error = data.get("error") or {}
            found = ToolError(str(error.get("message") or text[:500]))
            found.managed = "managed_target_unsupported" in text
            raise found
        return data.get("normalized_result", data.get("result"))

    def open(self, path, cancel):
        state = path.stat()
        key = (path, state.st_size, state.st_mtime_ns)
        self.connect(cancel)
        if self.opened == key:
            return
        self.opened = self.managed = None
        try:
            self.ask("open_binary", cancel, path=str(path))
        except ToolError as e:
            if not getattr(e, "managed", False):
                raise
            self.managed = self.ask(
                "inspect_managed_members", cancel, path=str(path), detail="complete"
            )
            if "methods" not in self.managed:
                self.managed = None
                raise ToolError("This .NET program is too large to read.") from e
        self.opened = key

    def call(self, name, arguments, cancel=None):
        path, _ = self.files.locate(arguments.get("path"))
        if not path.is_file():
            raise ToolError("File not found.")
        with path.open("rb") as f:
            if f.read(2) != b"MZ":
                raise ToolError("Not an EXE or DLL. Use read_file.")
        with self.lock:
            self.working = path.name
            if self.timer:
                self.timer.cancel()
            try:
                self.open(path, cancel)
                if name == "find_in_program":
                    work = self.find_managed if self.managed else self.find
                    text = work(str(arguments.get("text") or "").strip(), cancel)
                else:
                    wanted = str(arguments.get("function") or "").strip()
                    if not wanted:
                        raise ToolError("function is empty.")
                    work = self.read_managed if self.managed else self.read
                    text = self.part(work(wanted, cancel), arguments.get("start_line"))
            except InterruptedError:
                self.stop()  # It would go on analyzing.
                raise
            finally:
                self.working = ""
                if self.server:
                    self.timer = threading.Timer(IDLE, self.idle)
                    self.timer.daemon = True
                    self.timer.start()
        if len(text) > RESULT_LIMIT:
            text = text[:RESULT_LIMIT] + "\n[More not shown. Search for something narrower.]"
        return text, [], True

    @staticmethod
    def part(text, start):
        try:
            start = max(1, int(start or 1))
        except (TypeError, ValueError):
            start = 1
        lines, shown, size = text.split("\n"), [], 0
        for line in lines[start - 1 :]:
            line = line[:2000]
            size += len(line) + 1
            if size > RESULT_LIMIT - 200:
                shown.append(f"[Continues. Next: start_line={start + len(shown)}]")
                break
            shown.append(line)
        return "\n".join(shown)

    # Native programs

    def owners(self, address, cancel):
        """Names of the functions that use an address."""
        found = []
        for use in (self.ask("xrefs", cancel, address=address, detail="complete") or [])[:6]:
            try:
                owner = self.ask("resolve_containing_procedure", cancel, address=use)
            except ToolError:
                continue
            owner = owner or {}
            procedure = owner.get("procedure") or owner
            if isinstance(procedure, dict):
                name = procedure.get("name") or procedure.get("value") or procedure.get("address")
                if name and name not in found:
                    found.append(name)
        return found

    def find(self, text, cancel):
        about = self.ask("binary_overview", cancel)
        out = [f"{about['procedure_count']} functions, {about['string_count']} texts found."]
        look = dict(pattern=text or ".", mode="literal" if text else "regex", detail="complete")
        functions = self.ask("search_procedures", cancel, **look)
        if not text:
            away = [f["value"] for f in functions if f.get("procedure", {}).get("external")]
            out.append(f"\nUses from other DLLs: {', '.join(away)[:3000] or 'none found'}")
            own = [f for f in functions if not f.get("procedure", {}).get("external")]
            # Names the compiler left in say the most.
            functions = sorted(own, key=lambda f: bool(re.match(r"(?:thunk_)?FUN_", f["value"])))
        out.append("\nFunctions" + (":" if functions else ": none match."))
        out += [
            f"{f['address']}  {f['value']}"
            + ("  (from another DLL)" if f.get("procedure", {}).get("external") else "")
            for f in functions[:MOST]
        ]
        if len(functions) > MOST:
            out.append(f"[{len(functions) - MOST} more]")
        texts = self.ask("search_strings", cancel, **look)
        out.append("\nTexts" + (":" if texts else ": none match."))
        for n, t in enumerate(texts[:MOST]):
            used = self.owners(t["address"], cancel) if text and n < 12 else []
            out.append(
                f"{t['address']}  {json.dumps(t['value'][:200], ensure_ascii=False)}"
                + (f"  used in {', '.join(used)}" if used else "")
            )
        if len(texts) > MOST:
            out.append(f"[{len(texts) - MOST} more]")
        return "\n".join(out)

    def read(self, wanted, cancel):
        names = {}

        def named(addresses):
            shown = []
            for a in (addresses or [])[:30]:
                if a not in names:
                    try:
                        owner = self.ask("resolve_containing_procedure", cancel, address=a) or {}
                        owner = owner.get("procedure") or owner
                        names[a] = owner.get("name") or owner.get("value") or a
                    except (ToolError, AttributeError):
                        names[a] = a
                if names[a] not in shown:
                    shown.append(names[a])
            return ", ".join(shown) or "none found"

        code = self.ask("procedure_pseudo_code", cancel, procedure=wanted, detail="complete")
        if isinstance(code, dict):
            code = code.get("text") or code.get("pseudocode")
        if not code:
            raise ToolError("No code could be recovered for this function.")
        callers = self.ask("procedure_callers", cancel, procedure=wanted)
        callees = self.ask("procedure_callees", cancel, procedure=wanted)
        return (
            f"Called by: {named(callers)}\nCalls: {named(callees)}\n\n"
            + code.replace("\r\n", "\n").strip()
        )

    # .NET programs

    def find_managed(self, text, cancel):
        d, low = self.managed, text.casefold()
        out = [f".NET program: {len(d['types'])} classes, {len(d['methods'])} functions."]
        methods = [f"{m['declaring_type']}.{m['name']}" for m in d["methods"]]
        methods = [m for m in methods if low in m.casefold()]
        texts = [t["value"] for t in d["user_strings"]["literals"] if low in t["value"].casefold()]
        calls = [
            f"{c['caller']} calls {c['target_declaring_type']}.{c['target_name']}"
            for c in d["call_edges"]
            if text and low in f"{c['target_declaring_type']}.{c['target_name']}".casefold()
        ]
        for title, rows in (("Functions", methods), ("Calls", calls), ("Texts", texts)):
            rows = list(dict.fromkeys(rows))
            if title == "Calls" and not rows:
                continue
            out.append(f"\n{title}" + (":" if rows else ": none match."))
            out += [r[:300] for r in rows[:MOST]]
            if len(rows) > MOST:
                out.append(f"[{len(rows) - MOST} more]")
        return "\n".join(out)

    def read_managed(self, wanted, cancel):
        d = self.managed
        found = [
            m
            for m in d["methods"]
            if wanted.casefold() in (f"{m['declaring_type']}.{m['name']}".casefold(), m["name"].casefold(), m["token"])
        ]
        if not found:
            raise ToolError("No such function. Use find_in_program first.")
        texts = {t["token"]: t["value"] for t in d["user_strings"]["literals"]}
        out = []
        for m in found[:5]:
            full = f"{m['declaring_type']}.{m['name']}"
            calls = {c["il_offset"]: c for c in d["call_edges"] if c["caller_token"] == m["token"]}
            fields = {
                f["il_offset"]: f for f in d["field_accesses"] if f["method_token"] == m["token"]
            }
            users = sorted({c["caller"] for c in d["call_edges"] if c["target_token"] == m["token"]})
            out.append(f"{full}\nCalled by: {', '.join(users) or 'none found'}")
            steps = [
                (a["il_offset"], a["opcode"], a.get("operand"))
                for a in (m.get("body") or {}).get("anchors") or []
            ]
            if not steps:
                steps = [(o, c["opcode"], None) for o, c in sorted({**calls, **fields}.items())]
            for at, code, operand in steps:
                if at in calls:
                    c = calls[at]
                    operand = f"{c['target_declaring_type']}.{c['target_name']}"
                elif at in fields:
                    f = fields[at]
                    operand = f"{f['field_declaring_type']}.{f['field_name']}"
                elif operand in texts:
                    operand = json.dumps(texts[operand], ensure_ascii=False)
                out.append(f"  IL_{at:04x}  {code}" + (f" {operand}" if operand not in (None, "") else ""))
            out.append("")
        return "\n".join(out)
