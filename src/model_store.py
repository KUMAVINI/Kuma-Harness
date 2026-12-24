"""Download the models this app was tested with, straight from their publishers."""

import errno
import hashlib
import json
import struct
import http.client
import shutil
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urljoin
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,QLineEdit,QTabBar,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QScrollArea,
    QFrame,
    QVBoxLayout,
)

from interface import btn, frame, label
from lang import tr
from library import in_use,inspect_model,library_panel
from removal import erase, started
import strata_setup

HOST = "https://huggingface.co/"
ENGINE = "Strata"
STRATA = (
    "strata-engine/Qwen4-35B-A3B-Strata",
    "7075570aadec5c33168c9295521d032bc2b83c48",
)
HERETIC = (
    "OS-Software/Qwen4-35B-A3B-Uncensored-Heretic-v3-GGUF",
    "a31d2884817f3a887bf3df014d9ac4106a287b18",
)
QWEN_VL = (
    "Qwen/Qwen3-VL-4B-Instruct-GGUF",
    "1cd86afb9a95c410a6038ab3b40d8b578c892266",
)
LORA = ("conradlocke/krea2-identity-edit", "f33b26291c640e8ec50b0da420bfee3c9a660daa")


def item(source, remote, folder, size, sha256, name=""):
    """One file: pinned to a revision, so the hash always matches."""
    return dict(
        url=f"{HOST}{source[0]}/resolve/{source[1]}/{remote}",
        dest=f"{folder}/{name or Path(remote).name}".lstrip("/"),
        size=size,
        sha256=sha256,
    )


