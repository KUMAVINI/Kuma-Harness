# kuma-harness

![kuma-harness](docs/images/banner.jpg)

**English** | [한국어](README.ko.md) | [简体中文](README.zh-CN.md)

A PySide6 desktop app for Windows that chats and edits code with local language models, and makes and edits images and videos. Workflows join several steps and run them in one go. Models run on your own PC. When you switch models, it stops the engine it started to free GPU memory.

The interface is available in English, Korean and Simplified Chinese.

![Chat that fixed a file, with the changed lines beside it](docs/images/chat-en.png)

![Image Studio with a fox that was given a red scarf](docs/images/image-en.png)

![Video Studio with a cabin clip and a fox clip joined on the timeline](docs/images/video-en.png)

### Make images from a sentence

| Typed in Korean and translated in the app | Photographic scene, 22 seconds |
|---|---|
| ![A ramen shop in a rainy alley with a black cat holding an umbrella](docs/images/krea-ramen.jpg) | ![A log cabin by a frozen lake at dusk](docs/images/krea-cabin.jpg) |

### Change only what you ask for

| Original | “Put a red knitted scarf around the fox's neck” | “Change the background to a snowy forest” |
|---|---|---|
| ![Original ceramic fox](docs/images/krea-fox.jpg) | ![The same fox with a red scarf](docs/images/krea-fox-scarf.jpg) | ![The same fox in the snow](docs/images/krea-fox-snow.jpg) |

The banner, ramen shop, cabin and fox were made with Krea 2 on an RTX 5070 12 GB.

### Build in Blender

![Wooden chair with a slatted backrest](docs/images/chair.png)

Qwen4 Compact built this chair from one request. It was then lit and rendered separately in Blender.

## 1. Install

