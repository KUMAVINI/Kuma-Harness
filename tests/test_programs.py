"""Reading EXE and DLL files: real ones, broken ones, and .NET."""

import app_path
import os
import sys
import tempfile
from pathlib import Path

os.environ["KUMA_LANG"] = "ko"
from programs import BRIEF, common, report, texts_of

system = Path(os.environ["SystemRoot"]) / "System32"
full = report(system / "notepad.exe")
assert "Type: program with windows" in full and "Publisher: Microsoft" in full
assert "CreateFileW" in full and "== Texts in the file" in full
library = report(system / "version.dll")
assert "library (DLL)" in library and "GetFileVersionInfoW" in library
assert "== Functions it offers" in library
brief = report(system / "notepad.exe", brief=True)
assert len(brief) < BRIEF + 600 and "more not shown" in brief

# .NET keeps its names and texts.
net = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/MSBuild.exe"
if net.is_file():
    text = report(net)
    assert ", .NET" in text and "BuildProject" in text and "== Texts in the .NET code" in text
assert texts_of(b"\0\x05h\0i\0\0") == ["hi"]

# Real Korean stays; machine code that happens to look Korean does not.
assert common("파일을 열 수 없습니다") and common("plain") and not common("c쳌쳌쳌쳌")

# Broken files end in a clear error or a shorter report, never a crash or a hang.
raw = (system / "version.dll").read_bytes()
with tempfile.TemporaryDirectory() as temp:
    p = Path(temp) / "x.exe"
    for bad in (b"", b"MZ", b"MZ" + bytes(200), b"MZ" + b"\xff" * 200, b"text" * 100):
        p.write_bytes(bad)
        try:
            report(p)
            raise SystemExit("accepted")
        except ValueError:
            pass
    import random

    random.seed(3)
    for i in range(60):
        data = bytearray(raw[: random.randrange(300, len(raw))] if i % 2 else raw)
        for _ in range(40):
            data[random.randrange(len(data) if i % 3 else min(1024, len(data)))] = random.randrange(256)
        p.write_bytes(data)
        try:
            report(p)
        except ValueError:
            pass
print("programs OK")
