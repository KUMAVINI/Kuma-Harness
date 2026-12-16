"""Keep the image model on the graphics card between pictures.

sd-cli loads the model for every picture and quits. sd-server, from the same
engine, loads it once and takes requests on a local port. The sd-cli arguments
the studio already builds are split here into what loads the model (the
server's start) and what one picture asks for (a request). A start with other
model files ends the server and starts it again. Anything a request cannot
say yet (a DGL script, an unknown flag) returns None, and the caller runs
sd-cli as before.
"""

import base64
import json
import re
import socket
import subprocess as sp
import time
import urllib.error
import urllib.request
from pathlib import Path

ENGINES = {"vulkan": "Image", "cuda": "Image/cuda"}
NAMES = {"vulkan": "Vulkan", "cuda": "CUDA"}
IDLE = 180  # Seconds without a picture before the engine lets go of the model.
LOAD = {"-m", "--model", "--diffusion-model", "--llm", "--vae", "--params-backend"}
SWITCHES = {"--vae-tiling"}
TEXT = {"-p": "prompt", "-n": "negative_prompt"}
NUMBERS = {
    "-W": ("width", int), "-H": ("height", int), "-s": ("seed", int),
    "-b": ("batch_count", int), "--strength": ("strength", float),
}  # fmt: skip
SAMPLE = {
    "--steps": ("sample_steps", int), "--sampling-method": ("sample_method", str),
    "--scheduler": ("scheduler", str),
}  # fmt: skip
HIRES = {"--hires-scale": ("scale", float), "--hires-denoising-strength": ("denoising_strength", float)}
PICTURES = {"-i": "init_image", "--mask": "mask_image"}
LORA = re.compile(r"\s*<lora:([^:>]+):([-0-9.]+)>")


def engine_folder(root, choice):
    """The engine's folder. CUDA falls back to Vulkan when it is not installed."""
    folder = Path(root) / ENGINES.get(choice, ENGINES["vulkan"])
    if not (folder / "sd-cli.exe").is_file():
        folder = Path(root) / ENGINES["vulkan"]
    return folder


def engine_name(root, choice):
    return NAMES["cuda"] if engine_folder(root, choice).name == "cuda" else NAMES["vulkan"]


def has_cuda(root):
    return (Path(root) / ENGINES["cuda"] / "sd-server.exe").is_file()


