"""Offline integrations. Real DGL syntax and FFmpeg tests run when available."""

import os
import sys
import tempfile
import subprocess
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["KUMA_LANG"] = "ko"
import app_path
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QImage
from PySide6.QtCore import QProcess
from PySide6.QtTest import QTest
from unittest.mock import patch
import studio
from model_store import EROS, H3
from video_local import modify, media_jobs, ffmpeg, aligned, read_profiles
from video_panels import Advanced, Export
from video import arguments
from local_workbench import Workbench, cli_args, check_local, h3_script

app = QApplication([])
root = app_path.ROOT.parent


def execute(cmd, cwd):
    p = subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        timeout=35,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    assert p.returncode == 0, (cmd, p.stderr[-800:], p.stdout[-500:])
    return (p.stdout + p.stderr).decode("utf8", "replace")


with tempfile.TemporaryDirectory() as d:
    studio.APP = studio.OUT = base = Path(d).resolve()
    w = studio.Studio()
    page = w.videos
    if page.model.findText(EROS) < 0:
        page.model.addItem(EROS)  # Exercise the profile even without the optional weights.
    page.model.setCurrentText(EROS)
    w.store.root = root
    page.prompt.setPlainText("Blue sky")
    a = Advanced(page)
    a.turbo()
    a.set("frames", 126)
    a.set("repeat", 2)
    a.set("negative", "blur")
    a.set("vae-tiling", True)
    a.set("jobs", "second scene")
    a.accept()
    saved = read_profiles(page.profile_path)[EROS]
    assert "negative" not in saved and "jobs" not in saved and "frames" not in saved
    assert aligned(126) == 141 and not page.duration.isEnabled()
    page.model.setCurrentText(H3)
    assert page.duration.isEnabled() and not page.options()
    page.model.setCurrentText(EROS)
    img = QImage(128, 128, QImage.Format_RGB32)
    img.fill(0xFF444444)
    path = base / "start.png"
    assert img.save(str(path))
    opts = page.options()
    opts["end"] = str(path)
    raw = arguments(root, EROS, "blue sky", (128, 128), 22, 9, base / "clip.avi", path)
    args = modify(raw, root, EROS, opts, base, (128, 128))
    assert "--end-img" in args and "--vae-tiling" in args and "lcm" in args
    assert (base / "last.png").exists()
    opts.pop("end")
    opts["ref-image"] = [str(path)] * 2
    raw = arguments(root, EROS, "blue sky", (128, 128), 22, 9, base / "clip.avi")
    assert modify(raw, root, EROS, opts, base, (128, 128)).count("--ref-image") == 2
    opts.pop("ref-image")
    ex = Export(page)
    assert ex.values()["fps"] == 24
    bench = Workbench(page)
    from local_workbench import Variables, LocalServer, loopback_args

    if bench.recipes:
        variables = Variables(bench)
        assert "prompt_a" in variables.fields
        variables.set("prompt_a", "new scene")
        variables.accept()
        assert 'prompt_a = "new scene"' in bench.code.toPlainText()
    opts_api = LocalServer(bench).values()
    command = loopback_args(root, base, base / "key", opts_api)
    assert (
        command[command.index("--listen-ip") + 1] == "127.0.0.1"
        and command[command.index("--autodl") + 1] == "off"
    )
    bench.import_video()
    if bench.spec:
        assert "--diffusion-model" in cli_args(
            "vid_gen", bench.args.toPlainText(), bench.spec
        )
    for bad in ("rpc-servers=test", "autodl=on", "model=https://bad.example/"):
        try:
            cli_args("img_gen", bad, bench.spec)
        except ValueError:
            pass
        else:
            raise AssertionError(bad)
    print("recipes", len(bench.recipes), "options", len(bench.spec))
    for name, text in bench.recipes.items():
        if name.startswith("minimax_h3/"):
            s = h3_script(page, name, text)
            check_local(s)
            script = base / "check.dgl"
            script.write_text(s, "utf8")
            execute(
                [
                    bench.exe,
                    "-M",
                    "dgl",
                    "--autodl",
                    "off",
                    "--script",
                    script,
                    "--check",
                ],
                base,
            )
            print(name, "syntax OK")
    try:
        ff = ffmpeg(root)
    except ValueError:
        ff = None
    if ff:
        sample = base / "한글 sample.avi"
        execute(
            [
                ff,
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=128x96:rate=24:duration=1",
                "-f",
                "lavfi",
                "-i",
                "sine=duration=1",
                "-c:v",
                "mjpeg",
                "-c:a",
                "pcm_s16le",
                sample,
            ],
            base,
        )
        for fmt in ("mp4", "webm", "png", "jpg", "webp", "avi", "wav", "join"):
            dest = base / fmt
            jobs, output = media_jobs(
                root,
                [sample] * (2 if fmt == "join" else 1),
                dest,
                "mp4" if fmt == "join" else fmt,
                60 if fmt == "mp4" else 24,
                "motion",
                1,
                18,
                frames=48 if fmt == "join" else 24,
            )
            for job in jobs:
                execute(job, dest)
            found = list(dest.glob(output.name.replace("%06d", "*")))
            assert (
                len(found) == (24 if fmt in ("png", "jpg") else 1)
                and found[0].stat().st_size > 0
            )
            if fmt in ("mp4", "join"):
                log = execute([ff, "-i", output, "-f", "null", "-"], dest)
                assert (
                    "60 fps" if fmt == "mp4" else "00:00:02"
                ) in log and "Audio:" in log, log[-1600:]
            print(fmt, "OK")
    # Two real QProcess calls with a deterministic MJPEG fixture.
    import struct

    def chunk(tag, data):
        return tag + struct.pack("<I", len(data)) + data + b"\0" * (len(data) % 2)

    jpg = base / "frame.jpg"
    img.save(str(jpg))
    header = struct.pack("<14I", 41667, 0, 0, 272, 22, 0, 2, 0, 128, 128, 0, 0, 0, 0)
    clip = base / "fixture.avi"
    clip.write_bytes(
        chunk(
            b"RIFF",
            b"AVI "
            + chunk(b"avih", header)
            + chunk(
                b"LIST",
                b"movi"
                + chunk(b"00dc", jpg.read_bytes()) * 22
                + chunk(b"01wb", b"data"),
            ),
        )
    )
    calls = []

    class Fake(QProcess):
        def start(self, program, args):
            calls.append(args)
            super().start(
                sys.executable,
                [
                    "-c",
                    "import shutil,sys;shutil.copyfile(sys.argv[1],sys.argv[2])",
                    str(clip),
                    args[args.index("-o") + 1],
                ],
            )

    opts.update(frames=22, chain=True, repeat=1)
    page.resolution.setCurrentText("128 x 128")
    page.seed.setValue(23)
    (base / "Image").mkdir(exist_ok=True)
    (base / "Image/sd-cli.exe").touch()
    w.store.root = base
    with (
        patch.object(w.store, "missing", return_value=[]),
        patch("video_ui.QProcess", Fake),
    ):
        page.run()
        for _ in range(400):
            if page.process is None:
                break
            QTest.qWait(10)
    assert len(page.clips) == len(calls) == 2, page.info.text()
    assert "--init-img" not in calls[0] and "--init-img" in calls[1]
    assert calls[1][calls[1].index("-s") + 1] == "24"
    assert calls[1][calls[1].index("-p") + 1] == "second scene"
    print("queue + chain OK")
    bench.close()
    ex.close()
    w.close()
print("local video OK")
