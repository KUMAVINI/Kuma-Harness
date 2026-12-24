"""Isolated Real-ESRGAN worker. Keep one local model loaded for the whole film."""

import ctypes as ct
import os
import subprocess as sp
import sys
from pathlib import Path
from lang import tr


class Upscaler:
    def __init__(self, engine, model):
        self.directory = os.add_dll_directory(str(engine))
        lib = ct.CDLL(str(engine / "stable-diffusion.dll"))
        P, I, S, T = ct.c_void_p, ct.c_int, ct.c_size_t, ct.c_char_p

        def api(name, result, *args):
            fn = getattr(lib, "sd_" + name)
            fn.restype = result
            fn.argtypes = args
            setattr(self, name, fn)

        api("get_last_error", T)
        api("upscaler_opt_create", P)
        api("upscale_opt_create", P)
        api("opt_free", None, P)
        api("opt_set_string", I, P, T, T)
        api("opt_set_tensor", I, P, T, P)
        api("upscaler_create", I, P, ct.POINTER(P))
        api("upscaler_free", None, P)
        api("upscaler_get_scale", I, P)
        api("tensor_create", P, I, S, ct.POINTER(ct.c_int64), P, S)
        api("tensor_free", None, P)
        api("tensor_byte_size", S, P)
        api("tensor_data", P, P)
        api("upscale", I, P, P, ct.POINTER(P))
        api("result_get_image", P, P, S)
        api("result_free", None, P)
        self.ctx = P()
        opts = self.upscaler_opt_create()
        try:
            self.check(not opts)
            self.check(
                self.opt_set_string(opts, b"model_path", str(model).encode("utf8"))
            )
            self.check(self.upscaler_create(opts, ct.byref(self.ctx)))
            if self.upscaler_get_scale(self.ctx) != 4:
                raise RuntimeError(tr("4× Real-ESRGAN 모델이 필요합니다."))
        finally:
            self.opt_free(opts)

    def check(self, error):
        if error:
            raise RuntimeError(
                (self.get_last_error() or b"Real-ESRGAN failed").decode(
                    "utf8", "replace"
                )
            )

    def process(self, frame, w, h):
        shape = (ct.c_int64 * 3)(3, w, h)
        tensor = self.tensor_create(1, 3, shape, frame, len(frame))
        opts = self.upscale_opt_create()
        result = ct.c_void_p()
        try:
            self.check(not tensor or not opts)
            self.check(self.opt_set_tensor(opts, b"image", tensor))
            self.check(self.upscale(self.ctx, opts, ct.byref(result)))
            image = self.result_get_image(result, 0)
            self.check(not image or self.tensor_byte_size(image) != len(frame) * 16)
            return ct.string_at(self.tensor_data(image), len(frame) * 16)
        finally:
            self.result_free(result)
            self.opt_free(opts)
            self.tensor_free(tensor)

    def close(self):
        self.upscaler_free(self.ctx)
        self.directory.close()


def run(ffmpeg, engine, model, src, dest, w, h, fps, factor):
    w, h, fps, factor = map(int, (w, h, fps, factor))
    model = Upscaler(Path(engine), Path(model))
    base = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error"]
    decoder = base + ["-i", src, "-an", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]
    encoder = base + [
        "-n",
        "-f",
        "rawvideo",
        "-pixel_format",
        "rgb24",
        "-video_size",
        f"{w * 4}x{h * 4}",
        "-framerate",
        str(fps),
        "-i",
        "pipe:0",
        "-i",
        src,
        "-map",
        "0:v:0",
        "-map",
        "1:a:0?",
        "-c:a",
        "copy",
    ]
    if factor == 2:
        encoder += ["-vf", f"scale={w * 2}:{h * 2}:flags=lanczos"]
    encoder += [
        "-c:v",
        "libx264",
        "-threads",
        "6",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        dest,
    ]
    try:
        with (
            sp.Popen(
                decoder, stdout=sp.PIPE, creationflags=sp.CREATE_NO_WINDOW
            ) as reader,
            sp.Popen(
                encoder, stdin=sp.PIPE, creationflags=sp.CREATE_NO_WINDOW
            ) as writer,
        ):
            try:
                n = 0
                stop = Path(dest).with_suffix(".stop")
                while frame := reader.stdout.read(w * h * 3):
                    if stop.exists():
                        return
                    if len(frame) != w * h * 3:
                        raise RuntimeError(tr("프레임 읽기 실패"))
                    writer.stdin.write(model.process(frame, w, h))
                    n += 1
                    print(f"\nupscale_us={n * 1000000 // fps}", flush=True)
                writer.stdin.close()
                if reader.wait() or writer.wait() or not n:
                    raise RuntimeError(tr("FFmpeg 처리 실패"))
            finally:
                for proc in (reader, writer):
                    if proc.poll() is None:
                        proc.kill()
    finally:
        model.close()


if __name__ == "__main__":
    run(*sys.argv[1:])
