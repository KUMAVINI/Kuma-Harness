"""Local SeedVR2 video exports, isolated from the Qt process and its CUDA DLLs."""
import os
from pathlib import Path
import subprocess
import sys
try:
    from lang import tr
except ImportError:  # This file also runs in the engine's own Python, without the app.
    def tr(text, *values):
        return text.format(*values) if values else text

SCALES = {"seedvr2x2": 2, "seedvr2x4": 4}
DIT = "seedvr2_ema_3b_fp8_e4m3fn.safetensors"
VAE = "ema_vae_fp16.safetensors"


def installation(root):
    folder = Path(root).resolve() / "Image/SeedVR2"
    python = folder / "env/Scripts/python.exe"
    for path in (python, folder / "engine/inference_cli.py", folder / "models" / DIT,
                 folder / "models" / VAE):
        if not path.is_file() or not path.stat().st_size:
            raise ValueError(tr("SeedVR2 설치 파일이 없습니다. ") + str(path))
    return folder, python


def command(root, ffmpeg, source, output, scale):
    folder, python = installation(root)
    return [str(python), "-I", "-u", "-X", "utf8", str(Path(__file__).resolve()),
            str(folder), str(Path(ffmpeg).resolve()), str(Path(source).resolve()),
            str(Path(output).resolve()), str(SCALES[scale])]


def is_job(cmd):
    return len(cmd) > 5 and cmd[5] == str(Path(__file__).resolve())


def clean_intermediates(folder):
    for name in ("seedvr-input.avi", "seedvr-output.mkv"):
        try:
            (folder / name).unlink(missing_ok=True)
        except OSError:
            pass


def prepare(window):
    if window.busy or window.videos.process is not None:
        raise ValueError(tr("현재 생성이 끝난 뒤 SeedVR2를 실행하세요."))
    try:
        window.free_gpu()
    except Exception as error:
        raise ValueError(str(error)) from error


def encode(ffmpeg, source, dest, width, height, fps):
    # Read audio from the same timeline that supplied the frames.
    args = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-n",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}",
            "-framerate", str(fps), "-i", "pipe:0", "-i", str(source),
            "-map", "0:v:0", "-map", "1:a:0?", "-c:v", "libx264", "-pix_fmt", "yuv420p"]
    if dest.suffix == ".mkv":
        args += ["-crf", "10", "-preset", "veryfast", "-c:a", "copy"]
    else:
        args += ["-crf", "17", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"]
    return subprocess.Popen(args + [str(dest)], stdin=subprocess.PIPE,
                            creationflags=subprocess.CREATE_NO_WINDOW)


def run(folder, ffmpeg, source, dest, factor):
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    engine = Path(folder) / "engine"
    sys.path.insert(0, str(engine))
    os.chdir(engine)
    sys.argv = [str(engine / "inference_cli.py"), source]
    import inference_cli as cli
    import cv2
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError(tr("SeedVR2에 필요한 CUDA GPU를 찾지 못했습니다."))
    cap = cv2.VideoCapture(source)
    width, height, total = (int(cap.get(k)) for k in (
        cv2.CAP_PROP_FRAME_WIDTH, cv2.CAP_PROP_FRAME_HEIGHT, cv2.CAP_PROP_FRAME_COUNT))
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not cap.isOpened() or min(width, height, total, fps) <= 0:
        raise ValueError(tr("SeedVR2 원본 영상을 읽을 수 없습니다."))
    width, height = width * int(factor), height * int(factor)
    sys.argv += ["--model_dir", str(Path(folder) / "models"), "--dit_model", DIT,
                 "--resolution", str(min(width, height)), "--max_resolution", str(max(width, height)),
                 "--batch_size", "5", "--chunk_size", "8", "--temporal_overlap", "1",
                 "--dit_offload_device", "cpu", "--vae_offload_device", "cpu",
                 "--vae_encode_tiled", "--vae_decode_tiled", "--vae_encode_tile_size", "512",
                 "--vae_decode_tile_size", "512", "--vae_encode_tile_overlap", "64",
                 "--vae_decode_tile_overlap", "64", "--cache_dit", "--cache_vae"]
    if width * height > 1920 * 1080:
        sys.argv += ["--blocks_to_swap", "24"]
    args = cli.parse_arguments()
    proc = None
    count = 0
    stop = dest.with_suffix(".stop")
    try:
        with torch.inference_mode():
            for chunk in cli._stream_video_chunks(
                cap=cap, frames_to_process=total, chunk_size=args.chunk_size,
                overlap=args.temporal_overlap, args=args, device_id="0", debug=cli.debug,
                runner_cache={}, log_progress=True, total_chunks=(total+7)//8,
                cleanup_timer_name="chunk_cleanup"
            ):
                if proc is None:
                    proc = encode(ffmpeg, source, dest, width, height, fps)
                for frame in chunk:
                    if stop.exists():
                        raise InterruptedError(tr("SeedVR2 중지"))
                    rgb = frame.detach().cpu().float().clamp_(0, 1).mul_(255).byte().numpy()
                    if rgb.shape[:2] != (height, width):
                        rgb = cv2.resize(rgb, (width, height), interpolation=cv2.INTER_LANCZOS4)
                    proc.stdin.write(rgb.tobytes())
                    count += 1
                    print(f"upscale_us={int(count*1e6/fps)}", flush=True)
        if count != total or proc is None:
            raise RuntimeError(tr("SeedVR2 프레임 누락 {0}/{1}", count, total))
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError(tr("SeedVR2 영상 인코딩 실패"))
    finally:
        cap.release()
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()


if __name__ == "__main__":
    run(*sys.argv[1:4], Path(sys.argv[4]), sys.argv[5])

