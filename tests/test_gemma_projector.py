"""Gemma 4 GGUFs find the picture projector saved beside them under the same name."""

import app_path  # noqa: F401
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from library import gemma_projector


def gguf(path, arch):
    key, value = b"general.architecture", arch.encode()
    path.write_bytes(
        b"GGUF" + struct.pack("<IQQ", 3, 0, 1) + struct.pack("<Q", len(key)) + key
        + struct.pack("<I", 8) + struct.pack("<Q", len(value)) + value
    )
    return path


root = Path(tempfile.mkdtemp())
model = gguf(root / "gemma-4-12B-it-uncensored-heretic-Q4_K_M.gguf", "gemma4")
entry = dict(kind="gguf", path=str(model))
assert gemma_projector(entry) is None  # None yet.
gguf(root / "gemma-4-12B-it-other-mmproj-BF16.gguf", "clip")
assert gemma_projector(entry) is None  # Another model's.
gguf(root / "gemma-4-12B-it-uncensored-heretic-mmproj-text.gguf", "gemma4")
assert gemma_projector(entry) is None  # Not a projector inside.
proj = gguf(root / "gemma-4-12B-it-uncensored-heretic-mmproj-BF16.gguf", "clip")
assert gemma_projector(entry) == proj
assert gemma_projector(dict(kind="gguf", path=str(root / "Qwen3-8B-Q4_K_M.gguf"))) is None  # Not Gemma 4.
assert gemma_projector(dict(kind="strata", path=str(model))) is None
old = gguf(root / "gemma-4-26B-A4B-it-heretic.Q4_K_M.gguf", "gemma4")
assert gemma_projector(dict(kind="gguf", path=str(old))) is None  # Its own file name only.
named = gguf(root / "gemma-4-26B-A4B-it-heretic-mmproj.f16.gguf", "clip")
assert gemma_projector(dict(kind="gguf", path=str(old))) == named
print("gemma projector OK")
