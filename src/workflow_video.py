"""Local operations shared by workflow validation and the worker thread."""

from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import seedvr2
from lang import tr
from video import index_video, valid_video, engine_size, clip_name
from video_local import file, ffmpeg, media_jobs, REFS

FORMATS = ("mp4", "webm", "webp", "gif", "avi", "wav", "png", "jpg")
RATES = (24, 30, 48, 60, 120)
METHODS = ("motion", "repeat", "RIFE")


def validate_export(root, n):
    ffmpeg(root)
    if n["fmt"] != "wav" and n.get("scale", 1) in seedvr2.SCALES:
        seedvr2.installation(root)
    if n["fmt"] in ("mp4", "webm", "avi") and n["sound"] and not n["mute"]:
        file(n["sound"])
    if n["fmt"] != "wav" and n["method"] == "RIFE" and n["fps"] != 24:
        file(root / "Image/rife/rife-ncnn-vulkan.exe")
        if not (root / "Image/rife/rife-v4.6").is_dir():
            raise ValueError(tr("RIFE 모델이 없습니다."))


def validate_video(n, first):
    opts = n["options"]
    if opts.get("end") and not first:
        raise ValueError(tr("끝 이미지와 함께 쓸 첫 이미지를 연결하세요."))
    if first and any(opts.get(k) for k in REFS):
        raise ValueError(tr("다중 참조 설정을 비우거나 시작 이미지를 분리하세요."))
    for k in ("checkpoint", "end", "tae"):
        if opts.get(k):
            file(opts[k])
    for k in (*REFS, "lora"):
        for path in opts.get(k, []):
            file(path)


def execute(w, cmd, folder):
    w.check()
    with w.errorLog.open("wb") as log:
        w.task = subprocess.Popen(
            cmd,
            cwd=folder,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        while w.task.poll() is None:
            if w.cancel.wait(0.2):
                w.task.kill()
                w.task.wait()
                w.check()
    w.check()
    if w.task.returncode:
        raise RuntimeError(
            w.errorLog.read_text("utf8", errors="replace")[-550:] or tr("영상 처리 실패")
        )


def convert(w, n, paths):
    root = w.store.root
    folder = w.videos.folder / "Exports" / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    sources = [index_video(p) for p in paths]
    if len({(size, audio) for size, _, audio in sources}) != 1:
        raise ValueError(tr("합칠 영상의 해상도와 소리 유무를 맞춰 주세요."))
    if n["fmt"] == "wav" and not sources[0][2]:
        raise ValueError(tr("소리가 없는 영상입니다. 다른 영상을 선택하세요."))
    count = sum(len(x[1]) for x in sources)
    jobs, dest = media_jobs(
        root,
        paths,
        folder,
        n["fmt"],
        n["fps"],
        n["method"],
        n["scale"],
        n["quality"],
        n["sound"] if n["fmt"] in ("mp4", "webm", "avi") and not n["mute"] else "",
        n["mute"],
        count,
    )
    w.errorLog = folder / "export.log"
    try:
        for cmd in jobs:
            if seedvr2.is_job(cmd):
                w.free_gpu()
                stage = tr("SeedVR2 · CUDA 영상 확대 중")
            else:
                stage = tr("영상 내보내기 · {0}", n["fmt"].upper())
            w.bus.event.emit("stage", w.stepMark + stage)
            execute(w, cmd, folder)
    finally:
        seedvr2.clean_intermediates(folder)
    if "%06d" in dest.name:
        if next(folder.glob("frame_*." + n["fmt"]), None):
            return folder
    elif dest.is_file() and dest.stat().st_size:
        return dest
    raise RuntimeError(tr("내보낸 파일이 비어 있습니다."))


def hires(w, n, prompt, seed):
    """Use only the bundled two-pass H3 recipe, with fixed output paths."""
    from local_workbench import recipes, render_h3, check_local
    from media_library import save_film_note

    root = w.store.root
    folder = w.videos.folder
    folder.mkdir(parents=True, exist_ok=True)
    name = "minimax_h3/minimax-h3-latent-hires.dgl"
    text = recipes(root / "Image/sd-server.exe").get(name)
    if not text:
        raise ValueError(tr("현재 엔진에 H3 2단계 확대 예제가 없습니다."))
    size = engine_size(tuple(map(int, n["size"].split("x"))))
    text = render_h3(
        root, n["model"], name, text, {}, size, n["frames"], seed, prompt, False
    )
    check_local(text)
    w.free_gpu()
    with TemporaryDirectory(dir=folder, ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        (work / "output").mkdir()
        script = work / "hires.dgl"
        script.write_text(text, "utf8")
        w.errorLog = folder / "hires.log"
        w.bus.event.emit("stage", w.stepMark + tr("2단계 확대 중"))
        execute(
            w,
            [
                str(root / "Image/sd-cli.exe"),
                "-M",
                "dgl",
                "--script",
                str(script),
                "--autodl",
                "off",
                "--mmap",
                "--max-vram",
                "-1",
            ],
            work,
        )
        out = next((work / "output").glob("*.avi"), None)
        if not out or not valid_video(
            out, tuple(x * 2 for x in size), n["frames"], True
        ):
            raise RuntimeError(tr("확대 영상의 크기, 길이 또는 소리를 확인할 수 없습니다."))
        dest = clip_name(folder, n["model"], seed)
        out.rename(dest)
        save_film_note(dest, prompt=prompt, model=n["model"], seed=seed, size=f"{size[0] * 2} × {size[1] * 2}")
        return dest
