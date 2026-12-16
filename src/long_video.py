"""Long videos from short scenes. Each scene after the first starts from the
last 22 frames of the one before, picture and sound, so the cut does not show.

This is the shared-latent overlap of the engine's minimax-h3-av-continuation
example, split so that every scene is its own run: a scene can be stopped,
looked at and written again before the next one starts.
"""

import json
import re
import shutil
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory

from lang import tr
from model_store import EROS, MODELS
from video import (
    clip_name,
    crop_video,
    engine_size,
    fill_frame,
    frame_image,
    join_videos,
    valid_video,
)

OVERLAP = 22  # Frames carried from one scene into the next.
FPS = 24

HEAD = """
var {
    model_path = ""
    text_path = ""
    vae_path = ""
    audio_vae_path = ""
    first_frame_path = ""
    previous_path = ""
    output_path = "scene.avi"
    latent_path = "scene.npy"
    seed = 42
    rng_type = "cpu"
    width = 512
    height = 288
    frames = 56
    steps = 8
    method = "euler"
    scheduler = "discrete"
    audio_scale = 4
    overlap_frames = 22
}

fn fit_canvas(input, width, height) {
    shape = tensor::shape(input)
    crop_width = math::min(shape[1], math::floor(shape[2] * width / height))
    crop_height = math::min(shape[2], math::floor(shape[1] * height / width))
    start = [math::floor((shape[1] - crop_width) / 2), math::floor((shape[2] - crop_height) / 2)]
    cropped = tensor::crop(input, axes = [1, 2], start = start, size = [crop_width, crop_height])
    return tensor::interpolate(cropped, size = [width, height], axes = [1, 2], mode = "nearest")
}

# The latent keeps the sound after the picture channels, already scaled.
fn pack_av(video, audio, pad_value) {
    shape = tensor::shape(video)
    count = tensor::numel(audio)
    tail_channels = math::ceil_div(count, shape[0] * shape[1] * shape[2])
    tail_shape = [shape[0], shape[1], shape[2], tail_channels, 1]
    flat = tensor::reshape(audio, [count])
    padded = tensor::pad(flat, [0, math::product(tail_shape) - count], value = pad_value)
    return tensor::concat([video, tensor::reshape(padded, tail_shape)], axis = 3)
}

fn unpack_audio(packed, channels, audio_shape) {
    tail = packed[:, :, :, channels:]
    flat = tensor::reshape(tail, [tensor::numel(tail)])
    return tensor::reshape(flat[:math::product(audio_shape)], audio_shape)
}

fn carried(frame_count, requested) {
    # A carried tail must start on a block of 5 + 17k decoded frames.
    limit = math::min(requested, math::floor(frame_count / 2))
    aligned = 5 + 17 * math::floor((limit - 5) / 17)
    return aligned - math::min(aligned, 0)
}

fn save_scene(path, vae, audio_vae, latent, channels, audio_shape, audio_scale, fps, trim) {
    decoded = vae_decode(vae, dit_to_vae_latents(vae, latent[:, :, :, :channels]), tiling = tiling(tile_size_w = 256, tile_size_h = 256))
    sound = audio_vae_decode(audio_vae, tensor::div(unpack_audio(latent, channels, audio_shape), audio_scale))
    kept = tensor::shape(decoded)[3] - trim
    first_sample = math::floor(trim * sound.sample_rate / fps)
    samples = math::floor(kept * sound.sample_rate / fps)
    video = {frames = decoded[:, :, :, trim:], fps_num = fps, fps_den = 1}
    audio = {samples = sound.samples[:, first_sample:first_sample + samples], sample_rate = sound.sample_rate}
    return video::save(path, video, audio = audio)
}
"""

START = """
fn main(prompt) {
    model = load_dit(model_path, family = "minimax_h3")
    text = load_text_encoder(text_path, family = "minimax_h3")
    vae = load_vae(vae_path, family = "minimax_h3")
    audio_vae = load_audio_vae(audio_vae_path, family = "minimax_h3")
    fps = 24
    video_shape = latent_shape(vae, width = width, height = height, frames = frames)
    length = video_shape[2]
    frame_count = 4 * length - 3 * math::ceil_div(length, 5)
    audio_shape = [math::ceil_div(frame_count * 40, fps), 2, 32, 1]
    base = pack_av(tensor::zeros(video_shape), tensor::zeros(audio_shape), 0)
    rng = make_rng(rng_type, seed = seed)
FIRST
    sigmas = make_sigmas(predict, latent = base, steps = steps, scheduler = scheduler)
    start = add_noise(predict, base, tensor::randn_like(base, rng = rng), sigma = sigmas[0])
    latent = sample(start, sigmas, predict = predict, method = method, rng = rng)
    saved_latent = tensor::save(latent_path, latent)
    saved = save_scene(output_path, vae, audio_vae, latent, video_shape[3], audio_shape, audio_scale, fps, 0)
    return {output_path = saved, latent_path = saved_latent}
}
"""