PLE = item(
    STRATA,
    "Qwen4-35B-A3B-PLE-Q4.gguf",
    "",
    11520226288,
    "2d98fe1c307fa80497dfc5e10ac47afddee0154a210f420431fe51831cda2c60",
)
TOKENIZER = [
    item(STRATA, "tokenizer/" + name, "data/models/qwen4-35b-a3b/tokenizer", size, sha)
    for name, size, sha in (
        (
            "tokenizer.json",
            13305274,
            "acfb8b5f1aefe5b6705cb33f4bd82e0525efcd6c26658f26a15397696983262e",
        ),
        (
            "tokenizer_config.json",
            8645,
            "316eca8075beddb07a7b31357de252d0a208b9e550d44ec723459e46c8dafda9",
        ),
        (
            "chat_template.jinja",
            11897,
            "33d8fe1cbc49b3320af4afe54b00b9cb14dbf26745e2284fa601bbf46eb958e0",
        ),
        (
            "generation_config.json",
            201,
            "fd7aeda4b1c5c23c80381ab32a06bde66a1da9a0266a3ae75eff7395c83a09fc",
        ),
    )
]
# kind: "strata" runs on the Strata engine and is prepared after the download,
# "gguf" is registered after it. "extra" is the space the preparation needs.
MODELS = {
    ENGINE: dict(
        kind="engine",
        about=tr("Qwen4 모델을 실행하는 엔진 · 모델을 받으면 함께 설치됩니다"),
        page="https://github.com/Niko1221/Strata",
        license=tr("MIT · NVIDIA CUDA와 Microsoft 런타임 포함"),
        files=[],
        extra=400_000_000,
    ),
    "Qwen2.5 0.5B": dict(
        kind="gguf",
        title="Qwen2.5 0.5B Instruct · Q4_K_M",
        about=tr("작은 대화 모델 · 설치 확인용"),
        page="Qwen/Qwen2.5-0.5B-Instruct-GGUF",
        license="Apache-2.0",
        files=[
            item(
                (
                    "Qwen/Qwen2.5-0.5B-Instruct-GGUF",
                    "9217f5db79a29953eb74d5343926648285ec7e67",
                ),
                "qwen2.5-0.5b-instruct-q4_k_m.gguf",
                "Models",
                491400032,
                "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db",
            )
        ],
    ),
    "Compact": dict(
        kind="strata",
        title="Qwen4 35B-A3B · Strata Compact",
        about=tr("Qwen4 대화 · 코딩 · 가벼운 쪽"),
        page=STRATA[0],
        license="Apache-2.0",
        files=[
            item(
                STRATA,
                "Qwen4-35B-A3B-Compact.strata",
                "",
                11489329152,
                "57bd0ebba1813cbbc0677803fe63ea35a09bb6131273da765a8a2dde979a4829",
            ),
            PLE,
            *TOKENIZER,
        ],
    ),
    "Balanced": dict(
        kind="strata",
        title="Qwen4 35B-A3B · Strata Balanced",
        about=tr("Qwen4 대화 · 코딩 · RAM을 많이 사용"),
        page=STRATA[0],
        license="Apache-2.0",
        files=[
            item(
                STRATA,
                "Qwen4-35B-A3B-Balanced.strata",
                "",
                22636199936,
                "8f2ee55fe78b42653909e2d21caa8a120e7e9cf055b4af30506b2beca1340be7",
            ),
            PLE,
            *TOKENIZER,
        ],
    ),
    "Qwen4 Vision": dict(
        kind="strata",
        title="Qwen4 35B-A3B · Vision",
        about=tr("Qwen4 모델의 이미지 보기 기능"),
        page=STRATA[0],
        license="Apache-2.0",
        files=[
            item(
                STRATA,
                "Qwen4-35B-A3B-Vision.strata",
                "",
                893190144,
                "950cf1924f70cc7022d77a8608e2530441c877c4668095571392ded39f2005b0",
            )
        ],
    ),
    "Heretic v3": dict(
        kind="strata",
        title="Qwen4 35B-A3B Uncensored Heretic v3 · IQ4_XS",
        about=tr("거절을 줄인 Qwen4 변형 · 변환에 21 GB가 더 필요"),
        page=HERETIC[0],
        license="Apache-2.0",
        extra=21_000_000_000,
        files=[
            item(
                HERETIC,
                "Qwen4-35B-A3B-Uncensored-Heretic-v3-UD-IQ4_XS-00001-of-00002.gguf",
                "Heretic",
                20516282464,
                "40c7bdd2fd62becb73f69e1a2b921892047deff976376091ceba6419f8064e01",
            ),
            item(
                HERETIC,
                "Qwen4-35B-A3B-Uncensored-Heretic-v3-UD-IQ4_XS-00002-of-00002.gguf",
                "Heretic",
                11520258240,
                "419b93856e79a6f2338160d98d3b6b75042c57786af92c3010405b7b808dc4b4",
            ),
        ],
    ),
    "WAI Illustrious v17": dict(
        kind="image",
        about=tr("애니 이미지 만들기와 수정"),
        page="LyliaEngine/waiIllustriousSDXL_v170",
        license=tr("CDLA-Permissive-2.0 · 기반 모델 조건도 확인"),
        files=[
            item(
                (
                    "LyliaEngine/waiIllustriousSDXL_v170",
                    "5ef4e2da7173a160ad04aebcaa2fdcd6d20ed792",
                ),
                "waiIllustriousSDXL_v170.safetensors",
                "Image",
                6938040682,
                "f116b0c78ff441467b0cdc8f1936e1ed18ea31e9997c7b132b1b8db533f0bd04",
            )
        ],
    ),
    "SDXL Turbo": dict(
        kind="image",
        about=tr("이미지를 빠르게 만들기"),
        page="stabilityai/sdxl-turbo",
        license=tr("Stability AI Community · 상업적 이용은 조건 있음"),
        files=[
            item(
                (
                    "stabilityai/sdxl-turbo",
                    "71153311d3dbb46851df1931d3ca6e939de83304",
                ),
                "sd_xl_turbo_1.0_fp16.safetensors",
                "Image",
                6938081905,
                "e869ac7d6942cb327d68d5ed83a40447aadf20e0c3358d98b2cc9e270db0da26",
            )
        ],
    ),
    "Krea 2": dict(
        kind="image",
        about=tr("이미지 만들기와 말로 수정하기"),
        page=LORA[0],
        license=tr("비상업용만 가능 · Krea 2 Community 및 LoRA 라이선스"),
        files=[
            item(
                (
                    "vantagewithai/Krea-2-Turbo-GGUF",
                    "390847e2835c16bdf82303731e3d35b874760d89",
                ),
                "krea2_turbo-Q4_K_M.gguf",
                "Image/krea2",
                7486289184,
                "bc12f539de7a7a6ddf9bac17ec6e5bfecd42c3517190f491131d8464a1034b40",
            ),
            item(
                LORA,
                "krea2_general_edit_v2_r64.safetensors",
                "Image/krea2",
                457140008,
                "9d784bd3669388c9ae0069ad42fadac1302740fbab4cfe27b62a5565478a6aa4",
            ),
            item(
                QWEN_VL,
                "Qwen3VL-4B-Instruct-Q4_K_M.gguf",
                "Image/krea2",
                2497281664,
                "66358cb18bb6b3b1b6675aa412c7a88ef01d228f481184d13668e5201c730a0a",
            ),
            item(
                QWEN_VL,
                "mmproj-Qwen3VL-4B-Instruct-F16.gguf",
                "Image/krea2",
                836180256,
                "256f3a43bd4205ffef48d6b92715e1e70b5b0e9aef06522584967513a9985331",
            ),
            item(
                (
                    "Comfy-Org/Wan_2.1_ComfyUI_repackaged",
                    "d6258323e18f14c60d37899da97ca555f3118259",
                ),
                "split_files/vae/wan_2.1_vae.safetensors",
                "Image/krea2",
                253815318,
                "2fc39d31359a4b0a64f55876d8ff7fa8d780956ae2cb13463b0223e15148976b",
            ),
        ],
    ),
}

ANIMA = (
    "circlestone-labs/Anima",
    "1bb9a04f43992ebb2ad28bcdb79bf14fc6ddf101",
)
ANIMA_SHARED = [
    item(
        ANIMA,
        "split_files/text_encoders/qwen_3_06b_base.safetensors",
        "Image/anima",
        1192135096,
        "cd2a512003e2f9f3cd3c32a9c3573f820bb28c940f73c57b1ddaa983d9223eba",
    ),
    item(
        ANIMA,
        "split_files/vae/qwen_image_vae.safetensors",
        "Image/anima",
        253806246,
        "a70580f0213e67967ee9c95f05bb400e8fb08307e017a924bf3441223e023d1f",
    ),
]
ANIMA_LICENSE = tr("모델은 비상업용만 가능 · 만든 이미지는 상업적 이용 가능")
for name, about, file, size, sha in (
    (
        "Anima",
        tr("애니 이미지 · 품질 우선"),
        "anima-aesthetic-v1.1.safetensors",
        4182230656,
        "3c1868387a3a1ff504bbb87c33678321965ead381fcf87afbd0264daa600c082",
    ),
    (
        "Anima Turbo",
        tr("애니 이미지 · 빠르게 만들기"),
        "anima-turbo-v1.2.safetensors",
        4182230656,
        "61399914175858db09b03f329a93193277a8e682077695b5ee006c12fb22be21",
    ),
):
    MODELS[name] = dict(
        kind="image",
        about=about,
        page=ANIMA[0],
        license=ANIMA_LICENSE,
        files=[
            item(
                ANIMA, "split_files/diffusion_models/" + file, "Image/anima", size, sha
            ),
            *ANIMA_SHARED,
        ],
    )
