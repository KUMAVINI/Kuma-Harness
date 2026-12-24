"""Local BASALT pack validation and OpenAI-compatible server startup."""
import json
from pathlib import Path
from lang import tr
import subprocess


def installation(root):
    base = Path(root) / "basalt"
    for folder in (base, *sorted(base.glob("basalt-*-windows-x64"), reverse=True)):
        if all((folder / f).is_file() for f in ("bin/basalt.exe", "tools/model_file.py",
                                                  ".venv/Scripts/python.exe")):
            return folder
    raise ValueError(tr("BASALT 엔진이 없습니다. 설치 폴더와 Python 환경을 확인하세요."))


def inspect_pack(root, path):
    # Use the release's own parser. Do not import from the selected model directory.
    folder = installation(root)
    check = """
import json, sys
sys.path.insert(0, sys.argv[1])
from tools.model_file import ModelFile
model = ModelFile(sys.argv[2])
if 'meta' not in model.names() or model.section('meta')[1] > 64 * 1024**2:
    raise ValueError('Invalid BASALT metadata')
meta = json.loads(model.read('meta'))
if meta.get('format') != 'basalt':
    raise ValueError('Invalid BASALT pack')
print(json.dumps({'vision': 'vision/mmproj' in model.names(), 'bytes': model.total_bytes, 'arch': meta.get('arch', '')}))
"""
    try:
        result = subprocess.run(
            [str(folder / ".venv/Scripts/python.exe"), "-I", "-X", "utf8", "-c", check,
             str(folder), str(path)], cwd=folder, capture_output=True, text=True, encoding="utf8",
            errors="replace", timeout=25, creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired as error:
        raise ValueError(tr("BASALT 모델 확인 시간 초과")) from error
    if result.returncode:
        raise ValueError("BASALT · " + (result.stderr.strip().splitlines() or ["Invalid pack"])[-1])
    return json.loads(result.stdout)


def command(root, entry, vision=False):
    folder = installation(root)
    # Older catalog records do not include the pack architecture.
    arch = entry["arch"] if "arch" in entry else inspect_pack(root, entry["path"])["arch"]
    kv = entry.get("basalt_kv")
    if kv not in ("fp16", "fp8"):
        kv = "fp8" if arch == "gemma4" else "int8"
    args = [str(folder / "bin/basalt.exe"), "serve", "--model", str(Path(entry["path"]).resolve()),
            "--alias", "kuma-basalt", "--host", "127.0.0.1", "--port", "8080", "--gpu", "0",
            "--kv", kv, "--max-context", str(entry["context"])]
    if vision:
        if not entry.get("vision"):
            raise ValueError(tr("이 모델에는 이미지 입력이 설정되지 않았습니다."))
        args.extend(["--vision", "dynamic"])
    return args, folder


def ready(row):
    if row.get("owned_by") != "basalt" or row.get("id") != "kuma-basalt":
        return False
    status = row.get("status") or {}
    if status.get("value") in ("failed", "error"):
        raise RuntimeError(status.get("error") or tr("BASALT 모델 로드 실패"))
    return status.get("value") == "loaded"
