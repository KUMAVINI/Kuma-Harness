"""Long videos from short scenes. Wan uses the last image for continuation.
Each H3 scene after the first starts from the
last 22 frames of the one before, picture and sound, so the cut does not show.

This is the shared-latent overlap of the engine's minimax-h3-av-continuation
example, split so that every scene is its own run: a scene can be stopped,
looked at and written again before the next one starts.
"""

import json
import re
import shutil
import secrets
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory

from lang import tr
from model_store import MODELS, is_turbo, is_wan, supports_ref2va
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
    anchor_path = ""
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

# The picture becomes the first frame and stays fixed while the rest is made,
# the way a scene carries on from the one before. (Guiding with ref_latents
# alone let 10Eros drift away from the picture.)
PICTURE = """
    picture = tensor::unsqueeze(image::to_f32(fit_canvas(image::load(first_frame_path), width, height), channels = 3), axis = 2)
    encoded = vae_to_dit_latents(vae, vae_encode(vae, picture, rng = rng))
    video_pad = [0, 0, 0, 0, 0, length - tensor::shape(encoded)[2]]
    held = pack_av(tensor::pad(encoded, video_pad), tensor::zeros(audio_shape), 0)
    mask = pack_av(tensor::pad(tensor::zeros_like(encoded), video_pad, value = 1), tensor::full(audio_shape, 1), 1)
    condition = encode_prompt(text, prompt, width = width, height = height, media = [picture[:, :, 0]])
    predict = predictor(model, condition, audio_length = audio_shape[0])
"""
HELD = "latent = sample(start, sigmas, predict = predict, method = method, rng = rng, base = held, denoise_mask = mask)"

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


def default_steps(model):
    if is_wan(model):
        return 4
    return 8 if is_turbo(model) else 20