# Civitai only serves this file to signed-in users, so it comes through the browser.
MODELS["WAI-ANIMA"] = dict(
    kind="image",
    about=tr("WAI 제작자의 Anima 변형 · Civitai 로그인 필요"),
    page="https://civitai.com/models/2544636?modelVersionId=2983680",
    license=ANIMA_LICENSE,
    files=[
        dict(
            url="",
            dest="Image/anima/WAI-ANIMA1.safetensors",
            size=4182233976,
            sha256="9d5a1e1393c2978d6a979fab38fb0dee00bc2a94e354196c9f3cf2f6f56d5fbf",
        ),
        *ANIMA_SHARED,
    ],
)

UPSCALERS = "https://github.com/xinntao/Real-ESRGAN/releases/download/"
MODELS["Real-ESRGAN"] = dict(
    kind="upscaler",
    about=tr("완성된 이미지를 2배, 4배로 확대"),
    page="https://github.com/xinntao/Real-ESRGAN",
    license="BSD-3-Clause",
    files=[
        dict(
            url=UPSCALERS + "v0.1.0/RealESRGAN_x4plus.pth",
            dest="Image/upscalers/RealESRGAN_x4plus.pth",
            size=67040989,
            sha256="4fa0d38905f75ac06eb49a7951b426670021be3018265fd191d2125df9d682f1",
        ),
        dict(
            url=UPSCALERS + "v0.2.2.4/RealESRGAN_x4plus_anime_6B.pth",
            dest="Image/upscalers/RealESRGAN_x4plus_anime_6B.pth",
            size=17938799,
            sha256="f872d837d3c90ed2e05227bed711af5671a6fd1c9f7d7e91c911a61f155e99da",
        ),
    ],
)


H3 = "MiniMax H3 · FL2VA Q4"
H3_VAE = ("Comfy-Org/MiniMax-H3", "4b53a35191437de05370da548e59aeabe2a5a09a")
MODELS[H3] = dict(
    kind="video",
    about=tr("텍스트 또는 첫 이미지로 영상과 소리 생성 · 4B 인코더"),
    page="MiniMaxAI/MiniMax-H3",
    license="MiniMax H3 Community License · PrunaAI P-H3 · Qwen3-VL",
    files=[
        item(
            ("leejet/MiniMax-H3-GGUF", "eee1dd2f05b755b28bd1b785925cbfeebfcba9d9"),
            "minimax_h3_fl2va_pruned-Q4_K_M.gguf",
            "Image/h3",
            11420663904,
            "dd948e08ad0ba3c71bd42f368e283dd82e790f5122a63b276e22a3e0283d0c10",
        ),
        item(
            H3_VAE,
            "vae/minimax_h3_video_vae_int8_convrot.safetensors",
            "Image/h3",
            2811065184,
            "52a2c8c73583c86e4f41cdcce3a6ad0ea562987bc0bf3d60a0cef5f5c8e60c0e",
        ),
        item(
            H3_VAE,
            "vae/minimax_h3_audio_vae_fp32.safetensors",
            "Image/h3",
            605254808,
            "8e505d95dd1561d47abd43d4238fd40d9bb1ae9e147ed0a4cba778d76ae4db48",
        ),
        item(
            ("PrunaAI/P-H3-Image", "e6030847022639fea1ca0a52cf7f945ba5ae8d07"),
            "text_connector/diffusion_pytorch_model.safetensors",
            "Image/h3",
            262308352,
            "4c4ad8cbf37db8a2da22cdd9905e566e259cf3477ea242f6aee1cf3fb695f070",
            "p-h3-image_text_connector.safetensors",
        ),
        next(
            f
            for f in MODELS["Krea 2"]["files"]
            if f["dest"].endswith("Qwen3VL-4B-Instruct-Q4_K_M.gguf")
        ),
        next(
            f
            for f in MODELS["Krea 2"]["files"]
            if f["dest"].endswith("mmproj-Qwen3VL-4B-Instruct-F16.gguf")
        ),
    ],
)


EROS = "10Eros Max v1.0 · Hybrid INT8 HQ"
MODELS[EROS] = dict(
    kind="video",
    listed=False,  # Not offered for download. Kept so a copy already there still works.
    about=tr("8단계 영상 생성 · H3 인코더와 VAE 공유"),
    page="TenStrip/10Eros-Max",
    license="MiniMax H3 Community License · PrunaAI P-H3 · Qwen3-VL",
    files=[
        item(
            ("TenStrip/10Eros-Max", "e2411fbe43e7a4629e271aba9aad68fe3a5c0137"),
            "10Eros_Max_8stepTurbo_v1.0_hybrid-int8_HQ.safetensors",
            "Image/h3",
            22893198448,
            "776194990379ecaf81f8c56925164894f78f3ab27d905c23d85c1164f20ec5bc",
        ),
        *MODELS[H3]["files"][1:],
    ],
)


def title(name):
    """The full name of a model, where the short one would not say which it is."""
    return MODELS.get(name, {}).get("title", name)


def offered(name):
    """Whether the model is in the download list."""
    return MODELS[name].get("listed", True)


