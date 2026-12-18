"""Offline integration checks. No CUDA process or model downloads."""
import app_path
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import basalt_engine
from library import Catalog, inspect_model, supports_vision
from memory import context_size, thinking_fields


with TemporaryDirectory() as tmp:
    root = Path(tmp)
    pack = root / "테스트 모델.basalt"
    pack.touch()
    with patch.object(basalt_engine, "inspect_pack", return_value={"vision":True, "bytes":1024, "arch":""}):
        entry = inspect_model(pack, root)
    key = entry["id"]
    c = Catalog(root, root, {})
    c.items[key] = entry
    c.save()
    c = Catalog(root, root, {})
    assert supports_vision(c, key) and context_size(c, key) == 8192
    assert thinking_fields(c,key,"off",True) == {"reasoning_effort":"none"}
    c.set_context(key,16384)
    with patch.object(basalt_engine,"installation",return_value=root):
        for vision in (False,True):
            cmd,cwd=c.command(key,vision=vision)
            assert ("--vision" in cmd)==vision
            assert cmd[cmd.index("--max-context")+1]=="16384"
            assert cmd[cmd.index("--model")+1]==str(pack)
            assert cmd[cmd.index("--host")+1]=="127.0.0.1"
            assert cmd[cmd.index("--port")+1]=="8080"
        assert cmd[cmd.index("--kv") + 1] == "int8"
        with patch.object(basalt_engine, "inspect_pack", return_value={"arch": "gemma4"}):
            legacy = {k: v for k, v in entry.items() if k != "arch"}
            gemma, _ = basalt_engine.command(root, legacy)
            assert gemma[gemma.index("--kv") + 1] == "fp8"
            explicit, _ = basalt_engine.command(root, dict(legacy, basalt_kv="fp16"))
            assert explicit[explicit.index("--kv") + 1] == "fp16"
    row=dict(owned_by="basalt",id="kuma-basalt")
    for value in ("starting","loading","unloaded","loaded"):
        assert basalt_engine.ready(dict(row,status={"value":value}))==(value=="loaded")
    try:
        basalt_engine.ready(dict(row,status={"value":"failed","error":"bad pack"}))
    except RuntimeError as exc:
        assert str(exc)=="bad pack"
    else:
        raise AssertionError("Failed load not detected")
print("BASALT OK")
