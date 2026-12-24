"""Non-destructive timeline. 120 ticks per second covers 24, 30 and 60 fps."""

import functools
import json
import re
import subprocess
import uuid
from pathlib import Path

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter
from lang import tr

HZ = 120
LANES = (tr("T1   자막"), tr("V2   오버레이"), tr("V1   영상"), tr("A1   오디오"))
COLORS = ("#eab56e", "#b19aff", "#6da9fc", "#50cfb0")
SIZES = {
    "1080p  ·  16:9": (1920, 1080),
    "720p  ·  16:9": (1280, 720),
    "세로  ·  9:16": (1080, 1920),
    "정사각  ·  1:1": (1080, 1080),
    "원본 맞춤": (512, 288),
    "540p  ·  16:9": (960, 540),
}
STILL = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
MEDIA = STILL | {
    ".mp4",
    ".mov",
    ".mkv",
    ".avi",
    ".webm",
    ".m4v",
    ".mp3",
    ".wav",
    ".flac",
    ".m4a",
    ".aac",
    ".ogg",
}
BASE = [
    "-hide_banner",
    "-nostdin",
    "-protocol_whitelist",
    "file,pipe",
    "-format_whitelist",
    "avi,mov,matroska,webm,wav,mp3,flac,aac,ogg,image2,png_pipe,jpeg_pipe,webp_pipe,bmp_pipe",
]


def local(path):
    p = Path(path)
    if (
        not p.is_absolute()
        or str(p).startswith(("\\\\", "//"))
        or p.suffix.lower() not in MEDIA
    ):
        raise ValueError(tr("로컬 영상, 사진 또는 오디오를 선택하세요."))
    return p


