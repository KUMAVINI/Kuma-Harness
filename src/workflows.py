"""Picture and video workflows: a chart of steps joined by lines, saved and run in one go.

A workflow has nodes and links. A link carries words, a picture or a video, and one
picture can go on to several steps. workflow_ui.py draws the chart.
"""

import hashlib
import json
import re
import secrets
import shutil
import time
import uuid
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage

from history_ui import write_json
from image_tools import CHANGES, SHAPES, TURBO, supports_edit
from lang import tr
from model_store import EROS, H3
from workflow_video import (
    FORMATS,
    RATES,
    METHODS,
    validate_export,
    validate_video,
    convert,
    hires,
)
from video import FRAMES, SIZES, frame_image
from writing import TASKS
from novel import CHAPTERS, LENGTHS

NEGATIVE = "low quality, blurry, watermark, text, bad anatomy"
NODES = 30  # In one workflow.
HIRES = (0, 1.25, 1.5, 2.0)
FACTORS = (2, 4)
KOREAN_OR_CHINESE = re.compile("[가-힣一-鿿]")

# What each kind of node takes in and gives out.
KINDS = {
    "ask": ((), "text"),
    "text": ((), "text"),
    "open": ((), "image"),
    "make": (("text",), "image"),
    "edit": (("image", "text"), "image"),
    "enlarge": (("image",), "image"),
    "video": (("image", "text"), "video"),
    "frame": (("video",), "image"),
    "clip": ((), "video"),
    "hires_video": (("text",), "video"),
    "write": (("text",), "text"),
    "novel": (("text",), "text"),
    "long_video": (("image", "text"), "video"),
    "export": (("video",), None),
}
VIDEO_MODELS = (H3, EROS)
MOMENTS = ("first", "middle", "last", "number")
# A scene shorter than this has almost nothing to carry into the next.
SCENE_FRAMES = (56, 73, 90, 124)
WRITERS = ("write", "novel")  # Steps the language model does.


def titles():
    return {
        "ask": tr("그릴 것"),
        "text": tr("고정 문구"),
        "open": tr("이미지 열기"),
        "make": tr("만들기"),
        "edit": tr("수정"),
        "enlarge": tr("확대"),
        "video": tr("영상"),
        "frame": tr("장면 꺼내기"),
        "clip": tr("영상 열기"),
        "hires_video": tr("2단계 확대"),
        "write": tr("글 쓰기 · LLM"),
        "novel": tr("장편소설 · LLM"),
        "long_video": tr("장편 영상"),
        "export": tr("내보내기"),
    }


def can_change(entry):
    """Models that edit nodes may use: the ones known to follow a change."""
    return supports_edit(entry) and not (entry.get("krea") and entry.get("id"))


def node(kind, x=0, y=0, **values):
    """A new node with its usual settings."""
    base = dict(id=uuid.uuid4().hex, type=kind, x=x, y=y)
    base.update(
        {
            "ask": {},
            "text": dict(words=""),
            "open": dict(path=""),
            "make": dict(model="", shape="square", hires=0, words=""),
            "edit": dict(model="", change="medium", words=""),
            "enlarge": dict(factor=2),
            "video": dict(
                model=H3,
                size="512x288",
                frames=FRAMES[0],
                audio=True,
                words="",
                options={},
                seed=-1,
            ),
            "frame": dict(at="last", number=1),
            "clip": dict(path=""),
            "hires_video": dict(model=H3, size="320x192", frames=22, words="", seed=-1),
            "write": dict(task="scenes", count=6, words=""),
            "novel": dict(chapters=12, length=LENGTHS[1], words=""),
            "long_video": dict(model=H3, size="512x288", frames=90, words="", seed=-1),
            "export": dict(
                fmt="mp4",
                fps=60,
                method="motion",
                scale=1,
                quality=18,
                mute=False,
                sound="",
            ),
        }[kind]
    )
    return base | values


def link(a, b, port):
    return {"from": a["id"], "to": b["id"], "port": port}


# The chart


def by_id(flow):
    return {n["id"]: n for n in flow["nodes"]}


