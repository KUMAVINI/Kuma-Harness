# kuma-harness

![kuma-harness](docs/images/banner.jpg)

[English](README.md) | [한국어](README.ko.md) | **简体中文**

kuma-harness 是一款基于 PySide6 的 Windows 桌面应用，可以用本地语言模型对话和修改代码，并用 Krea 2 和 SDXL 生成、修改图像。模型在您自己的电脑上运行。切换模型时，它会关闭由自己启动的引擎，释放显存。

界面支持英语、韩语和简体中文。

![修改文件前请求确认的对话画面](docs/images/chat-zh.png)

![图像工作室：给狐狸围上红色围巾](docs/images/image-zh.png)

### 用一句话生成图像

| 用韩语输入，由应用翻译 | 照片风格的风景，22 秒 |
|---|---|
| ![雨巷里的拉面店和撑伞的黑猫](docs/images/krea-ramen.jpg) | ![黄昏时冰湖边的小木屋](docs/images/krea-cabin.jpg) |

### 只修改您要求的部分

| 原图 | “给狐狸围上红色针织围巾” | “把背景换成下过雪的森林” |
|---|---|---|
| ![陶瓷狐狸原图](docs/images/krea-fox.jpg) | ![围着红色围巾的同一只狐狸](docs/images/krea-fox-scarf.jpg) | ![雪地里的同一只狐狸](docs/images/krea-fox-snow.jpg) |

横幅、拉面店、小木屋和狐狸均在 RTX 5070 12 GB 上用 Krea 2 生成。修改狐狸时使用的是相同含义的英文指令。

### 在 Blender 中建模

![带竖条靠背的木椅](docs/images/chair.png)

这把椅子由 Qwen4 Compact 根据一次请求制作，之后在 Blender 中另行布光并渲染。

## 1. 安装

