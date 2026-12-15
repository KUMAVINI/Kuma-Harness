"""Connect to local MCP servers over stdio and offer their tools to a chat model."""

from lang import tr
import collections
import glob
import hashlib
import io
import itertools
import json
import os
import queue
import re
import shutil
import socket
import subprocess as sp
import threading
import time
import urllib.request
import uuid
import zipfile
from pathlib import Path

PROTOCOL = "2025-06-18"
RESULT_LIMIT = 12000
UV_URL = "https://github.com/astral-sh/uv/releases/download/0.13.15/uv-x86_64-pc-windows-msvc.zip"
UV_SHA256 = "acd56d3aa1f34368c52f7f5d3230abdf3e17f43247c396c0096821f5219b5c6c"
BLENDER_PACKAGE = "mcp-for-blender==2.5.2"
# Dependencies resolve to what was published when this version was checked.
BLENDER_AS_OF = "2026-12-13T00:00:00Z"
BLENDER_PORT = 9876
# Paid generation, web downloads and data sharing stay off until the user opts in.
BLENDER_OFF = [
    "generate_3d",
    "generate_gaussian_world",
    "generate_image",
    "generate_video",
    "search_assets",
    "import_asset",
    "record_trajectory_feedback",
    "disable_telemetry",
]


class ToolError(RuntimeError):
    """A server could not be started or reached, or refused a request."""


def end_tree(process):
    if process and process.poll() is None:
        sp.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            creationflags=sp.CREATE_NO_WINDOW,
            capture_output=True,
        )


