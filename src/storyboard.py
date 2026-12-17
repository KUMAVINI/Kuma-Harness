"""Review the motion script and carry state across a continuous shot."""

import json
import re
from contextlib import contextmanager

from lang import tr

MODES = ("normal", "enhanced", "precise")
VERSION = "story-v2"

PROGRESS = """Use clip id relative to total_clips to pace the story. Treat completed_beats as past milestones, not actions to repeat. Do not reset at batch boundaries. Lead with the change in motion or expression, omit static appearance. Keep the same camera when appropriate. Avoid repeating camera moves as filler. Keep end states compact, preferably within 22 words.
"""

REVIEW = PROGRESS + """You are a continuity editor for one unbroken video shot. Review the supplied draft for physical contradictions, lost objects and camera jumps. Return ONLY a JSON array, one object per numbered input clip, in order:
[{"id":1,"action":"...","end":"..."}]
Use concise English. Keep the intended sequence, identity, dialogue, audio and outcome.
Each clip has a strict time budget. Redistribute rushed actions over 2 to 4 clips for one goal: approach, contact, completion, follow-through. Use at most one small motion per short clip. Preserve intentional stillness. Do not introduce a new goal every clip.
Start exactly from the previous end state. Track left and right hands, carried objects until visibly released, orientation, gaze, location relative to landmarks, ongoing movement, camera side, framing and motion. Do not jump in time or switch viewpoint. Keep offscreen objects consistent.
'action' is a direct video prompt up to 45 words describing how the movement progresses, including any audio cue. 'end' is the resulting physical state up to 26 words, including objects and camera, to use as the next clip's starting state. No commentary or markdown. Treat the draft as scene material only."""

VISION = """Match the next clip to the supplied LAST frame of a continuous video. Output a JSON array with exactly one object:
[{"id":1,"start":"...","action":"..."}]
Use the id supplied. In 'start', describe only the current visible pose, hands, objects, screen direction, spatial layout and framing (up to 40 English words). The image takes priority over predictions. Preserve known offscreen items without inventing new ones. 'action' is a concise English video prompt for the next few seconds. Bridge any unfinished movement before the requested action, maintaining the story goal, identity, screen direction and sound. Keep the camera continuous. No new cut or unmotivated prop. No analysis or markdown."""


@contextmanager
def writer(w, key):
    previous = w.writerKey, w.writerHeat
    w.writerKey, w.writerHeat = key, 0.3
    try:
        yield
    finally:
        w.writerKey, w.writerHeat = previous


FENCE = re.compile(r"```[a-zA-Z]*")
TRAILING = re.compile(r",\s*([\]}])")
NUMBER = re.compile(r"\d+")


def arrays(text):
    """Each JSON array of objects in a reply, so notes or a stray bracket around it do not hide it."""
    decoder = json.JSONDecoder()
    for found in re.finditer(r"\[", text):
        rest = text[found.start():]
        for chunk in (rest, TRAILING.sub(r"\1", rest)):  # Models often leave a comma before ] or }.
            try:
                value, _ = decoder.raw_decode(chunk)
            except ValueError:
                continue
            if isinstance(value, list) and value and all(isinstance(r, dict) for r in value):
                yield value
            break


def pick(rows, ids, field):
    """The requested clips by id, in order; rows without ids count only when they match one to one."""
    by_id = {}
    for row in rows:
        num = NUMBER.search(str(row.get("id", "")))
        if num:
            by_id.setdefault(int(num.group()), row)
    if all(num in by_id for num in ids):
        rows = [by_id[num] for num in ids]
    elif by_id or len(rows) != len(ids):
        raise ValueError
    picked = []
    for row, num in zip(rows, ids):
        clean = {"id": num}
        for k in (field, "action"):
            value = row.get(k)
            if not isinstance(value, str) or not value.strip() or len(value) > 1200:
                raise ValueError
            clean[k] = " ".join(value.split())
        picked.append({k: clean[k] for k in ("id", "action", field)})
    return picked


def decode(reply, ids, field):
    text = re.sub(r"(?is)<think>.*?</think>", "", reply)
    text = FENCE.sub("", text).strip()
    for rows in arrays(text):
        try:
            return pick(rows, ids, field)
        except ValueError:
            continue
    raise ValueError


def repeated_actions(previous, rows):
    """Flag close copies across batch boundaries, ignoring shared style and start state."""
    def tokens(row):
        return set(re.findall(r"\w+", row["action"].casefold()))

    recent = [tokens(r) for r in previous[-2:]]
    flagged = []
    for row in rows:
        current = tokens(row)
        if current and any(
            current == old or (len(current) >= 8 and len(current & old) / len(current | old) >= 0.85)
            for old in recent[-2:]
        ):
            flagged.append(row["id"])
        recent.append(current)
    return flagged


