"""Delete a model from this PC, but never a file that another model still needs."""

import json
import os
import re
import shutil
from pathlib import Path

from PySide6.QtWidgets import QMessageBox

import strata_setup
from lang import tr
from library import ANIMA_SHARED, KREA_FILES, base_profile

LISTED = 8  # Files named in the question.


def same(path):
    return os.path.normcase(os.path.abspath(path))


def shards(path):
    """All parts of a split GGUF, or just the file."""
    path = Path(path)
    m = re.fullmatch(r"(.+)-\d{5}-of-(\d{5})\.gguf", path.name, re.I)
    if not m or int(m[2]) > 999:
        return [path]
    return [
        path.with_name(f"{m[1]}-{i:05d}-of-{m[2]}.gguf")
        for i in range(1, int(m[2]) + 1)
    ]


def converted(root, name):
    """Folders that Strata's setup made for a model, from its run profile."""
    profile = root / (strata_setup.PROFILES.get(name, "-") + ".json")
    try:
        text = json.dumps(json.loads(profile.read_text("utf-8-sig")))
    except (OSError, ValueError):
        return set()
    found = set()
    for value in re.findall(r'"((?:[^"\\]|\\.)*)"', text):
        path = Path(json.loads(f'"{value}"'))
        for base in ("data/packs", "data/models/qwen4-35b-a3b/prepared"):
            base = root / base
            if path.is_relative_to(base) and path != base and ".." not in path.parts:
                found.add(base / path.relative_to(base).parts[0])
    return found


def owned(store, name):
    """Everything a model from the download list put on the disk."""
    from model_store import MODELS, partial

    root, info = store.root, MODELS[name]
    paths = [root / f["dest"] for f in info["files"]]
    paths += [partial(p) for p in paths]
    if info["kind"] == "strata":
        if name in strata_setup.PROFILES:
            paths.append(root / (strata_setup.PROFILES[name] + ".json"))
            paths += sorted(converted(root, name))
        else:
            paths.append(root / strata_setup.MMPROJ)
    return paths


def started(store, name):
    """Whether a listed model is on the disk, complete or not."""
    from model_store import MODELS, partial

    files = MODELS[name]["files"]
    first = store.root / files[0]["dest"] if files else None
    return bool(first) and (first.is_file() or partial(first).is_file())


def needed(store, name="", entry=None):
    """Files that the other models use."""
    from model_store import MODELS

    root, keep = store.root, set()
    for other in MODELS:
        if other != name and (
            started(store, other) or other in (store.current, *store.queue)
        ):
            keep.update(owned(store, other))
    for e in store.w.catalog.items.values():
        if entry and e["id"] == entry["id"]:
            continue
        if not name or e["path"] not in map(str, owned(store, name)):
            keep.update(shards(e["path"]))
        if e.get("ple"):
            keep.update(shards(e["ple"]))
        if e.get("krea"):
            keep.update(root / "Image/krea2" / KREA_FILES[k] for k in ("text_path", "vae_path"))  # fmt: skip
        if e.get("anima"):
            keep.update(root / "Image/anima" / f for f in ANIMA_SHARED.values())
    return {same(p) for p in keep}


def listed_name(store, entry):
    """The download list's name for an added model that came from it."""
    from model_store import MODELS

    for name, info in MODELS.items():
        if info["files"] and same(store.path(info["files"][0])) == same(entry["path"]):
            return name
    return ""


def plan(store, name="", entry=None):
    """What to delete, and whether something stays because it is shared."""
    paths = owned(store, name) if name else shards(entry["path"])
    keep = needed(store, name, entry)
    found = [p for p in dict.fromkeys(paths) if p.exists()]
    return [p for p in found if same(p) not in keep], any(
        same(p) in keep for p in found
    )


def size(path):
    files = path.rglob("*") if path.is_dir() else [path]
    return sum(p.stat().st_size for p in files if p.is_file())


def blocked(store, name):
    """Why a model can't be deleted now, or nothing."""
    w = store.w
    if (
        w.busy
        or w.waiting
        or getattr(getattr(w, "videos", None), "process", None) is not None
    ):
        return tr("지금 하는 작업이 끝난 뒤 지울 수 있습니다.")
    if name and name in (store.current, *store.queue):
        return tr("받는 중인 모델입니다. 먼저 중지하세요.")
    profile = strata_setup.PROFILES.get(name)
    if profile and any(e["kind"] == "strata" for e in w.catalog.items.values()):
        left = [
            x
            for x in ("balanced", "compact")
            if x != profile and (store.root / (x + ".json")).is_file()
        ]
        if not left and base_profile(store.root).stem == profile:
            return tr(
                "직접 추가한 .strata 모델이 이 모델의 설정을 씁니다. 그 모델부터 목록에서 빼세요."
            )
    return ""


def erase(store, parent, name="", entry=None):
    """Ask, then delete for good. Returns whether anything changed."""
    from model_store import gigabytes

    if entry and not name:
        name = listed_name(store, entry)
    if name:
        entry = None
    title, shown = tr("모델 삭제"), name or entry["name"]
    problem = blocked(store, name)
    if problem:
        QMessageBox.information(parent, title, problem)
        return False
    paths, shared = plan(store, name, entry)
    if not paths:
        QMessageBox.information(
            parent,
            title,
            tr("지울 파일이 없습니다. 다른 모델이 쓰고 있거나 이미 지워졌습니다."),
        )
        return False
    text = tr(
        "{0}을(를) 이 PC에서 지울까요? {1}가 비워집니다.",
        shown,
        gigabytes(sum(map(size, paths))),
    )
    text += "\n\n" + "\n".join(str(p) for p in paths[:LISTED])
    if len(paths) > LISTED:
        text += "\n" + tr("외 {0}개", len(paths) - LISTED)
    if shared:
        text += "\n\n" + tr("다른 모델도 쓰는 파일은 남겨 둡니다.")
    text += "\n\n" + tr(
        "휴지통에 남지 않습니다. 다시 쓰려면 파일을 새로 받아야 합니다."
    )
    if (
        QMessageBox.warning(
            parent,
            title,
            text,
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        != QMessageBox.Yes
    ):
        return False
    problem = blocked(store, name)  # Something may have started meanwhile.
    if problem:
        QMessageBox.information(parent, title, problem)
        return False
    w = store.w
    if w.active:
        w.release()  # An open file can't be deleted.
    failed = []
    for p in paths:
        try:
            shutil.rmtree(p) if p.is_dir() else p.unlink(missing_ok=True)
        except OSError as e:
            failed.append(f"{p}\n{e.strerror or e}")
    catalog = w.catalog
    gone = {same(p) for p in paths if not p.exists()}
    kept = {k: e for k, e in catalog.items.items() if same(e["path"]) not in gone}
    if len(kept) < len(catalog.items):
        catalog.items = kept
        catalog.save()
    store.errors.pop(name, None)
    catalog.scan()
    catalog.fill(w)
    store.refresh()
    if failed:
        QMessageBox.warning(
            parent, title, tr("지우지 못한 파일이 있습니다.") + "\n\n" + failed[0]
        )
    else:
        w.status.setText(tr("{0}을(를) 지웠습니다.", shown))
    return True