1. Download the [latest source ZIP](https://github.com/KUMAVINI/Kuma-Harness/archive/refs/heads/main.zip), or use **Code → Download ZIP** on the repository page.
2. Extract the whole ZIP and open the folder that contains Install.cmd.
3. Double-click **Install.cmd**. A window asks where to install: `%LOCALAPPDATA%\kuma-harness` by default, or use **Browse** to pick another drive. You don't need to install Python, but the first run needs an internet connection.
4. When the window shows **Installed**, start **kuma-harness** from the desktop.
5. Select **Get models** to download a model or **Import model** to choose a local file.

You need Windows 11 x64 and a recent graphics driver with Vulkan support. The installer uses curl.exe and tar.exe. It downloads Python 3.14.5, PySide6, monitoring libraries, FFmpeg, and the Windows Vulkan builds of llama.cpp and stable-diffusion.cpp, checks their SHA-256 hashes, and installs them for the current user. Administrator rights are not required. Model weights are not included.

If you can't find the shortcut, press **Win + R** and enter the path below. If you installed somewhere else, run kuma-harness.cmd in that folder.

~~~text
%LOCALAPPDATA%\kuma-harness\kuma-harness.cmd
~~~

## 2. Add your first model

Download models from publishers you trust, check their license and terms, and keep them in a permanent folder. The app remembers the original path, so if you move a file, remove it from the list and add it again.

In **Models**, **Remove from list** leaves the file alone. **Delete files** shows which files go and how much space is freed, then deletes them from your PC. Files that other models use are kept. Deleted files don't go to the Recycle Bin.

| Goal | File you need | Setting |
|---|---|---|
| Chat and coding | Language model in GGUF format | Start with 8,192 tokens. |
| Illustration | Full SDXL checkpoint in .safetensors format | Use 24 steps for regular SDXL or 4 for Turbo. |
| Images from sentences, image editing | Krea 2 Turbo with an editing LoRA | [Five files](#make-and-edit-images-with-krea-2). Non-commercial use only. |
| Larger Qwen4 models | Compact, Balanced or Heretic v3 | [Get them in the app](#qwen4-models-and-strata). Needs an NVIDIA GPU. |

### Download models in the app

Choose **Models** to download the models this app was tested with. Files come straight from their publishers, are checked against a SHA-256 hash, and then appear in the model list. Downloads run in the background, can be stopped and resumed, and wait their turn if you start several.

![Models window](docs/images/models-en.png)

| Model | Size | Use and license |
|---|---|---|
| Strata | 0.8 GB | Engine for the Qwen4 models, installed along with them · MIT, includes NVIDIA CUDA and Microsoft runtimes |
| Qwen2.5 0.5B | 0.5 GB | Small chat model for checking the setup · Apache-2.0 |
| Compact | 23.0 GB | Qwen4 chat and coding · Apache-2.0 |
| Balanced | 34.2 GB | Qwen4 chat and coding, uses a lot of RAM · Apache-2.0 |
| Qwen4 Vision | 0.9 GB | Lets the Qwen4 models see images · Apache-2.0 |
| Heretic v3 | 32.0 GB | Qwen4 variant with fewer refusals, conversion needs another 21 GB · Apache-2.0 |
| WAI Illustrious v17 | 6.9 GB | Anime images · check the base model too |
| SDXL Turbo | 6.9 GB | Fast images · conditions on commercial use |
| MiniMax H3 | 18.4 GB | FL2VA Q4 · MiniMax H3 Community License |
| Krea 2 | 11.5 GB | Making images and editing by instruction · non-commercial use only |
| Anima | 5.6 GB | Anime images, quality first · model for non-commercial use, images may be used commercially |
| Anima Turbo | 5.6 GB | Anime images, fast · same terms as Anima |
| WAI-ANIMA | 5.6 GB | Anima variant by the maker of WAI · sign in to Civitai, download the file and choose it in the app · same terms as Anima |

The three Anima models share a text encoder and VAE (1.4 GB), so each one after the first is a 4.2 GB download. If a prompt has no rating tag, the app adds `safe`.

**Compact** and **Balanced** share an 11.5 GB file, so the second one needs less. Check each license in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) before use.

The list and **My models** show each publisher's logo and the full model name, for example `Qwen4 35B-A3B · Strata Compact`. Logos are the public profile pictures on Hugging Face and GitHub, fetched once and kept; if one can't be fetched, a letter stands in.

### Qwen4 models and Strata

Compact, Balanced, Qwen4 Vision and Heretic v3 run on [Strata](https://github.com/Niko1221/Strata), a separate open-source engine. The first time you get one of them, the app also installs Strata 0.1.79 from its official release and prepares the model with Strata's own setup. There is nothing to configure. If a file was already in place, click **Prepare**.

- You need an NVIDIA GTX 10 or newer graphics card and driver 576.02 or later. The app picks the CUDA 13 or CUDA 12 engine for your card. For AMD or Intel cards, set up Strata yourself and see [the section below](#optional-use-an-existing-strata-setup).
- The engine goes to `%LOCALAPPDATA%\Strata\components`, where Strata itself looks for it, and takes 1.2 to 2.3 GB. Everything else stays in the app's runtime folder. An existing Strata setup or profile is never overwritten.
- On an RTX 5070 12 GB with 32 GB of RAM, installing the engine and preparing all four took about three minutes after the download. All three chat models then answered a text question and a question about a photo. The CUDA 12 engine has not been tested here.
- Balanced and Heretic v3 are tight on 32 GB of RAM. Close other programs first.

### First chat

1. To test the installation, download **qwen2.5-0.5b-instruct-q4_k_m.gguf** from [Qwen2.5 0.5B Instruct GGUF](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/tree/main). It is very small, so use a larger coding model for real work.
2. Choose **Import model**, select the GGUF, check its name and context size, and click **Add model**.
3. In **Code · Chat**, type a question and press **Enter**. Shift + Enter starts a new line. The model loads on the first request.

Keep all parts of a split GGUF in the same folder. A file can pass the format check and still fail if the engine doesn't support its architecture or quantization. Choose a context size that fits both the model's limit and your memory.

### Long chats and chat options

When a chat gets long, the model summarizes the older part and continues. The original messages are never deleted and stay on screen. Summaries can contain mistakes, so repeat important requirements.

**Memory** at the bottom shows how much of the conversation is sent to the model (an estimate). Click it, or open **Settings**, to change the following. Click **Save** to apply changes or **Cancel** to keep the previous settings.

- **Replies and memory**: rules for every reply, thinking, reply length, temperature, Top P, tool uses, how much to remember, whether to summarize or forget older messages, and this chat's summary (view, edit or delete)
- **Chat model**: for each model, the context size (up to 512K for Heretic v3; the model reloads for the next reply), engine, KV cache and LoRA

**Chat guides:** under **Guide** below the message box, save guides such as one for coding and one for writing, and pick one per chat. It is added to the rules in Settings and applies from the next reply.

### Attach files and images

Click **Attach** below the input box, drop files anywhere on the window, or paste them with Ctrl + V.

- **Text files** such as code, CSV, logs and Markdown work with every chat model. They stay attached and are sent with each question until you press ×. Press **Edit** next to a file name to open its folder as a project and propose changes to it.
- **Folders** open as a project, and the model finds and reads files in them to answer. With tools off it can only read. Press × next to the project or above the input box to remove it from the list. No files are deleted.
- **Programs** (EXE, DLL) are read without being run: publisher and version, the Windows functions they use, the functions they offer, the texts inside and, for .NET, class and function names. Dropping the file sends a part; drop its folder to let the model read all of it in pieces. The original source code is not in the file, and packed or protected programs show little.
- Text in **docx, xlsx, pptx and hwpx** files is read. ZIP, SQLite and GGUF files show their structure. **PDF, doc, xls, ppt and hwp** can't be read; save them in a newer format or attach a screenshot.
- If something can't be attached, the reason appears above the input box.

Images work differently. Understanding them needs a Qwen4 model and **Qwen4 Vision** from **Models**. Regular GGUF models added to a basic installation are text only.

1. In **Code · Chat**, select Compact, Balanced or Heretic v3 with Vision set up.
2. Attach an image as described above, or paste a screenshot with Ctrl + V.
3. Remove an image with the × on its thumbnail. Type a question and press Enter. If you leave the question empty, the app asks for a description.

You can attach up to four PNG, JPG, BMP or WebP images at once. The longest side is reduced to 1280 pixels, so crop screenshots with small text. The first image request may reload the engine. Images are not saved in the chat history, so attach them again if a later question needs them. Your questions and the answers are saved.

### First image

1. Download a checkpoint, for example **sd_xl_turbo_1.0_fp16.safetensors** from [SDXL Turbo](https://huggingface.co/stabilityai/sdxl-turbo/tree/main). Its license sets conditions on commercial use.
2. Choose **Import model** and register it as **Turbo**. Register [WAI Illustrious v17](https://huggingface.co/LyliaEngine/waiIllustriousSDXL_v170) as regular SDXL. LoRA, standalone VAE and separate UNet files are not supported.
3. In **Image Studio**, check the model and resolution, enter a prompt such as `a blue teapot on a wooden table, soft daylight`, and click **Generate**.
4. Find the PNG and its settings in **Results**. Click a recent image to enlarge it. Double-click it or use **Load settings** to restore its prompt, seed and resolution. The bin button or Delete key moves the image and its settings to the Windows Recycle Bin.

**Save** next to **Generation settings** keeps the image model, size, seed, negative prompt, translation, strength and LoRA for future sessions. The adjacent **↶** button reloads them. The prompt and reference image stay separate.

There are 21 resolution presets for regular SDXL and 8 for Turbo. You can also type a size such as 1344x768 or swap width and height with ⇄. Both sides must be multiples of 8 and at least 64. The app warns about memory use above 1.6 million pixels.

A chat message never starts image generation by itself. **Translate prompt to English** handles Korean and Chinese prompts. Pick the model for this in **Translator** just below it. On **auto** it uses Compact if it is registered, or otherwise the selected chat model. English prompts are used as written.

### Edit an existing image

This works with **regular SDXL** models such as WAI Illustrious. Select an editing model before adding an image. The resolution stays unchanged unless you click **Match image ratio**.

1. Click **Preview** or **Choose file**. You can also paste an image or drop it on the window.
2. Describe the **whole finished picture**, not only the change. Example: `1girl, blue hair, school uniform, night city`
3. Set the **change strength**. Lower values stay closer to the original. The default is 55%.
4. Click **Edit**. The result is saved as a new file and the original is unchanged.

The app picks a resolution that matches the original's aspect ratio. If you choose another ratio, the image is cropped around its center. The whole picture is redrawn, so this cannot change only a selected area.

### Advanced image options

Open **Advanced** in the Image Studio settings. Everything is automatic or off until you change it.

- **Steps, CFG, sampler, scheduler and number of images** fine-tune the result. CFG applies to regular SDXL models.
- **LoRA → Add** registers a `.safetensors` LoRA. Only the LoRAs that fit the selected model are listed, and up to 3 can be combined.
- **LoRA settings** under Find tags in the generation settings, or **LoRA → Library**, shows the LoRAs you have: which model each is for, a preview picture, trigger words (the words written in the file are found for you), a default strength and notes. **Use in image** puts it in a free LoRA row and adds its trigger words to the description. Drop files on the window to add them; rename and delete (to the Recycle Bin) there too. **Style examples** keeps several images drawn with the LoRA (**Add images…**, **Studio image…**, or drop images on the window) to see next to it. Double-click to see one large; right-click to use it as the preview or take it out. Examples are kept in `Image/loras/examples/<LoRA name>`.
- **Find tags** in the generation settings searches JSON tag collections. Pick a file, category or section on the left and search by name or prompt. Click an entry to add its prompt to the description (tags already there are not added twice), and again to take it out. Entries with a prompt 2 offer it on right-click. What you put in gathers under **Picked tags** on the right; take one out with ×, or all with **Clear all**. Files added with **Tag file → Import JSON tag file** or by dropping are copied as they are into `Image/tags`. Make your own with **Tag file → New tag file**, then put in categories, sections, names, prompts and example pictures one by one with **Add tag**. **Save and add another** keeps the category for the next one. Right-click a tag to edit or delete it; the rest of the file is left as it was. The JSON you make can be shared as it is. The format is JSON with `sections` holding `name`, `category` and `rows`; in each row `tag` is the name, `desc` the prompt, `desc2` prompt 2 and `img` the example picture.
- **Highres fix** redraws at a larger size. **Upscale result** enlarges the finished image with Real-ESRGAN (85 MB, downloaded when first needed).
- The **Upscale** button under the image makes the shown image 2× or 4× larger. **Upscale an image from the PC** works on any other image too, and saves the result in the output folder. The upscale model is chosen automatically, or set it to photos or drawings · anime yourself. The original is kept. Images larger than about 2.5 megapixels (around 1600 × 1600) cannot be upscaled.
- With an NVIDIA GPU you can also pick **NVIDIA PiD 1.5 · CUDA** as the upscale model. The app does not download it: it works only after you install the [PiD](https://huggingface.co/nvidia/PiD) code and weights in `Image/PiD` yourself. The workflow **Enlarge** box offers it too.
- **Paint area to change** appears when you edit an image with a regular SDXL model such as WAI. Only the painted part is drawn again.

Editing by instruction with Krea 2 does not use these options, except **Upscale result**.

**Library:** **See all** next to the recent images, or **Ctrl + G**, shows every image and video you made. Search by description, model or seed, filter by model and date, mark favorites, and compare two images side by side. Descriptions of videos are kept from this version on.

![Library of images and videos](docs/images/library-en.png)

### Image engine · Vulkan and CUDA

When you make several images with the same model, it stays on the graphics card, so every image after the first starts drawing at once. It is unloaded only when you switch image models, or when the chat model or a video needs the card. After 3 minutes without an image, the engine lets go of the model so games and other programs get the memory back. The engine starts again only when you generate. Krea 2 edits and multi-reference images still start fresh for each image.

The **Vulkan** button next to the image model shows the engine in use; click it to switch to **CUDA**. The CUDA engine is a separate download: get `sd-master-98f6b26-bin-win-cuda12-x64.zip` and `cudart-sd-bin-win-cu12-x64.zip` from [stable-diffusion.cpp master-1237-98f6b26](https://github.com/leejet/stable-diffusion.cpp/releases/tag/master-1237-98f6b26) and unzip both into an `Image\cuda` folder inside the install folder. Without that folder the button is greyed out.

| RTX 5070 12GB · WAI Illustrious 832 × 1216, 24 steps | First image | Each image after |
|---|---|---|
| Before (a fresh start each time) | 13.1 s | 13.1 s |
| Vulkan | 13.5 s | 10.2 s |
| CUDA | 15.4 s | 11.4 s |

Vulkan was a little faster on this card, so it is the default. Other cards and larger models may differ.

### Workflows

**Workflows** on the left joins boxes into a flowchart and runs it in one go.

1. It starts with **Prompt → Make → Enlarge**. Add boxes with the buttons at the top or **Add step**. A new box is joined to the selected one where possible. You can also pick a finished flowchart from the templates.
2. Drag the dot on the right of a box onto another box to join them, or drop it on an empty spot, or just click it, to pick the next box. Blue lines carry text and orange lines carry images.
3. Click a box to change its model and text on the right. Join one image to several boxes to get a result from each branch.
4. Describe what to draw and click **Save and run** (Enter; Shift + Enter starts a new line). Finished boxes show their result, and each step is saved as its own file.

Click a line or box and press Delete to remove it. Ctrl+Z undoes and Ctrl+Y redoes. Right-click a box to duplicate it, and use **Fit view** and **Tidy up** to arrange the chart.

In chat, turn on **Tools** and ask, for example, "use my workflow to draw a fox". Image generation and **Run workflows from chat** must be on in **Settings → Tools and permissions → Create and edit images**, and one reply can make or edit up to 4 images. ComfyUI workflow files cannot be opened.

A **Video** box makes a video from words or an image. **Take a frame** picks the first, middle, last or any numbered frame; connect it to another **Video** box to start a new video from there. The videos are saved separately, not joined. Workflows with video can't be run from chat.

A **Long video** box treats each line of the text joined to it as one scene, makes the scenes in turn and joins them into one video. Each scene starts from the last 22 frames of the one before, picture and sound, so the seams don't show. A **Write · LLM** box uses the model chosen for chat to split a story into scenes, polish a prompt, or follow your own instruction, and frees the GPU before the next step. Pick the template **Story → long video → MP4** and type a one-line story. On an RTX 5070, three 2.3-second scenes at 320 × 192 with 10Eros (5.2 s in total) took about 5 minutes.

The template **Story → 1-minute video → MP4** splits a story into 14 scenes for a video of about one minute. Change the number of scenes or the scene length in the long video box and it shows the finished length right away.

In the **Scenes by hand** box you write what happens in each scene yourself. **Add scene** adds a field and × removes one; joined to a long video box, each field becomes one scene. The phone page can edit it too.

**Continue a video you already made:** press **Choose a video to continue** in the long video box, or join an **Add video** box and choose a Kuma AVI. New scenes start from its last frame and are saved after the original as `…-continued.avi`. The size must match the original, and it must have sound.

Image and video boxes show a small preview of the chosen file or the last result.

![Novel workflow](docs/images/workflow-en.png)

A **Novel · LLM** box plans an outline from your idea and then writes one chapter at a time. Choose the number of chapters (3 to 100) and the chapter length (short, medium or long), and optionally add a point of view or mood. Each chapter follows the outline and the end of the chapter before; at the end, the chapters are joined into one TXT. Pick the template **Idea → novel** and type your idea below.

**Picks up where it stopped:** if a novel or long video stops or fails part way, run the same workflow again. Finished chapters and scenes are skipped and it goes on from where it stopped. The in-between files are removed once everything is done.

### Make images from your phone

Turn on **Phone link** in **Settings › Web page** (or with the phone icon next to **Settings** at the bottom left). On a phone on the same Wi-Fi as the PC, open the address shown (for example `http://192.168.0.20:8765`) in the browser and enter the 6-digit code. You can then describe and make images, watch the progress, and see and save recent images. Choose the model, size and LoRAs (with strength) on the phone; advanced settings come from the PC screen. Picking a LoRA adds its trigger words to the description. Images from the phone are up to 1.6 MP, and it waits while an image is being edited on the PC. **Find tags** above the description box browses the PC's tag files with their pictures; tap a tag to add it, and remove picked tags from the top. **Delete** in the full view moves an image to the PC's Recycle Bin. The **Chat** tab continues the chat open on the PC: send messages to the LLM, watch the answer as it comes, stop it, or start a new chat. Messages from the phone don't use tools or attachments.

- If Windows Firewall asks the first time, allow only **private networks**. Don't turn it on on public Wi-Fi such as in a cafe.
- A phone that entered the code stays connected after the app restarts. **New code · disconnect all** makes every phone enter the code again.
- Only home networks and Tailscale addresses can connect. To use it away from home, don't open router ports; install [Tailscale](https://tailscale.com/) on the PC and the phone and open its address.
- The connection is plain HTTP, not encrypted. Use it only on a home Wi-Fi you trust.

### Make and edit images with Krea 2

**Krea 2** makes an image from a description in full sentences. If you add an image, it changes what you ask for and keeps the rest of the picture. Editing uses an unofficial combination of Krea 2 Turbo and a community editing LoRA, so results are less predictable than with a model made for editing.

> **Non-commercial use only:** the editing LoRA is free for personal and non-commercial use. Commercial use needs a license from its author. See the [LoRA license](https://huggingface.co/conradlocke/krea2-identity-edit/blob/main/LICENSE_V2.md) and the [Krea 2 Community License](https://huggingface.co/conradlocke/krea2-identity-edit/blob/main/LICENSE.pdf). Do not use it to make sexual or deceptive images of real people.

1. Choose **Models → Image → Krea 2**. To add the files yourself instead, create a **krea2** folder inside the **Image** folder of your install (by default `%LOCALAPPDATA%\kuma-harness\Image\krea2`) and put these five files in it, about 11 GB in total. Keep the file names.

| File | Size | Download from |
|---|---|---|
| krea2_turbo-Q4_K_M.gguf | 7.0 GB | [vantagewithai/Krea-2-Turbo-GGUF](https://huggingface.co/vantagewithai/Krea-2-Turbo-GGUF/tree/main) |
| krea2_general_edit_v2_r64.safetensors | 0.4 GB | [conradlocke/krea2-identity-edit](https://huggingface.co/conradlocke/krea2-identity-edit/tree/main) |
| Qwen3VL-4B-Instruct-Q4_K_M.gguf | 2.3 GB | [Qwen/Qwen3-VL-4B-Instruct-GGUF](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct-GGUF/tree/main) |
| mmproj-Qwen3VL-4B-Instruct-F16.gguf | 0.8 GB | [Qwen/Qwen3-VL-4B-Instruct-GGUF](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct-GGUF/tree/main) |
| wan_2.1_vae.safetensors | 0.2 GB | [Comfy-Org/Wan_2.1_ComfyUI_repackaged](https://huggingface.co/Comfy-Org/Wan_2.1_ComfyUI_repackaged/tree/main/split_files/vae) |

2. After a download, **Krea 2** appears by itself. If you added the files yourself, restart the app. It appears in the Image Studio model list. If a file is missing, **Models** shows its name.
3. To make an image, describe it and click **Generate**. Put text that should appear in the picture in quotation marks. Example: `A chalkboard sign that reads "KUMA CAFE" outside a small cafe, morning light, photograph`
4. To edit, choose an image, then say what to change and what to keep. Example: `Put a red scarf around the fox's neck. Keep everything else unchanged.`
5. Click **Edit**. The result is saved as a new file.

Leave **automatic translation** on for Korean or Chinese requests. Without it, Krea 2 understood simple requests but misread some words. Changing backgrounds and colors, adding and removing objects, and adding English text to a sign worked in our tests. On an RTX 5070 12 GB with 32 GB of RAM, making an image took 22 seconds at 1024 × 1024 and 29 seconds at 1536 × 1024. A 1024 × 1024 edit took 54 to 72 seconds, or 98 seconds with translation, and used almost all of the GPU memory. Close games and other GPU programs first. Both sides of the resolution must be multiples of 16.

**Several references:** **Add reference images** in the image settings takes up to 4 pictures to follow together, such as front and side views, or a person and a prop. Point at them in the description, for example "the robot from the first picture holds the teapot from the second picture". One 1024 × 768 image took about a minute. The editing LoRA is required.

### Create a video locally

Enter a width and height in **Resolution** (64–4096 pixels per side). Use ⇄ to swap them. A 640 × 360 clip is generated at 640 × 384 and center-cropped. Multiples of 32 skip cropping and re-encoding. High resolutions can exceed available memory.

Use **Turn into video** in Image studio to set the current image as the first frame. You can switch pages during generation. Chat and image generation become available again when the video job finishes.

Open **Video studio** and select MiniMax H3. Download missing files from the model list.

10Eros Max v1.0 is not offered for download in the app and is not shown in the model list. If you already have its files, you can pick it in Video studio.

Describe the scene and motion. Optionally open an image or use a studio image as the first frame; **Use studio image** lists the images made recently as pictures to choose from. Check the center crop in the preview. Start with 512 × 288 and 0.92 s. To go on from a finished video, pick a frame with the slider and press **New video from this frame**. Choose whether to generate audio. **Create video** unloads the chat model started by the app. Use **Open video** to play the result or **Video folder** to find previous clips in `Outputs/Videos` (24 FPS AVI). Try 320 × 192 if memory is tight.

**Several reference images** in the video settings adds pictures of how things should look. 10Eros takes them as is; MiniMax H3 needs a Ref2VA model file chosen in the detailed settings. They are not used together with a first image.

**Cut editor:** double-click a video under **Media** on the left, or drag it to the timeline below. **Import** adds videos, photos and sound from your PC. Drag the ends of a clip to trim it and the middle to move it; click the ruler to choose a spot and press **S** to split. **Detailed edit** adds captions, an overlay track, a sound track, volume, opacity and fades. **Generator** and **Edit** switch between the newest video and your edit.

**Export MP4** at the top saves the result in `Outputs/Videos/Exports`. Choose the size and FPS next to it, or make it 2× or 4× larger with **Upscale**. The original files are not changed. Your edit is saved automatically; save or open others in the **Project** menu. The installer downloads FFmpeg, which editing and exporting need.

**GIF converter:** **GIF converter** at the top of Video studio turns a video into a GIF, or a GIF into a video. For a GIF, choose the frame rate (8 to 24), the width and how much of the start to use; sound is dropped. For a video, choose how many times the GIF repeats and it is saved as MP4. Results go to `Outputs/Videos/GIF` and the original is not changed. The **Export** box in workflows can make a GIF too.

![GIF converter](docs/images/gif-en.png)

**SeedVR2 video upscaling:** the upscale menu of the video editor, MP4 export and the workflow template **SeedVR2 · Upscale video 2×** make a video 2× or 4× larger with SeedVR2 3B. It needs an NVIDIA GPU and is not downloaded by the app: it works only after you install the [ComfyUI-SeedVR2_VideoUpscaler](https://github.com/numz/ComfyUI-SeedVR2_VideoUpscaler) engine, its Python environment, the 3B FP8 model and the VAE in `Image/SeedVR2` yourself. On a 12 GB GPU, try 2× on a short part first. Other models are unloaded first to free GPU memory.

## 3. File access and connected programs

Turn on **Tools** below the chat input to let the model use the file actions you allow and the programs you connect.

### Read, edit and create files

![File access settings](docs/images/access-en.png)

Settings apply after you press **Save**. Discarding changes keeps the previous settings. The startup model and language take effect on next launch.

Open **Settings → Tools and permissions → File access** and set reading, editing and creating to **Allow**, **Ask each time** or **Block**. By default, reading is allowed, while editing and creating ask first.

**Thinking**, under Replies and memory in Settings, lets the model think before it answers. Code gets more accurate, but replies take longer. **Auto** thinks briefly, only when using tools or editing files. It works with Qwen4 models run by Strata (Compact, Balanced, Heretic v3).

**Commands and installs** lets the model run `pip install`, scripts and tests in the project folder. It asks each time unless you choose **Allow**. Commands that delete, download or reach outside the project ask even then, but this check can't catch every risk. Python packages go into the project's `.venv`.

**REA**, under the program connections, lets the model read functions of EXE and DLL files as C-like code (for .NET, the order of calls). Programs are not run and the analysis stays on this PC. The first look at a program takes minutes, and the recovered code is not the original source. It appears only when [REA](https://github.com/morluto/rea), Ghidra 12.2, JDK 25 and Node.js are in the `rea` folder of the runtime root (`app`, `ghidra`, `jdk`, `node`).

- File tools work only in the open project and in folders you add.
- With Ask first, the app shows the change in the chat before making it. The original is backed up to Outputs, and **Undo** reverts the last edit.
- There is no delete tool. Git's internal files and files that look like .env files, keys or credentials are always blocked.

These limits apply to the app's own file tools. MCP servers you add run with your user rights and are not restricted by them.

### Make images from chat

1. Open **Settings → Tools and permissions → Create and edit images** and turn on **Enabled**. It is off at first.
2. Choose the image model, which is then always used, turn on **Tools** below the message box, and ask, for example, `Make an image of a blue teapot on a wooden table`.
3. Check the prompt and choose **Run**. The image appears in the chat and in **Results**. You can then ask for a change, such as `Make the teapot red`.

The chat model is unloaded while an image is made and then loaded again, so each image took about 1–1.5 minutes on an RTX 5070 12 GB. A reply can make up to 4 images. Edits use the chosen model too: Krea 2 changes only what you ask for, while WAI and Anima redraw from the original. Color changes such as `make the blue teapot red` keep shapes and background almost unchanged, though other things of the same color may change too. Bigger changes such as clothes or pose also alter the composition, so choose Krea 2 to change just one thing. SDXL Turbo cannot edit, so Krea 2 is used instead.

### Blender and other programs (MCP)

You need a model that supports tool calls. This was tested with Strata Qwen4.

#### Blender

1. Install [Blender](https://www.blender.org/download/).
2. Choose **Settings → Tools and permissions → Programs → Add Blender → Install**. This needs an internet connection and installs [MCP for Blender](https://github.com/ahujasid/mcp-for-blender) and its Blender add-on.
3. Click **Open Blender**. Once it is detected, click **Connect**.
4. Turn on **Tools** below the chat input and ask for something such as "Model a wooden chair."

The chat shows the code the model wants to run, and nothing is changed until you click **Run**. **Allow all for this reply** stops asking until that reply ends. Qwen4 with Vision can look at the Blender view to check its work. Before the first change in each reply, a copy of the scene is saved to Outputs, and the latest 10 copies are kept. Save important work yourself.

By default, telemetry is off and safe mode is on. Safe mode blocks code that accesses files, the internet or other programs. It reduces the risk but cannot remove it, so review the code. Paid generation and online asset tools are off and can be enabled in the tool list.

#### Other MCP servers

Click **Add server** and enter a command or paste an mcpServers JSON block. Only local stdio servers are supported. Servers run with your user rights, so add only ones you trust. Settings, including environment variables, are stored as plain text in Harness/mcp.json. Choose **Apply to list → Save** before connecting.

## 4. Review and edit code

When tools change files, the answer lists the **changed files** with the number of lines added, changed and deleted. **Review code** shows them in color: green for added, yellow for changed and red for deleted. When the app window is wide, the changed files appear one below another beside the chat, and **Enlarge** shows before and after side by side. If the file hasn't changed since, **Restore this file** brings back its earlier content. The record is saved with the chat. Files changed directly by connected programs (MCP) are not shown.

- Press **Ctrl + O** to open a project and search its file names. Select several files with Ctrl or Shift. Selected files stay listed even if they don't match the search. The list shows up to 5,000 files, so open a subfolder for larger projects. Opening a project keeps the current chat.
- Attachments must be UTF-8 or CP949 (EUC-KR) text, up to 400 KB in total. Edits keep the original encoding. The model's actual context may be smaller. The conversation and the selected files are sent to the model.
- Turn on **Edit file** to request a revision of one primary file. Other files are used as references. **Review** shows added, changed and deleted lines in different colors. The whole file is replaced, so make sure nothing is missing from long files.
- When you approve an edit, the original is backed up to Outputs. **Undo** works in the same project if the file hasn't changed since. You run terminal commands yourself.
- **Stop** keeps the partial answer and leaves the model loaded. If it doesn't stop, click again to end the model. Use **Continue** to resume a stopped or cut-off answer.
- You can keep sending messages while an answer or image is being made. They wait above the input and run in order; press × to cancel one. Other chats, Image Studio and settings stay available, and a chat at work is marked ● on the left. Requests run one at a time because they share the GPU. Edit requests and deleting models have to wait until the work is done.
- Unsent text, attachments and unapplied edits are discarded when you close the app.
- Press **Ctrl + N** for a new chat. Open, delete, restore or permanently delete older chats in **Chat history**. In the sidebar, use the bin button to delete a recent chat, or right-click it to pin or rename it. Select attachments again after reopening a chat.

## 5. Settings and performance

**Settings** shows RAM, VRAM and page file information and lets you choose the language, startup model and refresh interval. The app follows your Windows language at first. To change it, choose **Language · 언어 · 语言**, save, and restart when asked. Existing chats stay as they were written. The app never changes Windows virtual memory settings.

**Themes:** pick Kuma, Monochrome Noir, Monochrome Paper, Deep Emerald, Midnight Ocean or Nebula Aurora in **Settings → General → Theme**. It changes after a restart.

![The six themes](docs/images/themes-en.jpg)

**Settings → Storage** changes the folder for images, videos and backups, for example to another drive. After you save and restart the app, new results go there; earlier results stay where they were. If the chosen folder can't be used (an unplugged drive, say), results go to the default `Outputs` folder. The page also shows the free space and where the models are.

**Workflow working files:** the same page shows how much space unfinished workflow files take and lets you delete them. Finished videos and images stay, but a cleared workflow starts from the beginning.

![Usage window · test data](docs/images/usage-en.png)

Pick the period with one click at the top: today, last 7 days, last 30 days or all time. **Overview** shows number cards (calls, tokens, speed and images, each with its details), the daily trend and the top five, and live CPU, GPU, RAM, VRAM and drive usage. **Model usage** has the comparison chart and the full table per model.

Open **Usage** with **Ctrl + Shift + U**. Filter by period or model, choose a chart metric and hover for values. Compare daily trends and the top five models or tasks. Click a table heading to sort. Completed calls are tracked locally in Harness/usage.sqlite3 starting with this update. Tool chats can make several calls. Input tokens include cache hits. Speed is weighted by decoding time. A dash indicates unavailable measurements. Statistics exclude prompts, replies, file contents and images.

**Usage → Performance**, or **Ctrl + Shift + M**, shows the last 60 seconds of CPU, GPU, RAM and VRAM use, along with storage space and disk speed, for the whole PC. GPU values come from the first NVIDIA device reported by NVML and may be empty on other hardware.

## Optional: use an existing Strata setup

You don't need this section if you get the Qwen4 models in the app. If you already use [Strata Terminal](https://github.com/Niko1221/Strata), set the user environment variable **KUMA_STRATA_ROOT** to a runtime folder with this layout before starting the app. The default is %LOCALAPPDATA%\kuma-harness. All engines and Outputs are then located relative to that folder.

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

On a PC with an RTX 5070 12 GB and 32 GB of RAM, Compact answered about one plain-color image, and Balanced and Heretic v3 about two. Images combined with a long 256K context were not tested. To repeat the test, prepare the profile and run python tests/test_vision.py Compact or python tests/test_vision.py Balanced pair.

## Updates, personal data and removal

To update, close the app and run Install.cmd from a new ZIP: the last install folder is already chosen, so press Install. Back up your own files separately. If you also run the app from source, a separate installation may replace the desktop shortcut of the same name.

- The Harness folder stores chats (session.json, chats), model paths (models.json) and logs as plain text. Outputs stores images, prompts and file backups. Check their contents before sharing them.
- The model server listens on 127.0.0.1:8080. Other programs on the same PC can access it.
- To remove the app, close it, save any results, backups and models you need, then delete the installation folder and shortcut. The language, startup model and refresh interval may remain in your user settings.
- When it starts, the app checks GitHub once a day for a new version and nothing else. It never installs by itself. Turn it off in **Settings → General → New version notice**.
- Errors and sudden exits are written to Harness/crash.log and sent nowhere. Open or copy the log in **Settings → This PC → Error log**.

## Troubleshooting

| Problem | What to check |
|---|---|
| A download fails during installation | Check your connection and run Install.cmd again. Verified downloads are reused. |
| The app doesn't start or a DLL is missing | Install the [Microsoft Visual C++ runtime x64](https://aka.ms/vs/17/release/vc_redist.x64.exe) and update your graphics driver. |
| A model doesn't load | Click **Open log** in the status bar, or check Harness/model.log or image.log. If memory is low, reduce the context or resolution. Strata Balanced needs a lot of free RAM, so close other programs and try again. |
| Port 8080 is in use | Close any other model server and try again. |
| A registered model isn't found | Check whether the file was moved and register it again. |

## For developers

The code is laid out as follows.

| | |
|---|---|
| `studio.py` | app window and entry point |
| `src/` | other modules, translations and the Krea 2 edit script |
| `tests/` | checks; `run_all.py` runs the ones that need no model |
| `setup/` | installer and its pinned downloads |
| `docs/` | images for this page |

Run from source on Windows x64 with Python 3.14. The default runtime is the folder above the repository. Set KUMA_STRATA_ROOT to reuse installed engines.

~~~powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:KUMA_STRATA_ROOT = "$env:LOCALAPPDATA\kuma-harness"
.\.venv\Scripts\python.exe studio.py
~~~

tests/test_monitor.py reads real Windows performance data. tests/test_library.py takes a model file path and runs real inference with it. tests/verify_ui.py and tests/test_workspace.py check the interface and file editing. Interface text is written in Korean in the source, and src/translations.json holds the English and Chinese text. tests/test_lang.py reports anything missing.

## License and copyright

kuma-harness is released under the [MIT License](LICENSE). Copyright (c) 2026 KUMAVINI. You may use, modify and distribute it, including commercially, if you keep the copyright and permission notice. It comes without warranty.

That license covers only the files in this repository.

- **Third-party software:** PySide6 (LGPL-3.0), llama.cpp (MIT), stable-diffusion.cpp (MIT), FFmpeg (GPL-3.0), MCP for Blender (GPL-3.0-or-later) and other components are not included here. They are downloaded from their publishers and stay under their own licenses. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for the full list.
- **Models:** No model weights are included. Each model has its own terms, which may limit commercial use or redistribution. Check its page first.
- **Your input and results:** Only use images, code and documents you have the right to use. Generated results can contain mistakes or resemble existing works, trademarks or real people. Review them before you publish or sell them.

Blender, NVIDIA, Python, Qt, Qwen, Stability AI, Strata, Windows and other names are trademarks of their respective owners. kuma-harness is an independent project and is not affiliated with or endorsed by them.
