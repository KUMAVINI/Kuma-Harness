"""What the 'write' step asks the language model to do."""

import re

TASKS = ("scenes", "prompt", "free")

SCENES = (
    "You write the shots of one long video that a video model makes clip by clip. "
    "Each clip lasts about {seconds} seconds and goes on exactly from the last moment "
    "of the clip before, in the same shot. Write exactly {count} lines, one clip per "
    "line, in English, with no numbers, titles or other text. In each line say in one "
    "or two sentences what happens and moves during that clip, how the camera moves, "
    "and what is heard: sounds, music or words spoken. Identify subjects clearly. "
    "Describe changes from the previous state without repeating static descriptions. "
    "Keep intentional holds. Do not replay completed actions. Reserve the ending "
    "for the final line. No cuts."
)
PROMPT = (
    "Rewrite the idea as one detailed English prompt for an image or video model: "
    "subject, look, place, light, camera, and for a video the movement and sound. "
    "Output only the prompt."
)
FREE = "Do what the instruction says with the text. Output only the result."


def messages(task, text, count=6, seconds=4, instruction=""):
    """The request for one write step."""
    if task == "scenes":
        system = SCENES.format(count=count, seconds=seconds)
        if instruction.strip():
            system += " Also follow this: " + instruction.strip()
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": text},
        ]
    if task == "prompt":
        extra = "\n\nAlso: " + instruction.strip() if instruction.strip() else ""
        return [
            {"role": "system", "content": PROMPT},
            {"role": "user", "content": text + extra},
        ]
    return [
        {"role": "system", "content": FREE},
        {"role": "user", "content": f"Instruction: {instruction}\n\nText:\n{text}"},
    ]


def answer(task, reply, count=6):
    """The usable part of the reply: thinking and stray lines left out."""
    reply = re.sub(r"(?s)<think>.*?</think>", "", reply).strip()
    if task != "scenes":
        return reply
    from long_video import scenes_in

    found = [x for x in scenes_in([reply]) if len(x.split()) >= 4]
    if len(found) == 1 and count > 1:
        found = regroup(found, count)
    return "\n".join(found[:count])


def regroup(lines, count):
    """Some models put every scene in one paragraph. Share its sentences out
    evenly so the film still gets the scenes asked for."""
    sentences = [
        x.strip()
        for line in lines
        for x in re.split(r"(?<=[.!?。！？])\s+|;\s+", line)
        if len(x.split()) >= 3
    ]
    if len(sentences) <= len(lines):
        return lines
    count = min(count, len(sentences))
    cut = [round(i * len(sentences) / count) for i in range(count + 1)]
    return [" ".join(sentences[a:b]) for a, b in zip(cut, cut[1:])]