# Video models the user adds: MiniMax H3 finetunes and merges in one
# .safetensors file. They share the encoders and VAEs of H3.
VIDEO_LIST = Path(__file__).resolve().parent.parent / "video-models.json"
TURBO_WORDS = ("turbo", "8step", "8-step", "lightning", "distill", "fast_h3", "fasth3")


def is_turbo(model):
    """Few-step models: 8 steps instead of 20."""
    return model == EROS or bool(MODELS.get(model, {}).get("turbo"))


def supports_ref2va(model):
    # Old registrations only recorded the few-step flag for 10Eros hybrids.
    return MODELS.get(model, {}).get("ref2va", is_turbo(model))


def h3_info(path, head, header_size):
    """Recognize joint audio/video checkpoints before considering image formats."""
    if not isinstance(head, dict):
        raise ValueError(tr("지원하지 않는 모델 헤더입니다."))
    meta = head.get("__metadata__") or {}
    if not isinstance(meta, dict):
        raise ValueError(tr("지원하지 않는 모델 헤더입니다."))
    blocks = {k.split(".")[1] for k in head if k.startswith("blocks.") and k.split(".")[1].isdigit()}
    required = {"audio_patch_proj.weight", "video_patch_proj.weight",
                "final_layer.video_out.weight", "final_layer.audio_out.weight"}
    if not required.issubset(head) or len(blocks) < 40:
        if str(meta.get("modelspec.architecture", "")).lower() == "minimax_h3":
            raise ValueError(tr("H3 영상 모델에 필요한 가중치가 빠져 있습니다. 전체 체크포인트를 선택하세요."))
        return None
    try:
        ranges = sorted(tuple(t["data_offsets"]) for k, t in head.items() if k != "__metadata__")
        end = 0
        for start, stop in ranges:
            if type(start) != int or type(stop) != int or start != end or stop < start:
                raise ValueError
            end = stop
        if end + 8 + header_size != path.stat().st_size:
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise ValueError(tr("파일 크기가 헤더와 다릅니다. 다운로드를 확인하세요.")) from None
    text = (path.name + " " + json.dumps(meta, ensure_ascii=False)).lower()
    turbo = any(x in text for x in TURBO_WORDS)
    family = " ".join(str(meta.get(k, "")) for k in
                      ("modelspec.title", "base_model", "overlay_model")).lower() + " " + path.name.lower()
    ref = "ref2va" in family or (turbo and "fl2va" not in family)
    return dict(kind="video", turbo=turbo, ref2va=ref)


def h3_file(path):
    """Return the step preset for a supported H3 checkpoint."""
    return inspect_h3(path)["turbo"]


def inspect_h3(path):
    path = Path(path)
    if path.suffix.lower() != ".safetensors":
        raise ValueError(tr("영상 모델은 .safetensors 파일만 추가할 수 있습니다."))
    with path.open("rb") as f:
        n = int.from_bytes(f.read(8), "little")
        if not 0 < n < 200_000_000:
            raise ValueError(tr("MiniMax H3 영상 모델 파일이 아닙니다."))
        info = h3_info(path, json.loads(f.read(n)), n)
    if not info:
        raise ValueError(tr("MiniMax H3 영상 모델 파일이 아닙니다."))
    return info


def add_video(path, name, turbo, save=True, *, ref2va=None):
    path = Path(path)
    base = MODELS[EROS if turbo else H3]
    size = path.stat().st_size if path.is_file() else -1
    MODELS[name] = dict(
        base,
        listed=False,
        custom=True,
        ref2va=ref2va if isinstance(ref2va, bool) else (turbo or "ref2va" in path.name.lower()),
        turbo=turbo,
        about=tr("직접 추가한 H3 영상 모델 · {0}단계", 8 if turbo else 20),
        files=[dict(url="", dest=str(path), size=size, sha256=None)] + base["files"][1:],
    )
    if save:
        try:
            save_videos()
        except OSError:
            del MODELS[name]
            raise


def is_wan(name):
    return MODELS.get(name, {}).get("family") == "wan22-i2v"


def add_wan(name, high, low, encoder, vae, *, save=True):
    """Keep both experts and shared components as user-owned file references."""
    paths = [Path(p) for p in (high, low, encoder, vae)]
    if name in MODELS or not name.strip():
        raise ValueError(tr("이미 등록된 모델 이름입니다."))
    if any(not p.is_absolute() for p in paths) or len(set(paths)) != 4:
        raise ValueError(tr("High, Low, UMT5, VAE 파일을 각각 선택하세요."))
    if save:
        from library import gguf_architecture
        if any(not p.is_file() for p in paths):
            raise ValueError(tr("Wan 2.2 구성 파일이 빠졌습니다."))
        if any(gguf_architecture(p) != "wan" for p in paths[:2]):
            raise ValueError(tr("Wan High와 Low GGUF를 확인하세요."))
    files = [dict(url="", dest=str(p), size=p.stat().st_size if p.is_file() else -1, sha256=None)
             for p in paths]
    MODELS[name] = dict(kind="video", family="wan22-i2v", custom=True, listed=False,
                        turbo=False, ref2va=False, files=files,
                        about="Wan 2.2 I2V · High + Low · UMT5-XXL · Wan 2.1 VAE")
    if save:
        try:
            save_videos()
        except OSError:
            del MODELS[name]
            raise


def remove_video(name):
    if MODELS.get(name, {}).get("custom"):
        del MODELS[name]
        save_videos()


def custom_videos():
    return [x for x, info in MODELS.items() if info.get("custom")]


