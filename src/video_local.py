"""Offline options and media jobs for Kuma. Commands are argv lists, never shell strings."""

import json
import os
import re
import hashlib
import shutil
import subprocess
from pathlib import Path
from model_store import EROS, MODELS, supports_ref2va
from video import fill_frame, engine_size
from vision import read_image
import seedvr2
from lang import tr

SAMPLERS = "euler euler_a heun dpm2 dpm++2s_a dpm++2m dpm++2mv2 ipndm ipndm_v lcm ddim_trailing tcd res_multistep res_2s er_sde euler_cfg_pp euler_a_cfg_pp euler_ge dpm++2m_sde dpm++2m_sde_bt lms".split()
SCHEDULES = "discrete karras exponential ays gits sgm_uniform simple smoothstep kl_optimal lcm bong_tangent ltx2 logit_normal flux2 flux beta llada_image".split()
REFS = ("ref-image", "ref-video", "ref-video-audio", "ref-audio")
SESSION = {
    *REFS,
    "end",
    "negative",
    "jobs",
    "repeat",
    "chain",
    "join",
    "frames",
    "lora",
    "checkpoint",
    "tae",
}


def local(path):
    if re.search(r"(?i)://|(?:^|[=\s])(?:\\\\|//)", str(path)):
        raise ValueError(tr("로컬 파일만 선택하세요."))
    return str(path)


def file(path):
    p = Path(local(path))
    if not p.is_file():
        raise ValueError(tr("파일을 찾을 수 없습니다 · {0}", p))
    return p.resolve()


def read_profiles(path):
    try:
        data = json.loads(path.read_text("utf8"))
        return (
            {k: v for k, v in data.items() if isinstance(v, dict)}
            if isinstance(data, dict)
            else {}
        )
    except (ValueError, OSError):
        return {}


def save_profile(path, model, options):
    profiles = read_profiles(path)
    profiles[model] = {k: v for k, v in options.items() if k not in SESSION}
    if profiles[model].get("preview") == "tae":
        profiles[model]["preview"] = ""
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(profiles, ensure_ascii=False, indent=2), "utf8")
    tmp.replace(path)