def inputs(flow, n, port):
    """The nodes joined to one input, top to bottom as they are on the chart."""
    nodes = by_id(flow)
    found = [
        nodes[x["from"]]
        for x in flow["links"]
        if x["to"] == n["id"] and x["port"] == port
    ]
    return sorted(found, key=lambda a: (a["y"], a["x"]))


def leads_to(flow, a, b):
    """Whether following the links from node id a arrives at b."""
    seen, ahead = set(), [a]
    while ahead:
        at = ahead.pop()
        if at == b:
            return True
        if at not in seen:
            seen.add(at)
            ahead += [x["to"] for x in flow["links"] if x["from"] == at]
    return False


def can_join(flow, a, b, port):
    nodes = by_id(flow)
    return (
        a in nodes
        and b in nodes
        and port in KINDS[nodes[b]["type"]][0]
        and KINDS[nodes[a]["type"]][1] == port
        and not leads_to(flow, b, a)  # A circle would never finish.
    )


def join(flow, a, b, port):
    """Text and export inputs accept several sources, other links replace the previous source."""
    if not can_join(flow, a, b, port):
        return False
    multiple = port == "text" or by_id(flow)[b]["type"] == "export"
    new = {"from": a, "to": b, "port": port}
    flow["links"] = [
        x
        for x in flow["links"]
        if x != new and not (not multiple and x["to"] == b and x["port"] == port)
    ] + [new]
    return True


def in_order(flow):
    """Every node after the ones it needs."""
    left, done, found = list(flow["nodes"]), set(), []
    while left:
        n = next(
            (
                n
                for n in left
                if all(x["from"] in done for x in flow["links"] if x["to"] == n["id"])
            ),
            None,
        )
        if n is None:
            break  # clean() and join() never let a circle in.
        left.remove(n)
        done.add(n["id"])
        found.append(n)
    return found


def draws(flow):
    """The nodes that give a new picture or video, in the order they run."""
    return [
        n for n in in_order(flow) if n["type"] not in ("ask", "text", "open", "clip")
    ]


def results(flow):
    """The last pictures: the ones no other step goes on with."""
    used = {x["from"] for x in flow["links"]}
    return [n for n in draws(flow) if n["id"] not in used]


def clean(flow):
    """Keep what is valid in a saved workflow, or None if it is not one."""
    if not isinstance(flow, dict):
        return None
    if isinstance(flow.get("steps"), list):
        flow = from_steps(flow)
    if not isinstance(flow.get("nodes"), list):
        return None
    allowed = {
        "shape": tuple(SHAPES),
        "hires": HIRES,
        "change": tuple(CHANGES),
        "factor": FACTORS,
        "size": tuple(f"{a}x{b}" for a, b in SIZES),
        "frames": range(22, 10018, 17),
        "fmt": FORMATS,
        "fps": RATES,
        "method": METHODS,
        "scale": (1, 2, 3, 4),
        "quality": range(52),
        "mute": (True, False),
        "audio": (True, False),
        "at": MOMENTS,
        "task": TASKS,
        "count": range(1, 61),
        "chapters": CHAPTERS,
        "length": LENGTHS,
    }
    found = dict(
        id=flow["id"] if isinstance(flow.get("id"), str) else uuid.uuid4().hex,
        name=str(flow.get("name") or "").strip()[:60] or tr("이름 없는 워크플로"),
        nodes=[],
        links=[],
    )
    for n in flow["nodes"][:NODES]:
        if not isinstance(n, dict) or n.get("type") not in tuple(KINDS):
            continue
        if not isinstance(n.get("id"), str) or n["id"] in by_id(found):
            continue
        new = node(n["type"])
        for key, usual in new.items():
            value = n.get(key)
            if key in ("x", "y"):
                number = isinstance(value, (int, float)) and abs(value) < 20000
                new[key] = value if number else usual
            elif key == "options" and isinstance(value, dict):
                new[key] = {
                    k: v
                    for k, v in value.items()
                    if isinstance(k, str)
                    and (
                        isinstance(v, (int, float, str, bool))
                        or (isinstance(v, list) and all(isinstance(p, str) for p in v))
                    )
                }
            elif key == "seed":
                new[key] = (
                    value if type(value) == int and -1 <= value <= 2147483647 else -1
                )
            elif key in allowed:
                new[key] = value if value in allowed[key] else usual
            elif key == "number":
                whole = isinstance(value, int) and 1 <= value <= 10017
                new[key] = value if whole else usual
            elif isinstance(value, str):
                new[key] = value
        found["nodes"].append(new)
    links = flow.get("links")
    for x in links if isinstance(links, list) else []:
        if isinstance(x, dict) and all(
            isinstance(x.get(k), str) for k in ("from", "to", "port")
        ):
            join(found, x["from"], x["to"], x["port"])
    return found if found["nodes"] else None