def save_videos():
    kept = []
    for name in custom_videos():
        model = MODELS[name]
        if is_wan(name):
            kept.append(dict(name=name, family=model["family"], paths=[f["dest"] for f in model["files"]]))
        else:
            kept.append(dict(name=name, path=model["files"][0]["dest"], turbo=model["turbo"],
                             ref2va=supports_ref2va(name)))
    tmp = VIDEO_LIST.with_suffix(".tmp")
    tmp.write_text(json.dumps(kept, ensure_ascii=False, indent=1), "utf8")
    tmp.replace(VIDEO_LIST)


def load_videos():
    try:
        kept = json.loads(VIDEO_LIST.read_text("utf8"))
    except (OSError, ValueError):
        return
    for x in kept if isinstance(kept, list) else []:
        try:
            if isinstance(x, dict) and x.get("family") == "wan22-i2v":
                paths = x.get("paths")
                if isinstance(paths, list) and len(paths) == 4:
                    add_wan(str(x["name"]), *paths, save=False)
                continue
            name, path, turbo = str(x["name"]), str(x["path"]), bool(x["turbo"])
        except (KeyError, TypeError, ValueError, OSError):
            continue
        if name and name not in MODELS:
            add_video(path, name, turbo, save=False, ref2va=x.get("ref2va"))


load_videos()


class Stopped(Exception):
    pass


def gigabytes(n):
    return f"{n / 1e9:.1f} GB" if n >= 5e7 or not n else f"{max(1, n / 1e6):.0f} MB"


def partial(dest):
    return dest.with_name(dest.name + ".part")


def ready(path, size):
    return path.is_file() and path.stat().st_size == size


def fetch(file, dest, cancel, report):
    """Download one file, resuming a partial one, and keep it only if it is intact."""
    part, size = partial(dest), file["size"]
    dest.parent.mkdir(parents=True, exist_ok=True)
    digest, have, failures = hashlib.sha256(), 0, 0
    if part.exists() and part.stat().st_size <= size:
        with part.open("rb") as f:
            while chunk := f.read(1 << 22):
                if cancel.is_set():
                    raise Stopped
                digest.update(chunk)
                have += len(chunk)
                report(have, True)
    while have < size:
        before = have
        try:
            request = urllib.request.Request(
                file["url"], headers={"Range": f"bytes={have}-"} if have else {}
            )
            with urllib.request.urlopen(request, timeout=30) as r:
                if have and r.status != 206:
                    digest, have = hashlib.sha256(), 0  # The server starts over.
                with part.open("ab" if have else "wb") as f:
                    while chunk := r.read(1 << 20):
                        if cancel.is_set():
                            raise Stopped
                        f.write(chunk)
                        digest.update(chunk)
                        have += len(chunk)
                        report(have, False)
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code not in (408, 429):
                raise RuntimeError(
                    tr("배포처에서 파일을 받을 수 없습니다 (HTTP {0}).", e.code)
                ) from e
        except (OSError, http.client.HTTPException) as e:
            if getattr(e, "errno", None) == errno.ENOSPC:
                raise RuntimeError(tr("디스크 공간이 부족합니다.")) from e
        failures = 0 if have > before else failures + 1
        if failures > 5:
            raise RuntimeError(
                tr("연결이 계속 끊깁니다. 인터넷을 확인하고 이어받기를 누르세요.")
            )
        if have < size and cancel.wait(min(2**failures, 20)):
            raise Stopped
    if have != size or digest.hexdigest() != file["sha256"]:
        part.unlink()
        if file["url"].startswith("file:"):
            raise RuntimeError(tr("선택한 파일이 배포된 원본과 다릅니다."))
        raise RuntimeError(tr("받은 파일이 손상되어 지웠습니다. 다시 받아 주세요."))
    part.replace(dest)