PLAIN = """
    condition = encode_prompt(text, prompt, width = width, height = height)
    predict = predictor(model, condition, audio_length = audio_shape[0])
"""

PICTURE = """
    picture = tensor::unsqueeze(image::to_f32(fit_canvas(image::load(first_frame_path), width, height), channels = 3), axis = 2)
    encoded = vae_to_dit_latents(vae, vae_encode(vae, picture, rng = rng))
    first = tensor::lerp(encoded, tensor::randn_like(encoded, rng = make_rng("cuda", seed = seed)), 0.001)
    condition = encode_prompt(text, prompt, width = width, height = height, media = [picture[:, :, 0]])
    predict = predictor(model, condition, audio_length = audio_shape[0], ref_latents = [first], keyframe_indices = [0])
"""

NEXT = """
fn main(prompt) {
    model = load_dit(model_path, family = "minimax_h3")
    text = load_text_encoder(text_path, family = "minimax_h3")
    vae = load_vae(vae_path, family = "minimax_h3")
    audio_vae = load_audio_vae(audio_vae_path, family = "minimax_h3")
    fps = 24
    video_shape = latent_shape(vae, width = width, height = height, frames = frames)
    length = video_shape[2]
    frame_count = 4 * length - 3 * math::ceil_div(length, 5)
    audio_shape = [math::ceil_div(frame_count * 40, fps), 2, 32, 1]
    trim = carried(frame_count, overlap_frames)
    video_overlap = math::ceil_div(trim * 5, 17)
    audio_overlap = math::ceil_div(trim * 40, fps)

    previous = tensor::load(previous_path)
    video_start = length - video_overlap
    audio_start = audio_shape[0] - audio_overlap
    video_tail = previous[:, :, video_start:, :video_shape[3]]
    audio_tail = unpack_audio(previous, video_shape[3], audio_shape)[audio_start:, :, :, :]
    video_pad = [0, 0, 0, 0, 0, video_start]
    audio_pad = [0, audio_start]
    base = pack_av(tensor::pad(video_tail, video_pad), tensor::pad(audio_tail, audio_pad), 0)
    mask = pack_av(tensor::pad(tensor::zeros_like(video_tail), video_pad, value = 1), tensor::pad(tensor::zeros_like(audio_tail), audio_pad, value = 1), 1)

    # Without seeing the picture it carries on from, the model tends to cut
    # to a new camera angle a few frames after the seam.
    seen = image::to_f32(fit_canvas(image::load(first_frame_path), width, height), channels = 3)
    condition = encode_prompt(text, prompt, width = width, height = height, media = [seen])
    predict = predictor(model, condition, audio_length = audio_shape[0])
    sigmas = make_sigmas(predict, latent = base, steps = steps, scheduler = scheduler)
    rng = make_rng(rng_type, seed = seed)
    start = add_noise(predict, base, tensor::randn_like(base, rng = rng), sigma = sigmas[0])
    # The carried frames stay at the noise level of each step until the end.
    latent = sample(start, sigmas, predict = predict, method = method, rng = rng, base = base, denoise_mask = mask)
    saved_latent = tensor::save(latent_path, latent)
    saved = save_scene(output_path, vae, audio_vae, latent, video_shape[3], audio_shape, audio_scale, fps, trim)
    return {output_path = saved, latent_path = saved_latent}
}
"""


