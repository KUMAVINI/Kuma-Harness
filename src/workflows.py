"""Picture and video workflows: a chart of steps joined by lines, saved and run in one go.

A workflow has nodes and links. A link carries words, a picture or a video, and one
picture can go on to several steps. workflow_ui.py draws the chart.
"""

import hashlib
import json
import re
import secrets
import shutil
import struct
import time
import uuid
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage

from history_ui import write_json
from image_tools import CHANGES, SHAPES, TURBO, supports_edit
from lang import tr
from library import supports_vision
from model_store import EROS, H3, is_wan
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
import storyboard
import seedvr2
from novel import CHAPTERS, LENGTHS, LANGUAGES as NOVEL_LANGUAGES

NEGATIVE = "low quality, blurry, watermark, text, bad anatomy"
NODES = 30  # In one workflow.
HIRES = (0, 1.25, 1.5, 2.0)
FACTORS = (2, 4)
KOREAN_OR_CHINESE = re.compile("[가-힣一-鿿]")
VIDEO_SIDES = (2, 64, 4096)  # Step, smallest, largest. The engine rounds up and crops.
IMAGE_SIDES = (8, 64, 2048)


def typed_size(value, sides):
    """A size typed as WxH, or None if the engine can't make it."""
    step, low, high = sides
    m = re.fullmatch(r"(\d{2,4})x(\d{2,4})", value) if isinstance(value, str) else None
    if not m:
        return None
    a, b = int(m[1]), int(m[2])
    return (a, b) if low <= min(a, b) and max(a, b) <= high and not a % step and not b % step else None


def shape_size(shape, entry):
    """A named shape, or a size typed for this box."""
    table = TURBO if entry.get("turbo") else SHAPES
    return table.get(shape) or SHAPES.get(shape) or typed_size(shape, IMAGE_SIDES)

# What each kind of node takes in and gives out.
KINDS = {
    "ask": ((), "text"),
    "text": ((), "text"),
    "open": ((), "image"),
    "make": (("text",), "image"),
    "edit": (("image", "text"), "image"),
    "enlarge": (("image",), "image"),
    "video": (("image", "text", "video"), "video"),
    "frame": (("video",), "image"),
    "clip": ((), "video"),
    "hires_video": (("text",), "video"),
    "write": (("text", "image"), "text"),
    "novel": (("text", "image"), "text"),
    "scene_text": ((), "text"),
    "long_video": (("image", "text", "video"), "video"),  # A video joined: the film goes on after it.
    "export": (("video",), None),
}
class VideoModels:
    """H3, 10Eros and the video models the user added, as they are now."""

    def __iter__(self):
        from model_store import custom_videos

        return iter([H3, EROS] + custom_videos())

    def __contains__(self, name):
        return name in list(self)


VIDEO_MODELS = VideoModels()
MOMENTS = ("first", "middle", "last", "number")
# A scene shorter than this has almost nothing to carry into the next.
SCENE_FRAMES = (56, 73, 90, 124)
SCENES_MAX = 120  # About 3 to 8 minutes of film.
PART_MAX = 4000  # Letters in one scene someone writes.
WRITERS = ("write", "novel")  # Steps the language model does.
HEATS = (0.4, 0.7, 1.0)  # How freely the language model writes.
WRITER_PICTURES = 4


def writer_pictures(flow, n, source=None, raw=None):
    """The pictures a writing step looks at, as PNG bytes. Only opened pictures
    can be used: writing comes before any picture is made."""
    from vision import read_image

    found = []
    for a in inputs(flow, n, "image"):
        image = read_image(a["path"], 1280) if a["path"] else (
            read_image(source, 1280) if source is not None else None
        )  # fmt: skip
        if image is None and raw:
            from PySide6.QtGui import QImage as _Q

            image = _Q.fromData(raw)
        if image is None or image.isNull():
            raise ValueError(tr("이미지 파일을 열 수 없습니다."))
        found.append(png(image))
    return found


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
        "clip": tr("영상 추가"),
        "hires_video": tr("2단계 확대"),
        "write": tr("글 쓰기 · LLM"),
        "novel": tr("장편소설 · LLM"),
        "scene_text": tr("장면별 글쓰기"),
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
            "enlarge": dict(factor=2, upscale_kind=""),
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
            "write": dict(task="scenes", count=6, words="", llm="", heat=0.7,
                          script_mode="normal", pace="normal", camera="natural", reviews=1),
            "novel": dict(chapters=12, length=LENGTHS[1], words="", llm="", heat=0.7, lang=""),
            "scene_text": dict(parts=["", "", ""]),
            "long_video": dict(guides={}, only_scene=False, model=H3, size="512x288", frames=90, words="", seed=-1,
                               consistent=True, retries=1, color_match=True, redo=0, steps=0, story_mode="normal"),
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
        # Writing comes before anything is drawn, so it can only see opened pictures.
        and not (port == "image" and nodes[b]["type"] in WRITERS and nodes[a]["type"] != "open")
        and not leads_to(flow, b, a)  # A circle would never finish.
    )


