"""Install the official Strata engine and prepare Qwen4 models with Strata's own setup."""

import ctypes
import functools
import json
import os
import re
import shutil
import struct
import subprocess as sp
import tarfile
import zipfile
from pathlib import Path

from lang import tr

RELEASE = "https://github.com/Niko1221/Strata/releases/download/v0.2.30/"
CONTROL = dict(
    url=RELEASE + "strata-control-0.1.79-windows-x86_64.zip",
    dest="Downloads/strata-control-0.1.79.zip",
    size=63715634,
    sha256="4030f65db047f78a5eb07c308122b5744243692dd8a9a1df17ef3735d90ea4a5",
)
# The CUDA 13 engine needs an RTX card or GTX 16, the CUDA 12 one also runs GTX 10.
ENGINES = [
    dict(
        url=RELEASE + "strata-q4-lite-0.1.79-windows-x86_64-cuda-cuda13.tar.gz",
        dest="Downloads/0.1.79-windows-x86_64-cuda-cuda13.tar.gz",
        size=756392366,
        sha256="b0c3e95ac45bc3dd25aa7139e426fb53cc9fbbe9b3ca7d05f73c95d927d90425",
        driver=580.65,
        compute=7.5,
        unpacked=1242213969,
    ),
    dict(
        url=RELEASE + "strata-q4-lite-0.1.79-windows-x86_64-cuda-cuda12.tar.gz",
        dest="Downloads/0.1.79-windows-x86_64-cuda-cuda12.tar.gz",
        size=1292520881,
        sha256="54c7c99d548f90021e8a748838bc98f1cebdd483348ece4e32679f1a0b9915d5",
        driver=576.02,
        compute=6.0,
        unpacked=2277290073,
    ),
]
PROFILES = {"Compact": "compact", "Balanced": "balanced", "Heretic v3": "heretic"}
HERETIC = "Heretic/Qwen4-35B-A3B-Uncensored-Heretic-v3-UD-IQ4_XS-0000{0}-of-00002.gguf"
READER = ["strata-vision.exe", "MSVCP140.dll", "VCRUNTIME140.dll", "VCRUNTIME140_1.dll"]
MMPROJ = "mmproj-Qwen4-35B-A3B-Vision.gguf"


class Cancelled(Exception):
    pass


@functools.cache
def gpu():
    """(driver, compute capability) of the newest NVIDIA card, or None."""
    try:
        text = sp.run(
            ["nvidia-smi", "--query-gpu=driver_version,compute_cap", "--format=csv"],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=sp.CREATE_NO_WINDOW,
        ).stdout
    except (OSError, sp.SubprocessError):
        return None
    cards = re.findall(r"^(\d+\.\d+)[\d.]*, *(\d+\.\d+)", text, re.M)
    return max(
        ((float(a), float(b)) for a, b in cards), key=lambda x: x[1], default=None
    )


def memory():
    """Installed RAM in MiB."""
    status = ctypes.create_string_buffer(struct.pack("<I", 64), 64)  # MEMORYSTATUSEX
    ctypes.windll.kernel32.GlobalMemoryStatusEx(status)
    return struct.unpack_from("<Q", status, 8)[0] >> 20


def engine():
    """The engine package for this PC."""
    card = gpu()
    if card:
        for x in ENGINES:
            if card[0] >= x["driver"] and card[1] >= x["compute"]:
                return x
    raise RuntimeError(
        tr(
            "Strata에는 GTX 10 이상의 NVIDIA 그래픽카드와 576.02 이상의 드라이버가 필요합니다. 드라이버를 업데이트한 뒤 앱을 다시 켜 주세요."
        )
    )


def engines():
    """Where Strata itself looks for the Qwen4 engine."""
    own = os.environ.get("STRATA_COMPONENTS_DIR")
    base = Path(own or Path(os.environ["LOCALAPPDATA"]) / "Strata/components")
    return base / "shapes/q4_lite/engine"


def has_engine():
    return any(engines().glob("*/engine-component.json"))


def has_control(root):
    return (root / "control/strata.py").is_file()


def installed(root):
    return has_control(root) and has_engine()


def files(root):
    """The packages still to be downloaded."""
    out = [] if has_control(root) else [CONTROL]
    return out if has_engine() else [*out, engine()]


