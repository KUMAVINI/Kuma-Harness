"""Run every check that runs without real inference. Install at least one image model first."""

import subprocess
import sys
from pathlib import Path

NEED_MODELS = {"test_library.py", "test_vision.py"}
here = Path(__file__).resolve().parent
failed = []
for path in [*sorted(here.glob("test_*.py")), here / "verify_ui.py"]:
    if path.name in NEED_MODELS:
        continue
    try:
        code = subprocess.run(
            [sys.executable, "-X", "utf8", "-W", "ignore", path], timeout=180
        ).returncode
    except subprocess.TimeoutExpired:  # Usually a window waiting for an answer.
        code = 1
    print("ok    " if not code else "FAILED", path.name, flush=True)
    if code:
        failed.append(path.name)
sys.exit(", ".join(failed) if failed else 0)
