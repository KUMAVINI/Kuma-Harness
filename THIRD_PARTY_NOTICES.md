# Third-party notices

The [MIT License](LICENSE) covers only the files in this repository. This repository does not contain the programs, libraries or model weights listed below. The installer, the app or the user downloads them from their publishers, and each one stays under its own license.

License information was checked in December 2026. The publisher's current terms always take precedence over this summary.

## Downloaded by the installer

Exact versions, addresses and SHA-256 hashes are in [downloads.json](downloads.json). The files are used unmodified.

| Component | Version | License |
|---|---|---|
| [Python](https://www.python.org/) | 3.14.5 | [PSF License](https://docs.python.org/3/license.html) |
| [PySide6 Essentials, PySide6 Addons and Shiboken6](https://doc.qt.io/qtforpython-6/) (Qt for Python) | 6.12.1 | LGPL-3.0-only, GPL-2.0-only or GPL-3.0-only; used here under [LGPL-3.0](https://www.gnu.org/licenses/lgpl-3.0.html) |
| [psutil](https://github.com/giampaolo/psutil) | 7.2.2 | BSD-3-Clause |
| [nvidia-ml-py](https://pypi.org/project/nvidia-ml-py/) | 13.620.70 | BSD |
| [llama.cpp](https://github.com/ggml-org/llama.cpp) | b13171 | MIT, Copyright (c) 2023-2026 The ggml authors |
| [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp) | master-1237-98f6b26 | MIT, Copyright (c) 2023 leejet |
| [FFmpeg](https://ffmpeg.org/), [essentials build by Gyan Doshi](https://www.gyan.dev/ffmpeg/builds/) | 9.1 | [GPL-3.0](https://www.gnu.org/licenses/gpl-3.0.html) |

These packages can include further components with their own notices, such as Qt modules, the FFmpeg libraries used by Qt Multimedia (LGPL-2.1-or-later) and the LLVM OpenMP runtime.

### FFmpeg

The installer downloads the unmodified FFmpeg build from [its publisher](https://github.com/GyanD/codexffmpeg/releases/tag/9.1) and places `ffmpeg.exe` in the `Image` folder. The app starts it as a separate program and does not link to it. This repository and its release files do not contain FFmpeg. The publisher names the [source code of this build](https://github.com/FFmpeg/FFmpeg/commit/74e4393595) and the [libraries it includes](https://www.gyan.dev/ffmpeg/builds/#libraries). Video formats such as H.264 can be covered by patents in some countries; the software licenses do not cover patent fees.

### Qt and the LGPL

The app uses Qt through the separate, unmodified PySide6 libraries. The PySide6 Addons package also contains modules that are only available under the GPL or a commercial license, such as Qt Charts and Qt Data Visualization; the app does not use them. The libraries are installed as ordinary files in `python\Lib\site-packages`, so you can replace them with a compatible version of your own. Qt source code is available from [download.qt.io](https://download.qt.io/official_releases/) and the Qt for Python source from [code.qt.io](https://code.qt.io/cgit/pyside/pyside-setup.git/).

## Downloaded only if you set up Blender

| Component | Version | License |
|---|---|---|
| [MCP for Blender](https://github.com/ahujasid/mcp-for-blender) | 2.5.2 | GPL-3.0-or-later |
| [uv](https://github.com/astral-sh/uv) | 0.13.15 | MIT or Apache-2.0 |
| Python for that environment | 3.13 | PSF License |

MCP for Blender runs as a separate process and installs its own Blender add-on. Its Python dependencies are under their own licenses. Blender itself is installed by the user and is licensed under the [GNU GPL](https://www.blender.org/about/license/). The small Blender startup script that kuma-harness adds is part of this repository and is under the MIT License, which is compatible with the GPL.

## Downloaded only if you get a Qwen4 model

| Component | Version | License |
|---|---|---|
| [Strata](https://github.com/Niko1221/Strata) control and Qwen4 engine | 0.1.79 | MIT, Copyright (c) 2026 Niko1221 and the Strata contributors |
| NVIDIA CUDA runtime libraries in the engine package | CUDA 13 or 12 | NVIDIA CUDA Toolkit EULA |
| Microsoft Visual C++ runtime in the engine package | | Microsoft redistributable terms |

Both packages come unmodified from the official Strata release on GitHub; kuma-harness does not redistribute them. The engine package includes these license texts and those of its built-in components in its `licenses` folder. The control package also includes Python and Python packages under their own licenses.

## Models mentioned in the README

No model is included or downloaded automatically. **Get models** in the app downloads the models you choose from their publishers on Hugging Face. Heretic v3 and Qwen4 Vision are also converted on your PC for use with Strata. Read the model's own page before using it, especially for commercial use or redistribution.

| Model | License stated by the publisher |
|---|---|
| [Qwen2.5 0.5B Instruct GGUF](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF) | Apache-2.0 |
| [Qwen4-35B-A3B Strata packs](https://huggingface.co/strata-engine/Qwen4-35B-A3B-Strata) | Apache-2.0 |
| [Qwen4-35B-A3B Uncensored Heretic v3 GGUF](https://huggingface.co/OS-Software/Qwen4-35B-A3B-Uncensored-Heretic-v3-GGUF) | Apache-2.0 |
| [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN) x4plus and x4plus anime 6B | [BSD-3-Clause](https://github.com/xinntao/Real-ESRGAN/blob/master/LICENSE) |
| [SDXL Turbo](https://huggingface.co/stabilityai/sdxl-turbo) | [Stability AI Community License](https://huggingface.co/stabilityai/sdxl-turbo/blob/main/LICENSE.md). Commercial use has conditions, including a revenue limit. |
| [WAI Illustrious v17](https://huggingface.co/LyliaEngine/waiIllustriousSDXL_v170) | The page states CDLA-Permissive-2.0. Its listed base model, [Illustrious XL early release v0](https://huggingface.co/OnomaAIResearch/Illustrious-xl-early-release-v0), states the [Fair AI Public License 1.0-SD](https://freedevproject.org/faipl-1.0-sd/), so check both. |
| [Krea 2 Turbo](https://huggingface.co/krea/Krea-2-Turbo), used as a [GGUF conversion](https://huggingface.co/vantagewithai/Krea-2-Turbo-GGUF) | [Krea 2 Community License](https://huggingface.co/conradlocke/krea2-identity-edit/blob/main/LICENSE.pdf). It includes use restrictions and content moderation duties. Organizations with annual revenue of $1 million or more need an enterprise license. |
| [Anima](https://huggingface.co/circlestone-labs/Anima) by CircleStone Labs, and [WAI-ANIMA](https://civitai.com/models/2544636) by WAI0731, which is based on it | [CircleStone Labs Non-Commercial License](https://huggingface.co/circlestone-labs/Anima/blob/main/LICENSE.md). The models are for non-commercial use only; outputs may be used for any lawful purpose. As a derivative of Cosmos-Predict2, the NVIDIA Open Model License also applies. |
| [Krea 2 General Edit V2 LoRA](https://huggingface.co/conradlocke/krea2-identity-edit) by Lars Bouaraba | [Krea 2 Identity Edit V2 License](https://huggingface.co/conradlocke/krea2-identity-edit/blob/main/LICENSE_V2.md) together with the Krea 2 Community License. Free for personal and non-commercial use only; commercial use needs a license from the author. |
| [Qwen3-VL-4B-Instruct GGUF](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct-GGUF) | Apache-2.0 |
| [Wan 2.1 VAE](https://huggingface.co/Comfy-Org/Wan_2.1_ComfyUI_repackaged) | Apache-2.0 |

## Optional video models

[MiniMax H3](https://huggingface.co/MiniMaxAI/MiniMax-H3) uses the [leejet GGUF](https://huggingface.co/leejet/MiniMax-H3-GGUF) and [Comfy-Org VAEs](https://huggingface.co/Comfy-Org/MiniMax-H3). [10Eros Max v1.0](https://huggingface.co/TenStrip/10Eros-Max) is a separate H3 derivative. Review the MiniMax H3 Community License Agreement on the model pages before use. Both configurations use the [P-H3-Image connector](https://huggingface.co/PrunaAI/P-H3-Image) with the Qwen3-VL files listed above. The installer does not include these weights.

## Optional upscalers you install yourself

The app only starts these if you have installed them in `Image/SeedVR2` or `Image/PiD`. It does not download or redistribute their code or weights.

| Project | License stated by the publisher |
|---|---|
| [ComfyUI-SeedVR2_VideoUpscaler](https://github.com/numz/ComfyUI-SeedVR2_VideoUpscaler) with [SeedVR2](https://github.com/ByteDance-Seed/SeedVR) 3B weights | Apache-2.0. Check the model page of the weights you use. |
| [NVIDIA PiD](https://huggingface.co/nvidia/PiD) | Code: Apache-2.0. The weights come with NVIDIA's own terms; read them on the model page before use. |

## Trademarks

Blender, Krea, NVIDIA, Python, Qt, Qwen, Stability AI, Strata, Windows and other names belong to their respective owners. They are used only to describe compatibility. kuma-harness is an independent project and is not affiliated with or endorsed by them.