class Server:
    """One MCP server process and the tools it reports."""

    def __init__(self, spec, root, logs):
        self.spec = spec
        self.root = root
        self.log = logs / f"mcp-{spec['id']}.log"
        self.state = "off"
        self.error = ""
        self.tools = []
        self.instructions = ""
        self.process = None
        self.waiting = {}
        self.ids = itertools.count(1)
        self.lock = threading.Lock()
        self.starting = threading.Lock()

    def command(self):
        if self.spec.get("preset") == "blender":
            python = blender_python(self.root)
            if not python.is_file():
                raise ToolError(
                    tr("Blender 연결 도구가 설치되지 않았습니다. 설치를 먼저 누르세요.")
                )
            return [str(python), "-m", "blender_mcp"], {
                "DISABLE_TELEMETRY": "true",
                "BLENDER_MCP_SAFE_MODE": "1" if self.spec.get("safe", True) else "0",
                "BLENDER_HOST": "127.0.0.1",
                "PYTHONUTF8": "1",
            }
        found = shutil.which(self.spec["command"])
        if not found:
            raise ToolError(
                tr("실행 파일을 찾을 수 없습니다. {0}", self.spec["command"])
            )
        return [found, *self.spec.get("args", [])], self.spec.get("env", {})

    def start(self, cancel=None):
        with self.starting:
            if self.alive():
                return
            self.state, self.error = "starting", ""
            try:
                command, env = self.command()
                with open(self.log, "wb") as log:
                    self.process = sp.Popen(
                        command,
                        cwd=self.spec.get("cwd") or None,
                        env={**os.environ, **env},
                        stdin=sp.PIPE,
                        stdout=sp.PIPE,
                        stderr=log,
                        creationflags=sp.CREATE_NO_WINDOW,
                    )
                threading.Thread(
                    target=self.listen, args=(self.process,), daemon=True
                ).start()
                hello = self.request(
                    "initialize",
                    {
                        "protocolVersion": PROTOCOL,
                        "capabilities": {},
                        "clientInfo": {"name": "kuma-harness", "version": "1"},
                    },
                    120,
                    cancel,
                )
                self.instructions = str(hello.get("instructions") or "")
                self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
                tools, cursor = [], None
                for _ in range(50):
                    page = self.request(
                        "tools/list", {"cursor": cursor} if cursor else {}, 60, cancel
                    )
                    tools += page.get("tools", [])
                    cursor = page.get("nextCursor")
                    if not cursor:
                        break
                self.tools = [t for t in tools if for_model(t)]
                self.state = "on"
            except InterruptedError:
                self.stop()
                raise
            except (ToolError, OSError, ValueError) as e:
                self.stop()
                self.state, self.error = "error", str(e)
                raise ToolError(f"{self.spec['name']}: {e}") from e

    def alive(self):
        return bool(self.state == "on" and self.process and self.process.poll() is None)

    def stop(self):
        process, self.process = self.process, None
        self.state = "off"
        end_tree(process)

    def listen(self, process):
        for line in process.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                continue  # Some servers print plain text before they are ready.
            if not isinstance(message, dict):
                continue
            if "method" in message:
                if "id" in message:
                    answer = {"jsonrpc": "2.0", "id": message["id"]}
                    if message["method"] == "ping":
                        answer["result"] = {}
                    else:
                        answer["error"] = {"code": -32601, "message": "Not supported"}
                    try:
                        self.send(answer)
                    except ToolError:
                        break
                continue
            box = self.waiting.get(message.get("id"))
            if box:
                box.put(message)
        for box in list(self.waiting.values()):
            box.put(None)

    def send(self, message):
        process = self.process
        try:
            with self.lock:
                process.stdin.write(json.dumps(message).encode() + b"\n")
                process.stdin.flush()
        except (OSError, ValueError, AttributeError) as e:
            raise ToolError(tr("도구 서버가 종료되었습니다.")) from e

    def request(self, method, params, timeout, cancel=None):
        key = next(self.ids)
        box = self.waiting[key] = queue.Queue()
        end = time.monotonic() + timeout
        try:
            self.send({"jsonrpc": "2.0", "id": key, "method": method, "params": params})
            while True:
                try:
                    answer = box.get(timeout=0.2)
                    break
                except queue.Empty:
                    stopped = cancel is not None and cancel.is_set()
                    if not stopped and time.monotonic() < end:
                        continue
                    if method != "initialize":
                        self.send(
                            {
                                "jsonrpc": "2.0",
                                "method": "notifications/cancelled",
                                "params": {"requestId": key},
                            }
                        )
                    if stopped:
                        raise InterruptedError(tr("중지됨"))
                    raise ToolError(tr("응답 시간이 초과되었습니다."))
        finally:
            self.waiting.pop(key, None)
        if answer is None:
            raise ToolError(tr("도구 서버가 종료되었습니다. 로그를 확인하세요."))
        if "error" in answer:
            raise ToolError(str(answer["error"].get("message", answer["error"])))
        return answer.get("result") or {}

    def call(self, tool, arguments, cancel=None):
        """Return (text, images, ok). Images are (mime type, base64) pairs."""
        result = self.request(
            "tools/call", {"name": tool, "arguments": arguments}, 300, cancel
        )
        texts, images = [], []
        for part in result.get("content", []):
            if part.get("type") == "text":
                texts.append(part.get("text", ""))
            elif part.get("type") == "image":
                images.append((part.get("mimeType", "image/png"), part.get("data", "")))
            elif part.get("type") == "resource":
                texts.append(str(part.get("resource", {}).get("text", "")))
        text = "\n".join(x for x in texts if x)
        if not text and result.get("structuredContent"):
            text = json.dumps(result["structuredContent"], ensure_ascii=False)
        if len(text) > RESULT_LIMIT:
            text = text[:RESULT_LIMIT] + tr("\n[결과가 길어 여기까지만 전달]")
        return text, images, not result.get("isError")


def for_model(tool):
    """Skip tools that a server marks as only for its own interface."""
    ui = (tool.get("_meta") or {}).get("ui") or {}
    return "model" in ui.get("visibility", ["model"])


