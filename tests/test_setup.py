"""The installer must fetch every library that requirements.txt asks for."""

import json
import re
from pathlib import Path

root = Path(__file__).resolve().parent.parent
wheels = set()
for package in json.loads((root / "setup/downloads.json").read_text("utf-8")):
    assert re.fullmatch(r"[0-9a-f]{64}", package["sha256"]), package["url"]
    name = package["url"].rsplit("/", 1)[1]
    if name.endswith(".whl"):
        wheels.add(tuple(name.lower().split("-")[:2]))
for line in (root / "requirements.txt").read_text("utf-8").split():
    name, version = line.split("==")
    assert (name.lower().replace("-", "_"), version) in wheels, "Not installed: " + line
tools = [p["file"] for p in json.loads((root / "setup/downloads.json").read_text("utf-8")) if "file" in p]
assert [x for x in tools if x.endswith("/ffmpeg.exe")], "The video editor needs ffmpeg.exe"
print("setup OK")