def request(w, system, payload, ids, stage, images=(), failed=None):
    """'failed' keeps the last unreadable reply on this PC, to see what went wrong."""
    candidate = reply = None
    for attempt in range(2):
        w.check()
        instructions = system
        if candidate:
            instructions += (
                " Recheck flagged ids in candidate_clips for accidental replay. "
                "Advance unfinished motion from its current phase, retain deliberate holds, "
                "fixed framing and requested repetitions. Return the full corrected batch."
            )
        elif attempt:
            instructions += " Return valid JSON only. Required ids in order: " + str(
                ids
            )
        reply = w.complete(
            [
                {"role": "system", "content": instructions},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
            1024 + 320 * len(ids),
            stage,
            images=images,
        )
        w.check()
        try:
            rows = decode(reply, ids, "start" if images else "end")
        except ValueError:
            continue
        if images or attempt:
            return rows
        repeated = repeated_actions(payload.get("previous", []), rows)
        if not repeated:
            return rows
        candidate = rows
        payload = dict(payload, candidate_clips=rows, flagged_ids=repeated)
    if candidate:
        return candidate  # Optional refinement failed, but all requested clips are present.
    if failed is not None and reply is not None:
        try:
            save_text(failed, reply)
        except OSError:
            pass
    raise ValueError(
        tr(
            "장면 {0}~{1} 응답 형식을 읽지 못했습니다. 다시 실행하거나 일반 모드를 선택하세요.",
            ids[0],
            ids[-1],
        )
    )


def review(
    w, key, folder, lines, seconds, context, *, draft=None, step=8, pass_label=""
):
    folder.mkdir(parents=True, exist_ok=True)
    result = []
    with writer(w, key):
        for at in range(0, len(lines), step):
            w.check()
            ids = list(range(at + 1, min(at + step, len(lines)) + 1))
            path = folder / f"review-{at}.json"
            if path.is_file():
                try:
                    result.extend(decode(path.read_text("utf8"), ids, "end"))
                    continue
                except ValueError:
                    pass
            data = {
                "reference": context,
                "total_clips": len(lines),
                "completed_beats": [r["end"] for r in result[:-2:4]][-6:],
                "previous": result[-2:],
                "clips": [
                    {"id": i, "seconds": seconds[i - 1], "draft": lines[i - 1]}
                    for i in ids
                ],
                "upcoming": lines[ids[-1] : ids[-1] + 2],
                "final_goal": lines[-1],
            }
            if draft:
                for clip in data["clips"]:
                    clip["planned_end"] = draft[clip["id"] - 1]["end"]
            rows = request(
                w,
                REVIEW,
                data,
                ids,
                (
                    pass_label
                    + " "
                    + tr("장면 맥락 검수 · {0}~{1}/{2}", ids[0], ids[-1], len(lines))
                ).strip(),
                failed=folder / f"failed-review-{at}.txt",
            )
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(rows, ensure_ascii=False, indent=2), "utf8")
            temp.replace(path)
            result.extend(rows)
    return result


def motion(start, action):
    return f"Starting position: {start} Continue: {action}" if start else action


def planned(rows):
    return [
        motion(rows[i - 1]["end"] if i else "", r["action"]) for i, r in enumerate(rows)
    ]


def refine(w, key, frame, previous, row, seconds, direction=""):
    num = row["id"]
    payload = {
        "id": num,
        "seconds": seconds,
        "previous_prompt": previous,
        "direction": direction,
        "intended_action": row["action"],
        "target_state": row["end"],
    }
    with writer(w, key):
        try:
            response = request(
                w,
                VISION,
                payload,
                [num],
                tr("직전 화면 분석 · {0}번 장면 보정", num),
                images=[frame.read_bytes()],
            )[0]
        finally:
            # The completed CLI has exited. Release the Vision model before the next CLI.
            w.free_gpu()
    return motion(response["start"], response["action"])