def join(flow, a, b, port):
    """Text, export and the pictures of an edit accept several sources; other
    links replace the previous source."""
    if not can_join(flow, a, b, port):
        return False
    kind = by_id(flow)[b]["type"]
    multiple = (
        port == "text" or kind == "export"
        or (port == "image" and kind in ("edit", *WRITERS)) or (port == "video" and kind == "video")
    )  # fmt: skip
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
        n for n in in_order(flow) if n["type"] not in ("ask", "text", "scene_text", "open", "clip")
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
        "upscale_kind": ("", "pid"),
        "size": tuple(f"{a}x{b}" for a, b in SIZES),
        "frames": range(22, 10018, 17),
        "fmt": FORMATS,
        "fps": RATES,
        "method": METHODS,
        "scale": (1, 2, 3, 4, *seedvr2.SCALES),
        "quality": range(52),
        "story_mode": storyboard.MODES,
        "script_mode": storyboard.MODES,
        "pace": tuple(storyboard.PACES),
        "camera": tuple(storyboard.CAMERAS),
        "reviews": range(4),
        "steps": range(201),  # 0 follows the selected video model.
        "retries": (0, 1, 2),
        "redo": range(SCENES_MAX + 1),
        "mute": (True, False),
        "audio": (True, False),
        "at": MOMENTS,
        "task": TASKS,
        "count": range(1, SCENES_MAX + 1),
        "chapters": CHAPTERS,
        "length": LENGTHS,
        "heat": HEATS,
        "lang": NOVEL_LANGUAGES,
    }
    found = dict(
        id=flow["id"] if isinstance(flow.get("id"), str) else uuid.uuid4().hex,
        name=str(flow.get("name") or "").strip()[:60] or tr("이름 없는 워크플로"),
        nodes=[],
        links=[],
    )
    if isinstance(flow.get("prompt"), str) and flow["prompt"]:
        found["prompt"] = flow["prompt"]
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
            elif key == "guides":
                from scene_guides import clean as clean_guides
                new[key] = clean_guides(value, SCENES_MAX)
            elif key == "parts":
                kept = [x[:PART_MAX] for x in value if isinstance(x, str)] if isinstance(value, list) else []
                new[key] = kept[:SCENES_MAX] or usual
            elif key in ("consistent", "color_match", "only_scene"):
                new[key] = value if isinstance(value, bool) else usual
            elif key in ("redo", "retries", "steps", "reviews"):
                new[key] = value if type(value) is int and value in allowed[key] else usual
            elif key == "seed":
                new[key] = (
                    value if type(value) == int and -1 <= value <= 2147483647 else -1
                )
            elif key == "size" and typed_size(value, VIDEO_SIDES):
                new[key] = value
            elif key == "shape" and typed_size(value, IMAGE_SIDES):
                new[key] = value
            elif key in allowed:
                new[key] = value if value in allowed[key] else usual
            elif key == "number":
                whole = isinstance(value, int) and 1 <= value <= 10017
                new[key] = value if whole else usual
            elif isinstance(value, str):
                new[key] = value
        if new["type"] in ("video", "long_video") and is_wan(new["model"]):
            from video import wan_frames
            frames = n.get("frames")
            if type(frames) is int and 5 <= frames <= 10001:
                new["frames"] = wan_frames(frames)
            if new["type"] == "video":
                new["audio"] = False
        found["nodes"].append(new)
    links = flow.get("links")
    for x in links if isinstance(links, list) else []:
        if isinstance(x, dict) and all(
            isinstance(x.get(k), str) for k in ("from", "to", "port")
        ):
            join(found, x["from"], x["to"], x["port"])
    # Existing scripted films can opt back into the exact old cache with Normal.
    legacy = {x["id"] for x in flow["nodes"] if isinstance(x, dict) and x.get("type") == "long_video"
              and isinstance(x.get("id"), str) and "story_mode" not in x}
    for film_node in found["nodes"]:
        if film_node["id"] in legacy and not film_node["redo"] and any(
            src.get("task") == "scenes" for src in inputs(found, film_node, "text")
        ):
            film_node["story_mode"] = "enhanced"
    # Migrate connected scene writers only. Never change an explicit mode or a partial rerender.
    old_writers = {x["id"] for x in flow["nodes"] if isinstance(x, dict)
                   and isinstance(x.get("id"), str) and x.get("type") == "write" and "script_mode" not in x}
    for film_node in found["nodes"]:
        if film_node.get("story_mode") in ("enhanced", "precise") and not film_node["redo"]:
            for source in inputs(found, film_node, "text"):
                if source["id"] in old_writers and source["task"] == "scenes":
                    source["script_mode"] = "enhanced"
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
        else scene_lines(a) if a["type"] == "scene_text"
        else a["words"]
        for a in inputs(flow, n, "text")
    ]  # fmt: skip
    return [x.strip() for x in found if x.strip()]