1. 下载[最新源码 ZIP](https://github.com/ggk1035/Kuma-Harness/archive/refs/heads/main.zip)，或在仓库页面选择 **Code → Download ZIP**。
2. 解压全部文件，打开 Install.cmd 所在的文件夹。
3. 双击 **Install.cmd**。无需另外安装 Python，但首次安装需要联网。
4. 窗口显示 **Installed** 后，从桌面启动 **kuma-harness**。
5. 模型列表最初是空的。请通过**添加模型→ 添加文件**注册下文介绍的模型。

需要 Windows 11 x64 和支持 Vulkan 的较新显卡驱动。安装程序使用 curl.exe 和 tar.exe，下载 Python 3.14.5、PySide6、监控库，以及 llama.cpp 和 stable-diffusion.cpp 的 Windows Vulkan 版本，校验 SHA-256 后安装到当前用户目录。不需要管理员权限。安装内容不包含模型权重。

如果找不到快捷方式，请按 **Win + R** 并输入：

~~~text
%LOCALAPPDATA%\kuma-harness\kuma-harness.cmd
~~~

## 2. 添加第一个模型

请从可信的发布者处下载模型，确认许可证和使用条件，并保存在固定的文件夹中。应用会记住原始路径，移动文件后请取消注册并重新添加。**取消注册**不会删除原文件。

| 用途 | 所需文件 | 设置 |
|---|---|---|
| 对话和编程 | GGUF 格式的语言模型 | 建议先使用 8,192 个 token。 |
| 插画 | .safetensors 格式的完整 SDXL 检查点 | 普通 SDXL 用 24 步，Turbo 用 4 步。 |
| 用句子生成图像、修改图像 | Krea 2 Turbo 和编辑 LoRA | [需要五个文件](#用-krea-2-生成和修改图像)。仅限非商业用途。 |
| 更大的 Qwen4 模型 | Compact、Balanced 或 Heretic v3 | [在应用中下载](#qwen4-模型与-strata)。需要 NVIDIA GPU。 |

### 在应用中下载模型

选择**添加模型 → 下载模型**，即可下载本应用测试过的模型。文件直接来自各发布者，经 SHA-256 校验后加入模型列表。下载在后台进行，可以停止后继续；同时选择多个时会依次下载。

![下载模型窗口](docs/images/models-zh.png)

| 模型 | 大小 | 用途和许可证 |
|---|---|---|
| Strata | 0.8 GB | Qwen4 模型的引擎，随模型一并安装 · MIT，包含 NVIDIA CUDA 和 Microsoft 运行库 |
| Qwen2.5 0.5B | 0.5 GB | 用于确认安装的小型对话模型 · Apache-2.0 |
| Compact | 23.0 GB | Qwen4 对话和编程 · Apache-2.0 |
| Balanced | 34.2 GB | Qwen4 对话和编程，占用大量 RAM · Apache-2.0 |
| Qwen4 Vision | 0.9 GB | 让 Qwen4 模型能够查看图像 · Apache-2.0 |
| Heretic v3 | 32.0 GB | 减少拒答的 Qwen4 变体，转换还需要 21 GB · Apache-2.0 |
| WAI Illustrious v17 | 6.9 GB | 动漫图像 · 请同时查看基础模型 |
| SDXL Turbo | 6.9 GB | 快速生成图像 · 商业使用有条件限制 |
| Krea 2 | 11.5 GB | 生成图像并用文字修改 · 仅限非商业用途 |

**Compact** 和 **Balanced** 共用一个 11.5 GB 的文件，因此下载第二个时会更小。使用前请在 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 中查看许可证。

### Qwen4 模型与 Strata

Compact、Balanced、Qwen4 Vision 和 Heretic v3 通过独立的开源引擎 [Strata](https://github.com/Niko1221/Strata) 运行。首次下载其中任意一个时，应用还会安装官方发布的 Strata 0.1.79，并用 Strata 自带的安装工具准备模型，无需另行配置。如果文件已经存在，请点击**准备**。

- 需要 NVIDIA GTX 10 或更新的显卡，以及 576.02 或更高版本的驱动。应用会根据显卡选择 CUDA 13 或 CUDA 12 引擎。AMD 或 Intel 显卡请自行安装 Strata，并参阅[下文](#可选使用已有的-strata-环境)。
- 引擎安装在 Strata 默认查找的 `%LOCALAPPDATA%\Strata\components`，占用 1.2 到 2.3 GB。其余内容保存在应用的运行时文件夹中。已有的 Strata 和运行配置不会被覆盖。
- 在 RTX 5070 12 GB 和 32 GB RAM 的电脑上，不计下载时间，安装引擎并准备全部四项约需三分钟。三个对话模型都正确回答了文字问题和照片问题。CUDA 12 引擎尚未测试。
- 32 GB RAM 运行 Balanced 和 Heretic v3 时较为紧张，请先关闭其他程序。

### 第一次对话

1. 若要确认安装是否正常，可从 [Qwen2.5 0.5B Instruct GGUF](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/tree/main) 下载 **qwen2.5-0.5b-instruct-q4_k_m.gguf**。这个模型很小，实际编程建议使用更大的代码模型。
2. 选择**添加模型→ 添加文件**，选中 GGUF，确认名称和上下文大小后点击**注册并选择**。
3. 在**代码 · 对话**中输入问题并按 **Ctrl + Enter**。首次请求时会加载模型。

分卷 GGUF 的所有文件须放在同一文件夹。即使通过格式检查，如果引擎不支持该架构或量化方式，模型仍可能无法运行。请根据模型上限和实际内存选择上下文大小。

### 附加文件和图像

点击输入框下方的**附件**，把文件拖到窗口任意位置，或用 Ctrl + V 粘贴。

- **文本文件**（代码、CSV、日志、Markdown 等）可用于所有对话模型。在点击 × 之前，它们会一直保留并随每次提问发送。点击文件名旁的**修改**，可将其所在文件夹作为项目打开并生成修改方案。
- 拖入**文件夹**会将其作为项目打开。
- 无法读取 **PDF 和 Office 文档**。请另存为文本，或附加截图。
- 无法附加的文件会在输入框上方显示原因。

图像的要求不同。理解图像需要在**下载模型**中获取 Qwen4 模型和 **Qwen4 Vision**。在基本安装中添加的普通 GGUF 模型只支持文本。

1. 在**代码 · 对话**中选择已配置 Vision 的 Compact、Balanced 或 Heretic v3。
2. 用上述方式附加图像，或用 Ctrl + V 粘贴截图。
3. 点击缩略图上的 × 可移除图像。输入问题后按 Ctrl + Enter 发送。不输入问题时，应用会请求描述图像。

一次最多可附加四张 PNG、JPG、BMP 或 WebP 图像。长边会缩小到最多 1280 像素，因此文字较小时请只截取需要的部分。首次图像请求可能会重新加载引擎。图像本身不会保存到对话记录，后续问题需要时请重新附加。问题和回答会保存。

### 生成第一张图像

1. 下载一个检查点，例如 [SDXL Turbo](https://huggingface.co/stabilityai/sdxl-turbo/tree/main) 的 **sd_xl_turbo_1.0_fp16.safetensors**。其许可证对商业使用有条件限制。
2. 选择**添加模型→ 添加文件**，将其注册为 **Turbo**。[WAI Illustrious v17](https://huggingface.co/LyliaEngine/waiIllustriousSDXL_v170) 请注册为普通 SDXL。不支持 LoRA、单独的 VAE 和分离的 UNet 文件。
3. 在**图像工作室**中确认模型和分辨率，输入英文提示词，例如 `a blue teapot on a wooden table, soft daylight`，然后点击**生成**。
4. 在**结果文件夹**中查看 PNG 和设置。点击最近的图像可放大。双击图像或点击**加载设置**可恢复提示词、种子和分辨率。点击垃圾桶按钮或按 Delete 键，会将图像及其设置移到 Windows 回收站。

点击生成设置旁的**保存**即可在下次启动时使用当前图像模型、分辨率、种子、负面提示词、自动翻译、修改强度和 LoRA。点击旁边的 **↶** 按钮可重新加载。默认设置不含正面提示词和参考图。

普通 SDXL 有 21 种预设分辨率，Turbo 有 8 种。也可以直接输入 1344x768 这样的尺寸，或用 ⇄ 交换宽高。宽和高都必须是 8 的倍数且不小于 64。超过 160 万像素时会显示内存警告。

对话请求不会自动转为图像生成。**提示词自动译成英文**适用于韩语和中文提示词，优先使用已注册的 Compact，否则使用当前选择的对话模型。直接用英语编写提示词则不需要此功能。

### 修改已有图像

此功能适用于 WAI Illustrious 等**普通 SDXL** 模型。如果当前选择的是 Turbo，选择图像后应用会自动切换到可修改图像的模型。

1. 点击**当前图像**或**选择文件**。也可以粘贴图像或将其拖到窗口中。
2. 请描述**完成后的整个画面**，而不只是要修改的部分。例如：`1girl, blue hair, school uniform, night city`
3. 调整**修改强度**。数值越低越接近原图，默认值为 55%。
4. 点击**修改**。结果保存为新文件，不会改动原图。

应用会按原图比例自动选择分辨率。若改用其他比例，图像会以中心为准裁剪。此功能会重绘整张图，不能只修改指定区域。

### 高级图像设置

在图像工作室的设置中打开**高级设置**。未更改前，所有选项均为自动或关闭。

- 用**步数、CFG、采样器、调度器和每次生成张数**微调结果。CFG 仅适用于普通 SDXL 模型。
- 通过 **LoRA → 添加**登记 `.safetensors` LoRA。列表只显示适合当前模型的 LoRA，最多可同时使用 3 个。
- **高清修复**会以更大尺寸重绘。**完成后放大**使用 Real-ESRGAN 放大成品，首次使用时下载 85 MB。
- 用 WAI 等普通 SDXL 模型修改图像时，会出现**涂抹要修改的区域**，仅重绘涂抹的部分。

用 Krea 2 按文字要求修改时，仅**完成后放大**有效。

### 用 Krea 2 生成和修改图像

**Krea 2** 可以根据句子描述生成图像。添加图像后，它只修改您要求的部分，其余保持不变。修改功能由 Krea 2 Turbo 和社区制作的编辑 LoRA 组合而成，属于非官方方式，效果可能不如专门的编辑模型稳定。

> **仅限非商业用途：** 编辑 LoRA 仅对个人和非商业用途免费，商业使用需要获得作者许可。请查看 [LoRA 许可证](https://huggingface.co/conradlocke/krea2-identity-edit/blob/main/LICENSE_V2.md)和 [Krea 2 Community License](https://huggingface.co/conradlocke/krea2-identity-edit/blob/main/LICENSE.pdf)。请勿用它制作真实人物的色情或欺骗性图像。

1. 选择**添加模型 → 下载模型 → Krea 2** 进行下载。如需自行放置文件，请在安装目录的 **Image** 文件夹中新建 **krea2** 文件夹（默认位置为 `%LOCALAPPDATA%\kuma-harness\Image\krea2`），放入以下五个文件，共约 11 GB。请勿更改文件名。

| 文件 | 大小 | 下载位置 |
|---|---|---|
| krea2_turbo-Q4_K_M.gguf | 7.0 GB | [vantagewithai/Krea-2-Turbo-GGUF](https://huggingface.co/vantagewithai/Krea-2-Turbo-GGUF/tree/main) |
| krea2_general_edit_v2_r64.safetensors | 0.4 GB | [conradlocke/krea2-identity-edit](https://huggingface.co/conradlocke/krea2-identity-edit/tree/main) |
| Qwen3VL-4B-Instruct-Q4_K_M.gguf | 2.3 GB | [Qwen/Qwen3-VL-4B-Instruct-GGUF](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct-GGUF/tree/main) |
| mmproj-Qwen3VL-4B-Instruct-F16.gguf | 0.8 GB | [Qwen/Qwen3-VL-4B-Instruct-GGUF](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct-GGUF/tree/main) |
| wan_2.1_vae.safetensors | 0.2 GB | [Comfy-Org/Wan_2.1_ComfyUI_repackaged](https://huggingface.co/Comfy-Org/Wan_2.1_ComfyUI_repackaged/tree/main/split_files/vae) |

2. 在应用中下载后会直接显示；自行放置文件时请重新启动应用。图像工作室的模型列表中会出现 **Krea 2**。如果缺少文件，**添加模型**窗口会显示文件名。
3. 若要生成图像，请描述画面并点击**生成**。需要出现在画面中的文字请加引号。例如：`小咖啡馆门前写着"KUMA CAFE"的黑板，清晨的阳光，照片`
4. 若要修改，请选择图像，然后说明要修改和保留的部分。例如：`给狐狸围上红色围巾，其余保持不变。`
5. 点击**修改**。结果保存为新文件。

使用中文或韩语时，请保持**提示词自动译成英文**开启。不翻译时，简单的韩语要求可以理解，但有些词会被误解。在测试中，更换背景和颜色、添加和移除物体、在牌子上添加英文文字均能正常完成。在 RTX 5070 12 GB 和 32 GB RAM 的电脑上，生成 1024 × 1024 的图像需要 22 秒，1536 × 1024 需要 29 秒。修改一张 1024 × 1024 的图像需要 54 到 72 秒，包含翻译时为 98 秒，并会占用几乎全部显存。请先关闭游戏等使用 GPU 的程序。宽和高都必须是 16 的倍数。

## 3. 文件权限与程序连接

打开对话输入框下方的**工具**后，模型可以使用您允许的文件操作和已连接的程序。

### 读取、修改和创建文件

![文件访问设置](docs/images/access-zh.png)

常规设置和工具权限需在各自窗口点击**保存设置**才会生效。放弃更改会保留原设置。启动模型和语言将在下次启动时生效。

在**工具与权限→ 文件访问**中，可将读取、修改和创建分别设为**允许**、**执行前询问**或**禁止**。默认允许读取，修改和创建前会询问。

- 文件工具只能在已打开的项目和您添加的文件夹中使用。
- 设为询问时，应用会先在对话中显示改动再执行。原文件备份到 Outputs，**撤销**可恢复最近一次修改。
- 没有删除文件的功能。Git 内部文件，以及看起来像 .env、密钥或凭据的文件始终禁止访问。

这些限制只适用于应用自带的文件工具。您另外添加的 MCP 服务器以您的用户权限运行，不受此限制。

### 在对话中生成图像

1. 打开**工具与权限→ 图像生成**，开启**启用**。默认关闭。点击**保存设置**。
2. 选择默认图像模型，开启输入框下方的**工具**，然后输入要求，例如“生成一张木桌上蓝色茶壶的图像”。
3. 确认提示词后点击**执行**。图像会显示在对话和图像工作室的结果列表中。之后可以继续要求修改，例如“把茶壶改成红色”。

生成图像时会卸载对话模型，完成后重新加载。在 RTX 5070 12 GB 上，每张约需 1～1.5 分钟。每条回复最多生成 4 张，对话中的修改使用 Krea 2。

### Blender 和其他程序（MCP）

需要支持工具调用的模型。目前已用 Strata Qwen4 测试。

#### Blender

1. 安装 [Blender](https://www.blender.org/download/)。
2. 选择**工具与权限→ 添加 Blender→ 保存设置→ 安装**。此步骤需要联网，会安装 [MCP for Blender](https://github.com/ahujasid/mcp-for-blender) 及其 Blender 插件。
3. 点击**打开 Blender**，检测到后点击**连接**。
4. 打开输入框下方的**工具**，然后提出“制作一把木椅模型”之类的请求。

模型要运行的代码会显示在对话中，点击**执行**后才会生效。点击**本次回答全部允许**后，在该回答结束前不再询问。配置了 Vision 的 Qwen4 可以查看 Blender 画面来检查结果。每次回答首次改动前，会在 Outputs 中保存场景副本，并保留最近 10 份。重要的工作请自行保存。

默认关闭遥测并开启安全模式。安全模式会阻止访问文件、互联网和其他程序的代码。它能降低风险，但无法完全消除，请检查代码。付费生成和在线素材工具默认关闭，可在工具列表中开启。

#### 其他 MCP 服务器

点击**添加服务器**，输入启动命令或粘贴 mcpServers JSON。仅支持在本机运行的 stdio 服务器。服务器以您的用户权限运行，请只添加可信的服务器。设置（包括环境变量）以明文保存在 Harness/mcp.json 中。连接前请点击**应用到列表 → 保存设置**。

## 4. 审查和修改代码

- 按 **Ctrl + O** 打开项目并搜索文件名。可用 Ctrl 或 Shift 选择多个文件。已选文件即使不匹配搜索词也会保留在列表中。列表最多显示 5,000 个文件，更大的项目请打开子文件夹。打开项目不会中断当前对话。
- 附件须为 UTF-8 或 CP949（EUC-KR）文本，总计不超过 400 KB。修改后保留原编码。模型的实际上下文可能更小。最近 8 轮对话和当前选择的文件会发送给模型。
- 打开**修改建议**可请求修改一个主文件，其他文件仅供参考。在**审查改动**中检查删除和新增的行。由于会替换整个文件，请确认长文件没有遗漏内容。
- 批准修改后，原文件会备份到 Outputs。如果仍在同一项目中且文件此后没有变化，可用**撤销**恢复。终端命令由您自行运行。
- 点击**停止**会保留已生成的内容，模型也会留在内存中。如果没有停止，再点击一次可关闭模型。停止或被截断的回答可用**继续**接着生成。
- 关闭应用时会保存未发送的文字，下次启动时恢复。附加的文件、图像和未应用的修改不会保存。
- 按 **Ctrl + N** 开始新对话。在**对话记录**中可打开、删除、恢复或永久删除以前的对话。侧边栏中的最近对话可用垃圾桶按钮直接删除，右键点击可置顶或重命名。重新打开对话后请再次选择附件。

## 5. 设置与性能分析

**设置**中可查看 RAM、显存和页面文件信息，并指定语言、启动模型和刷新间隔。首次启动时使用 Windows 的语言。若要更改，请选择 **Language · 언어 · 语言**，保存后按提示重新启动。已有的对话内容保持原样。应用不会更改 Windows 虚拟内存设置。

**概览**同时显示模型用量、每日趋势、模型对比、实时 CPU、GPU、RAM、显存和磁盘使用率。小窗口中可在**模型用量**查看完整表格。

点击**使用统计**或按 **Ctrl + Shift + U**。可按时间、模型筛选，切换图表指标，悬停查看数值，对比每日趋势和前五项模型或任务。点击表头排序。更新后完成的模型调用会记录在本机的 Harness/usage.sqlite3。工具对话可包含多次调用。输入词元含缓存复用，速度按生成时间加权平均。— 表示未测量。统计不保存提示词、回复、文件内容或图像。

**使用统计 → 性能分析**（或按 **Ctrl + Shift + M**）显示整台电脑最近 60 秒的 CPU、GPU、RAM 和显存使用情况，以及存储空间和磁盘速度。GPU 数据来自 NVIDIA NVML 的第一个设备，不支持的硬件可能没有数值。

## 可选：使用已有的 Strata 环境

如果在应用中下载了 Qwen4 模型，则无需进行此设置。如果您已经配置了 [Strata Terminal](https://github.com/Niko1221/Strata)，可在启动应用前将用户环境变量 **KUMA_STRATA_ROOT** 设为具有以下结构的运行时文件夹。默认位置是 %LOCALAPPDATA%\kuma-harness。指定其他位置后，所有引擎和 Outputs 都以该文件夹为准。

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

请先确认各模型能在 Strata 中运行，再将对应的 serve 配置 JSON 复制为上述名称。配置中的引擎、模型和分词器路径必须有效。请勿使用来源不明的配置。

- [Compact 和 Balanced](https://huggingface.co/strata-engine/Qwen4-35B-A3B-Strata) 是两个独立的包。有基准 balanced.json 和 PLE Q4 时，可以注册相同结构的 Qwen4-35B-A3B Compact、Balanced 和 Ultra 包。PLE Q4 文件请放在包所在文件夹或运行时根目录。
- [Heretic v3 UD-IQ4_XS](https://huggingface.co/OS-Software/Qwen4-35B-A3B-Uncensored-Heretic-v3-GGUF) 是另行发布的无审查模型。请在 Strata 中将其配置为自定义 GGUF，并把该配置用作 heretic.json。
- 256K 上下文需要足够的内存和兼容的模型。在一台电脑上能运行，不代表在所有电脑上都能运行。

### 配置 Strata Qwen4 Vision

对于 Compact 和 Balanced，请从 [Strata 模型页面](https://huggingface.co/strata-engine/Qwen4-35B-A3B-Strata/tree/main)下载 **Qwen4-35B-A3B-Vision.strata**，放入运行时根目录。需要处理图像时，应用会在 CPU 上运行 Vision，不会更改原配置。

Heretic v3 需要包含 --native 的配置、兼容的 strata-vision.exe 和 mmproj-Qwen4-35B-A3B-Vision.gguf。请将 Strata 引擎包中的 strata-vision.exe 放入运行时根目录，并在该目录中用以下命令转换 Vision 文件。已用 Strata Terminal 0.1.79 的转换工具测试。

~~~powershell
.\control\python\python.exe .\control\tools\qwen4_vision_strata_to_gguf.py --strata .\Qwen4-35B-A3B-Vision.strata --out .\mmproj-Qwen4-35B-A3B-Vision.gguf
~~~

可以在运行时根目录的 vision-options.json 中为各模型指定 ram_reserve_mib。例如 {"balanced":{"ram_reserve_mib":22000}} 只会更改使用 Vision 时的保留值，且要求 Balanced 配置中已有 --ram-reserve-mib。Heretic 的 --native 配置可用同样方式指定 vram_reserve_mib 和 prefill。请根据可用内存调整。

在 RTX 5070 12 GB 和 32 GB RAM 的电脑上，Compact 能回答关于一张纯色图像的问题，Balanced 和 Heretic v3 能回答关于两张的问题。尚未测试图像与 256K 长文本同时使用的情况。若要重现测试，请准备好配置并运行 python tests/test_vision.py Compact 或 python tests/test_vision.py Balanced pair。

## 更新、个人数据与卸载

更新时请关闭应用，然后运行新 ZIP 中的 Install.cmd。个人文件请另行备份。如果您也从源码运行本应用，单独安装可能会替换同名的桌面快捷方式。

- Harness 文件夹以明文保存对话（session.json、chats）、未发送的文字（session-draft.json）、模型路径（models.json）和日志。Outputs 保存图像、提示词和文件备份。分享前请检查内容。
- 模型服务器使用 127.0.0.1:8080，同一台电脑上的其他程序也可以访问。
- 卸载时请先关闭应用，保存需要的结果、备份和模型，再删除安装文件夹和快捷方式。语言、启动模型和刷新间隔可能会留在用户设置中。

## 疑难解答

| 问题 | 检查内容 |
|---|---|
| 安装时下载失败 | 检查网络连接并重新运行 Install.cmd。已校验的文件会重复使用。 |
| 应用无法启动或缺少 DLL | 安装 [Microsoft Visual C++ 运行时 x64](https://aka.ms/vs/17/release/vc_redist.x64.exe) 并更新显卡驱动。 |
| 模型加载失败 | 点击状态栏的**打开日志**，或查看 Harness/model.log 或 image.log。内存不足时请降低上下文或分辨率。Strata Balanced 需要较多空闲 RAM，请关闭其他程序后重试。 |
| 8080 端口被占用 | 关闭其他模型服务器后重试。 |
| 找不到已注册的模型 | 检查文件是否被移动，并重新注册。 |

## 开发者

文件夹结构如下。

| | |
|---|---|
| `studio.py` | 应用窗口和入口 |
| `src/` | 其他模块、译文和 Krea 2 编辑脚本 |
| `tests/` | 测试。`run_all.py` 会运行所有不需要模型的测试 |
| `setup/` | 安装脚本及其下载清单 |
| `docs/` | 说明文档的图像 |

可在 Windows x64 和 Python 3.14 上从源码运行。默认运行时是仓库的上一级文件夹。若要复用已安装的引擎，请设置 KUMA_STRATA_ROOT。

~~~powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:KUMA_STRATA_ROOT = "$env:LOCALAPPDATA\kuma-harness"
.\.venv\Scripts\python.exe studio.py
~~~

tests/test_monitor.py 会读取真实的 Windows 性能数据。tests/test_library.py 接收模型文件路径并进行真实推理。tests/verify_ui.py 和 tests/test_workspace.py 检查界面和文件修改流程。源码中的界面文字为韩语，英语和中文译文在 src/translations.json 中，tests/test_lang.py 会检查是否有遗漏。

## 许可证与版权

kuma-harness 以 [MIT 许可证](LICENSE)发布。Copyright (c) 2026 ggk1035。只要保留版权声明和许可声明，即可使用、修改和分发，包括商业用途。本软件不提供任何保证。

该许可证仅适用于本仓库中的文件。

- **第三方软件：** PySide6（LGPL-3.0）、llama.cpp（MIT）、stable-diffusion.cpp（MIT）、MCP for Blender（GPL-3.0-or-later）等组件不包含在本仓库中，而是从各自的发布者处下载，并遵循各自的许可证。完整列表见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
- **模型：** 不包含模型权重。每个模型都有各自的条款，可能限制商业使用或再分发，请先查看其发布页面。
- **输入和结果：** 请只使用您有权使用的图像、代码和文档。生成结果可能有错误，也可能与现有作品、商标或真实人物相似。公开或销售前请自行检查。

Blender、NVIDIA、Python、Qt、Qwen、Stability AI、Strata、Windows 等名称是其各自所有者的商标。kuma-harness 是独立项目，与上述各方没有关联，也未获得其认可。