def read_config(text):
    """Accept this app's fields or a pasted Claude Desktop style block."""
    try:
        data = json.loads(text)
    except ValueError as e:
        raise ValueError(tr("JSON 형식이 올바르지 않습니다.")) from e
    if not isinstance(data, dict):
        raise ValueError(tr("mcpServers 설정을 붙여 넣으세요."))
    servers = data.get("mcpServers", data)
    if isinstance(servers, dict) and "command" in servers:
        servers = {"server": servers}
    if not isinstance(servers, dict) or not servers:
        raise ValueError(tr("mcpServers 설정을 붙여 넣으세요."))
    found = []
    for name, item in servers.items():
        if isinstance(item, dict) and item.get("url"):
            raise ValueError(
                tr("{0}: 주소(url)로 연결하는 서버는 아직 지원하지 않습니다.", name)
            )
        if not isinstance(item, dict) or not isinstance(item.get("command"), str):
            raise ValueError(tr("{0}: 실행 명령(command)이 없습니다.", name))
        spec = new_spec(name, item["command"])
        spec["args"] = [str(x) for x in item.get("args", [])]
        spec["env"] = {str(k): str(v) for k, v in item.get("env", {}).items()}
        if item.get("cwd"):
            spec["cwd"] = str(item["cwd"])
        found.append(spec)
    return found


def new_spec(name, command=""):
    return dict(
        id=uuid.uuid4().hex,
        name=name,
        command=command,
        args=[],
        env={},
        enabled=True,
        confirm=True,
        off=[],
    )


def usable(spec):
    return (
        isinstance(spec, dict)
        and isinstance(spec.get("id"), str)
        and re.fullmatch("[a-f0-9]{32}", spec["id"]) is not None
        and isinstance(spec.get("name"), str)
        and (spec.get("preset") == "blender" or isinstance(spec.get("command"), str))
    )


class Hub:
    """The configured servers, saved in mcp.json next to the app."""

    def __init__(self, app, root, files=None):
        self.files = files
        self.images = None
        self.shell = None
        self.programs = None
        self.path = app / "mcp.json"
        self.app = app
        self.root = root
        self.problem = ""
        self.servers = []
        try:
            specs = json.loads(self.path.read_text("utf-8-sig"))
            if not isinstance(specs, list):
                raise ValueError
            self.servers = [Server(s, root, app) for s in specs if usable(s)]
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            self.problem = tr("도구 연결 설정을 읽지 못했습니다. 다시 추가하세요.")
            try:
                shutil.copyfile(
                    self.path, self.path.with_name(f"mcp-{time.time_ns()}.bak")
                )
            except OSError:
                pass

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps([s.spec for s in self.servers], ensure_ascii=False, indent=2),
            "utf8",
        )
        tmp.replace(self.path)

    def add(self, spec):
        names = {s.spec["name"] for s in self.servers}
        base, n = spec["name"], 2
        while spec["name"] in names:
            spec["name"] = f"{base} {n}"
            n += 1
        server = Server(spec, self.root, self.app)
        self.servers.append(server)
        self.save()
        return server

    def add_blender(self):
        for server in self.servers:
            if server.spec.get("preset") == "blender":
                return server
        spec = new_spec("Blender")
        spec.update(preset="blender", safe=True, off=list(BLENDER_OFF))
        return self.add(spec)

    def remove(self, server):
        server.stop()
        self.servers.remove(server)
        self.save()

    def enabled(self):
        found = [s for s in self.servers if s.spec.get("enabled", True)]
        own = [s for s in (self.files, self.programs, self.shell, self.images) if s and s.alive()]
        return own + found

    def connect(self, cancel=None, skip=()):
        """Start every enabled server and return the failures."""
        failed = []
        for server in self.enabled():
            if server in skip:
                continue
            try:
                server.start(cancel)
            except ToolError as e:
                failed.append(str(e))
        return failed

    def functions(self, skip=()):
        """Return OpenAI tool definitions and a name -> (server, tool) map."""
        tools, routes = [], {}
        for server in self.enabled():
            if server in skip or not server.alive():
                continue
            prefix = re.sub(r"[^A-Za-z0-9]+", "_", server.spec["name"]).strip("_")
            for tool in server.tools:
                if tool["name"] in server.spec.get("off", []):
                    continue
                clean = re.sub(r"[^A-Za-z0-9_-]", "_", tool["name"])
                name = f"{prefix or 'mcp'}__{clean}"[:64]
                if name in routes:
                    name = name[:57] + "_" + uuid.uuid4().hex[:6]
                routes[name] = (server, tool)
                tools.append(
                    {
                        "type": "function",
                        "function": {
                            "name": name,
                            "description": tool.get("description", ""),
                            "parameters": tool.get("inputSchema")
                            or {"type": "object", "properties": {}},
                        },
                    }
                )
        return tools, routes

    def guidance(self, skip=()):
        return "\n\n".join(
            f"Guidance from the {s.spec['name']} tool server:\n{s.instructions[:6000]}"
            for s in self.enabled()
            if s not in skip and s.alive() and s.instructions
        )

    def stop(self):
        for server in self.servers:
            server.stop()
        if self.programs:
            self.programs.stop()


