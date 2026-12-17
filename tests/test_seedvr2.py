"""Offline export planning and media I/O. SeedVR2 neural inference is stubbed."""
import app_path
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import seedvr2
from video_local import media_jobs, ffmpeg
from workflows import node, clean
from video_editor import MODES

root = app_path.ROOT.parent
for scale in seedvr2.SCALES:
    assert scale in MODES
    assert clean(dict(nodes=[node("export",scale=scale)]))["nodes"][0]["scale"] == scale
assert clean(dict(nodes=[node("export",scale=3)]))["nodes"][0]["scale"] == 3
with TemporaryDirectory() as td:
    temp = Path(td)
    try:
        seedvr2.installation(temp)
    except ValueError:
        pass
    else:
        raise AssertionError("Missing SeedVR2 install accepted")
    if (root / "Image/SeedVR2/env/Scripts/python.exe").is_file():
        ff = ffmpeg(root)
        clip = temp / "소리 포함.avi"
        subprocess.run([ff,"-loglevel","error","-f","lavfi","-i","testsrc2=size=128x96:rate=24:duration=0.5",
                        "-f","lavfi","-i","sine=duration=0.5","-c:v","mjpeg","-c:a","pcm_s16le",clip],check=True)
        jobs,out=media_jobs(root,[clip],temp/"export","mp4",24,"motion","seedvr2x2",18,frames=12)
        assert len(jobs)==2 and seedvr2.is_job(jobs[0]) and "lanczos" not in str(jobs[1])
        assert jobs[0][-1]=="2"
        folder,python=seedvr2.installation(root)
        editor=temp/"edited.mp4"
        cmd=seedvr2.command(root,ff,clip,editor,"seedvr2x4")
        # Exercise the installed CLI's argument parsing and overlap handling on CPU.
        code="""
import sys,os,runpy
from pathlib import Path
script,folder,ff,src,dst,factor,editor=sys.argv[1:]
sys.argv=[script,src]
sys.path.insert(0,str(Path(folder)/'engine'))
import inference_cli as cli
import torch
torch.cuda.is_available=lambda: True
cli._process_frames_core=lambda frames_tensor,**kwargs: frames_tensor
run=runpy.run_path(script)['run']
for target,f in [(dst,factor),(editor,'4')]:
    run(folder,ff,src,Path(target),f)
"""
        env=dict(os.environ,CUDA_VISIBLE_DEVICES="",HF_HUB_OFFLINE="1")
        subprocess.run([python,"-I","-X","utf8","-c",code,*jobs[0][5:],editor],env=env,check=True)
        subprocess.run(jobs[1],check=True)
        for file,sz in ((out,"256x192"),(editor,"512x384")):
            res=subprocess.run([ff,"-hide_banner","-i",file,"-map","0:v","-map","0:a","-f","null","-"],
                               capture_output=True,check=True)
            assert sz.encode() in res.stderr and b"24 fps" in res.stderr
        seedvr2.clean_intermediates(out.parent)
        assert out.exists() and not Path(jobs[0][-2]).exists()
print("SeedVR2 integration OK")