class Store(QObject):
    """Downloads one model at a time in the background, the rest in a queue."""

    finished = Signal(str, str)

    def __init__(self, window):
        super().__init__(window)
        self.w = window
        self.root = window.catalog.root
        self.queue = []
        self.current = ""
        self.errors = {}
        self.picked = {}  # Files the user downloaded in a browser.
        self.cancel = threading.Event()
        self.done = self.total = self.speed = 0
        self.checking = self.preparing = False
        self.dialog = None
        self.mark = (0, 0)
        self.finished.connect(self.complete)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)

    def path(self, file):
        return self.root / file["dest"]

    def files(self, name):
        if MODELS[name]["kind"] != "engine":
            return MODELS[name]["files"]
        try:
            return strata_setup.files(self.root)
        except RuntimeError:
            return []  # No package fits this PC. run() and the window say why.

    def missing(self, name):
        files = [f for f in self.files(name) if not ready(self.path(f), f["size"])]
        if MODELS[name]["kind"] == "strata" and strata_setup.prepared(self.root, name):
            files = [f for f in files if f not in TOKENIZER]  # Already converted.
        return files

    def prepared(self, name):
        """Whether nothing is left to do after the download."""
        kind = MODELS[name]["kind"]
        if kind == "engine":
            return strata_setup.installed(self.root)
        return kind != "strata" or strata_setup.prepared(self.root, name)

    def saved(self, name):
        """Bytes of unfinished files already on disk."""
        total = 0
        for f in self.missing(name):
            try:
                total += partial(self.path(f)).stat().st_size
            except FileNotFoundError:  # Not started, or finished just now.
                pass
        return total

    def start(self, name):
        if name == self.current or name in self.queue:
            return
        if not self.missing(name) and self.prepared(name):
            return
        self.errors.pop(name, None)
        if MODELS[name]["kind"] == "strata":
            self.start(ENGINE)
        self.queue.append(name)
        self.advance()

    def stop(self, name):
        if name in self.queue:
            self.queue.remove(name)
        elif name == self.current:
            self.cancel.set()
        self.refresh()

    def discard(self, name):
        """Delete unfinished downloads of a model that is not in progress."""
        if name == self.current or name in self.queue:
            return
        busy = {f["dest"] for f in self.files(self.current)} if self.current else ()
        for f in self.missing(name):
            if f["dest"] not in busy:
                partial(self.path(f)).unlink(missing_ok=True)
        self.errors.pop(name, None)
        self.refresh()

    def advance(self):
        if not self.current and self.queue:
            self.current = self.queue.pop(0)
            self.cancel.clear()
            self.done = self.speed = 0
            self.preparing = False
            self.mark = (time.monotonic(), 0)
            self.total = sum(f["size"] for f in self.missing(self.current))
            self.timer.start(500)
            threading.Thread(target=self.run, args=(self.current,), daemon=True).start()
        self.refresh()

    def run(self, name):
        try:
            kind = MODELS[name]["kind"]
            if kind == "engine":
                strata_setup.files(self.root)  # Says so if no engine fits this PC.
            files = self.missing(name)
            need = sum(f["size"] for f in files) - self.saved(name)
            if not self.prepared(name):
                need += MODELS[name].get("extra", 0)
            free = shutil.disk_usage(self.root).free
            if need + 2e9 > free:
                raise RuntimeError(
                    tr(
                        "디스크 공간이 부족합니다. {0}가 더 필요합니다.",
                        gigabytes(need + 2e9 - free),
                    )
                )
            before = 0
            for f in files:
                dest = self.path(f)
                if dest.exists():
                    raise RuntimeError(
                        tr(
                            "같은 이름의 다른 파일이 있습니다. 옮긴 뒤 다시 시도하세요: {0}",
                            dest,
                        )
                    )

                def report(have, checking, before=before):
                    self.done, self.checking = before + have, checking

                f = dict(f, url=f["url"] or self.picked.get(f["dest"], ""))
                if not f["url"]:
                    raise RuntimeError(tr("배포처에서 받은 파일을 먼저 선택하세요."))
                fetch(f, dest, self.cancel, report)
                before += f["size"]
            if not self.prepared(name):
                self.preparing = True
                if kind == "engine":
                    strata_setup.install(self.root, self.cancel)
                else:
                    strata_setup.prepare(self.root, name, self.cancel)
            self.finished.emit(name, "")
        except (Stopped, strata_setup.Cancelled):
            self.finished.emit(name, "stopped")
        except Exception as e:
            self.finished.emit(name, str(e)[:300])

    def complete(self, name, problem):
        self.current = ""
        self.preparing = self.checking = False
        self.timer.stop()
        if problem and name == ENGINE:  # Don't fetch models that can't run.
            for x in [x for x in self.queue if MODELS[x]["kind"] == "strata"]:
                self.queue.remove(x)
                self.errors[x] = tr("Strata를 먼저 설치해 주세요.")
        if problem and problem != "stopped":
            self.errors[name] = problem
            self.w.status.setText(tr("{0} 받기 실패 · {1}", name, problem))
        elif not problem:
            self.use(name)
        self.advance()

    def use(self, name):
        """Put a finished model in the lists, once the window is idle."""
        if self.w.busy or self.w.waiting:
            QTimer.singleShot(1000, self, lambda: self.use(name))
            return
        catalog, note = self.w.catalog, ""
        if MODELS[name]["kind"] == "gguf":
            try:
                path = self.path(MODELS[name]["files"][0])
                entry = inspect_model(path, self.root)
                taken = {x["name"] for x in catalog.items.values()}
                if all(Path(x["path"]) != path for x in catalog.items.values()):
                    entry["name"] = name if name not in taken else path.stem
                    catalog.items[entry["id"]] = entry
                    catalog.save()
            except (ValueError, OSError) as e:
                note = str(e)
        model, size = self.w.artModel.currentText(), self.w.sizebox.currentText()
        catalog.scan()
        catalog.fill(self.w)
        if self.w.artModel.currentText() == model and size:
            self.w.sizebox.setCurrentText(size)
        if MODELS[name]["kind"] == "video":
            self.w.videos.refresh()
        self.w.status.setText(note or tr("{0} 받기 완료", name))
        self.refresh()

    def describe(self):
        if self.preparing:
            return tr("설치와 변환 중 · 몇 분 걸릴 수 있습니다")
        if self.checking:
            return tr("이미 받은 부분 확인 중")
        left = ""
        if self.speed > 1e4:
            minutes = round((self.total - self.done) / self.speed / 60)
            left = tr(" · 약 {0}분 남음", max(1, minutes))
        return (
            f"{gigabytes(self.done)} / {gigabytes(self.total)}"
            f" · {self.speed / 1e6:.1f} MB/s" + left
        )

    def percent(self):
        return int(100 * self.done / self.total) if self.total else 0

    def refresh(self):
        now, (then, done) = time.monotonic(), self.mark
        if self.current and now - then >= 1:
            rate = max(0, self.done - done) / (now - then)
            self.speed = rate if not self.speed else 0.7 * self.speed + 0.3 * rate
            self.mark = (now, self.done)
            if self.checking:
                self.speed = 0
        self.w.downloadButton.setVisible(bool(self.current))
        if self.current:
            self.w.downloadButton.setText(
                tr("{0} 준비 중", self.current)
                if self.preparing
                else tr("{0} 받는 중 {1}%", self.current, self.percent())
            )
        if self.dialog and self.dialog.isVisible():
            self.dialog.refresh()

    def show(self,tab=None):
        if not self.dialog:
            self.dialog = StoreDialog(self)
        if tab is None:
            tab=self.dialog.category(self.current) if self.current else min(self.w.pages.currentIndex(),2)+1
        self.dialog.search.clear()
        self.dialog.tabs.setCurrentIndex(tab)
        self.dialog.filter_rows()
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()
        self.dialog.refresh()

    def shutdown(self):
        """Stop, keeping partial files so the next start can resume."""
        self.queue.clear()
        self.cancel.set()
        if self.dialog:
            self.dialog.close()


