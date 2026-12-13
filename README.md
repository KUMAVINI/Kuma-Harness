# kuma-harness

**English** | [한국어](README.ko.md) | [简体中文](README.zh-CN.md)

A PySide6 desktop app for Windows that reads and edits code with a local language model and creates images with SDXL. When you switch models, it stops the engine it started to free GPU memory.

> The app's interface is currently in Korean. This guide gives each button's Korean label in parentheses.

## 1. Install

1. Download the [latest source ZIP](https://github.com/ggk1035/Kuma-Harness/archive/refs/heads/main.zip), or use **Code → Download ZIP** on the repository page.
2. Extract the whole ZIP and open the folder that contains Install.cmd.
3. Double-click **Install.cmd**. You don't need to install Python, but the first run needs an internet connection.
4. When the window shows **Installed**, start **kuma-harness** from the desktop.
5. The model list is empty at first. Use **Add model (모델 추가) → Add file (파일 추가)** to register a model as described below.

You need Windows 11 x64 and a recent graphics driver with Vulkan support. The installer uses curl.exe and tar.exe. It downloads Python 3.14.5, PySide6, monitoring libraries, and the Windows Vulkan builds of llama.cpp and stable-diffusion.cpp, checks their SHA-256 hashes, and installs them for the current user. Administrator rights are not required. Model weights are not included.

If you can't find the shortcut, press **Win + R** and enter:

~~~text
%LOCALAPPDATA%\kuma-harness\kuma-harness.cmd
~~~

## 2. Add your first model

Download models from publishers you trust, check their license and terms, and keep them in a permanent folder. The app remembers the original path, so if you move a file, unregister it and add it again. **Unregister (등록 해제)** does not delete the file.

| Goal | File you need | Setting |
|---|---|---|
| Chat and coding | Language model in GGUF format | Start with 8,192 tokens. |
| Illustration | Full SDXL checkpoint in .safetensors format | Use 24 steps for regular SDXL or 4 for Turbo. |
| Existing Strata setup | Qwen4-35B-A3B .strata pack, PLE Q4 and a base profile | Read the optional Strata section first. |

### First chat

1. To test the installation, download **qwen2.5-0.5b-instruct-q4_k_m.gguf** from [Qwen2.5 0.5B Instruct GGUF](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/tree/main). It is very small, so use a larger coding model for real work.
2. Choose **Add model (모델 추가) → Add file (파일 추가)**, select the GGUF, check its name and context size, and click **Register and select (등록하고 선택)**.
3. In **Code · Chat (코드 · 대화)**, type a question and press **Ctrl + Enter**. The model loads on the first request.

Keep all parts of a split GGUF in the same folder. A file can pass the format check and still fail if the engine doesn't support its architecture or quantization. Choose a context size that fits both the model's limit and your memory.

### Attach screenshots and photos

Image understanding needs the **Strata Qwen4 Vision** setup described below. Regular GGUF models added to a basic installation are text only.

1. In **Code · Chat (코드 · 대화)**, select Compact, Balanced or Heretic v3 with Vision set up.
2. Click **Image (이미지)** below the input box, drop a file on the input box, or paste a screenshot with Ctrl + V.
3. Remove an image with the × on its thumbnail. Type a question and press Ctrl + Enter. If you leave the question empty, the app asks for a description.

You can attach up to four PNG, JPG, BMP or WebP images at once. The longest side is reduced to 1280 pixels, so crop screenshots with small text. The first image request may reload the engine. Images are not saved in the chat history, so attach them again if a later question needs them. Your questions and the answers are saved.

### First image

1. Download a checkpoint, for example **sd_xl_turbo_1.0_fp16.safetensors** from [SDXL Turbo](https://huggingface.co/stabilityai/sdxl-turbo/tree/main). Its license sets conditions on commercial use.
2. Choose **Add model (모델 추가) → Add file (파일 추가)** and register it as **Turbo**. Register [WAI Illustrious v17](https://huggingface.co/LyliaEngine/waiIllustriousSDXL_v170) as regular SDXL. LoRA, standalone VAE and separate UNet files are not supported.
3. In **Image Studio (이미지 스튜디오)**, check the model and resolution, enter a prompt such as `a blue teapot on a wooden table, soft daylight`, and click **Generate (생성하기)**.
4. Find the PNG and its settings in **Results folder (결과 폴더)**. Click a recent image to enlarge it. Double-click it or use **Load settings (설정 불러오기)** to restore its prompt, seed and resolution. The bin button or Delete key moves the image and its settings to the Windows Recycle Bin.

There are 21 resolution presets for regular SDXL and 8 for Turbo. You can also type a size such as 1344x768 or swap width and height with ⇄. Both sides must be multiples of 8 and at least 64. The app warns about memory use above 1.6 million pixels.

A chat message never starts image generation by itself. Automatic Korean-to-English prompt translation uses Compact if it is registered, or otherwise the selected chat model. You don't need it if you write prompts in English.

### Edit an existing image

This works with **regular SDXL** models such as WAI Illustrious. The controls are hidden for Turbo.

1. Click **Edit shown image (보이는 이미지 수정)** or **Choose file (파일에서 선택)**. You can also paste or drop an image on the input box.
2. Describe the **whole finished picture**, not only the change. Example: `1girl, blue hair, school uniform, night city`
3. Set the **change strength (변경 강도)**. Lower values stay closer to the original. The default is 55%.
4. Click **Edit (수정하기)**. The result is saved as a new file and the original is unchanged.

The app picks a resolution that matches the original's aspect ratio. If you choose another ratio, the image is cropped around its center. The whole picture is redrawn, so this cannot change only a selected area.

## 3. File access and connected programs

Turn on **Tools (도구)** below the chat input to let the model use the file actions you allow and the programs you connect.

### Read, edit and create files

Open **Tools and permissions (도구와 권한) → File access (파일 접근)** and set reading, editing and creating to **Allow (허용)**, **Ask first (실행 전에 묻기)** or **Block (차단)**. By default, reading is allowed, while editing and creating ask first.

- File tools work only in the open project and in folders you add.
- With Ask first, the app shows the change in the chat before making it. The original is backed up to Outputs, and **Undo (적용 취소)** reverts the last edit.
- There is no delete tool. Git's internal files and files that look like .env files, keys or credentials are always blocked.

These limits apply to the app's own file tools. MCP servers you add run with your user rights and are not restricted by them.

### Blender and other programs (MCP)

You need a model that supports tool calls. This was tested with Strata Qwen4.

#### Blender

1. Install [Blender](https://www.blender.org/download/).
2. Choose **Tools and permissions (도구와 권한) → Add Blender (Blender 추가) → Install (설치)**. This needs an internet connection and installs [MCP for Blender](https://github.com/ahujasid/mcp-for-blender) and its Blender add-on.
3. Click **Open Blender (Blender 열기)**. Once it is detected, click **Connect (연결하기)**.
4. Turn on **Tools (도구)** below the chat input and ask for something such as "Model a wooden chair."

The chat shows the code the model wants to run, and nothing is changed until you click **Run (실행)**. **Allow all for this reply (이번 답변은 모두 허용)** stops asking until that reply ends. Qwen4 with Vision can look at the Blender view to check its work. Before the first change in each reply, a copy of the scene is saved to Outputs, and the latest 10 copies are kept. Save important work yourself.

By default, telemetry is off and safe mode is on. Safe mode blocks code that accesses files, the internet or other programs. It reduces the risk but cannot remove it, so review the code. Paid generation and online asset tools are off and can be enabled in the tool list.

#### Other MCP servers

Click **Add server (서버 추가)** and enter a command or paste an mcpServers JSON block. Only local stdio servers are supported. Servers run with your user rights, so add only ones you trust. Settings, including environment variables, are stored as plain text in Harness/mcp.json.

## 4. Review and edit code

- Press **Ctrl + O** to open a project and search its file names. Select several files with Ctrl or Shift. Selected files stay listed even if they don't match the search. The list shows up to 5,000 files, so open a subfolder for larger projects. Opening a project keeps the current chat.
- Attachments must be UTF-8 or CP949 (EUC-KR) text, up to 400 KB in total. Edits keep the original encoding. The model's actual context may be smaller. The last 8 exchanges and the selected files are sent to the model.
- Turn on **Suggest edit (수정안)** to request a revision of one primary file. Other files are used as references. Check removed and added lines in **Review changes (변경 검토)**. The whole file is replaced, so make sure nothing is missing from long files.
- When you approve an edit, the original is backed up to Outputs. **Undo (적용 취소)** works in the same project if the file hasn't changed since. You run terminal commands yourself.
- **Stop (중지)** keeps the partial answer and leaves the model loaded. If it doesn't stop, click again to end the model. Use **Continue (이어서 작성)** to resume a stopped or cut-off answer.
- Unsent text is saved when you close the app and restored next time. Attached images and unapplied edits are not.
- Press **Ctrl + N** for a new chat. Open, delete, restore or permanently delete older chats in **Chat history (대화 기록)**. In the sidebar, use the bin button to delete a recent chat, or right-click it to pin or rename it. Select attachments again after reopening a chat.

## 5. Settings and performance

**Settings (설정)** shows RAM, VRAM and page file information and lets you choose the startup model and refresh interval. The app never changes Windows virtual memory settings.

**Performance (성능 분석)**, or **Ctrl + Shift + M**, shows the last 60 seconds of CPU, GPU, RAM and VRAM use, along with storage space and disk speed, for the whole PC. GPU values come from the first NVIDIA device reported by NVML and may be empty on other hardware.

## Optional: use an existing Strata setup

GGUF models in a basic installation run on llama.cpp. If you already use [Strata Terminal](https://github.com/Niko1221/Strata), set the user environment variable **KUMA_STRATA_ROOT** to a runtime folder with this layout before starting the app. The default is %LOCALAPPDATA%\kuma-harness. All engines and Outputs are then located relative to that folder.

~~~text
runtime/
  control/strata.py
  control/python/python.exe
  balanced.json
  compact.json
  heretic.json
  llama/llama-server.exe
  Image/sd-cli.exe
  Outputs/
~~~

Check that each model runs in Strata first, then copy its serve profile JSON to the matching name above. The engine, model and tokenizer paths in the profile must be valid. Don't use profiles from unknown sources.

- [Compact and Balanced](https://huggingface.co/strata-engine/Qwen4-35B-A3B-Strata) are separate packs. With a base balanced.json and PLE Q4, you can register Qwen4-35B-A3B Compact, Balanced and Ultra packs of the same structure. Put the PLE Q4 file in the pack folder or the runtime root.
- [Heretic v3 UD-IQ4_XS](https://huggingface.co/OS-Software/Qwen4-35B-A3B-Uncensored-Heretic-v3-GGUF) is a separately published, uncensored model. Prepare it in Strata as a custom GGUF and use that profile as heretic.json.
- A 256K context needs enough memory and a compatible model. Working on one PC doesn't guarantee that it works on every PC.

### Set up Strata Qwen4 Vision

For Compact and Balanced, download **Qwen4-35B-A3B-Vision.strata** from the [Strata model page](https://huggingface.co/strata-engine/Qwen4-35B-A3B-Strata/tree/main) and put it in the runtime root. The app runs Vision on the CPU for requests that need images. Your original profiles are not changed.

Heretic v3 needs a profile with --native, a compatible strata-vision.exe and mmproj-Qwen4-35B-A3B-Vision.gguf. Put strata-vision.exe from the Strata engine package in the runtime root and convert the Vision file there with this command. It was tested with the converter in Strata Terminal 0.1.79.

~~~powershell
.\control\python\python.exe .\control\tools\qwen4_vision_strata_to_gguf.py --strata .\Qwen4-35B-A3B-Vision.strata --out .\mmproj-Qwen4-35B-A3B-Vision.gguf
~~~

You can set ram_reserve_mib per model in an optional vision-options.json in the runtime root. For example, {"balanced":{"ram_reserve_mib":22000}} changes only the value used with Vision, for a Balanced profile that already has --ram-reserve-mib. Heretic --native profiles accept vram_reserve_mib and prefill in the same way. Adjust them to your available memory.

On a PC with an RTX 5070 12 GB and 32 GB of RAM, Compact answered about one plain-color image, and Balanced and Heretic v3 about two. Images combined with a long 256K context were not tested. To repeat the test, prepare the profile and run python test_vision.py Compact or python test_vision.py Balanced pair.

## Updates, personal data and removal

To update, close the app and run Install.cmd from a new ZIP. Back up your own files separately. If you also run the app from source, a separate installation may replace the desktop shortcut of the same name.

- The Harness folder stores chats (session.json, chats), unsent text (session-draft.json), model paths (models.json) and logs as plain text. Outputs stores images, prompts and file backups. Check their contents before sharing them.
- The model server listens on 127.0.0.1:8080. Other programs on the same PC can access it.
- To remove the app, close it, save any results, backups and models you need, then delete the installation folder and shortcut. The startup model and refresh interval may remain in your user settings.

## Troubleshooting

| Problem | What to check |
|---|---|
| A download fails during installation | Check your connection and run Install.cmd again. Verified downloads are reused. |
| The app doesn't start or a DLL is missing | Install the [Microsoft Visual C++ runtime x64](https://aka.ms/vs/17/release/vc_redist.x64.exe) and update your graphics driver. |
| A model doesn't load | Click **Open log (로그 열기)** in the status bar, or check Harness/model.log or image.log. If memory is low, reduce the context or resolution. Strata Balanced needs a lot of free RAM, so close other programs and try again. |
| Port 8080 is in use | Close any other model server and try again. |
| A registered model isn't found | Check whether the file was moved and register it again. |

## For developers

Run from source on Windows x64 with Python 3.14. The default runtime is the folder above the repository. Set KUMA_STRATA_ROOT to reuse installed engines.

~~~powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:KUMA_STRATA_ROOT = "$env:LOCALAPPDATA\kuma-harness"
.\.venv\Scripts\python.exe studio.py
~~~

test_monitor.py reads real Windows performance data. test_library.py takes a model file path and runs real inference with it. verify_ui.py and test_workspace.py check the interface and file editing.

## License and copyright

kuma-harness is released under the [MIT License](LICENSE). Copyright (c) 2026 ggk1035. You may use, modify and distribute it, including commercially, if you keep the copyright and permission notice. It comes without warranty.

That license covers only the files in this repository.

- **Third-party software:** PySide6 (LGPL-3.0), llama.cpp (MIT), stable-diffusion.cpp (MIT), MCP for Blender (GPL-3.0-or-later) and other components are not included here. They are downloaded from their publishers and stay under their own licenses. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for the full list.
- **Models:** No model weights are included. Each model has its own terms, which may limit commercial use or redistribution. Check its page first.
- **Your input and results:** Only use images, code and documents you have the right to use. Generated results can contain mistakes or resemble existing works, trademarks or real people. Review them before you publish or sell them.

Blender, NVIDIA, Python, Qt, Qwen, Stability AI, Strata, Windows and other names are trademarks of their respective owners. kuma-harness is an independent project and is not affiliated with or endorsed by them.
