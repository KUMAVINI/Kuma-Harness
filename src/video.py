"""Local H3 and Wan 2.2 I2V generation with stable-diffusion.cpp."""

import struct
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from lang import tr
from model_store import EROS, MODELS, is_turbo, is_wan

FPS = 24  # What the H3 models are made for.
# H3 decodes 5 + 17n frames, so arbitrary durations round up.
FRAMES = (22, 39, 56, 73, 90, 124)
SIZES = (
    (512, 288), (288, 512), (384, 384), (864, 480), (480, 864), (320, 192),
    (640, 360), (768, 432), (960, 540), (1024, 576), (1280, 720), (1920, 1080),
    (512, 512), (768, 768), (640, 480), (768, 1024), (720, 1280), (1080, 1920),
)  # fmt: skip


WAN_FRAMES = (9, 25, 49, 73, 81, 97, 121)


def wan_frames(count):
    return 1 + 4 * ((max(5, count) + 2) // 4)


def wan_tail(count):
    """Frames dropped from the end of a Wan scene the next one carries on from.
    Wan's last frames come out soft, so the next scene starts from a sharper one."""
    return min(4, (wan_frames(count) - 1) // 4)


def length_name(count):
    return tr("{0}초", f"{count / FPS:.2f}")


def clip_name(folder, model, seed):
    tag = "Wan22" if is_wan(model) else "10Eros" if model == EROS else "H3"
    return folder / f"{tag}_{datetime.now():%Y%m%d_%H%M%S_%f}_{seed}.avi"


def fill_frame(image, size):
    """Cut the middle of a picture to fill a frame of this size."""
    width, height = size
    # Crop before scaling to avoid a huge intermediate panorama.
    w, h = image.width(), image.height()
    cw = min(w, max(1, round(h * width / height)))
    ch = min(h, max(1, round(w * height / width)))
    return image.copy((w - cw) // 2, (h - ch) // 2, cw, ch).scaled(
        width, height, Qt.IgnoreAspectRatio, Qt.SmoothTransformation
    )


def frame_image(path, at):
    """One frame of a saved video. at is first, middle, last or a number from 1."""
    pictures = index_video(path)[1]
    last = len(pictures) - 1
    i = {"first": 0, "middle": len(pictures) // 2, "last": last}.get(at)
    offset, size = pictures[min(last, at - 1) if i is None else i]
    with path.open("rb") as stream:
        stream.seek(offset)
        image = QImage.fromData(stream.read(size), "JPEG")
    if image.isNull():
        raise ValueError(tr("이미지 파일을 열 수 없습니다."))
    return image


def arguments(
    root, model, prompt, size, frames, seed, output, initial=None, audio=True
):
    if is_wan(model):
        if initial is None:
            raise ValueError(tr("Wan 2.2 I2V에는 첫 이미지가 필요합니다."))
        high, low, encoder, vae = (str(root / f["dest"]) for f in MODELS[model]["files"])
        return [
            "-M", "vid_gen", "--diffusion-model", low, "--high-noise-diffusion-model", high,
            "--t5xxl", encoder, "--vae", vae, "--init-img", str(initial),
            "-W", str(size[0]), "-H", str(size[1]), "--video-frames", str(wan_frames(frames)),
            "--fps", str(FPS), "--steps", "2", "--high-noise-steps", "2",
            "--cfg-scale", "1", "--sampling-method", "euler", "--scheduler", "simple",
            "--flow-shift", "5", "-p", prompt, "-s", str(seed), "--rng", "cpu",
            "--mmap", "--offload-to-cpu", "--max-vram", "-1", "--vae-tiling", "-o", str(output),
        ]
    dit, vae, sound, connector, llm, vision = (
        str(root / f["dest"]) for f in MODELS[model]["files"]
    )
    width, height = size
    args = [
        "-M",
        "vid_gen",
        "--diffusion-model",
        dit,
        "--vae",
        vae,
        "--llm",
        llm,
        "--embeddings-connectors",
        connector,
        "-p",
        prompt,
        "-W",
        str(width),
        "-H",
        str(height),
        "--cfg-scale",
        "1.0",
        "--fps",
        str(FPS),
        "--video-frames",
        str(frames),
        "--steps",
        "8" if is_turbo(model) else "20",
        "--rng",
        "cpu",
        "-s",
        str(seed),
        "--mmap",
        "--max-vram",
        "-1",
        "-o",
        str(output),
    ]
    if initial:
        args += ["--init-img", str(initial), "--llm_vision", vision]
    if audio:
        args += ["--audio-vae", sound]
    return args


def index_video(path):
    """Index sd-cli MJPEG chunks for seeking without decoding the entire AVI."""
    with path.open("rb") as stream:
        header = stream.read(65536)
        length = path.stat().st_size
        if (
            header[:4] != b"RIFF"
            or header[8:12] != b"AVI "
            or struct.unpack_from("<I", header, 4)[0] + 8 != length
        ):
            raise ValueError
        offset = header.index(b"avih") + 8
        count, width, height = struct.unpack_from("<I12xII", header, offset + 16)
        stream.seek(header.index(b"movi") + 4)
        pictures = []
        sound = False
        while stream.tell() < length:
            chunk = stream.read(8)
            if len(chunk) != 8:
                raise ValueError
            kind, n = struct.unpack("<4sI", chunk)
            if kind == b"idx1":
                break
            if stream.tell() + n > length:
                raise ValueError
            if kind == b"00dc":
                pictures.append((stream.tell(), n))
                if n < 4 or stream.read(2) != b"\xff\xd8":
                    raise ValueError
                n -= 2
            elif kind == b"01wb" and n:
                sound = True
            stream.seek(n + (n % 2), 1)
        if not pictures or len(pictures) != count:
            raise ValueError
        return (width, height), pictures, sound


def valid_video(path, size, frames, audio=False):
    try:
        dimensions, pictures, sound = index_video(path)
        return dimensions == size and len(pictures) == frames and (sound or not audio)
    except (OSError, ValueError, struct.error):
        return False


def join_videos(sources, dest, check=lambda: None, *, skip_first=(), drop_last=None):
    """One AVI from several of the same size and sound, as sd-cli writes them.
    skip_first drops the first frame of those clips, drop_last {clip: n} their last n."""
    drop_last = {i: n for i, n in (drop_last or {}).items() if n > 0}
    found = [index_video(p) for p in sources]
    if len({(size, sound) for size, _, sound in found}) != 1:
        raise ValueError(tr("합칠 영상의 해상도와 소리 유무를 맞춰 주세요."))
    heads = []
    for path in sources:
        with path.open("rb") as stream:
            head = stream.read(65536)
        heads.append(head[: head.index(b"movi") + 4])
    header = bytearray(heads[0])
    end = len(header) - 4

    def counts(head):
        """Where each frame or sample count is, with its value."""
        spots = [head.index(b"avih") + 8 + 16]
        at = head.find(b"strh")
        while 0 <= at < end:
            spots.append(at + 8 + 32)
            at = head.find(b"strh", at + 1)
        dmlh = head.find(b"dmlh")
        if 0 <= dmlh < end:
            spots.append(dmlh + 8)
        return [(x, struct.unpack_from("<I", head, x)[0]) for x in spots]

    if (skip_first or drop_last) and found[0][2]:
        raise ValueError("Frame skipping requires silent clips")
    removed = len(skip_first) + sum(drop_last.values())
    totals = [sum(c[i][1] for c in map(counts, heads)) - removed for i in range(len(counts(header)))]
    for (spot, _), total in zip(counts(header), totals):
        struct.pack_into("<I", header, spot, total)
    with dest.open("wb") as out:
        out.write(header)
        movi = end
        index = bytearray()
        for i, path in enumerate(sources):
            skip = i in skip_first
            keep_until = len(found[i][1]) - drop_last.get(i, 0)
            frame = 0
            check()
            with path.open("rb") as src:
                length = path.stat().st_size
                src.seek(src.read(65536).index(b"movi") + 4)
                while src.tell() < length:
                    kind, n = struct.unpack("<4sI", src.read(8))
                    if kind == b"idx1":
                        break
                    data = src.read(n)
                    src.seek(n % 2, 1)
                    if kind == b"00dc":
                        frame += 1
                        if frame > keep_until:
                            continue
                    if skip and kind == b"00dc":
                        skip = False
                        continue
                    if kind not in (b"00dc", b"01wb"):
                        continue
                    index.extend(struct.pack("<4sIII", kind, 16, out.tell() - movi, n))
                    out.write(struct.pack("<4sI", kind, n) + data + bytes(n % 2))
        last = out.tell()
        out.write(struct.pack("<4sI", b"idx1", len(index)) + index)
        size = out.tell()
        out.seek(4)
        out.write(struct.pack("<I", size - 8))
        out.seek(movi - 4)
        out.write(struct.pack("<I", last - movi))
    return dest


def engine_size(size):
    """The H3 CLI rounds each dimension up to the next 32-pixel boundary."""
    return tuple((v + 31) // 32 * 32 for v in size)


def crop_video(source, dest, size, transform=None):
    """Stream sd-cli's MJPEG AVI, keeping PCM chunks and rebuilding the AVI index.

    Yield once per frame so the GUI can cancel between frames.
    """
    from PySide6.QtCore import QBuffer, QIODevice

    w, h = size
    width, height = engine_size(size)
    with source.open("rb") as src, dest.open("wb") as out:
        header = bytearray(src.read(65536))
        movi = header.index(b"movi")
        main = header.index(b"avih") + 8
        video = header.index(b"vidsMJPG")
        bitmap = header.index(b"strf", video) + 8
        if header[movi - 8 : movi - 4] != b"LIST":
            raise ValueError
        struct.pack_into("<II", header, main + 32, w, h)
        struct.pack_into("<HH", header, video + 52, w, h)
        struct.pack_into("<II", header, bitmap + 4, w, h)
        struct.pack_into("<I", header, bitmap + 20, w * h * 3)
        out.write(header[: movi + 4])
        src.seek(movi + 4)
        index = bytearray()
        frame_index = 0
        while True:
            kind, n = struct.unpack("<4sI", src.read(8))
            if kind == b"idx1":
                break
            if kind not in (b"00dc", b"01wb") or n > 16 * 1024 * 1024:
                raise ValueError
            data = src.read(n)
            src.seek(n % 2, 1)
            if kind == b"00dc":
                image = QImage.fromData(data, "JPEG")
                if (image.width(), image.height()) != (width, height):
                    raise ValueError
                cropped = image.copy((width - w) // 2, (height - h) // 2, w, h)
                if transform:
                    cropped = transform(cropped, frame_index)
                frame_index += 1
                buf = QBuffer()
                if not buf.open(QIODevice.WriteOnly) or not cropped.save(
                    buf, "JPEG", 98
                ):
                    raise ValueError
                data = bytes(buf.data())
                yield
            index.extend(struct.pack("<4sIII", kind, 16, out.tell() - movi, len(data)))
            out.write(struct.pack("<4sI", kind, len(data)))
            out.write(data)
            if len(data) % 2:
                out.write(bytes(1))
        end = out.tell()
        out.write(struct.pack("<4sI", b"idx1", len(index)))
        out.write(index)
        length = out.tell()
        out.seek(4)
        out.write(struct.pack("<I", length - 8))
        out.seek(movi - 4)
        out.write(struct.pack("<I", end - movi))