def from_steps(flow):
    """Workflows used to be a plain list of steps."""
    new, before, x = dict(flow, nodes=[], links=[]), None, 240
    ask = node("ask", 0, 0)
    new["nodes"].append(ask)
    for s in flow["steps"]:
        if not isinstance(s, dict) or s.get("type") not in tuple(KINDS):
            continue
        n = node(s["type"], x, 0) | {k: v for k, v in s.items() if k != "id"}
        new["nodes"].append(n)
        if before and "image" in KINDS[n["type"]][0]:
            new["links"].append(link(before, n, "image"))
        if n["type"] == "make" or (n["type"] == "edit" and n["model"] != "Krea 2"):
            new["links"].append(link(ask, n, "text"))
        before, x = n, x + 240
    return new


class Workflows:
    """The saved workflows, in one file next to the other settings."""

    def __init__(self, app):
        self.path = app / "workflows.json"
        self.items = []
        self.unreadable = False
        try:
            data = json.loads(self.path.read_text("utf-8-sig"))
            self.items = [x for x in map(clean, data) if x]
            self.unreadable = len(self.items) < len(data)
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError):
            self.unreadable = True

    def save(self, items):
        if self.unreadable:  # Never overwrite what could not be read.
            shutil.copyfile(
                self.path, self.path.with_name(f"workflows-{time.time_ns()}.bak")
            )
            self.unreadable = False
        write_json(self.path, items)
        self.items = items

    def find(self, name):
        return next((x for x in self.items if x["name"] == name), None)


# Running


def asks(flow):
    """Whether what is typed for this run goes anywhere."""
    used = {x["from"] for x in flow["links"]}
    return any(n["type"] == "ask" and n["id"] in used for n in flow["nodes"])


def takes_picture(flow):
    """Whether it starts from a picture chosen at the time."""
    used = {x["from"] for x in flow["links"]}
    return any(
        n["type"] == "open" and not n["path"] and n["id"] in used for n in flow["nodes"]
    )


def incoming(flow, n, prompt, written=None):
    """The words joined to a node. A write step gives what it wrote."""
    written = written or {}
    found = [
        prompt if a["type"] == "ask"
        else written.get(a["id"], "") if a["type"] in WRITERS
        else a["words"]
        for a in inputs(flow, n, "text")
    ]  # fmt: skip
    return [x.strip() for x in found if x.strip()]


def words_for(flow, n, prompt, written=None):
    """The words that reach a node: the ones joined to it, then its own."""
    own = [] if n["type"] in WRITERS else [n["words"].strip()]
    return incoming(flow, n, prompt, written) + [x for x in own if x]


def writers(flow):
    """Until they run, write steps count as having written something."""
    return {n["id"]: "…" for n in flow["nodes"] if n["type"] in WRITERS}


def scene_seconds(flow, n):
    """How long each written scene should be, from the long video it goes to."""
    from long_video import new_frames

    for x in flow["links"]:
        target = by_id(flow).get(x["to"])
        if x["from"] == n["id"] and target and target["type"] == "long_video":
            return max(1, round(new_frames(target["frames"], False) / 24))
    return 4