def carried(frames, requested=OVERLAP):
    """How many frames the next scene takes over, as the script works it out."""
    limit = min(requested, frames // 2)
    return max(0, 5 + 17 * ((limit - 5) // 17))


def new_frames(frames, first, model=None):
    """Frames a scene adds to the film. A Wan scene repeats the picture it starts
    from, and the scene before gives up its soft last frames."""
    if first:
        return frames
    if is_wan(model):
        from video import wan_tail
        return frames - 1 - wan_tail(frames)
    return frames - carried(frames)


def total_frames(frames, scenes, model=None):
    return frames + (scenes - 1) * new_frames(frames, False, model) if scenes else 0


def scenes_in(texts):
    """One scene per line. Numbers and bullets the writer added are dropped."""
    found = []
    for text in texts:
        for line in text.splitlines():
            line = re.sub(r"^\s*(?:[-*•]|\d{1,3}[.)]|(?:scene|장면)\s*\d+\s*[:.)-]?)\s*", "", line, flags=re.I)
            if line.strip():
                found.append(line.strip())
    return found


def film(w, model, scenes, size, frames, seed, first=None, tell=lambda i, n: None, keep=None, *,
         retries=None, color_match=False, redo=0, steps=0, adjust=None, guides=None, only_scene=False, audit_key=None, slot_hashes=None):
    """Make the scenes one after another and join them. Runs on the work thread.

    With a keep folder every finished scene stays there, so running again with the
    same scenes goes on from the first scene that is not done yet."""
    from workflow_video import execute
    from continuity import assess, match_color
    from media_library import save_film_note
    from scene_guides import cuts
    from vision import read_image

    guides = guides or {}
    common = [guides[k] for k in ("character", "style") if guides.get(k)]
    wan = is_wan(model)
    skip = set()
    if wan:
        from video import arguments, wan_frames, wan_tail
        from video_local import modify
        frames = wan_frames(frames)
        if steps == 1:
            raise ValueError(tr("Wan은 최소 2스텝이 필요합니다."))
        for i in range(len(scenes)):
            slot = guides.get("slots", {}).get(str(i+1), {})
            if i and not cuts(slot, model):
                skip.add(i)
            elif not (slot.get("path") or common or (not i and first is not None)):
                raise ValueError(tr("Wan 장면 {0}에 시작 이미지를 지정하세요.", i + 1))
    strength = guides.get("strength", 100)

    root, folder = w.store.root, w.videos.folder
    native = engine_size(size)
    w.check()
    folder.mkdir(parents=True, exist_ok=True)
    revision = 0
    if redo and not 1 <= redo <= len(scenes):
        raise ValueError(tr("다시 만들 장면은 1~{0} 사이로 선택하세요.", len(scenes)))
    if keep:
        keep.mkdir(parents=True, exist_ok=True)
        made_before = keep / "film.txt"
        take = keep / "revision.txt"
        if take.exists():
            revision = int(take.read_text("utf8"))
        if slot_hashes is not None:
            from scene_guides import update_slots
            update_slots(keep, slot_hashes, redo, only_scene, len(scenes))
        if redo:
            # The scene before the redone ones must exist, with or without a joined film:
            # a run may have made every scene and stopped before joining them.
            if redo > 1 and not made_before.is_file() and not (keep / str(redo - 2) / "done").exists():
                raise ValueError(tr("같은 입력과 설정으로 먼저 전체 영상을 만드세요."))
            # Invalidate dependent checkpoints before clearing the completion marker.
            # The previous exported film remains untouched.
            if only_scene and not all((keep / str(j) / "done").is_file() for j in range(len(scenes)) if j != redo-1):
                raise ValueError(tr("한 장면만 교체하려면 같은 설정으로 전체 장면을 먼저 완성하세요."))
            for index in range(redo - 1, redo if only_scene else len(scenes)):
                (keep / str(index) / "done").unlink(missing_ok=True)
            if redo == 1 and first is None:
                (keep / "anchor.png").unlink(missing_ok=True)
            revision = secrets.randbelow(2147483646) + 1
            take.write_text(str(revision), "utf8")
            made_before.unlink(missing_ok=True)
        elif made_before.is_file() and Path(made_before.read_text("utf8")).is_file():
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
        anchor = temp / "anchor.png"  # The film's first picture, for every scene.
        palette = anchor  # Colours every scene is held to, until a cut starts a new look.
        if first is None and common:
            first = read_image(common[0], 2048)
        if first is not None:
            look = temp / "first.png"
            if not fill_frame(first, native).save(str(look), "PNG"):
                raise RuntimeError(tr("첫 이미지를 저장할 수 없습니다."))
            if not guides.get("slots", {}).get("1", {}).get("path"):
                shutil.copyfile(look, anchor)
        for i, text in enumerate(scenes):
            w.check()
            part = temp / str(i)
            done = [part / x for x in (("done", "last.png") if wan else ("done", "scene.npy", "last.png"))]
            if keep and all(x.is_file() for x in done):  # Made in an earlier run.
                out = part / "cropped.avi"
                if not out.is_file() and native == size:
                    out = part / "scene.avi"
                if out.is_file():
                    if (part / "palette.png").is_file():
                        palette = part / "palette.png"
                    made.append(out)
                    look = part / "last.png"
                    previous = look if wan else part / "scene.npy"
                    if not anchor.is_file():
                        frame_image(part / "scene.avi", "first").save(str(anchor), "PNG")
                    continue
            tell(i, len(scenes))
            w.bus.event.emit(
                "stage", w.stepMark + tr("장편 영상 · 장면 {0}/{1}", i + 1, len(scenes))
            )
            slot = guides.get("slots", {}).get(str(i + 1), {})
            scene_path = slot.get("path")
            cut = bool(i and cuts(slot, model))
            if cut:
                previous = look = None
            if adjust and previous:
                previous_text = previous.parent / "prompt.txt"
                prior = previous_text.read_text("utf8") if previous_text.exists() else scenes[i - 1]
                text = adjust(i, look, prior)
                w.check()
            if part.exists():  # Stopped half way.
                shutil.rmtree(part)
            part.mkdir()
            refs = list(dict.fromkeys(common))
            if scene_path and previous:
                if scene_path not in refs:
                    refs.append(scene_path)
            elif scene_path or (cut and common):
                source_path = scene_path or common[0]
                look = part / "guide.png"
                if not fill_frame(read_image(source_path, 2048), native).save(str(look), "PNG"):
                    raise RuntimeError(tr("장면 기준 이미지를 저장할 수 없습니다."))
                if source_path in refs:
                    refs.remove(source_path)
                if i == 0:
                    shutil.copyfile(look, anchor)
            if not common and previous and anchor.is_file() and guides:
                refs.insert(0, str(anchor))
            ref_args = dict(references=refs, strength=strength) if refs and supports_ref2va(model) else {}
            (part / "prompt.txt").write_text(text, "utf8")
            out, latent = part / "scene.avi", part / "scene.npy"
            w.errorLog = folder / "long-video.log"
            checks = []
            best = None
            for attempt in range((retries or 0) + 1):
                w.check()
                trial = part if not attempt else part / f"retry-{attempt}"
                if attempt:
                    trial.mkdir()
                    w.bus.event.emit("stage", w.stepMark + tr(
                        "장면 {0} · 화면 변화가 커서 다시 생성 중 ({1}/{2})", i + 1, attempt, retries))
                scene_seed = (seed + i + revision + attempt * 104729) % 2147483648
                candidate = trial / "scene.avi"
                if wan:
                    args = arguments(root, model, text, native, frames, scene_seed, candidate, look, False)
                    args = modify(args, root, model, dict(steps=steps or 4), trial, native)
                else:
                    args = scene_args(
                        root, model, text, native, frames, scene_seed,
                        candidate, trial / "scene.npy", previous, look, folder=trial, steps=steps,
                        anchor=anchor if anchor.is_file() else None,
                        anchor_seed=seed if retries is not None else None, **ref_args,
                    )
                execute(w, [str(root / "Image/sd-cli.exe")] + args, root / "Image")
                length = frames if wan else new_frames(frames, previous is None)
                if not valid_video(candidate, native, length, not wan):
                    if best is not None:
                        break
                    raise RuntimeError(
                        tr("장면 {0}을 만들지 못했습니다. 해상도나 길이를 줄여 보세요.", i + 1)
                    )
                compare = scene_path or guides.get("character") or guides.get("style")
                if retries is None or not (previous or (audit_key and compare)):
                    break
                metrics = assess(candidate, look, anchor, length) if previous else {"score": 0}
                if audit_key and compare:
                    from scene_guides import audit
                    issues = audit(w, audit_key, i, compare, candidate, text)
                    metrics["issues"] = issues
                    if issues:
                        metrics["score"] += 1 + len(issues) / 4
                checks.append(dict(seed=scene_seed, **metrics))
                if best is None or metrics["score"] < checks[best]["score"]:
                    best = attempt
                    if attempt:
                        (trial / "scene.avi").replace(out)
                        if not wan:
                            (trial / "scene.npy").replace(latent)
                            scene_args(
                                root, model, text, native, frames, scene_seed, out, latent,
                                previous, look, folder=part, anchor=anchor if anchor.is_file() else None, anchor_seed=seed, steps=steps, **ref_args,
                            )
                if attempt:
                    shutil.rmtree(trial)
                if metrics["score"] <= 1:
                    break
            if checks:
                (part / "quality.json").write_text(
                    json.dumps(dict(selected=best, attempts=checks), indent=2), "utf8")
            transform = match_color(made[-1], out, palette if palette.is_file() else None) if color_match and made and not cut else None
            if cut:
                palette = part / "palette.png"
                if not frame_image(out, "first").save(str(palette), "PNG"):
                    raise RuntimeError(tr("이미지 변환 실패"))
            look = part / "last.png"
            # Wan carries on from one picture: a sharp one a few frames before the
            # end, in the colours the film will show, not the soft raw last frame.
            at = frames - wan_tail(frames) if wan else "last"
            handoff = frame_image(out, at)
            if wan and transform:
                handoff = transform(handoff, at - 1)
            if not handoff.save(str(look), "PNG"):
                raise RuntimeError(tr("이미지 변환 실패"))
            if wan:  # Frames after the handoff are dropped when the scenes are joined.
                (part / "handoff.txt").write_text(str(frames - at), "utf8")
            if not anchor.is_file() and not frame_image(out, "first").save(str(anchor), "PNG"):
                raise RuntimeError(tr("이미지 변환 실패"))
            if native != size or transform:
                cropped = part / "cropped.avi"
                for _ in crop_video(out, cropped, size, transform):
                    w.check()
                out = cropped
            (part / "done").write_text("", "utf8")
            made.append(out)
            previous = look if wan else latent
        dest = clip_name(folder, model, seed)
        # Scenes kept from before the sharper handoff end on their real last frame.
        marks = {i - 1: temp / str(i - 1) / "handoff.txt" for i in skip}
        tails = {i: int(m.read_text("utf8")) for i, m in marks.items() if m.is_file()}
        join_videos(made, dest, w.check, skip_first=skip, drop_last=tails)
        save_film_note(dest, prompt="\n".join(scenes), model=model, seed=seed, size=f"{size[0]} × {size[1]}")
        if keep:
            (keep / "film.txt").write_text(str(dest), "utf8")
        return dest


# Like Motion Context: the motion comes from the frames carried over, and the
# film's first picture is a Ref2VA reference that only keeps how the people and
# things look. It is not a frame, so the scene does not go back to it.
ANCHORED = """    anchor = tensor::unsqueeze(image::to_f32(fit_canvas(image::load(anchor_path), width, height), channels = 3), axis = 2)
    anchor_latent = vae_to_dit_latents(vae, vae_encode(vae, anchor, rng = make_rng(rng_type, seed = seed)))
    anchor_ref = tensor::lerp(anchor_latent, tensor::randn_like(anchor_latent, rng = make_rng("cuda", seed = seed)), 0.001)
    condition = encode_prompt(text, prompt, width = width, height = height, media = [seen, anchor[:, :, 0]])
    predict = predictor(model, condition, audio_length = audio_shape[0], ref_latents = [anchor_ref])"""


def script(previous=None, first_frame=None, anchor=None):
    """The program for one scene. A later scene needs the last frame of the
    scene before as its first_frame, to look at, and may have an anchor: the
    first picture of the film."""
    if previous:
        text = HEAD + NEXT
        if anchor:
            plain = (
                "    condition = encode_prompt(text, prompt, width = width, height = height, media = [seen])\n"
                "    predict = predictor(model, condition, audio_length = audio_shape[0])"
            )
            assert plain in text
            text = text.replace(plain, ANCHORED)
        return text
    if not first_frame:
        return HEAD + START.replace("FIRST", PLAIN)
    free = "latent = sample(start, sigmas, predict = predict, method = method, rng = rng)"
    noise = "add_noise(predict, base,"
    return HEAD + START.replace("FIRST", PICTURE).replace(free, HELD).replace(noise, "add_noise(predict, held,")


def scene_args(root, model, prompt, size, frames, seed, out, latent, previous=None, first_frame=None, steps=None, folder=None, anchor=None, anchor_seed=None, references=(), strength=100):  # fmt: skip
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
        steps=steps or default_steps(model),
        overlap_frames=OVERLAP,
    )
    if previous:
        values["previous_path"] = Path(previous).as_posix()
    if first_frame:
        values["first_frame_path"] = Path(first_frame).as_posix()
    anchor = anchor if previous and not references and supports_ref2va(model) else None  # Needs a Ref2VA model.
    if anchor:
        values["anchor_path"] = Path(anchor).as_posix()
    text = script(previous, first_frame, anchor)
    if references and supports_ref2va(model):
        from scene_guides import reference_script
        text = reference_script(text, references, strength, seed if anchor_seed is None else anchor_seed)
    if anchor and anchor_seed is not None:
        # Only the reference encoder uses a fixed seed. Motion still has fresh noise.
        text = text.replace(ANCHORED, ANCHORED.replace("seed = seed", f"seed = {anchor_seed}"))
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