def unpack(archive, target, cancel):
    """Extract next to the target and rename, so it is there completely or not at all."""
    if target.exists():
        raise RuntimeError(
            tr("같은 이름의 다른 파일이 있습니다. 옮긴 뒤 다시 시도하세요: {0}", target)
        )
    temp = target.with_name(target.name + ".unpacking")
    shutil.rmtree(temp, ignore_errors=True)
    temp.mkdir(parents=True)
    try:
        if archive.suffix == ".zip":
            with zipfile.ZipFile(archive) as z:
                for member in z.infolist():
                    if cancel.is_set():
                        raise Cancelled
                    z.extract(member, temp)
        else:
            with tarfile.open(archive) as t:
                for member in t:
                    if cancel.is_set():
                        raise Cancelled
                    t.extract(member, temp, filter="data")
        temp.rename(target)
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def install(root, cancel):
    for file in files(root):
        archive = root / file["dest"]
        if file is CONTROL:
            target = root / "control"
        else:
            target = engines() / archive.name.removesuffix(".tar.gz")
            target.parent.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(target.parent).free < file["unpacked"] + 1e9:
                raise RuntimeError(tr("디스크 공간이 부족합니다."))
        unpack(archive, target, cancel)
    for file in (CONTROL, *ENGINES):
        (root / file["dest"]).unlink(missing_ok=True)
    try:
        (root / "Downloads").rmdir()
    except OSError:
        pass  # Not empty, or never made.


def prepared(root, name):
    """Whether nothing is left to do after the download."""
    if name in PROFILES:
        return (root / (PROFILES[name] + ".json")).is_file()
    return all((root / f).is_file() for f in (READER[0], MMPROJ))


def run(root, args, cancel):
    """Run one of Strata's tools with its own Python, keeping its settings in our folder."""
    data = root / "data"
    (data / "install").mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    env.update(
        STRATA_CONTROL_INSTALL="1",
        STRATA_INSTALL_DIR=str(data / "install"),
        STRATA_SETTINGS_FILE=str(data / "settings.json"),
        PYTHONUTF8="1",
    )
    log = data / "install/setup.log"
    with log.open("wb") as out:
        p = sp.Popen(
            [str(root / "control/python/python.exe"), *args],
            cwd=root / "control",
            env=env,
            stdin=sp.DEVNULL,
            stdout=out,
            stderr=sp.STDOUT,
            creationflags=sp.CREATE_NO_WINDOW,
        )
        while p.poll() is None:
            if cancel.wait(0.3):
                sp.run(
                    ["taskkill", "/F", "/T", "/PID", str(p.pid)],
                    capture_output=True,
                    creationflags=sp.CREATE_NO_WINDOW,
                )
                p.wait()
                raise Cancelled
    if p.returncode:
        lines = log.read_text("utf8", "replace").splitlines()
        why = [x.strip()[3:].strip() for x in lines if x.strip().startswith("[X]")]
        raise RuntimeError(
            tr("모델 준비 실패: {0} · 기록: {1}", (why or lines or [""])[-1][:200], log)
        )


def prepare(root, name, cancel):
    """Turn downloaded files into something the app can start."""
    if name not in PROFILES:
        package = max(engines().glob("*/strata-vision.exe"), default=None)
        if not package:
            raise RuntimeError(tr("Strata를 먼저 설치해 주세요."))
        for f in READER:
            if not (root / f).exists():
                shutil.copy2(package.with_name(f), root / f)
        if not (root / MMPROJ).exists():
            temp = root / (MMPROJ + ".part")
            run(
                root,
                [
                    "tools/qwen4_vision_strata_to_gguf.py",
                    "--strata",
                    str(root / "Qwen4-35B-A3B-Vision.strata"),
                    "--out",
                    str(temp),
                ],
                cancel,
            )
            temp.replace(root / MMPROJ)
        return
    if not installed(root):
        raise RuntimeError(tr("Strata를 먼저 설치해 주세요."))
    args = "setup.py --yes --no-start --no-browser --family qwen4-35b-a3b".split()
    args += "--context 262144 --vision none --mtp off".split()
    args += ["--data-dir", str(root / "data")]
    if name == "Heretic v3":
        tag = "custom-hereticv3"
        args += ["--model", "UD-IQ4_XS", "--custom-label", "HereticV3"]
        args += ["--gguf-dir", str(root / "Heretic")]
        for i in (1, 2):
            args += ["--gguf-file", f"shard{i}={root / HERETIC.format(i)}"]
    else:
        tag = name.lower()
        args += ["--model", name, "--ple", "q4", "--gguf-dir", str(root)]
    run(root, args, cancel)
    made = root / f"data/install/strata-qwen4-35b-a3b-{tag}.json"
    config = json.loads(made.read_text("utf-8-sig"))
    # Answer at once, like the other models in the app.
    config.update(effort="off", thinking="off", ui_thinking_written="off")
    if name != "Heretic v3":
        # Windows lets the graphics card lock about half of the RAM. Without a reserve
        # Balanced fails to start. Reading images needs more room (vision-options.json).
        ram = memory()
        config["args"] += ["--ram-reserve-mib", str(ram * 55 // 100)]
        options = root / "vision-options.json"
        if not options.exists():
            reserve = {"balanced": {"ram_reserve_mib": ram * 67 // 100}}
            options.write_text(json.dumps(reserve), "utf8")
    target = root / (PROFILES[name] + ".json")
    temp = target.with_suffix(".tmp")
    temp.write_text(json.dumps(config, ensure_ascii=False, indent=1), "utf8")
    temp.replace(target)
