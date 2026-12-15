"""What the 'write' step asks the language model to do."""

import re

TASKS = ("scenes", "prompt", "free")

SCENES = (
    "You write the shots of one long video that a video model makes clip by clip. "
    "Each clip lasts about {seconds} seconds and goes on exactly from the last moment "
    "of the clip before, in the same shot. Write exactly {count} lines, one clip per "
    "line, in English, with no numbers, titles or other text. In each line say in one "
    "or two sentences what happens and moves during that clip, how the camera moves, "
    "and what is heard: sounds, music or words spoken. The model reads each line on "
    "its own, so name the characters and their look, the place and the light again in "
    "every line. Let the story move on gradually from clip to clip, with no cuts."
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
    return "\n".join(found[:count])
