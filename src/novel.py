"""Long novels, written one chapter at a time so a local model can go past its
reply limit. An outline comes first, then each chapter from the outline and the
end of the chapter before. Every chapter is saved as soon as it is written, so a
stopped novel goes on from where it stopped.
"""

import json
import re

from lang import tr

LENGTHS = (800, 1500, 2500)  # Words in one chapter.
CHAPTERS = range(1, 101)
CARRY = 2000  # Characters of the chapter before that the next one sees.

OUTLINE = (
    "You plan a novel. On the first line write its title. Then write exactly "
    "{count} lines, one for each chapter in order, each saying in one or two "
    "sentences what happens in that chapter. Let the story build up and reach a "
    "clear ending in the last chapter. {language} "
    "No numbers, headings or other text."
)
PICTURES = (
    " Pictures come with the idea: base the characters, places and look on them, "
    "and name what they show in the plan so later chapters keep it."
)
LANGUAGES = ("", "Korean", "English", "Chinese", "Japanese")  # "": as the idea is written.


def language(lang, of="the idea"):
    return f"Write in {lang}." if lang else f"Write in the same language as {of}."
CHAPTER = (
    "You are writing a novel one chapter at a time. Write chapter {at} of {count} "
    "in full: about {words} words of finished prose, with dialogue where it fits. "
    "Follow the plan for this chapter, go on smoothly from where the chapter before "
    "ended, and keep names, facts and tone the same. "
    "{ending} {language} "
    "Start with the line '{heading}'. Output only the chapter."
)


def outline_messages(idea, count, instruction="", lang="", pictures=False):
    system = OUTLINE.format(count=count, language=language(lang)) + (PICTURES if pictures else "")
    if instruction.strip():
        system += " Also follow this: " + instruction.strip()
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": idea},
    ]


MORE = (
    "You are planning a novel and the plan was cut short. Write the plan for the "
    "next {count} chapters only, one line for each in order, each saying in one or "
    "two sentences what happens. Go on from the chapters already planned and lead "
    "to {ending}. {language} No title, numbers, headings or other text."
)


def outline_tokens(count):
    """Room for the title and one or two sentences per chapter; Korean takes more tokens."""
    return min(16384, 1024 + 160 * count)


def more_messages(idea, title, plan, count, instruction="", lang=""):
    """The request for the plan lines still missing after plan."""
    left = count - len(plan)
    ending = "a clear ending in the last chapter" if left else "the end"
    system = MORE.format(count=left, ending=ending, language=language(lang))
    if instruction.strip():
        system += " Also follow this: " + instruction.strip()
    done = "\n".join(f"{i + 1}. {x}" for i, x in enumerate(plan))
    user = f"Idea:\n{idea}\n\nTitle: {title}\n\nChapters planned so far:\n{done}\n\nNow plan chapters {len(plan) + 1} to {count}."
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def clean_reply(reply):
    return re.sub(r"(?s)<think>.*?</think>", "", reply or "").strip()


def plan_lines(reply):
    """The model's plan lines, without chapter numbers."""
    from long_video import scenes_in

    lines = scenes_in([clean_reply(reply)])
    lines = [
        re.sub(
            r"^\s*(?:#+\s*)?(?:(?:chapter\s*\d+|제?\s*\d+\s*장)\s*[:.)-]?)?\s*", "", x, flags=re.I
        ).strip()
        for x in lines
    ]
    return [x for x in lines if x]


NUMBERED = re.compile(r"^\s*(?:#+\s*)?(?:chapter\s*|제\s*)?(\d+)\s*(?:장)?\s*[:.)-]", re.I)


def new_lines(reply, title, plan):
    """Plan lines in a continuation that are new: not the title again, not a chapter
    numbered as one already planned, and not a line already there."""
    known = {squash(x) for x in plan} | {squash(title)}
    found = []
    for raw in clean_reply(reply).splitlines():
        number = NUMBERED.match(raw)
        if number and int(number.group(1)) <= len(plan):
            continue  # A planned chapter told again.
        line = plan_lines(raw)
        if line and squash(line[0]) not in known:
            found.append(line[0])
            known.add(squash(line[0]))
    return found


def squash(text):
    return re.sub(r"[\W_]+", "", text).lower()