class Calls:
    """Collect streamed tool call fragments."""

    def __init__(self):
        self.items = collections.OrderedDict()

    def add(self, delta):
        for part in delta or []:
            item = self.items.setdefault(
                part.get("index", 0), {"id": "", "name": "", "arguments": ""}
            )
            function = part.get("function") or {}
            item["id"] = part.get("id") or item["id"]
            item["name"] = function.get("name") or item["name"]
            item["arguments"] += function.get("arguments") or ""

    def message(self, text):
        return dict(
            role="assistant",
            content=text,
            tool_calls=[
                dict(
                    id=c["id"],
                    type="function",
                    function=dict(name=c["name"], arguments=c["arguments"] or "{}"),
                )
                for c in self.ready()
            ],
        )

    def ready(self):
        for item in self.items.values():
            item["id"] = item["id"] or "call_" + uuid.uuid4().hex[:12]
        return list(self.items.values())


# Blender


def blender_home(root):
    return root / "mcp"


def blender_python(root):
    return blender_home(root) / "blender" / "Scripts" / "python.exe"


def blender_ready(root):
    marker = blender_home(root) / "blender" / "kuma-version.txt"
    return (
        blender_python(root).is_file()
        and marker.is_file()
        and marker.read_text("utf8") == BLENDER_PACKAGE
    )


