"""Kuma's offline NVIDIA PiD 1.5 Flux image decoder."""
from pathlib import Path
import os
import sys
try:
    from lang import tr
except ImportError:  # This file also runs in the engine's own Python, without the app.
    def tr(text, *values):
        return text.format(*values) if values else text

WEIGHTS = "model_ema_bf16.pth"
LABEL = "NVIDIA PiD 1.5 · CUDA"
CAPTION = "A high quality image, sharp details, faithful colors and natural textures."


def command(folder, source, dest, factor):
    folder = Path(folder).resolve()
    python = folder.parent / "SeedVR2/env/Scripts/python.exe"
    for path in [python, folder / WEIGHTS, folder / "PiD-main/checkpoints/ae.safetensors",
                 folder / "gemma/tokenizer.json", folder / "deps/hydra/__init__.py"]:
        if not path.is_file():
            raise RuntimeError(tr("NVIDIA PiD 설치 파일을 찾을 수 없습니다. ") + str(path))
    return [str(python), "-I", "-X", "utf8", str(Path(__file__).resolve()), str(folder),
            str(Path(source).resolve()), str(Path(dest).resolve()), str(factor)]


def load(folder, source):
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", WANDB_MODE="disabled",
                      GIT_PYTHON_REFRESH="quiet", HF_HUB_DISABLE_TELEMETRY="1")
    os.chdir(folder / "PiD-main")
    sys.path[:0] = [str(folder / "deps"), os.getcwd()]
    sys.argv = ["from_clean", "--backbone", "flux", "--input_path", source,
                "--pid_ckpt_type", "2kto4k_v1pt5", "--checkpoint_path", str(folder / WEIGHTS),
                "--scale", "4", "--degrade_sigmas", "0", "--cfg_scale", "1", "--pid_inference_steps", "4"]
    import torch
    from transformers import AutoTokenizer
    from pid._src.models import pixeldit_model as pixel
    from pid._src.inference.cli_utils import parse_clean_args
    from pid._src.utils.model_loader import load_model_from_checkpoint

    torch.set_grad_enabled(False)
    if not torch.cuda.is_available():
        raise RuntimeError("PiD requires CUDA")
    # Precompute both fixed captions once. Release Gemma before allocating the VAE.
    pixel._TEXT_ENCODER_DICT["gemma-2-2b-it"] = str(folder / "gemma")
    cache = folder / "captions-v1.pt"
    original = pixel.PixelDiTModel._encode_text_raw
    if cache.exists():
        vectors = torch.load(cache, map_location="cuda", weights_only=True)
        pixel._load_text_encoder = lambda *a, **kw: (AutoTokenizer.from_pretrained(folder / "gemma"), None)
    else:
        vectors = {}

    def encode(self, captions):
        key = tuple(captions)
        if not vectors:
            for text in (key, (CAPTION,)):
                vectors[text] = original(self, list(text))
            self.text_encoder.cpu()
            torch.cuda.empty_cache()
            tmp = cache.with_suffix(".tmp")
            torch.save(vectors, tmp)
            tmp.replace(cache)
        return vectors[key]

    pixel.PixelDiTModel._encode_text_raw = encode
    args = parse_clean_args()
    # The distilled weights are already EMA. A training shadow consumes another 5.2 GiB.
    model, _ = load_model_from_checkpoint(args.experiment, args.checkpoint_path,
                                          config_file=args.config_file, instantiate_ema=False,
                                          enable_fsdp=False, strict=False)
    model.eval()
    model.net.to(dtype=torch.bfloat16)
    model.autocast_dtype = torch.bfloat16
    torch.cuda.empty_cache()
    print("PiD loaded", torch.cuda.memory_allocated() // 1048576, flush=True)
    torch.cuda.reset_peak_memory_stats()
    return model


def tile(model, rgb):
    import torch
    from PIL import Image
    h, w = rgb.shape[:2]
    x = torch.from_numpy(rgb.copy()).permute(2, 0, 1).unsqueeze(0)
    x = (x.cuda().float() / 127.5 - 1).bfloat16()
    data = {model.config.input_caption_key: [CAPTION], "LQ_latent": model.encode_lq_latent(x).bfloat16(),
            "degrade_sigma": torch.zeros(1, device="cuda")}
    y = model.generate_samples_from_batch(data, cfg_scale=1, num_steps=4, seed=42,
                                          image_size=(h*4, w*4))[0]
    print("PiD peak MiB", torch.cuda.max_memory_allocated() // 1048576, flush=True)
    pixels = y.squeeze(1).float().clamp(-1, 1).add(1).mul(127.5).round().byte()
    return Image.fromarray(pixels.permute(1, 2, 0).cpu().numpy())


def starts(size, limit=448, overlap=64):
    if size <= limit:
        return [0]
    steps = (size - overlap - 1) // (limit - overlap)
    return [round(i * (size - limit) / (16 * steps)) * 16 for i in range(steps + 1)]


def upscale(image, factor, render):
    import numpy as np
    from PIL import Image
    w, h = image.size
    rgb = np.asarray(image.convert("RGB"))
    pw, ph = [max(128, (v + 15) // 16 * 16) for v in (w, h)]
    rgb = np.pad(rgb, ((0, ph-h), (0, pw-w), (0, 0)), mode="reflect")
    result = Image.new("RGB", (pw*factor, ph*factor))
    for y in starts(ph):
        for x in starts(pw):
            block = render(rgb[y:y+448, x:x+448])
            if factor == 2:
                block = block.resize((block.width//2, block.height//2), Image.Resampling.LANCZOS)
            mask = None
            if x or y:
                ramp = np.linspace(0, 1, 64*factor, dtype=np.float32)
                alpha = np.ones((block.height, block.width), dtype=np.float32)
                if x:
                    alpha[:, :len(ramp)] *= ramp
                if y:
                    alpha[:len(ramp)] *= ramp[:, None]
                mask = Image.fromarray((alpha * 255).astype("uint8"))
            result.paste(block, (x*factor, y*factor), mask)
    result = result.crop((0, 0, w*factor, h*factor))
    if "A" in image.getbands() or "transparency" in image.info:
        result.putalpha(image.convert("RGBA").getchannel("A").resize(result.size, Image.Resampling.LANCZOS))
    return result


def main(folder, source, dest, factor):
    from PIL import Image
    image = Image.open(source)
    model = load(Path(folder), source)
    result = upscale(image, int(factor), lambda rgb: tile(model, rgb))
    with open(dest, "xb") as output:
        result.save(output, "PNG")


if __name__ == "__main__":
    main(*sys.argv[1:])