def aligned(n):
    return 5 + 17 * ((max(22, n) - 5 + 16) // 17)


def plan(prompt, o):
    extra = [x.strip() for x in o.get("jobs", "").splitlines() if x.strip()]
    jobs = [p for p in [prompt] + extra for _ in range(int(o.get("repeat", 1)))]
    if len(jobs) > 100:
        raise ValueError(tr("한 번에 최대 100개 작업을 넣을 수 있습니다."))
    return jobs


def modify(args, root, model, o, target, size):
    args = list(args)

    def replace(key, value):
        args[args.index("--" + key) + 1] = str(value)

    def add(key, value):
        args.extend(["--" + key, str(value)])

    from model_store import is_wan
    if is_wan(model):
        steps = int(o.get("steps", 4))
        if not 2 <= steps <= 200:
            raise ValueError(tr("Wan 생성 단계는 2~200 사이로 선택하세요."))
        replace("high-noise-steps", steps // 2)
        replace("steps", steps - steps // 2)
        return args

    if o.get("checkpoint"):
        replace("diffusion-model", file(o["checkpoint"]))
    for k in ("steps", "cfg-scale", "rng", "max-vram"):
        if k in o:
            replace(k, o[k])
    for k in (
        "sampling-method",
        "scheduler",
        "sigmas",
        "sampler-rng",
        "cache-mode",
        "cache-option",
        "attn-type",
        "linear-type",
        "conv-direct",
        "backend",
        "params-backend",
        "auto-fit",
        "batched-cfg",
        "extra-sample-args",
        "model-args",
        "lora-apply-mode",
    ):
        if o.get(k):
            add(k, local(o[k]))
    for k in (
        "flow-shift",
        "max-ram",
        "threads",
        "compression-quality",
        "eta",
        "guidance",
        "img-cfg-scale",
        "strength",
    ):
        if o.get(k, 0) > 0:
            add(k, o[k])
    for k in (
        "offload-to-cpu",
        "disable-prefetch",
        "disable-segmented-compute",
        "eager-load",
        "temporal-tiling",
        "vae-tiling",
    ):
        if o.get(k):
            args.append("--" + k)
    if not o.get("mmap", True):
        args.remove("--mmap")
    if o.get("vae-tiling"):
        add("vae-tile-size", o["tile"])
        add("vae-tile-overlap", o["overlap"])
    if o.get("temporal-tiling"):
        if o["toverlap"] >= o["temporal"]:
            raise ValueError(tr("시간 겹침은 시간 타일보다 작아야 합니다."))
        add(
            "extra-tiling-args",
            f"temporal_tile_frames={o['temporal']},temporal_tile_overlap={o['toverlap']}",
        )
    if o.get("negative"):
        add("negative-prompt", o["negative"])
    if o.get("preview") == "tae":
        if not o.get("tae"):
            raise ValueError(tr("TAE 미리보기용 모델을 지정하세요."))
        add("taesd", file(o["tae"]))
        args.append("--taesd-preview-only")
    if o.get("preview"):
        add("preview", o["preview"])
        add("preview-path", target / "preview.avi")
        add("preview-interval", o["interval"])
        if o.get("noisy"):
            args.append("--preview-noisy")
    if o.get("lora"):
        paths = [file(p) for p in o["lora"]]
        if len({p.parent for p in paths}) > 1:
            raise ValueError(tr("같은 폴더에 있는 LoRA를 선택하세요."))
        if any(re.search(r"[<>:]", p.stem) for p in paths):
            raise ValueError(tr("LoRA 파일 이름을 확인하세요."))
        add("lora-model-dir", paths[0].parent)
        args[args.index("-p") + 1] += " " + " ".join(
            f"<lora:{p.stem}:{o['weight']}>" for p in paths
        )
    if o.get("end"):
        if "--init-img" not in args:
            raise ValueError(tr("마지막 이미지를 쓰려면 첫 이미지도 지정하세요."))
        end = fill_frame(read_image(file(o["end"]), 4096), engine_size(size))
        path = target / "last.png"
        if not end.save(str(path)):
            raise ValueError(tr("마지막 이미지 저장 실패"))
        add("end-img", path)
    if any(o.get(k) for k in REFS):
        if "--init-img" in args:
            raise ValueError(tr("참조 모드와 첫·끝 프레임 모드를 따로 사용하세요."))
        if not o.get("checkpoint") and not supports_ref2va(model):
            raise ValueError(tr("참조 모드용 Ref2VA 모델 파일을 선택하세요."))
        if len(o.get("ref-video-audio", [])) > len(o.get("ref-video", [])):
            raise ValueError(tr("교체할 소리마다 참조 영상이 필요합니다."))
        add("llm_vision", root / MODELS[model]["files"][5]["dest"])
        for k in REFS:
            for p in o.get(k, []):
                folder = k == "ref-video" and Path(local(p)).is_dir()  # Frames at 24 fps.
                add(k, Path(p).resolve() if folder else file(p))
    return args


REF_SECONDS = 10  # The start of a reference video is enough to follow.
REF_SIDE = 768


def ref_video(root, src, cache):
    """A reference video as the engine reads it: a folder of frames at 24 fps,
    and its sound as WAV when it has any. Made once per file and kept."""
    src = Path(file(src))
    stat = src.stat()
    key = hashlib.sha1(f"{src}|{stat.st_size}|{stat.st_mtime_ns}".encode()).hexdigest()[:16]
    folder = Path(cache) / key
    frames, sound = folder / "frames", folder / "sound.wav"
    if not (folder / "done").is_file():
        shutil.rmtree(folder, ignore_errors=True)
        frames.mkdir(parents=True)
        ff = str(ffmpeg(root))
        quiet = dict(capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        scale = (
            f"fps=24,scale='if(gt(iw,ih),min({REF_SIDE},iw),-2)':'if(gt(iw,ih),-2,min({REF_SIDE},ih))'"
            ",scale=trunc(iw/2)*2:trunc(ih/2)*2"
        )
        done = subprocess.run(
            [ff, "-hide_banner", "-nostdin", "-loglevel", "error", "-i", str(src),
             "-t", str(REF_SECONDS), "-vf", scale, "-an", str(frames / "%05d.png")],
            **quiet,
        )  # fmt: skip
        if done.returncode or not any(frames.iterdir()):
            shutil.rmtree(folder, ignore_errors=True)
            raise ValueError(tr("참조 영상을 읽을 수 없습니다 · {0}", src.name))
        subprocess.run(
            [ff, "-hide_banner", "-nostdin", "-loglevel", "error", "-i", str(src),
             "-t", str(REF_SECONDS), "-map", "0:a:0", "-ac", "2", "-ar", "32000", str(sound)],
            **quiet,
        )  # fmt: skip  # No sound is fine.
        (folder / "done").write_text("", "utf8")
    return frames, (sound if sound.is_file() and sound.stat().st_size > 1000 else None)


def ref_options(root, videos, cache):
    """ref-video, and ref-video-audio when every video has sound (they pair by order)."""
    made = [ref_video(root, p, cache) for p in videos]
    found = {"ref-video": [str(f) for f, _ in made]}
    if made and all(s for _, s in made):
        found["ref-video-audio"] = [str(s) for _, s in made]
    return found


def ffmpeg(root):
    for path in (
        root / "Image/ffmpeg.exe",
        shutil.which("ffmpeg.exe"),
        Path(os.getenv("LOCALAPPDATA", ".")) / "oopz/ffmpeg.exe",
        Path(os.getenv("ProgramFiles", ".")) / "Virtual Desktop Streamer/ffmpeg.exe",
    ):
        if path and Path(path).is_file():
            return Path(path)
    raise ValueError(tr("Image 폴더에 로컬 ffmpeg.exe가 필요합니다."))


def media_jobs(
    root,
    clips,
    folder,
    fmt,
    fps,
    method,
    scale,
    quality,
    audio="",
    mute=False,
    frames=0,
):
    """Return sequential jobs and destination. Never replace an existing export."""
    ff = ffmpeg(root)
    files = [file(x) for x in clips]
    folder.mkdir(exist_ok=False, parents=True)
    prefix = [
        str(ff),
        "-hide_banner",
        "-nostdin",
        "-loglevel",
        "warning",
        "-n",
        "-protocol_whitelist",
        "file,pipe",
    ]
    if len(files) > 1:
        listing = folder / "clips.txt"
        listing.write_text(
            "".join(
                "file '" + p.as_posix().replace("'", "'\\''") + "'\n" for p in files
            ),
            "utf8",
        )
        inputs = ["-f", "concat", "-safe", "0", "-i", str(listing)]
    else:
        inputs = ["-i", str(files[0])]
    jobs = []
    filters = []
    if scale in seedvr2.SCALES and fmt != "wav":
        source = files[0]
        if len(files) > 1:
            source = folder / "seedvr-input.avi"
            jobs.append(prefix + inputs + ["-map", "0:v:0", "-map", "0:a?", "-c", "copy", str(source)])
        enlarged = folder / "seedvr-output.mkv"
        jobs.append(seedvr2.command(root, ff, source, enlarged, scale))
        inputs = ["-i", str(enlarged)]
        scale = 1
    if fps != 24 and fmt not in ("wav", "gif"):
        if method == "RIFE":
            rife = file(root / "Image/rife/rife-ncnn-vulkan.exe")
            if len(files) != 1 or not frames:
                raise ValueError(tr("RIFE는 한 번에 한 영상만 변환합니다."))
            models = rife.parent / "rife-v4.6"
            if not models.is_dir():
                raise ValueError(tr("Image/rife/rife-v4.6 모델 폴더가 필요합니다."))
            src, out = folder / "input", folder / "interpolated"
            src.mkdir()
            out.mkdir()
            jobs.extend(
                [
                    prefix + inputs + [str(src / "%08d.png")],
                    [
                        str(rife),
                        "-m",
                        str(models),
                        "-i",
                        str(src),
                        "-o",
                        str(out),
                        "-n",
                        str(round(frames * fps / 24)),
                        "-f",
                        "%08d.png",
                    ],
                ]
            )
            inputs = ["-framerate", str(fps), "-i", str(out / "%08d.png")] + inputs
        elif method == "motion":
            filters.append(
                f"tpad=stop_mode=clone:stop=2,minterpolate=fps={fps}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1"
            )
        else:
            filters.append(f"fps={fps}")
    if scale != 1:
        filters.append(f"scale=iw*{scale}:ih*{scale}:flags=lanczos")
    if audio:
        inputs += ["-protocol_whitelist", "file,pipe", "-i", str(file(audio))]
    ai = int("-framerate" in inputs) + int(bool(audio))
    cmd = prefix + inputs
    dest = folder / ("frame_%06d." + fmt if fmt in ("png", "jpg") else "video." + fmt)
    if fmt == "wav":
        cmd += ["-map", f"{ai}:a:0", "-vn", "-c:a", "pcm_s16le"]
    else:
        cmd += ["-map", "0:v:0"]
        if fmt in ("mp4", "webm", "avi"):
            filters.append("pad=ceil(iw/2)*2:ceil(ih/2)*2")
            if not mute:
                cmd += [
                    "-map",
                    f"{ai}:a:0?",
                    "-c:a",
                    {"mp4": "aac", "webm": "libopus", "avi": "pcm_s16le"}[fmt],
                ]
        if fmt == "gif":  # Light enough to share: 12 FPS, its own palette.
            from gif_tools import PALETTE

            filters = ["fps=12", *filters, PALETTE]
        if filters:
            cmd += ["-vf", ",".join(filters)]
        if frames:
            cmd += ["-t", f"{frames / 24:.8f}"]
        if fmt == "mp4":
            codec = (
                "mpeg4" if ff.parent.name == "Virtual Desktop Streamer" else "libx264"
            )
            cmd += ["-c:v", codec, "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
            cmd += ["-crf", str(quality)] if codec == "libx264" else ["-q:v", "3"]
        elif fmt == "webm":
            cmd += ["-c:v", "libvpx-vp9", "-b:v", "0", "-crf", str(quality)]
        elif fmt == "gif":
            cmd += ["-loop", "0", "-an"]
        elif fmt == "webp":
            cmd += ["-c:v", "libwebp_anim", "-loop", "0", "-an"]
        elif fmt == "avi":
            cmd += ["-c:v", "mjpeg", "-q:v", "2"]
        elif fmt == "jpg":
            cmd += ["-q:v", "2"]
    jobs.append(cmd + [str(dest)])
    return jobs, dest