def probe(exe, path):
    p = local(path)
    r = subprocess.run(
        [
            str(exe),
            *BASE,
            "-i",
            str(p),
            "-map",
            "0:V:0?",
            "-frames:v",
            "1",
            "-an",
            "-vf",
            "scale=144:80:force_original_aspect_ratio=decrease",
            "-c:v",
            "mjpeg",
            "-f",
            "image2pipe",
            "pipe:1",
        ],
        check=False,
        capture_output=True,
        timeout=20,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    info = r.stderr.decode("utf8", "replace").split("Stream mapping:")[0]
    sound = "Audio:" in info
    still = p.suffix.lower() in STILL
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", info)
    if (not r.stdout and not sound) or (not still and not m):
        raise ValueError(tr("미디어를 읽을 수 없습니다."))
    length = (
        HZ * 5
        if still
        else round(HZ * (int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])))
    )
    if length <= 0:
        raise ValueError(tr("길이가 없는 파일입니다."))
    image = r.stdout
    if sound and not image and length <= HZ * 600:
        try:
            wave = subprocess.run(
                [
                    str(exe),
                    *BASE,
                    "-i",
                    str(p),
                    "-filter_complex",
                    "aformat=channel_layouts=mono,showwavespic=s=1600x90:colors=0x70ead1:scale=sqrt",
                    "-frames:v",
                    "1",
                    "-c:v",
                    "png",
                    "-f",
                    "image2pipe",
                    "pipe:1",
                ],
                capture_output=True,
                check=False,
                timeout=12,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            image = wave.stdout
        except subprocess.TimeoutExpired:
            pass
    dims = re.search(r"Video:[^\n]*?\b(\d{2,5})x(\d{2,5})\b", info)
    return {
        "pixels": [int(dims[1]), int(dims[2])] if dims else None,
        "path": str(p),
        "kind": "image" if still else "video" if r.stdout else "audio",
        "sound": sound,
        "length": length,
    }, image


def piece(asset, lane, start):
    return dict(
        **asset,
        id=uuid.uuid4().hex,
        lane=lane,
        start=start,
        offset=0,
        duration=asset["length"],
        fade_in=0,
        fade_out=0,
        volume=100,
        opacity=100,
        scale=100,
        x=50,
        y=50,
    )


def gain(c, pos):
    value = 1.0
    if c["fade_in"]:
        value *= min(1, (pos - c["start"]) / min(c["duration"], c["fade_in"]))
    if c["fade_out"]:
        value *= min(1, (end(c) - pos) / min(c["duration"], c["fade_out"]))
    return max(0, value)


def end(c):
    return c["start"] + c["duration"]


def duration(clips):
    return max(map(end, clips), default=0)


def valid(clips):
    seen = set()
    for c in sorted(clips, key=lambda c: c["start"]):
        if c["id"] in seen or not isinstance(c["id"], str):
            raise ValueError(tr("클립 ID 오류"))
        seen.add(c["id"])
        kind = c["kind"]
        pixels = c.get("pixels")
        if pixels is not None and (
            not isinstance(pixels, (list, tuple))
            or len(pixels) != 2
            or any(type(x) != int or not 0 < x <= 65535 for x in pixels)
        ):
            raise ValueError(tr("원본 해상도 오류"))
        if (
            c["lane"]
            not in {"text": (0,), "image": (1, 2), "video": (1, 2), "audio": (3,)}[kind]
        ):
            raise ValueError(tr("트랙 종류 오류"))
        if kind != "text":
            local(c["path"])
        elif not isinstance(c["text"], str):
            raise ValueError(tr("자막 형식 오류"))
        for k, lo, hi in (
            ("lane", 0, 3),
            ("duration", 1, 86400 * HZ),
            ("start", 0, 86400 * HZ),
            ("offset", 0, 86400 * HZ),
            ("length", 1, 86400 * HZ),
            ("fade_in", 0, 60 * HZ),
            ("fade_out", 0, 60 * HZ),
            ("volume", 0, 100),
            ("opacity", 0, 100),
            ("scale", 5, 200),
            ("x", 0, 100),
            ("y", 0, 100),
        ):
            if type(c[k]) != int or not lo <= c[k] <= hi:
                raise ValueError(tr("클립 속성 범위 오류"))
        if kind in ("audio", "video") and c["offset"] + c["duration"] > c["length"]:
            raise ValueError(tr("원본 범위를 벗어났습니다."))
    last = [0] * 4
    for c in sorted(clips, key=lambda c: c["start"]):
        i = c["lane"]
        if c["start"] < last[i]:
            raise ValueError(
                tr("같은 트랙의 클립이 겹칩니다. 빈 공간이나 다른 영상 트랙으로 옮기세요.")
            )
        last[i] = end(c)


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf8")
    tmp.replace(path)


def title(text, w, h):
    img = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    font = QFont("Malgun Gothic")
    font.setBold(True)
    font.setPixelSize(max(12, round(min(w, h) * 0.062)))
    p.setFont(font)
    rect = QRect(0, 0, w, h)
    for delta, color in ((3, "#111111"), (0, "#ffffff")):
        p.setPen(QColor(color))
        p.drawText(
            rect.translated(delta, delta), Qt.AlignCenter | Qt.TextWordWrap, text
        )
    p.end()
    return img


@functools.lru_cache(maxsize=4)
def script_option(exe):
    """How this ffmpeg reads a filter graph from a file. Version 9 dropped the old name."""
    text = subprocess.run(
        [str(exe), "-hide_banner", "-h", "long"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
        timeout=20,
    ).stdout
    return "-filter_complex_script" if b"-filter_complex_script" in text else "-/filter_complex"


def render(
    clips, muted, size, fps, temp, out, factor=1, intermediate=False, script="-filter_complex_script"
):
    valid(clips)
    w, h = size
    total = duration(clips) / HZ
    args = [
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-progress",
        "pipe:1",
        "-n",
    ]
    graph = [f"color=black:s={w}x{h}:r={fps}:d={total}[base]"]
    previous = "base"
    audio = []
    sources = 0
    for c in sorted(clips, key=lambda x: -x["lane"]):
        lane = c["lane"]
        if muted[lane]:
            continue
        i = sources
        sources += 1
        length = c["duration"] / HZ
        start = c["start"] / HZ
        path = c["path"]
        if c["kind"] == "text":
            path = str(temp / f"title{i}.png")
            if not title(c["text"], w, h).save(path):
                raise OSError(tr("자막 저장 실패"))
        args += BASE[2:]
        if c["kind"] in ("image", "text"):
            args += ["-loop", "1", "-framerate", str(fps)]
        else:
            args += ["-ss", str(c["offset"] / HZ)]
        args += ["-t", str(length), "-i", path]
        vf = af = ""
        for key, mode in (("fade_in", "in"), ("fade_out", "out")):
            if c[key]:
                d = min(length, c[key] / HZ)
                fade = f"fade=t={mode}:st={0 if mode == 'in' else length - d}:d={d}"
                vf += "," + fade + ":alpha=1"
                af += ",a" + fade
        if lane != 3:
            scale = c["scale"] / 100
            x, y = c["x"] / 100, c["y"] / 100
            graph.append(
                f"[{i}:V:0]setpts=PTS-STARTPTS,fps={fps},scale={max(2, round(w * scale))}:{max(2, round(h * scale))}:force_original_aspect_ratio=decrease,setsar=1,format=rgba,colorchannelmixer=aa={c['opacity'] / 100}{vf},tpad=stop_mode=clone:stop_duration=1,setpts=PTS+{start}/TB[v{i}]"
            )
            graph.append(
                f"[{previous}][v{i}]overlay=x=W*{x}-w/2:y=H*{y}-h/2:eof_action=pass:enable='gte(t,{start})*lt(t,{start + length})'[o{i}]"
            )
            previous = f"o{i}"
        if c["sound"] and c["volume"]:
            graph.append(
                f"[{i}:a:0]asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,volume={c['volume'] / 100}{af},adelay={round(start * 1000)}:all=1[a{i}]"
            )
            audio.append(f"[a{i}]")
    if not sources:
        raise ValueError(tr("활성 트랙이 없습니다."))
    if audio:
        graph.append(
            "".join(audio)
            + f"amix=inputs={len(audio)}:normalize=0,alimiter=limit=0.97:level=0,apad=whole_dur={total}[mix]"
        )
    if factor != 1:
        graph.append(
            f"[{previous}]scale={w * factor}:{h * factor}:flags=lanczos[large]"
        )
        previous = "large"
    filters = temp / "filters.txt"
    filters.write_text(";\n".join(graph), "utf8")
    args += [script, str(filters), "-map", f"[{previous}]"]
    if audio:
        args += ["-map", "[mix]", "-c:a", "aac", "-b:a", "192k"]
    return args + [
        "-t",
        str(total),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "12" if intermediate else "18",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(out),
    ]