def split(args, loras=None):
    """(load, body, out, pictures) from sd-cli arguments, or None if only sd-cli can do it.

    loras: the LoRA folder the engine was started with. A request names its
    files from there; LoRAs from anywhere else need sd-cli."""
    load, body, sample, hires, pictures, out = [], {}, {}, {}, {}, None
    lora_dir = None
    i = 1
    while i < len(args):
        flag = args[i]
        if flag in SWITCHES:
            load.append(flag)
            i += 1
            continue
        if flag == "--hires":
            hires["enabled"] = True
            i += 1
            continue
        if i + 1 >= len(args):
            return None
        value = args[i + 1]
        if flag in LOAD:
            load += [flag, str(value)]
        elif flag == "--lora-model-dir":
            lora_dir = Path(value)
        elif flag in TEXT:
            body[TEXT[flag]] = str(value)
        elif flag in NUMBERS:
            body[NUMBERS[flag][0]] = NUMBERS[flag][1](value)
        elif flag in SAMPLE:
            sample[SAMPLE[flag][0]] = SAMPLE[flag][1](value)
        elif flag == "--cfg-scale":
            sample["guidance"] = {"txt_cfg": float(value)}
        elif flag in HIRES:
            hires[HIRES[flag][0]] = HIRES[flag][1](value)
        elif flag in PICTURES:
            pictures[PICTURES[flag]] = Path(value)
        elif flag in ("-o", "--output"):
            out = Path(value)
        else:
            return None
        i += 2
    if out is None or not load:
        return None
    # The server reads no <lora:name:weight> tags; it takes a list of files.
    tags = LORA.findall(body.get("prompt", ""))
    if tags:
        if lora_dir is None or loras is None or Path(lora_dir) != Path(loras):
            return None
        body["prompt"] = LORA.sub("", body["prompt"])
        body["lora"] = []
        for name, weight in tags:
            found = [p for p in lora_dir.glob(name + ".*") if p.suffix in (".safetensors", ".ckpt", ".gguf")]
            if not found:
                return None
            path = found[0].relative_to(lora_dir).as_posix()
            body["lora"].append({"path": path, "multiplier": float(weight)})
    if sample:
        body["sample_params"] = sample
    if hires:
        body["hires"] = hires
    return load, body, out, pictures


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Painter:
    """One sd-server, started by the app and ended by it."""

    def __init__(self, log, loras=None):
        self.log = Path(log)
        self.loras = Path(loras) if loras else None  # Started with every engine.
        self.process = None
        self.key = None
        self.port = 0

    def running(self):
        return self.process is not None and self.process.poll() is None

    def stop(self):
        p, self.process, self.key = self.process, None, None
        if p is not None and p.poll() is None:
            sp.run(
                ["taskkill", "/PID", str(p.pid), "/T", "/F"],
                creationflags=getattr(sp, "CREATE_NO_WINDOW", 0),
                capture_output=True,
            )
            try:
                p.wait(timeout=10)
            except sp.TimeoutExpired:
                pass

    def call(self, method, path, body=None, timeout=10):
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )  # fmt: skip
        try:
            with urllib.request.urlopen(request, timeout=timeout) as reply:
                return json.load(reply)
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf8", "replace")[:300]
            raise RuntimeError(f"The image engine refused the request ({e.code}): {text}") from None

    def start(self, folder, load, cancel):
        self.stop()
        self.port = free_port()
        work = self.log.parent / "image-server"
        work.mkdir(parents=True, exist_ok=True)
        args = [str(folder / "sd-server.exe"), *load, "--listen-port", str(self.port)]
        args += ["--weight-residency-ttl", str(IDLE), "--output-dir", str(work)]
        if self.loras is not None and self.loras.is_dir():
            args += ["--lora-model-dir", str(self.loras)]
        with open(self.log, "wb") as log:
            self.process = sp.Popen(
                args, cwd=work, stdout=log, stderr=sp.STDOUT,
                creationflags=getattr(sp, "CREATE_NO_WINDOW", 0),
            )  # fmt: skip
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                self.process = None
                raise RuntimeError("The image engine stopped while starting.")
            if cancel.is_set():
                self.stop()
                raise InterruptedError
            try:
                self.call("GET", "/sdcpp/v1/capabilities", timeout=2)
                self.key = (str(folder), tuple(load))
                return
            except (OSError, ValueError):
                time.sleep(0.3)
        self.stop()
        raise RuntimeError("The image engine did not start in time.")

    def make(self, folder, args, cancel):
        """Make the pictures args ask for. False: these arguments need sd-cli."""
        parts = split(args, self.loras)
        if parts is None or not (Path(folder) / "sd-server.exe").is_file():
            return False
        load, body, out, pictures = parts
        for field, path in pictures.items():
            body[field] = base64.b64encode(Path(path).read_bytes()).decode("ascii")
        if not self.running() or self.key != (str(folder), tuple(load)):
            self.start(folder, load, cancel)
        job = self.call("POST", "/sdcpp/v1/img_gen", body, timeout=30)
        while True:
            if cancel.wait(0.3):
                try:
                    self.call("POST", f"/sdcpp/v1/jobs/{job['id']}/cancel")
                except (OSError, ValueError):
                    self.stop()
                raise InterruptedError
            if not self.running():
                raise RuntimeError("The image engine stopped.")
            try:
                state = self.call("GET", f"/sdcpp/v1/jobs/{job['id']}")
            except (OSError, ValueError):
                continue
            if state["status"] == "completed":
                break
            if state["status"] in ("failed", "cancelled"):
                error = state.get("error") or {}
                raise RuntimeError(error.get("message") or state["status"])
        images = state["result"]["images"]
        if not images:
            raise RuntimeError("The image engine returned no picture.")
        if len(images) == 1 and body.get("batch_count", 1) < 2:
            names = [out]
        else:
            names = [out.with_name(f"{out.stem}_{i}{out.suffix}") for i in range(len(images))]
        for name, image in zip(names, images):
            name.write_bytes(base64.b64decode(image["b64_json"]))
        return True