def problem(w, flow, prompt="", source=True):
    """Why a workflow can't run now and the node to look at, or None."""
    entries, todo = w.image_access.entries(), draws(flow)
    if not todo:
        return tr("이미지나 영상을 만드는 상자를 추가하세요."), ""
    written = writers(flow)
    for n in todo:
        at = n["id"]
        if n["type"] in WRITERS:
            if not w.model.currentData():
                return tr("글을 쓸 대화 모델을 먼저 고르세요."), at
            if not incoming(flow, n, prompt, written):
                if any(a["type"] == "ask" for a in inputs(flow, n, "text")):
                    return tr("무엇을 쓸지 적으세요."), at
                return tr("'그릴 것'이나 '고정 문구'를 이어 주세요."), at
            if n["type"] == "write" and n["task"] == "free" and not n["words"].strip():
                return tr("LLM에게 시킬 일을 적으세요."), at
            continue
        if n["type"] == "long_video":
            if n["model"] not in VIDEO_MODELS:
                return "영상 모델을 선택하세요.", at
            if w.store.missing(n["model"]):
                return tr("영상 모델이 없습니다. 모델 관리의 영상에서 받으세요."), at
            before = inputs(flow, n, "image")
            if before and before[0]["type"] == "open" and not before[0]["path"] and not source:
                return tr("시작할 이미지가 없습니다. 이미지 스튜디오에서 먼저 선택하세요."), before[0]["id"]
            if not incoming(flow, n, prompt, written):
                return tr("장면 설명을 이어 주세요. 한 줄이 한 장면입니다."), at
            continue
        if n["type"] in ("frame", "export"):
            try:
                for src in inputs(flow, n, "video"):
                    if src["type"] == "clip":
                        from video_local import file

                        if not src["path"]:
                            return "먼저 AVI 파일을 선택하세요.", src["id"]
                        file(src["path"])
                if n["type"] == "export":
                    validate_export(w.store.root, n)
            except (OSError, ValueError) as exc:
                return str(exc), at
            if not inputs(flow, n, "video"):
                return tr("이 단계에 영상을 연결하세요."), at
            continue
        if "image" in KINDS[n["type"]][0]:
            before = inputs(flow, n, "image")
            if not before and n["type"] != "video":  # A video can do without.
                return tr("이 단계에 이미지를 연결하세요."), at
            if before and before[0]["type"] == "open":
                path = before[0]["path"]
                if path and not Path(path).is_file():
                    return tr("이미지 파일을 찾을 수 없습니다."), before[0]["id"]
                if not path and not source:
                    return tr(
                        "시작할 이미지가 없습니다. 이미지 스튜디오에서 먼저 선택하세요."
                    ), before[0]["id"]
        if n["type"] == "enlarge":
            continue
        entry = entries.get(n["model"])
        if n["type"] in ("video", "hires_video"):
            if n["model"] not in VIDEO_MODELS:
                return "영상 모델을 선택하세요.", at
            missing = w.store.missing(n["model"])
            if n["type"] == "video":
                try:
                    validate_video(n, bool(before))
                except (OSError, ValueError) as exc:
                    return str(exc), at
                if n["options"].get("checkpoint"):
                    from model_store import MODELS

                    missing = [
                        x
                        for x in missing
                        if x["dest"] != MODELS[n["model"]]["files"][0]["dest"]
                    ]
            if missing:
                return tr("영상 모델이 없습니다. 모델 관리의 영상에서 받으세요."), at
        elif not entry or (n["type"] == "edit" and not can_change(entry)):
            return tr("이 단계의 모델을 선택하세요."), at
        if not words_for(flow, n, prompt, written):
            if any(a["type"] == "ask" for a in inputs(flow, n, "text")):
                return tr("무엇을 그릴지 적으세요."), at
            return (
                tr("무엇을 그릴지 적거나 '그릴 것'을 연결하세요.")
                if n["type"] == "make"
                else tr("장면과 움직임을 적거나 '그릴 것'을 연결하세요.")
                if n["type"] in ("video", "hires_video")
                else tr("이 단계에서 바꿀 내용을 적으세요.")
            ), at
    return None


def needs_upscaler(flow):
    return any(n["type"] == "enlarge" for n in flow["nodes"])


def films(flow):
    return any(
        n["type"] in ("video", "frame", "hires_video", "export", "clip")
        for n in flow["nodes"]
    )


def cost(flow):
    """Pictures the image model has to draw."""
    return sum(n["type"] in ("make", "edit") for n in flow["nodes"])


def runs_folder(access, flow):
    """Where a workflow keeps finished parts of long steps until it is done."""
    return access.out / "workflow-runs" / re.sub(r"[^0-9A-Za-z_-]", "", flow["id"])[:40]