def fits(prior, size, wan=False):
    """A film can only be joined after a video of its own size and audio layout."""
    from video import index_video

    try:
        found, _, sound = index_video(prior)
    except (OSError, ValueError, struct.error):
        raise ValueError(tr("이어 만들 영상을 읽지 못했습니다. 하네스에서 만든 AVI를 고르세요."))
    if tuple(found) != tuple(size):
        raise ValueError(tr("이어 만들 영상은 {0}×{1}입니다. '장편 영상'의 해상도를 같게 맞춰 주세요.", *found))
    if wan and sound:
        raise ValueError(tr("Wan은 무음 AVI에만 이어 만들 수 있습니다."))
    if not wan and not sound:
        raise ValueError(tr("이어 만들 영상에 소리가 없습니다. 소리가 있는 영상을 고르세요."))


def after(prior, made, check=lambda: None, *, overlap=False):
    """The video joined to a film, then the film: one AVI beside the film."""
    from video import join_videos

    dest = made.with_name(f"{made.stem}-continued.avi")
    join_videos([prior, made], dest, check, skip_first={1} if overlap else ())
    return dest


def scene_lines(n):
    """The scenes someone wrote, one per line: a long video makes one scene of each line."""
    return "\n".join(" ".join(x.split()) for x in n["parts"] if x.strip())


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
            return max(1, round(new_frames(target["frames"], False, target["model"]) / 24))
    return 4


def story_writer(flow, n, fallback):
    return next((a["llm"] for a in inputs(flow, n, "text")
                 if a.get("llm") and a.get("task") == "scenes"), fallback)


def missing_file(flow, todo, source):
    """A file some step will open that is not there. Found now, not after an hour of work."""
    for n in todo:
        if inputs(flow, n, "image") and inputs(flow, n, "video"):
            continue  # Only one of them may stay, which problem() says.
        for a in inputs(flow, n, "image"):
            if a["type"] != "open":
                continue
            if a["path"] and not Path(a["path"]).is_file():
                return tr("이미지 파일을 찾을 수 없습니다."), a["id"]
            if not a["path"] and not source:
                return tr("시작할 이미지가 없습니다. 이미지 스튜디오에서 먼저 선택하세요."), a["id"]
        for a in inputs(flow, n, "video"):
            if a["type"] == "clip" and not a["path"]:
                return tr("먼저 AVI 파일을 선택하세요."), a["id"]
            if a["type"] == "clip" and not Path(a["path"]).is_file():
                return tr("영상 파일을 찾을 수 없습니다."), a["id"]
        guides = n.get("guides") or {}
        for path in [guides.get("character"), guides.get("style")]:
            if path and not Path(path).is_file():
                return tr("공통 기준 이미지를 찾을 수 없습니다. 다시 고르세요."), n["id"]
        for number, slot in guides.get("slots", {}).items():
            if slot.get("path") and not Path(slot["path"]).is_file():
                return tr("{0}번 장면의 기준 이미지를 찾을 수 없습니다. 다시 고르세요.", number), n["id"]
    return None