def read_outline(reply, count):
    """The title and one plan line per chapter, from the model's outline."""
    lines = plan_lines(reply)
    title = ""
    first = lines[0] if lines else ""
    named = len(first) < 40 and not first.endswith((".", "!", "?", "。"))
    if len(lines) > count or (len(lines) > 1 and named):
        title = re.sub(r"^(?:title|제목)\s*[:：]\s*", "", lines.pop(0), flags=re.I)
        title = title.strip("\"'“”《》「」*# ")
    return title, lines[:count]


def chapter_messages(title, plan, at, words, before="", instruction="", lang=""):
    """The request for chapter at (counted from 0)."""
    count = len(plan)
    heading = tr("제{0}장", at + 1)  # Not "{0}장": that one counts pictures.
    ending = (
        "This is the last chapter: bring the story to its end."
        if at == count - 1
        else "The story goes on after this chapter, so do not end it here."
    )
    system = CHAPTER.format(
        at=at + 1, count=count, words=words, ending=ending, heading=heading,
        language=language(lang, "the plan"),
    )  # fmt: skip
    if instruction.strip():
        system += " Also follow this: " + instruction.strip()
    plan_text = "\n".join(f"{i + 1}. {x}" for i, x in enumerate(plan))
    user = f"Title: {title}\n\nPlan:\n{plan_text}\n\n"
    if before:
        user += f"The chapter before ended like this:\n...{before[-CARRY:]}\n\n"
    user += f"Now write chapter {at + 1}: {plan[at]}"
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def tokens_for(words):
    """Room for one chapter. Korean and Chinese take more tokens per word."""
    return min(8192, words * 3 + 1000)


def joined(title, chapters):
    head = [title, ""] if title else []
    return "\n".join(head + ["\n\n".join(x.strip() for x in chapters)]).strip() + "\n"


def write(w, idea, count, words, instruction, folder, tell=lambda at, count: None, lang="", images=()):
    """Write the novel into folder, keeping what an earlier run already wrote.
    Runs on the work thread. Returns the whole text."""
    w.keepVision = True  # One engine for the outline with pictures and every chapter.
    try:
        return written(w, idea, count, words, instruction, folder, tell, lang, images)
    finally:
        w.keepVision = False


def written(w, idea, count, words, instruction, folder, tell, lang, images):
    folder.mkdir(parents=True, exist_ok=True)
    outline = folder / "outline.json"
    if outline.is_file():
        title, plan = json.loads(outline.read_text("utf8"))
    else:
        w.check()
        tell(-1, count)
        reply = w.complete(
            outline_messages(idea, count, instruction, lang, bool(images)),
            outline_tokens(count), tr("장편소설 · 줄거리"), **({"images": images} if images else {}),
        )  # fmt: skip  # Only the outline looks at the pictures; it names what they show.
        title, plan = read_outline(reply, count)
        if not plan:
            raise RuntimeError(tr("LLM이 쓴 글이 비어 있습니다. 다시 실행해 보세요."))
        for _ in range(3):  # A plan cut short: ask for the chapters still missing.
            if len(plan) >= count:
                break
            if len(plan) > 1:
                plan.pop()  # The last line may have been cut midway.
            w.check()
            reply = w.complete(
                more_messages(idea, title, plan, count, instruction, lang),
                outline_tokens(count - len(plan)), tr("장편소설 · 줄거리 이어 쓰기"),
            )  # fmt: skip
            more = new_lines(reply, title, plan)[: count - len(plan)]
            if not more:
                break
            plan += more
        if len(plan) < count:
            raise RuntimeError(tr("줄거리가 {0}장 중 {1}장만 나왔습니다. 다시 실행해 보세요.", count, len(plan)))
        outline.write_text(json.dumps([title, plan], ensure_ascii=False), "utf8")
    chapters = []
    for at in range(len(plan)):
        part = folder / f"{at + 1:03}.txt"
        if part.is_file():
            chapters.append(part.read_text("utf8"))
            continue
        w.check()
        tell(at, len(plan))
        reply = w.complete(
            chapter_messages(title, plan, at, words, chapters[-1] if chapters else "", instruction, lang),
            tokens_for(words),
            tr("장편소설 · {0}/{1}장", at + 1, len(plan)),
        )  # fmt: skip
        text = clean_reply(reply)
        if not text:
            raise RuntimeError(tr("LLM이 쓴 글이 비어 있습니다. 다시 실행해 보세요."))
        part.write_text(text + "\n", "utf8")
        chapters.append(text)
    return joined(title, chapters)