class StoreDialog(QDialog):
    def __init__(self, store):
        super().__init__(store.w)
        self.store = store
        self.setWindowTitle(tr("모델 관리"))
        self.resize(820,600)
        self.setMinimumSize(700,460)
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 22, 22, 18)
        v.setSpacing(10)
        self.library,self.reload_items,self.add_file=library_panel(store.w,self)
        top=QHBoxLayout()
        top.addWidget(label(tr("모델 관리"),"title"))
        top.addStretch()
        top.addWidget(btn(tr("내 모델 불러오기"),self.add_file,"plus","soft"))
        v.addLayout(top)
        line=QHBoxLayout()
        self.tabs=QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.setUsesScrollButtons(False)
        # One weight for all, so choosing a tab never makes the row too narrow.
        self.tabs.setStyleSheet("QTabBar::tab {font-weight:700}")
        for title in (tr("내 모델"),tr("대화"),tr("이미지"),tr("영상")):
            self.tabs.addTab(title)
        self.tabs.setCurrentIndex(1)
        line.addWidget(self.tabs)
        line.addStretch()
        self.search=QLineEdit()
        self.search.setPlaceholderText(tr("모델 검색"))
        self.search.setClearButtonEnabled(True)
        line.addWidget(self.search)
        v.addLayout(line)
        self.head = label("")
        self.head.setWordWrap(True)
        v.addWidget(self.head)
        v.addWidget(self.library,1)
        body, rows = frame("", 0, 8)
        self.scroll=scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        v.addWidget(scroll, 1)
        from model_logos import Logos

        self.logos = Logos(self.store.root / "logos")
        self.logos.ready.connect(self.show_logo)
        # Models no longer offered stay out of the list, even with their files here.
        shown = [x for x in MODELS if not MODELS[x].get("custom") and offered(x)]
        self.rows = {name: self.row(name, rows) for name in sorted(shown,key=lambda key:key==ENGINE)}
        rows.addStretch()
        foot = label(
            tr(
                "이 창을 닫아도 계속 받습니다. 앱을 끄면 멈추고, 다음에 이어서 받습니다."
            )
        )
        foot.setWordWrap(True)
        v.addWidget(foot)
        self.foot=foot
        self.tabs.currentChanged.connect(lambda _:self.search.clear())
        self.tabs.currentChanged.connect(self.filter_rows)
        self.search.textChanged.connect(self.filter_rows)
        self.filter_rows()

    @staticmethod
    def category(name):
        return {"image":2,"upscaler":2,"video":3}.get(MODELS[name]["kind"],1)

    def filter_rows(self):
        tab=self.tabs.currentIndex()
        self.library.setVisible(tab==0)
        if not tab:self.reload_items()
        self.scroll.setVisible(bool(tab))
        self.foot.setVisible(bool(tab))
        self.search.setVisible(bool(tab))
        query=self.search.text().strip().casefold()
        for name,row in self.rows.items():
            row["card"].setVisible(self.category(name)==tab and query in (name+" "+title(name)+" "+MODELS[name]["about"]).casefold())
        self.scroll.verticalScrollBar().setValue(0)

    def show_logo(self, key):
        for name, row in self.rows.items():
            if row["maker"] == key:
                row["logo"].setPixmap(self.logos.picture(key, name))

    def row(self, name, rows):
        from model_logos import SIZE, maker

        info = MODELS[name]
        card, v = frame("settings", 13, 5)
        line = QHBoxLayout()
        key = maker(name, info)
        logo = QLabel()
        logo.setFixedSize(SIZE, SIZE)
        logo.setPixmap(self.logos.picture(key, name))
        self.logos.request(key)
        line.addWidget(logo, 0, Qt.AlignTop)
        line.addSpacing(4)
        title=label(MODELS[name].get("title", name),"cardtitle")
        title.setWordWrap(True)
        line.addWidget(title,1)
        page = btn(
            tr("배포처"),
            lambda: QDesktopServices.openUrl(QUrl(urljoin(HOST, info["page"]))),
            kind="tiny",
        )
        discard = btn(
            tr("다운로드 취소 및 파일 삭제"), lambda: self.store.discard(name), kind="danger"
        )
        remove = btn(tr("삭제"), lambda: erase(self.store, self, name), kind="danger")
        action = btn(tr("받기"), lambda: self.act(name), kind="soft")
        for x in (page, discard, remove, action):
            x.setAccessibleName(f"{name} · {x.text()}")
            line.addWidget(x)
        v.addLayout(line)
        about=label(info["about"])
        about.setWordWrap(True)
        v.addWidget(about)
        license_line=label(tr("라이선스: {0}", info["license"]))
        license_line.setWordWrap(True)
        v.addWidget(license_line)
        state = label("")
        state.setWordWrap(True)
        v.addWidget(state)
        bar = QProgressBar()
        bar.setFixedHeight(5)
        bar.setTextVisible(False)
        v.addWidget(bar)
        rows.addWidget(card)
        return dict(card=card,action=action, discard=discard, remove=remove, state=state, bar=bar, logo=logo, maker=key)

    def pick(self, name, file):
        """Get a file that the publisher only gives to signed-in users."""
        box = QMessageBox(self)
        box.setWindowTitle(tr("모델 받기"))
        box.setText(
            tr(
                "{0}은(는) 배포처에 로그인해야 받을 수 있습니다.\n\n1. 배포처를 열어 로그인하고 {1} ({2})을 받으세요.\n2. 받은 파일을 선택하면 원본인지 확인한 뒤 등록합니다.",
                name,
                Path(file["dest"]).name,
                gigabytes(file["size"]),
            )
        )
        page = box.addButton(tr("배포처 열기"), QMessageBox.ActionRole)
        choose = box.addButton(tr("받은 파일 선택"), QMessageBox.AcceptRole)
        box.addButton(tr("취소"), QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is page:
            QDesktopServices.openUrl(QUrl(MODELS[name]["page"]))
        if box.clickedButton() is not choose:
            return False
        path, _ = QFileDialog.getOpenFileName(
            self, tr("받은 파일 선택"), str(Path.home() / "Downloads"), "*.safetensors"
        )
        if not path:
            return False
        if Path(path).stat().st_size != file["size"]:
            QMessageBox.warning(
                self, tr("모델 받기"), tr("선택한 파일이 배포된 원본과 다릅니다.")
            )
            return False
        self.store.picked[file["dest"]] = Path(path).resolve().as_uri()
        return True

    def act(self, name):
        store, info = self.store, MODELS[name]
        if name == store.current or name in store.queue:
            store.stop(name)
            return
        size = sum(f["size"] for f in store.missing(name)) - store.saved(name)
        if info["kind"] in ("engine", "strata") and not store.prepared(ENGINE):
            try:
                strata_setup.files(store.root)
            except RuntimeError as e:
                QMessageBox.warning(self, tr("모델 받기"), str(e))
                return
        if not store.missing(name) and (
            info["kind"] == "engine" or store.prepared(ENGINE)
        ):
            store.start(name)  # Downloaded before, only the preparation is left.
            return
        by_hand = [f for f in store.missing(name) if not f["url"]]
        if by_hand and not self.pick(name, by_hand[0]):
            return
        text = tr(
            "{0}을(를) 받을까요?\n\n크기: {1}\n저장 위치: {2}\n라이선스: {3}\n\n받기 전에 배포처에서 이용 조건을 확인하세요.",
            name,
            gigabytes(size),
            store.path(store.files(name)[0]).parent,
            info["license"],
        )
        if info["kind"] == "strata" and not store.prepared(ENGINE):
            text += "\n\n" + tr(
                "이 모델에 필요한 Strata 엔진도 먼저 설치합니다 ({0}, {1}).",
                gigabytes(sum(f["size"] for f in store.missing(ENGINE))),
                MODELS[ENGINE]["license"],
            )
        if QMessageBox.question(self, tr("모델 받기"), text) == QMessageBox.Yes:
            store.start(name)

    def refresh(self):
        store = self.store
        try:
            free = gigabytes(shutil.disk_usage(store.root).free)
        except OSError:
            free = "?"
        self.head.setText(tr("디스크 여유 공간 {0}", free))
        w=store.w
        selected=(w.model.currentText(),w.artModel.currentText(),w.videos.model.currentText())
        running=in_use(w)
        for name, row in self.rows.items():
            missing, prepared = store.missing(name), store.prepared(name)
            saved = store.saved(name) if missing else 0
            active, waiting = name == store.current, name in store.queue
            row["bar"].setVisible(active)
            row["bar"].setRange(0, 0 if active and store.preparing else 100)
            row["bar"].setValue(store.percent() if active else 0)
            row["discard"].setVisible(bool(saved) and not active and not waiting)
            row["remove"].setVisible(
                started(store, name) and not saved and not active and not waiting
            )
            row["action"].setEnabled(bool(missing) or not prepared)
            row["action"].setText(
                tr("중지")
                if active
                else tr("대기 취소")
                if waiting
                else (tr("선택됨") if name in selected else tr("설치됨"))
                if not missing and prepared
                else tr("준비하기")
                if not missing and name != ENGINE
                else tr("이어받기")
                if saved
                else tr("받기")
            )
            size = gigabytes(sum(f["size"] for f in missing))
            if active:
                state = store.describe()
            elif waiting:
                state = tr("앞의 모델을 다 받으면 시작합니다.")
            elif name in store.errors:
                state = store.errors[name]
            elif not missing:
                state = (
                    tr("준비됨")
                    if prepared
                    else tr("파일은 받음 · 준비하기를 누르면 쓸 수 있습니다.")
                    if name != ENGINE
                    else tr("설치 안 됨")
                )
            elif saved:
                state = tr("{0} 중 {1} 받음", size, gigabytes(saved))
            else:
                state = tr("받을 크기 {0}", size)
            if prepared and not missing and name in selected:
                state=tr("선택됨")
            if name in running:
                state=tr("사용 중")
            row["state"].setText(state)
        snapshot=(selected,running,tuple(store.w.catalog.items),tuple(store.w.catalog.base),tuple(store.w.catalog.images),tuple(name for name in MODELS if MODELS[name]["kind"]=="video" and not store.missing(name)))
        if not self.tabs.currentIndex() and getattr(self,"last_models",None)!=snapshot:
            self.last_models=snapshot
            self.reload_items()