def carried(frames, requested=OVERLAP):
    """How many frames the next scene takes over, as the script works it out."""
    limit = min(requested, frames // 2)
    return max(0, 5 + 17 * ((limit - 5) // 17))


def new_frames(frames, first):
    """Frames a scene adds to the film."""
    return frames if first else frames - carried(frames)


def total_frames(frames, scenes):
    return frames + (scenes - 1) * new_frames(frames, False) if scenes else 0


def scenes_in(texts):
    """One scene per line. Numbers and bullets the writer added are dropped."""
    found = []
    for text in texts:
        for line in text.splitlines():
            line = re.sub(r"^\s*(?:[-*•]|\d{1,3}[.)]|(?:scene|장면)\s*\d+\s*[:.)-]?)\s*", "", line, flags=re.I)
            if line.strip():
                found.append(line.strip())
    return found


def film(w, model, scenes, size, frames, seed, first=None, tell=lambda i, n: None, keep=None):
    """Make the scenes one after another and join them. Runs on the work thread.

    With a keep folder every finished scene stays there, so running again with the
    same scenes goes on from the first scene that is not done yet."""
    from workflow_video import execute

    root, folder = w.store.root, w.videos.folder
    native = engine_size(size)
    w.check()
    folder.mkdir(parents=True, exist_ok=True)
    if keep:
        keep.mkdir(parents=True, exist_ok=True)
        made_before = keep / "film.txt"
        if made_before.is_file() and Path(made_before.read_text("utf8")).is_file():
            return Path(made_before.read_text("utf8"))
        kept_seed = keep / "seed.txt"
        if kept_seed.is_file():
            seed = int(kept_seed.read_text("utf8"))
        else:
            kept_seed.write_text(str(seed), "utf8")
    w.free_gpu()
    place = nullcontext(str(keep)) if keep else TemporaryDirectory(dir=folder, ignore_cleanup_errors=True)
    with place as temp:
        temp, made, previous, look = Path(temp), [], None, None
        if first is not None:
            look = temp / "first.png"
            if not fill_frame(first, native).save(str(look), "PNG"):
                raise RuntimeError(tr("첫 이미지를 저장할 수 없습니다."))
        for i, text in enumerate(scenes):
            w.check()
            part = temp / str(i)
            done = [part / x for x in ("done", "scene.npy", "last.png")]
            if keep and all(x.is_file() for x in done):  # Made in an earlier run.
                out = part / ("cropped.avi" if native != size else "scene.avi")
                if out.is_file():
                    made.append(out)
                    previous, look = part / "scene.npy", part / "last.png"
                    continue
            tell(i, len(scenes))
            w.bus.event.emit(
                "stage", w.stepMark + tr("장편 영상 · 장면 {0}/{1}", i + 1, len(scenes))
            )
            if part.exists():  # Stopped half way.
                shutil.rmtree(part)
            part.mkdir()
            out, latent = part / "scene.avi", part / "scene.npy"
            args = scene_args(
                root, model, text, native, frames, (seed + i) % 2147483648,
                out, latent, previous, look, folder=part,
            )  # fmt: skip
            w.errorLog = folder / "long-video.log"
            execute(w, [str(root / "Image/sd-cli.exe")] + args, root / "Image")
            if not valid_video(out, native, new_frames(frames, i == 0), True):
                raise RuntimeError(
                    tr("장면 {0}을 만들지 못했습니다. 해상도나 길이를 줄여 보세요.", i + 1)
                )
            look = part / "last.png"
            if not frame_image(out, "last").save(str(look), "PNG"):
                raise RuntimeError(tr("이미지 변환 실패"))
            if native != size:
                cropped = part / "cropped.avi"
                for _ in crop_video(out, cropped, size):
                    w.check()
                out = cropped
            (part / "done").write_text("", "utf8")
            made.append(out)
            previous = latent
        dest = clip_name(folder, model, seed)
        join_videos(made, dest, w.check)
        if keep:
            (keep / "film.txt").write_text(str(dest), "utf8")
        return dest


def script(previous=None, first_frame=None):
    """The program for one scene. A later scene needs the last frame of the
    scene before as its first_frame, to look at."""
    if previous:
        return HEAD + NEXT
    return HEAD + START.replace("FIRST", PICTURE if first_frame else PLAIN)


def scene_args(root, model, prompt, size, frames, seed, out, latent, previous=None, first_frame=None, steps=None, folder=None):  # fmt: skip
    """sd-cli arguments for one scene. The script is written into folder."""
    paths = [(root / f["dest"]).as_posix() for f in MODELS[model]["files"]]
    values = dict(
        model_path=paths[0],
        text_path=paths[4],
        vae_path=paths[1],
        audio_vae_path=paths[2],
        output_path=Path(out).as_posix(),
        latent_path=Path(latent).as_posix(),
        seed=seed,
        width=size[0],
        height=size[1],
        frames=frames,
        steps=steps or (8 if model == EROS else 20),
        overlap_frames=OVERLAP,
    )
    if previous:
        values["previous_path"] = Path(previous).as_posix()
    if first_frame:
        values["first_frame_path"] = Path(first_frame).as_posix()
    text = script(previous, first_frame)
    for key, value in values.items():
        text, n = re.subn(
            rf"(?m)^    {key} = .+$",
            lambda _: f"    {key} = " + json.dumps(value, ensure_ascii=False),
            text,
            count=1,
        )
        assert n == 1, key
    text = text.replace(
        'load_text_encoder(text_path, family = "minimax_h3"',
        'load_text_encoder(text_path, family = "minimax_h3", connectors_path = '
        + json.dumps(paths[3])
        + ", vision_path = "
        + json.dumps(paths[5]),
    )
    path = Path(folder) / "scene.dgl"
    path.write_text(text, "utf8")
    return [
        "-M", "dgl", "--script", str(path), "--dgl-input", "prompt=" + prompt,
        "--autodl", "off", "--mmap", "--max-vram", "-1",
    ]  # fmt: skip