def problem(w, flow, prompt="", source=True):
    """Why a workflow can't run now and the node to look at, or None."""
    entries, todo = w.image_access.entries(), draws(flow)
    if not todo:
        return tr("이미지나 영상을 만드는 상자를 추가하세요."), ""
    lost = missing_file(flow, todo, source)
    if lost:
        return lost
    written = writers(flow)
    for n in todo:
        at = n["id"]
        if n["type"] in WRITERS:
            seen = inputs(flow, n, "image")
            if any(a["type"] != "open" for a in seen):
                return tr("글쓰기 상자에는 '이미지 열기' 상자의 이미지만 이을 수 있습니다."), at
            if len(seen) > WRITER_PICTURES:
                return tr("글쓰기 상자에는 이미지를 {0}장까지 이을 수 있습니다.", WRITER_PICTURES), at
            key = n.get("llm") or w.model.currentData()
            if seen and key and not supports_vision(w.catalog, key):
                return tr("이미지를 보려면 Vision이 설치된 Gemma 4 또는 Qwen4 모델을 선택하세요."), at
            if n.get("llm"):
                if w.model.findData(n["llm"]) < 0:
                    return tr("글 쓸 모델을 찾을 수 없습니다. 다시 고르세요."), at
            elif not w.model.currentData():
                return tr("글을 쓸 대화 모델을 먼저 고르세요."), at
            if not incoming(flow, n, prompt, written):
                if any(a["type"] == "ask" for a in inputs(flow, n, "text")):
                    return tr("무엇을 쓸지 적으세요."), at
                return tr("'그릴 것'이나 '고정 문구'를 이어 주세요."), at
            if n["type"] == "write" and n["task"] == "free" and not n["words"].strip():
                return tr("LLM에게 시킬 일을 적으세요."), at
            continue
        if n["type"] == "hires_video" and is_wan(n["model"]):
            return tr("Wan 2.2 I2V는 첫 이미지를 연결한 영상 생성 단계에서 사용하세요."), at
        if n["type"] == "long_video":
            mode = n.get("story_mode", "normal")
            if mode != "normal":
                key = story_writer(flow, n, w.model.currentData())
                if not key:
                    return tr("맥락 검수에 사용할 글쓰기 모델을 선택하세요."), at
                if mode == "precise" and not supports_vision(w.catalog, key):
                    return tr("정밀 연속성에는 Vision이 설치된 Gemma 4 또는 Qwen4 모델이 필요합니다."), at
            if n["model"] not in VIDEO_MODELS:
                return tr("영상 모델을 선택하세요."), at
            if w.store.missing(n["model"]):
                return tr("영상 모델이 없습니다. 모델 관리의 영상에서 받으세요."), at
            before, films_in = inputs(flow, n, "image"), inputs(flow, n, "video")
            if is_wan(n["model"]):
                g = n.get("guides") or {}
                if not (before or films_in or g.get("character") or g.get("style")
                        or g.get("slots", {}).get("1", {}).get("path")):
                    return tr("Wan은 시작 이미지를 연결하거나 1번 장면에 기준 이미지를 지정하세요."), at
                if n.get("steps") == 1:
                    return tr("Wan은 자동 또는 2~200스텝을 선택하세요."), at
            if films_in and before:
                return tr("시작 이미지와 이어 만들 영상 중 하나만 이어 주세요."), at
            if films_in and films_in[0]["type"] == "clip":
                if not films_in[0]["path"]:
                    return tr("먼저 AVI 파일을 선택하세요."), films_in[0]["id"]
                try:
                    from video_local import file

                    fits(file(films_in[0]["path"]), tuple(map(int, n["size"].split("x"))), is_wan(n["model"]))
                except ValueError as exc:
                    return str(exc), at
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
                            return tr("먼저 AVI 파일을 선택하세요."), src["id"]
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
            if n.get("upscale_kind") == "pid":
                import pid_image
                try:
                    pid_image.command(w.store.root / "Image/PiD", ".", ".", n["factor"])
                except RuntimeError as error:
                    return str(error), at
            continue
        entry = entries.get(n["model"])
        if n["type"] in ("video", "hires_video"):
            if n["model"] not in VIDEO_MODELS:
                return tr("영상 모델을 선택하세요."), at
            if is_wan(n["model"]):
                if not before:
                    return tr("Wan 2.2 I2V에는 시작 이미지를 연결하세요."), at
                if set(n["options"]) - {"steps"}:
                    return tr("Wan 2.2 I2V용으로 영상 설정을 다시 선택하세요."), at
            missing = w.store.missing(n["model"])
            if n["type"] == "video" and inputs(flow, n, "video"):
                from model_store import supports_ref2va

                if before:
                    return tr("참조 영상과 첫 이미지는 함께 쓸 수 없습니다. 하나만 이으세요."), at
                if len(inputs(flow, n, "video")) > 3:
                    return tr("참조 영상은 3개까지 이을 수 있습니다."), at
                if not supports_ref2va(n["model"]) and not n["options"].get("checkpoint"):
                    return tr("참조 영상은 10Eros 같은 8단계 모델이나 Ref2VA 모델 파일이 있어야 합니다."), at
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
        elif n["type"] == "edit" and len(inputs(flow, n, "image")) > 1:
            from krea_refs import MOST

            if not entry.get("krea"):
                return tr("이미지 여러 장을 참조하려면 Krea 2 계열 모델을 고르세요."), at
            if len(inputs(flow, n, "image")) > MOST + 1:
                return tr("이미지는 {0}장까지 이을 수 있습니다.", MOST + 1), at
            if not w.edit_lora():
                return tr("여러 장 참조에는 Krea 2 수정 LoRA가 필요합니다. 모델 관리에서 받으세요."), at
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
    return any(n["type"] == "enlarge" and n.get("upscale_kind") != "pid" for n in flow["nodes"])


