"""Where the app keeps what it makes. Read once at start; a change needs a restart."""

import json
import os
import shutil
import uuid
from pathlib import Path

NAME = "storage.json"  # Next to the models, so each Strata folder has its own.


def default_output(root):
    return Path(root) / "Outputs"


def configured(root):
    """The folder chosen in the settings, or "" for the default."""
    try:
        data = json.loads((Path(root) / NAME).read_text("utf8"))
        return str(data.get("output") or "") if isinstance(data, dict) else ""
    except (OSError, ValueError):
        return ""


def usable(folder):
    """True if files can be made and removed there."""
    folder = Path(folder)
    if not folder.is_absolute():
        return False
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / f".kuma-{uuid.uuid4().hex}"
        probe.write_bytes(b"")
        probe.unlink()
        return True
    except OSError:
        return False


def output_folder(root):
    """The folder to use now. The default when the chosen one can't be used."""
    chosen = configured(root)
    if chosen and usable(chosen):
        return Path(chosen)
    folder = default_output(root)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def save(root, output):
    """Keep the choice. "" goes back to the default."""
    path = Path(root) / NAME
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps({"output": str(output or "")}, ensure_ascii=False), "utf8")
    os.replace(temp, path)


def space(folder):
    """(free, total) bytes of the drive that holds folder, or None."""
    folder = Path(folder)
    while not folder.exists() and folder.parent != folder:
        folder = folder.parent
    try:
        usage = shutil.disk_usage(folder)
    except OSError:
        return None
    return usage.free, usage.total
