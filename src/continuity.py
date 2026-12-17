"""Visual continuity for single-shot workflows. No second model during rendering."""

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from video import frame_image

PROFILE = (
    "Produce one compact English visual reference, at most 22 words on one line. "
    "Use the supplied image as ground truth when present. Describe only stable "
    "visible traits: character identities, hair, facial features, clothing, proportions, "
    "art medium, line weight, shading and palette. Omit poses, motion, framing, "
    "dialogue and temporary lighting. Do not invent details or add headings."
)
MOTION = (
    "Keep the supplied visual reference unchanged. Focus on motion, sound and timing. "
    "Begin each action where the preceding line ends. Maintain screen direction and "
    "camera velocity. No new stylistic descriptions, cuts or resets."
)
LOCK = (
    "Continuous shot, same characters and style."
)


def cache(access, folder):
    """Completed renders survive cleanup of transient workflow steps."""
    return Path(access.out) / "workflow-continuity" / folder.parent.name / folder.name


def compose(lines, common, profiles):
    prefix = " ".join(dict.fromkeys(x for x in (common, *profiles, LOCK) if x))
    return [f"{line} {prefix}" for line in lines]


def pixels(image):
    small = image.scaled(32, 18, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return rgb(small)


def rgb(image):
    converted = image.convertToFormat(QImage.Format_RGB888)
    return bytes(converted.constBits())


def means(data):
    return tuple(sum(data[c::3]) / (len(data) // 3) for c in range(3))


def distance(a, b):
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def assess(out, previous, anchor, frames):
    """Coarse cut/colour heuristics only. Discount normal adjacent-frame motion."""
    start = pixels(frame_image(out, "first"))
    second = pixels(frame_image(out, 2))
    end = pixels(frame_image(out, "last"))
    prior = pixels(QImage(str(previous)))
    ref = pixels(QImage(str(anchor)))
    jump = distance(start, prior)
    motion = distance(second, start)
    # A scene can continue cleanly and then abruptly cut a few frames later.
    early = distance(pixels(frame_image(out, min(7, frames))), start)
    drift = distance(means(end), means(ref))
    excess = max(0, jump - motion * 1.4, early * 0.55 - motion * 2)
    score = max(excess / 32, drift / 60)
    return {
        "score": round(score, 3),
        "jump": round(jump, 2),
        "motion": round(motion, 2),
        "early": round(early, 2),
        "palette": round(drift, 2),
    }


@lru_cache(maxsize=25)
def lut(offset):
    return bytes(max(0, min(255, i + offset)) for i in range(256))


def match_color(previous, current):
    """Match small RGB offsets at the cut, fading the correction over 24 frames."""
    before = means(pixels(frame_image(previous, "last")))
    after = means(pixels(frame_image(current, "first")))
    delta = [max(-12, min(12, round(a - b))) for a, b in zip(before, after)]
    if not any(delta):
        return None

    def apply(image, index):
        if index >= 24:
            return image
        data = bytearray(rgb(image))
        for channel, value in enumerate(delta):
            data[channel::3] = data[channel::3].translate(
                lut(round(value * (24 - index) / 24))
            )
        return QImage(
            data,
            image.width(),
            image.height(),
            len(data) // image.height(),
            QImage.Format_RGB888,
        ).copy()

    return apply