def run_folder(access, flow, n, *made_from):
    """The parts of one step for these inputs. Other inputs start over."""
    key = hashlib.sha1(json.dumps(made_from, ensure_ascii=False).encode()).hexdigest()[:12]
    return runs_folder(access, flow) / f"{n['id'][:12]}-{key}"


def png(image):
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


def run(w, flow, prompt, source=None, raw=None, translate=True):
    """Do the steps on the work thread. Returns the last result of each branch."""

    def tell(state, n=None, path="", text=""):
        at = n["id"] if n else ""
        data = dict(flow=flow["id"], node=at, state=state, path=str(path), text=text)
        w.bus.event.emit("flow", json.dumps(data))

    tell("start")
    runs = runs_folder(w.image_access, flow)
    try:
        made = steps(w, flow, prompt, source, raw, translate, tell)
    except Exception as e:
        text = tr("중지했습니다.") if w.cancel.is_set() else str(e)
        if runs.is_dir() and any(runs.iterdir()):
            text += " " + tr("다시 실행하면 멈춘 곳부터 이어서 합니다.")
        tell("failed", text=text)
        raise
    finally:
        w.stepMark = ""
    shutil.rmtree(runs, ignore_errors=True)  # Everything is in the results now.
    tell("end")
    return made


def steps(w, flow, prompt, source, raw, translate, tell):
    access, entries, todo = w.image_access, w.image_access.entries(), draws(flow)

    def new_file():
        seed = secrets.randbelow(2147483647)
        return seed, access.out / f"{time.strftime('%Y%m%d-%H%M%S')}-{seed}.png"

    # Write and translate first. The language model has to leave the GPU before drawing.
    texts, known, written, pictures = {}, {}, {}, {}
    for n in todo:
        if n["type"] not in WRITERS:
            continue
        w.check()
        tell("running", n)
        text = "\n\n".join(incoming(flow, n, prompt, written))
        if n["type"] == "novel":
            from novel import write as write_novel

            folder = run_folder(access, flow, n, text, n["chapters"], n["length"], n["words"])
            made = write_novel(
                w, text, n["chapters"], n["length"], n["words"], folder,
                lambda at, count: tell(
                    "running", n,
                    text=tr("줄거리 쓰는 중") if at < 0 else tr("{0}/{1}장 쓰는 중", at + 1, count),
                ),
            )  # fmt: skip
        else:
            seconds = scene_seconds(flow, n)
            folder = run_folder(access, flow, n, n["task"], text, n["count"], seconds, n["words"])
            kept = folder / "written.txt"
            if kept.is_file():  # Written before a stop. The scenes made from it stay valid.
                made = kept.read_text("utf8")
            else:
                made = w.write_text(n["task"], text, n["count"], seconds, n["words"])
                folder.mkdir(parents=True, exist_ok=True)
                kept.write_text(made, "utf8")
        written[n["id"]] = made
        seed, out = new_file()
        out = out.with_suffix(".txt")
        out.write_text(made.rstrip("\n") + "\n", "utf8")
        pictures[n["id"]] = out, None, None
        tell("done", n, out, made)
    for n in todo:
        if n["type"] in ("enlarge", "frame", "export", "long_video", *WRITERS):
            continue
        if n["type"] in (
            "video",
            "hires_video",
        ):  # Sent as written, like in Video Studio.
            texts[n["id"]] = ". ".join(words_for(flow, n, prompt, written))
            continue
        entry = entries[n["model"]]
        krea, editing = bool(entry.get("krea")), n["type"] == "edit"
        text = (". " if krea else ", ").join(words_for(flow, n, prompt, written))
        if translate and KOREAN_OR_CHINESE.search(text):
            key = text, krea, editing
            if key not in known:
                known[key] = w.translate_prompt(text, entry, editing)
            text = known[key]
        texts[n["id"]] = text

    # pictures: node to (file, bytes, the model that drew it).
    for n in flow["nodes"]:
        if n["type"] in ("open", "clip"):
            own = (Path(n["path"]), None) if n["path"] else (source, raw)
            pictures[n["id"]] = (*own, {"krea": True})
    for i, n in enumerate(todo, 1):
        if n["type"] in WRITERS:
            continue
        w.check()
        w.stepMark = f"{i}/{len(todo)}  ·  "
        tell("running", n)
        seed, out = new_file()
        if n.get("seed", -1) >= 0:
            seed = n["seed"]
        if n["type"] == "long_video":
            from long_video import film, scenes_in

            before = inputs(flow, n, "image")
            first = None
            if before:
                path, data, _ = pictures[before[0]["id"]]
                first = QImage.fromData(data) if path is None else QImage(str(path))
                if first.isNull():
                    raise RuntimeError(tr("이미지 파일을 열 수 없습니다."))
            common = n["words"].strip()
            scenes = [
                x + (" " + common if common else "")
                for x in scenes_in(incoming(flow, n, prompt, written))
            ]
            look = hashlib.sha1(png(first)).hexdigest() if first is not None else ""
            keep = run_folder(access, flow, n, n["model"], scenes, n["size"], n["frames"], n["seed"], look)
            made = film(
                w, n["model"], scenes, tuple(map(int, n["size"].split("x"))),
                n["frames"], seed, first,
                lambda at, count: tell("running", n, text=tr("장면 {0}/{1}", at + 1, count)),
                keep,
            )  # fmt: skip
            pictures[n["id"]] = made, None, None
            tell("done", n, made)
            continue
        if n["type"] in ("export", "hires_video"):
            if n["type"] == "export":
                made = convert(
                    w, n, [pictures[x["id"]][0] for x in inputs(flow, n, "video")]
                )
            else:
                made = hires(w, n, texts[n["id"]], seed)
            pictures[n["id"]] = made, None, None
            tell("done", n, made)
            continue
        before = inputs(flow, n, "image")
        path, data, drawn = pictures[before[0]["id"]] if before else (None,) * 3
        if n["type"] == "frame":
            clip = pictures[inputs(flow, n, "video")[0]["id"]][0]
            at = n["number"] if n["at"] == "number" else n["at"]
            if not frame_image(clip, at).save(str(out), "PNG"):
                raise RuntimeError(tr("이미지 변환 실패"))
            pictures[n["id"]] = out, None, {"krea": True}
            tell("done", n, out)
            continue
        if n["type"] == "video":
            first = None
            if before:
                first = QImage.fromData(data) if path is None else QImage(str(path))
                if first.isNull():
                    raise RuntimeError(tr("이미지 파일을 열 수 없습니다."))
            size = tuple(map(int, n["size"].split("x")))
            made = w.film(
                n["model"],
                texts[n["id"]],
                size,
                n["frames"],
                seed,
                first,
                n["audio"],
                n["options"],
            )
            pictures[n["id"]] = made, None, None
            tell("done", n, made)
            continue
        if n["type"] == "enlarge":
            if path is None or path.parent != access.out:
                # Results go to the results folder, never beside the user's file.
                image = QImage.fromData(data) if path is None else QImage(str(path))
                if image.isNull() or not image.save(str(out), "PNG"):
                    raise RuntimeError(tr("이미지 파일을 열 수 없습니다."))
                path = out
            w.errorLog = access.path.with_name("image.log")
            w.free_gpu(pictures=True)
            made = w.extras.enlarge_file(path, n["factor"], w.extras.upscaler(drawn))
            pictures[n["id"]] = made, None, drawn
            tell("done", n, made)
            continue
        entry, text = entries[n["model"]], texts[n["id"]]
        job = dict(entry=entry, prompt=text, negative=NEGATIVE)
        picture, strength, options = None, 0, {}
        if n["type"] == "make":
            job["size"] = (TURBO if entry.get("turbo") else SHAPES)[n["shape"]]
            options = {"hires": n["hires"]} if n["hires"] else {}
        else:
            job.update(source=path, raw=data, strength=CHANGES[n["change"]])
            picture, job["size"] = access.reference(job)
            strength = job["strength"]
        started = w.draw(
            entry, text, [str(x) for x in job["size"]], seed, NEGATIVE,
            picture, out, w.cancel, strength, options,
        )  # fmt: skip
        access.describe(job, out, seed)
        w.extras.describe(out, options)
        w.usage.image(entry["name"], started, picture is not None)
        pictures[n["id"]] = out, None, entry
        tell("done", n, out)
    return [pictures[n["id"]][0] for n in results(flow)]