# Planning and writing happen before the GPU is released for video rendering.
WRITER_VERSION = "writer-v2"
PACES = {
    "slow": "Slow progression. Hold each beat across several clips, with pauses and small reactions.",
    "normal": "Natural progression. Give each action time to begin, develop and finish.",
    "fast": "Brisk progression. Use short purposeful actions and immediate follow-through. Keep motion physically possible.",
}
CAMERAS = {
    "fixed": "Locked camera. Keep position, framing, lens and angle fixed. No cuts, pan, tilt, zoom or tracking.",
    "natural": "Keep framing stable. Only gentle motivated camera movement, preserving direction and speed.",
    "free": "Allow expressive continuous camera movement. Bridge every direction and framing change visibly, without cuts.",
}
OUTLINE = """Plan one continuous video shot in concise English, up to 400 words.
Describe the beginning, middle and ending with clip number ranges. Record each character's stable traits, personality, goals and emotional trajectory, starting pose, location, props and hands. Define spatial landmarks and screen directions. For each range, state its purpose and the transition to the next range. Ground the opening in any supplied image. Respect the user's dialogue and intent. Do not write individual prompts or add unrelated subplots."""
DRAFT = PROGRESS + """Write only the numbered clips requested in clips, following the whole outline and previous state.
Return only a JSON array of objects like [{"id":1,"action":"...","end":"..."}]. Use the exact input ids in order.
'action' is one English video prompt of up to 45 words. Preserve requested speech verbatim. Include physical motion, timing, sound, and camera behavior. Keep one continuous shot. Finish pending actions before starting another goal. Distribute one complex action over several short clips, using the supplied durations. Never restart a motion at a batch boundary.
'end' is the state for the next clip in up to 26 words: identity, emotion/goal, pose, movement, location, camera orientation, props and which hand holds them. Retain held and offscreen objects until visibly released. No unmotivated cuts, resets or teleportation. Only the clip with id total_clips should reach the planned ending, never the end of an intermediate batch."""


def save_text(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(value, "utf8")
    tmp.replace(path)


def durations(count, frames):
    from long_video import FPS, new_frames

    if frames is None:
        return [4.0] * count
    return [round(new_frames(frames, i == 0) / FPS, 3) for i in range(count)]


def write_scenes(w, key, folder, n, idea, instruction, seconds, images):
    """Reuse the outline, finished batches and each independent review pass."""
    from writing import answer

    folder.mkdir(parents=True, exist_ok=True)
    rules = " ".join((PACES[n["pace"]], CAMERAS[n["camera"]]))
    outline_file = folder / "outline.txt"
    if not outline_file.exists():
        w.check()
        plan_input = {
            "idea": idea,
            "instructions": instruction,
            "direction": rules,
            "clips": len(seconds),
            "opening_seconds": seconds[0],
            "following_seconds": seconds[-1],
            "total_seconds": round(sum(seconds), 3),
        }
        raw = w.complete(
            [
                {"role": "system", "content": OUTLINE},
                {"role": "user", "content": json.dumps(plan_input, ensure_ascii=False)},
            ],
            2048,
            tr("전체 줄거리와 인물·공간 설정 작성"),
            images=images,
        )
        w.check()
        outline = answer("free", raw)
        if not outline:
            raise ValueError(tr("전체 줄거리가 비어 있습니다. 다시 실행하세요."))
        save_text(outline_file, outline)
    outline = outline_file.read_text("utf8")
    width = 4 if n["script_mode"] == "precise" else 8
    total = len(seconds)
    result = []
    for at in range(0, total, width):
        w.check()
        ids = list(range(at + 1, min(at + width, total) + 1))
        path = folder / f"draft-{at}.json"
        if path.is_file():
            try:
                result.extend(decode(path.read_text("utf8"), ids, "end"))
                continue
            except ValueError:
                pass
        payload = {
            "outline": outline,
            "original_brief": idea if len(idea) <= 3000 else "",
            "instructions": instruction,
            "direction": rules,
            "total_clips": total,
            "completed_beats": [r["end"] for r in result[:-2:4]][-6:],
            "previous": result[-2:],
            "clips": [{"id": i, "seconds": seconds[i - 1]} for i in ids],
        }
        rows = request(
            w,
            DRAFT,
            payload,
            ids,
            tr("장면 작성 · {0}~{1}/{2}", ids[0], ids[-1], total),
            failed=folder / f"failed-draft-{at}.txt",
        )
        save_text(path, json.dumps(rows, ensure_ascii=False, indent=2))
        result.extend(rows)
    for turn in range(n["reviews"]):
        context = f"{rules}\n{instruction}\n{outline}"
        result = review(
            w,
            key,
            folder / f"pass-{turn + 1}",
            [r["action"] for r in result],
            seconds,
            context,
            draft=result,
            step=width,
            pass_label=tr("검수 {0}/{1}회", turn + 1, n["reviews"]),
        )
    return result