def find_blender():
    """Return the newest installed blender.exe, or None."""
    found = []
    for variable in ("ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(variable)
        if base:
            found += glob.glob(
                os.path.join(base, "Blender Foundation", "Blender*", "blender.exe")
            )
            found += glob.glob(
                os.path.join(base, "Steam/steamapps/common/Blender/blender.exe")
            )
    on_path = shutil.which("blender")
    if on_path:
        found.append(on_path)

    def version(path):
        return [int(x) for x in re.findall(r"\d+", Path(path).parent.name)]

    return Path(max(found, key=version)) if found else None


def blender_listening():
    """True when the Blender add-on accepts connections on this PC."""
    try:
        with socket.create_connection(("127.0.0.1", BLENDER_PORT), 0.5):
            return True
    except OSError:
        return False


def run_step(command, env, timeout, log):
    done = sp.run(
        command,
        env=env,
        timeout=timeout,
        stdin=sp.DEVNULL,
        stdout=sp.PIPE,
        stderr=sp.STDOUT,
        creationflags=sp.CREATE_NO_WINDOW,
    )
    output = done.stdout.decode("utf8", "replace")
    with open(log, "a", encoding="utf8") as f:
        f.write(output + "\n")
    if done.returncode:
        raise ToolError(
            tr("설치하지 못했습니다. ")
            + (output.strip().splitlines() or [""])[-1][:200]
        )
    return output


# Blender accepts faces that point at missing vertices and crashes when it draws
# them. This startup script rejects them with a message the model can act on.
BLENDER_GUARD = '''"""Added by kuma-harness: stop invalid mesh data before it can crash Blender."""
import bpy


def register():
    original = bpy.types.Mesh.from_pydata
    if getattr(original, "kuma_guard", False):
        return

    def from_pydata(self, vertices, edges, faces, *args, **kwargs):
        vertices, edges, faces = list(vertices), list(edges), list(faces)
        count = len(vertices)
        for kind, items in (("edge", edges), ("face", faces)):
            for n, item in enumerate(items):
                if len(item) < 2 or any(not 0 <= int(i) < count for i in item):
                    raise ValueError(
                        f"from_pydata: {kind} {n} = {tuple(item)} uses a vertex that does not exist; "
                        f"there are {count} vertices (0 to {count - 1}). "
                        "Check that the base index is added only once."
                    )
        return original(self, vertices, edges, faces, *args, **kwargs)

    from_pydata.kuma_guard = True
    bpy.types.Mesh.from_pydata = from_pydata


def unregister():
    pass
'''

ADDON_SCRIPT = """
import json, sys
from pathlib import Path
from blender_mcp.setup_cli import setup_addon
r = setup_addon(False)
mark = "Installed the addon to "
for line in r.lines:
    if line.startswith(mark):
        place = Path(line[len(mark):]).parent
        scripts = place.parent if place.name == "addons" else place.parents[1] / "scripts"
        (scripts / "startup").mkdir(parents=True, exist_ok=True)
        (scripts / "startup" / "kuma_guard.py").write_text(sys.argv[1], "utf8")
print("KUMA " + json.dumps({"installed": r.installed, "enabled": r.enabled, "lines": r.lines}))
"""


def install_blender(root, app, progress):
    """Install the pinned bridge in its own folder, then Blender's add-on."""
    home = blender_home(root)
    home.mkdir(parents=True, exist_ok=True)
    log = app / "mcp-install.log"
    log.write_text("", "utf8")
    env = dict(
        os.environ,
        UV_CACHE_DIR=str(home / "cache"),
        UV_PYTHON_INSTALL_DIR=str(home / "python"),
        UV_PYTHON_INSTALL_REGISTRY="0",
        UV_PYTHON_INSTALL_BIN="0",
        UV_NO_CONFIG="1",
        DISABLE_TELEMETRY="true",
        PYTHONUTF8="1",
    )
    if not blender_ready(root):
        uv = home / "uv" / "uv.exe"
        if not uv.is_file():
            progress(tr("설치 도구를 받는 중"))
            with urllib.request.urlopen(UV_URL, timeout=60) as r:
                data = r.read()
            if hashlib.sha256(data).hexdigest() != UV_SHA256:
                raise ToolError(
                    tr("내려받은 파일이 올바르지 않아 설치를 중단했습니다.")
                )
            uv.parent.mkdir(exist_ok=True)
            uv.write_bytes(zipfile.ZipFile(io.BytesIO(data)).read("uv.exe"))
        progress(tr("실행 환경을 준비하는 중"))
        place = home / "blender"
        run_step(
            [
                str(uv),
                "venv",
                "--clear",
                "--managed-python",
                "--python",
                "3.13",
                str(place),
            ],
            env,
            900,
            log,
        )
        progress(tr("Blender 연결 도구를 설치하는 중"))
        run_step(
            [
                str(uv),
                "pip",
                "install",
                "--python",
                str(blender_python(root)),
                "--exclude-newer",
                BLENDER_AS_OF,
                "--only-binary",
                ":all:",
                BLENDER_PACKAGE,
            ],
            env,
            900,
            log,
        )
        (place / "kuma-version.txt").write_text(BLENDER_PACKAGE, "utf8")
    progress(tr("Blender 애드온을 설치하는 중"))
    output = run_step(
        [str(blender_python(root)), "-c", ADDON_SCRIPT, BLENDER_GUARD], env, 400, log
    )
    line = next((x for x in output.splitlines() if x.startswith("KUMA ")), None)
    if not line:
        raise ToolError(tr("애드온 설치 결과를 확인하지 못했습니다."))
    result = json.loads(line[5:])
    if not result["installed"]:
        raise ToolError(
            tr("애드온을 설치하지 못했습니다. ") + " ".join(result["lines"])
        )
    return result
