"""Image workflow settings and PiD tiling without loading CUDA models."""
import app_path
from pathlib import Path
import subprocess
import pid_image
from workflows import node, clean, needs_upscaler

for kind in ("", "pid", "other"):
    flow = clean({"nodes": [node("enlarge", factor=4, upscale_kind=kind)]})
    assert flow["nodes"][0]["upscale_kind"] == ("pid" if kind == "pid" else "")
    assert needs_upscaler(flow) == (kind != "pid")

folder = app_path.ROOT.parent / "Image/PiD"
if (folder / pid_image.WEIGHTS).is_file():
    cmd = pid_image.command(folder, "원본.png", "결과.png", 4)
    subprocess.run([cmd[0], "-I", "-c", """
import sys
sys.path.insert(0, sys.argv[1])
from PIL import Image
import numpy as np
from pid_image import upscale
def render(a):
    assert max(a.shape[:2]) <= 448 and all(v % 16 == 0 for v in a.shape[:2])
    return Image.fromarray(a).resize((a.shape[1]*4,a.shape[0]*4), Image.Resampling.NEAREST)
for size in [(37, 85), (449, 193), (953, 581)]:
    img = Image.new("RGBA", size, (202,43,113,192))
    for f in (2,4):
        out = upscale(img, f, render)
        assert out.size == (size[0]*f, size[1]*f)
        assert out.getextrema() == ((202,202),(43,43),(113,113),(192,192))
""", str(Path(pid_image.__file__).parent)], check=True)
print("PiD OK")