def films(flow):
    return any(
        n["type"] in ("video", "long_video", "frame", "hires_video", "export", "clip")
        for n in flow["nodes"]
    )


def only_pictures(flow):
    """Whether every result is a picture, which is all a chat reply can show."""
    return all(n["type"] in ("make", "edit", "enlarge") for n in results(flow))


def cost(flow):
    """Pictures the image model has to draw."""
    return sum(n["type"] in ("make", "edit") for n in flow["nodes"])


def runs_folder(access, flow):
    """Where a workflow keeps finished parts of long steps until it is done."""
    return access.out / "workflow-runs" / re.sub(r"[^0-9A-Za-z_-]", "", flow["id"])[:40]


def run_folder(access, flow, n, *made_from):
    """The parts of one step for these inputs. Other inputs start over."""
    key = hashlib.sha1(json.dumps(made_from, ensure_ascii=False).encode()).hexdigest()[:12]
    if flow.get("_draft_for"):
        flow = dict(flow, id=flow["_draft_for"])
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
    from long_video import scenes_in

    access, entries, todo = w.image_access, w.image_access.entries(), draws(flow)

    def new_file():
        seed = secrets.randbelow(2147483647)
        return seed, access.out / f"{time.strftime('%Y%m%d-%H%M%S')}-{seed}.png"

    # Write and translate first. The language model has to leave the GPU before drawing.
    from continuity import MOTION, PROFILE, cache, compose

    profiles, scripts = {}, {}
    locked_writers = {
        src["id"] for target in todo if target.get("consistent")
        for src in inputs(flow, target, "text") if src.get("task") == "scenes"
    }
    texts, known, written, pictures = {}, {}, {}, {}
    for n in todo:
        if n["type"] not in WRITERS:
            continue
        w.check()
        tell("running", n)
        w.writerKey = n.get("llm") or None  # None: the chat model.
        w.writerHeat = n.get("heat", 0.7)
        text = "\n\n".join(incoming(flow, n, prompt, written))
        seen = writer_pictures(flow, n, source, raw)
        look = [hashlib.sha1(x).hexdigest() for x in seen]
        if n["type"] == "novel":
            from novel import write as write_novel

            folder = run_folder(access, flow, n, text, n["chapters"], n["length"], n["words"], n["lang"], look)
            made = write_novel(
                w, text, n["chapters"], n["length"], n["words"], folder,
                lambda at, count: tell(
                    "running", n,
                    text=tr("줄거리 쓰는 중") if at < 0 else tr("{0}/{1}장 쓰는 중", at + 1, count),
                ),
                n["lang"], seen,
            )  # fmt: skip
        else:
            seconds = scene_seconds(flow, n)
            folder = run_folder(access, flow, n, n["task"], text, n["count"], seconds, n["words"], look)
            instruction = n["words"]
            if n["id"] in locked_writers:
                folder = cache(access, run_folder(
                    access, flow, n, "visual-v2", text, n["count"], seconds, instruction,
                    look, w.writerKey or w.model.currentData(), w.writerHeat,
                ))
                folder.mkdir(parents=True, exist_ok=True)
                profile = folder / "appearance.txt"
                if not profile.is_file():
                    description = w.write_text("free", text, 1, seconds, PROFILE, *([seen] if seen else []))
                    profile.write_text(" ".join(description.split()[:26]), "utf8")
                profiles[n["id"]] = profile.read_text("utf8")
                instruction = " ".join((instruction, MOTION, profiles[n["id"]])).strip()
            kept = folder / "written.txt"
            if n["task"] == "scenes" and n.get("script_mode","normal") != "normal":
                target = next((t for t in todo if t["type"]=="long_video"
                               and n in inputs(flow,t,"text")),None)
                from scene_guides import durations
                timing = durations(target, n["count"])
                key = w.writerKey or (getattr(w,"running",None) or {}).get("key") or w.model.currentData()
                folder = cache(access,run_folder(access,flow,n,storyboard.WRITER_VERSION,
                    text, instruction, timing, look, key, w.writerHeat, n["script_mode"],n["pace"],n["camera"]))
                plan = storyboard.write_scenes(w,key,folder,n,text,instruction,timing,seen)
                scripts[n["id"]] = (plan,timing)
                made = "\n".join(storyboard.planned(plan))
                storyboard.save_text(folder / "written.txt", made)
            else:
                made = kept.read_text("utf8") if kept.is_file() else None
                count = n["count"]
                for attempt in range(2):
                    if made is not None and (n["task"] != "scenes" or len(scenes_in([made])) == count):
                        break
                    w.check()
                    hint = instruction
                    if made is not None:
                        hint += (f" Previous draft had {len(scenes_in([made]))} clips. Rewrite the entire "
                                 f"sequence in exactly {count} lines. Spread the beats over all lines, "
                                 "keeping the same ending. Do not pad by replaying actions.")
                    made = w.write_text(n["task"], text, count, seconds, hint, *([seen] if seen else []))
                if n["task"] == "scenes" and len(scenes_in([made])) != count:
                    raise ValueError(tr("요청한 {0}장면 중 {1}장면만 작성되어 영상 생성을 중단했습니다. 대본 연속성 강화 모드를 사용해 보세요.", count, len(scenes_in([made]))))
                if not kept.is_file() or kept.read_text("utf8") != made:
                    folder.mkdir(parents=True, exist_ok=True)
                    storyboard.save_text(kept, made)
        written[n["id"]] = made
        seed, out = new_file()
        out = out.with_suffix(".txt")
        out.write_text(made.rstrip("\n") + "\n", "utf8")
        pictures[n["id"]] = out, None, None
        tell("done", n, out, made)
    w.writerKey = w.writerHeat = None
    if flow.get("_draft_for"):
        return [pictures[n["id"]][0] for n in todo if n["type"] in WRITERS]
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
            from long_video import default_steps, film

            before = inputs(flow, n, "image")
            first, prior = None, None
            if inputs(flow, n, "video"):  # Go on from the last frame of this video.
                prior = Path(pictures[inputs(flow, n, "video")[0]["id"]][0])
                fits(prior, tuple(map(int, n["size"].split("x"))), is_wan(n["model"]))
                first = frame_image(prior, "last")
            elif before:
                path, data, _ = pictures[before[0]["id"]]
                first = QImage.fromData(data) if path is None else QImage(str(path))
                if first.isNull():
                    raise RuntimeError(tr("이미지 파일을 열 수 없습니다."))
            common = n["words"].strip()
            lines = scenes_in(incoming(flow, n, prompt, written))
            if not lines:
                raise ValueError(tr("생성할 장면 설명이 없습니다."))
            mode = n.get("story_mode", "normal")
            options = {}
            shared = [profiles.get(a["id"], "") for a in inputs(flow, n, "text")]
            look = hashlib.sha1(png(first)).hexdigest() if first is not None else ""
            extra = ()
            if n.get("consistent"):
                options = {k: n[k] for k in ("retries", "color_match", "redo")}
                extra = (n["retries"], n["color_match"])

            def format_scene(action):
                if n.get("consistent"):
                    return compose([action], common, shared)[0]
                return action + (" " + common if common else "")

            if mode != "normal":
                default_key = (getattr(w, "running", None) or {}).get("key") or w.model.currentData()
                key = story_writer(flow, n, default_key)
                from scene_guides import durations
                seconds = durations(n, len(lines))
                context = " ".join(x for x in [common, *shared] if x)
                folder = cache(access, run_folder(access, flow, n, storyboard.VERSION, lines,
                                                 seconds, context, key, look))
                sources = inputs(flow,n,"text")
                writer_node = sources[0] if len(sources)==1 else None
                prepared = scripts.get(writer_node["id"]) if writer_node else None
                direction = ""
                if prepared and prepared[1] == seconds:
                    # Keep the writer's state even with zero reviews. Vision may still adjust it.
                    plan = prepared[0]
                    direction = storyboard.PACES[writer_node["pace"]] + " " + storyboard.CAMERAS[writer_node["camera"]]
                else:
                    plan = storyboard.review(w, key, folder, lines, seconds, context)
                lines = storyboard.planned(plan)
                extra += (storyboard.VERSION, mode, key, plan)
                if mode == "precise" and direction:
                    extra += (direction,)
                if mode == "precise":
                    def adjust(index, frame, previous):
                        return format_scene(storyboard.refine(w, key, frame, previous, plan[index], seconds[index], direction))
                    options["adjust"] = adjust
            scenes = [format_scene(line) for line in lines]
            guides = n.get("guides")
            if guides:
                from scene_guides import signature
                shared_signature, slots = signature(guides, len(scenes))
                extra += ("scene-guides-v1", shared_signature)
                options["slot_hashes"] = slots
                options["guides"] = guides
                if mode == "precise" and n.get("consistent"):
                    options["audit_key"] = key
            if options.get("redo") and n.get("only_scene"):
                options["only_scene"] = True
            custom_steps = n.get("steps", 0)
            if custom_steps and custom_steps != default_steps(n["model"]):
                extra += ("steps", custom_steps)
            keep = run_folder(access, flow, n, n["model"], scenes, n["size"], n["frames"], n["seed"], look, *extra)
            if guides or n.get("consistent") or mode != "normal":
                keep = cache(access, keep)
            if custom_steps:
                options["steps"] = custom_steps
            made = film(
                w, n["model"], scenes, tuple(map(int, n["size"].split("x"))),
                n["frames"], seed, first,
                lambda at, count: tell("running", n, text=tr("장면 {0}/{1}", at + 1, count)),
                keep, **options,
            )  # fmt: skip
            if prior is not None:
                custom_start = (guides or {}).get("slots", {}).get("1", {}).get("path")
                made = after(prior, made, w.check, overlap=is_wan(n["model"]) and not custom_start)
            pictures[n["id"]] = made, None, None
            tell("done", n, made, str(keep) if n.get("consistent") or mode != "normal" else "")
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
            options = n["options"]
            clips = [pictures[x["id"]][0] for x in inputs(flow, n, "video")]
            if clips:  # Videos to follow: movement, look and voice.
                from video_local import ref_options

                options = dict(options, **ref_options(w.store.root, clips, access.out / "ref-videos"))
            made = w.film(
                n["model"],
                texts[n["id"]],
                size,
                n["frames"],
                seed,
                first,
                n["audio"],
                options,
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
            made = w.extras.enlarge_file(path, n["factor"], w.extras.upscaler(drawn, n.get("upscale_kind", "")))
            pictures[n["id"]] = made, None, drawn
            tell("done", n, made)
            continue
        entry, text = entries[n["model"]], texts[n["id"]]
        job = dict(entry=entry, prompt=text, negative=NEGATIVE)
        picture, strength, options = None, 0, {}
        if n["type"] == "make":
            job["size"] = shape_size(n["shape"], entry)
            options = {"hires": n["hires"]} if n["hires"] else {}
        else:
            job.update(source=path, raw=data, strength=CHANGES[n["change"]])
            picture, job["size"] = access.reference(job)
            strength = job["strength"]
        refs = []
        for x in before[1:] if n["type"] == "edit" else []:  # More pictures to follow.
            p, d, _ = pictures[x["id"]]
            image = QImage.fromData(d) if p is None else QImage(str(p))
            if image.isNull():
                raise RuntimeError(tr("이미지 파일을 열 수 없습니다."))
            refs.append(image)
        started = w.draw(
            entry, text, [str(x) for x in job["size"]], seed, NEGATIVE,
            picture, out, w.cancel, strength, options, refs,
        )  # fmt: skip
        access.describe(job, out, seed)
        w.extras.describe(out, options)
        w.usage.image(entry["name"], started, picture is not None)
        pictures[n["id"]] = out, None, entry
        tell("done", n, out)
    return [pictures[n["id"]][0] for n in results(flow)]
