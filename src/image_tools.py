"""Image making for the chat model, as a built-in tool the user can turn off."""

import base64
import json
import re
import secrets
import shutil
import time
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage

from file_tools import tool
from lang import tr
from library import KREA, builtin
from mcp_tools import ToolError
from recolor import COLORS, recolor
from vision import read_image

ANY = "*"  # The chat model picks the image model.
LIMIT = 4  # Images per reply, so a model that keeps retrying has to stop.
SHAPES = {
    "square": (1024, 1024),
    "landscape": (1216, 832),
    "portrait": (832, 1216),
}
TURBO = {"square": (768, 768), "landscape": (896, 640), "portrait": (640, 896)}


# How much of the old picture a tag-based model may repaint.
# Below about 0.9 the old colors stay, whatever the prompt says.
CHANGES = {"small": 0.5, "medium": 0.75, "large": 0.92}
UPSCALERS = {
    "photo": "RealESRGAN_x4plus.pth",
    "anime": "RealESRGAN_x4plus_anime_6B.pth",
}
RECOLORED = 0.4  # Enough to blend in a color that is already in place.


def supports_edit(entry):
    if not entry or entry.get("turbo"):
        return False
    if not entry.get("krea") or not entry.get("id"):
        return True
    return any(
        re.search(r"(?:krea[\s_.-]*2?[\s_.-]*)?noct(?=$|[\s_.-]|v?\d)", name, re.I)
        for name in (Path(entry.get("path", "")).stem, entry.get("name", ""))
    )


def image_request(prompt, has_source):
    """Recognize direct drawing requests, leaving questions and code tasks alone."""
    text = prompt.lower().strip()
    if re.search(
        r"코드|함수|스크립트|버튼|설정|프롬프트|방법|어떻게|가능해|왜 |(?:하|들|리|꾸|주|보|우)지\s*마|말고\s*설명|설명해|예시|오류|버그|거짓말|안\s*되|파일명|문서|파일을|영어로|한국어로|문장|프로젝트|프로그램|폴더|그래프|도구|번역|python|javascript"
        r"|\b(?:code|how|why|prompt|script|don't|do not|folder|directory|filename|file|document|explain|translate)\b|怎么|代码|提示词",
        text,
    ):
        return None
    if re.search(r"워크플로|\bworkflow\b|工作流", text) and re.search(
        r"만들어|그려|실행|돌려|적용|생성\s*해|(?:으로|로)\s*(?:해|부탁)|\b(?:run|use|apply|make)\b|运行|执行|生成",
        text,
    ):
        return "run_workflow"
    picture = re.search(
        r"이미지|그림|사진|일러스트|짤|\.png\b|\b(?:photo|image|picture|illustration)\b|图片|图像|照片",
        text,
    )
    follow_up = re.search(
        r"색|옷|머리|스타일|얼굴|포즈|구도|조명|채도|인물|저거|이거|이걸|위에|방금|다시|첨부|원본|배경|(?:으로|로)\s*바꿔"
        r"|\b(?:color|colour|it|this|that|shirt|hair|sky|pose|background)\b|颜色|这张",
        text,
    )
    short_edit = re.fullmatch(
        r"(?:좀\s*)?(?:수정|편집|보정|변경)\s*(?:해\s*(?:줘|주세요))?[.! ]*", text
    )
    if picture or (has_source and (follow_up or short_edit)):
        if re.search(
            r"바꿔|바꾸어|고쳐|지워|없애|빼줘|넣어\s*줘|다시\s*그려|입혀|(?:크게|작게|밝게|어둡게)\s*해"
            r"|(?:편집|수정|변경|교체|제거|추가|변환|보정|조정)(?:\s*해|\s*좀|하자|$)"
            r"|\b(?:edit|change|replace|remove|recolor|redraw|modify)\b|修改|换成|改成|去掉",
            text,
        ):
            return "edit_image"
    if re.search(
        r"그려\s*(?:줘|주세요|봐)|^(?:please )?(?:draw|paint) |画一", text
    ) or (
        picture
        and re.search(r"만들어|생성\s*해|그려|\b(?:make|generate|create)\b|生成", text)
    ):
        return "generate_image"
    return None


def unverified_image_reply(text, steps):
    """Check each sentence so saving a script is not mistaken for saving a picture."""
    if any(step.get("pictures") for step in steps):
        return False
    for sentence in re.split(r"(?<=[.!?。！？])\s+|\n+", text):
        if _image_claim(sentence):
            return True
    return False


def _image_claim(text):
    if (
        re.search(r"(?:스크립트|프로그램|[\w.-]+\.py)(?:을|를)?\s*(?:작성|생성|수정|저장|만들)", text)
        or "코드" in text
        or "프롬프트" in text
    ):
        return False
    if not re.search(
        r"이미지|그림|사진|일러스트|\b(?:photo|image|picture|illustration)\b|图片|图像|照片",
        text,
        re.I,
    ):
        return False
    return bool(
        re.search(
            r"(?:수정|생성|변경|편집|완성|저장)(?:을\s*)?(?:했|됐|되었|하였|완료)|만들었|그렸|그려봤|바꿨|바꿔봤"
            r"|\b(?:i(?:'ve| have)? (?:generated|edited|created|made|saved)|here(?:'s| is) (?:your|the) (?:edited|generated)|(?:image|picture) (?:has been |is )?(?:created|edited|saved|ready))\b"
            r"|已(?:经)?(?:生成|修改|保存|完成)",
            text,
            re.I,
        )
    )


def edit_sources(history, attached):
    if attached:
        return [
            "attached" if not i else f"attached {i + 1}" for i in range(len(attached))
        ]
    return [
        Path(p).name
        for msg in history[-40:]
        for step in msg.get("steps") or []
        for p in step.get("pictures", [])
        if Path(p).is_file()
    ][-8:]


FLOW_MODES = ("off", "ask", "allow")


class ImageServer:
    """Looks like an MCP server to the app. The window does the GPU work."""

    error = ""

    def __init__(self, app, out, catalog, files, draw, usage=None):
        self.path = app / "image-tools.json"
        self.out = out
        self.catalog = catalog
        self.files = files
        self.usage = usage
        self.draw = draw  # draw(entry, prompt, size, seed, negative, source, out, cancel, strength)
        self.spec = {"id": "images", "name": "Images", "enabled": False}
        self.confirm = True
        self.workflows = "off"  # Saved workflows from chat: off, ask or allow.
        self.model = ""
        self.attached = ()
        self.window = None
        self.left = LIMIT
        self.made = []
        try:
            saved = json.loads(self.path.read_text("utf-8-sig"))
            self.spec["enabled"] = saved.get("enabled") is True
            self.confirm = saved.get("confirm") is not False
            if saved.get("workflows") in FLOW_MODES:
                self.workflows = saved["workflows"]
            self.model = str(saved.get("model", ""))
        except (OSError, ValueError, AttributeError):
            pass

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(
                {
                    "enabled": self.spec["enabled"],
                    "confirm": self.confirm,
                    "workflows": self.workflows,
                    "model": self.model,
                },
                ensure_ascii=False,
            ),
            "utf8",
        )
        tmp.replace(self.path)

    def entries(self):
        """Installed image models by name."""
        found = {
            name: builtin(name, path)
            for name, path in list(self.catalog.images.items())
        }
        found.update(
            (e["name"], e)
            for e in list(self.catalog.items.values())
            if e["kind"] == "image"
        )
        return found

    def default(self):
        names = list(self.entries())
        if self.model in names:
            return self.model
        return KREA if KREA in names else names[0] if names else ""

    def editor(self):
        """Use the selected editor, falling back to Krea 2 when necessary."""
        entries = self.entries()
        entry = entries.get(self.default(), {})
        if supports_edit(entry):
            return entry
        return entries.get(KREA)

    def choices(self):
        """Models the chat model may use: the one in Settings, unless it may pick."""
        entries = self.entries()
        if self.model == ANY:
            return entries
        return {n: e for n, e in entries.items() if n == self.default()}

    def flows(self):
        """Saved workflows that can run now, by name."""
        from workflows import films, needs_upscaler, only_pictures, problem

        w = self.window
        return {
            f["name"]: f
            for f in (list(w.workflows.items) if w else ())
            if not films(f) and only_pictures(f)  # Videos take too long for one reply.
            and not problem(w, f, "x")
            and not (
                needs_upscaler(f)
                and not all(
                    (w.extras.upscalers / x).is_file() for x in UPSCALERS.values()
                )
            )
        }

    @property
    def tools(self):
        entries = self.entries()
        if not entries:
            return []
        found = [
            tool(
                "generate_image",
                "draw",
                "Make new images from a description. Returns the file names.",
                ["prompt"],
                prompt=("string", "What to draw, in English"),
                model=("string", f"Image model. Default: {self.default()}"),
                shape=("string", "Image shape. Default: square"),
                count=("integer", f"How many variations, 1 to {LIMIT}. Default: 1"),
                negative=("string", "What to avoid. Only for tag-based models."),
            )
        ]
        fields = found[0]["inputSchema"]["properties"]
        if self.model == ANY:
            fields["model"]["enum"] = list(entries)
        else:
            del fields["model"]
        fields["shape"]["enum"] = list(SHAPES)
        editor = self.editor()
        if editor:
            image = (
                "string",
                "File name returned by an image tool, or 'attached' for the picture the user attached",
            )
            if editor.get("krea"):
                found.append(
                    tool(
                        "edit_image",
                        "redraw",
                        "Change an existing image by instruction and save it as a new file.",
                        ["image", "instruction"],
                        image=image,
                        instruction=(
                            "string",
                            "What to change, in English. Say what must stay the same. Put text to write in quotes.",
                        ),
                    )
                )
            else:
                found.append(
                    tool(
                        "edit_image",
                        "redraw",
                        "Redraw an existing image with changes and save it as a new file. "
                        "The model sees the old picture but does not follow commands.",
                        ["image", "prompt"],
                        image=image,
                        prompt=(
                            "string",
                            "The whole finished picture in English tags, not a command. "
                            "Repeat the earlier prompt with the change worked in.",
                        ),
                        change=(
                            "string",
                            "How far to move from the old picture. small: light and detail. "
                            "medium: style, weather, patterns. "
                            "large: different clothes, objects or pose. Default: medium",
                        ),
                        old_color=(
                            "string",
                            "To give something a new color, the color it has now. "
                            "Shapes and background stay. Use it with new_color, without change.",
                        ),
                        new_color=("string", "The color it should get"),
                        negative=(
                            "string",
                            "What to avoid, always including the old look: "
                            "'blue teapot, blue' when the teapot becomes red",
                        ),
                    )
                )
                fields = found[-1]["inputSchema"]["properties"]
                fields["change"]["enum"] = list(CHANGES)
                fields["old_color"]["enum"] = fields["new_color"]["enum"] = COLORS
        flows = self.flows() if self.workflows != "off" else {}
        if flows:
            from workflows import asks, draws, takes_picture

            about = "; ".join(
                f"{n}: {', then '.join(s['type'] for s in draws(f))}"
                + (" (needs prompt)" if asks(f) else "")
                + (" (needs image)" if takes_picture(f) else "")
                for n, f in flows.items()
            )
            found.append(
                tool(
                    "run_workflow",
                    "draw",
                    "Run a workflow the user saved, only when they ask for it. "
                    "It does its steps by itself and returns the finished pictures. " + about,
                    ["workflow"],
                    workflow=("string", "Name of the workflow"),
                    prompt=("string", "What to draw, in English"),
                    image=(
                        "string",
                        "Only for workflows that need an image: file name returned by "
                        "an image tool, or 'attached' for the picture the user attached",
                    ),
                )
            )
            found[-1]["inputSchema"]["properties"]["workflow"]["enum"] = list(flows)
        if self.files.roots() and self.files.policy["create"] != "off":
            found.append(
                tool(
                    "save_image",
                    "create",
                    "Copy a finished image into the user's project so that files can use it.",
                    ["image", "path"],
                    image=("string", "File name returned by an image tool"),
                    path=("string", "New .png path, relative to the project"),
                )
            )
        return found

    @property
    def instructions(self):
        entries = self.choices()
        tags = [n for n, e in entries.items() if not e.get("krea")]
        text = (
            "Use the image tools only when the user wants a picture or a change to one. "
            "An image exists or changes only after a tool call in this reply succeeds, "
            "so never say it is done without calling the tool. Each call takes a minute or more, "
            f"and at most {LIMIT} images can be made per reply, so ask for variations in one call. "
            "Write prompts in English."
        )
        if len(tags) < len(entries):
            text += (
                " Krea models want full sentences: subject, place, light, style. "
                "Put any text to show in the image in double quotes."
            )
        if tags:
            text += f" These models want short comma-separated tags instead: {', '.join(tags)}."
        return (
            text
            + " The app shows finished images to the user; do not repeat file paths."
        )

    def alive(self):
        return bool(self.spec["enabled"] and self.entries())

    def start(self, cancel=None):
        self.left = LIMIT
        self.made = []

    def stop(self):
        pass

    def asks(self, item):
        if item.get("name") == "run_workflow":  # Its own setting, apart from single images.
            return self.workflows != "allow"
        if item["action"] == "create":
            return self.files.policy["create"] != "allow"
        return self.confirm

    def find(self, name):
        """Resolve a picture. Only finished images and attachments are reachable."""
        name = str(name or "").strip()
        if name.lower().startswith("attached"):
            if not self.attached:
                raise ToolError("The user did not attach a picture to this message.")
            number = name[8:].strip(" #")
            at = int(number) - 1 if number.isdigit() else 0
            if not 0 <= at < len(self.attached):
                raise ToolError("There is no attached picture with that number.")
            return None, self.attached[at]
        p = self.out / Path(name.replace("\\", "/")).name
        if p.suffix.lower() != ".png" or not p.is_file() or p.is_symlink():
            raise ToolError("Image not found. Use a file name returned by a tool.")
        return p, None

    def read(self, name, a):
        """Check a request and fill in the defaults."""
        if name == "save_image":
            source, _ = self.find(a.get("image"))
            if not source:
                raise ToolError("Only images made by a tool can be saved.")
            target, _ = self.files.locate(a.get("path"), write=True)
            if target.suffix.lower() != ".png":
                raise ToolError("The path must end in .png.")
            if target.exists():
                raise ToolError("The file already exists. Choose another name.")
            return dict(source=source, target=target)
        prompt = a.get("prompt")
        if name == "run_workflow":
            return self.read_flow(a)
        if name == "edit_image":  # Either name will do; models mix them up.
            prompt = a.get("instruction") or prompt
        prompt = str(prompt or "")
        if not prompt.strip():
            raise ToolError("Describe the image.")
        entries = self.entries()
        if name == "edit_image":
            source, raw = self.find(a.get("image"))
            change = str(a.get("change") or "medium")
            if change not in CHANGES:
                raise ToolError("change must be small, medium or large.")
            editor = self.editor()
            colors = [str(a.get(k) or "").lower() for k in ("old_color", "new_color")]
            if editor.get("krea") or not any(colors):
                colors = []
            elif not all(c in COLORS for c in colors) or colors[0] == colors[1]:
                raise ToolError(
                    "Give two different colors as old_color and new_color: "
                    + ", ".join(COLORS)
                )
            return dict(
                entry=editor,
                colors=colors,
                prompt=prompt.strip(),
                source=source,
                raw=raw,
                count=1,
                negative=str(a.get("negative") or ""),
                strength=RECOLORED if colors else CHANGES[change],
            )
        model = self.default()
        if self.model == ANY:
            model = str(a.get("model") or "") or model
        if model not in entries:
            raise ToolError("Unknown model. Choose one of: " + ", ".join(entries))
        entry = entries[model]
        shape = str(a.get("shape") or "square")
        if shape not in SHAPES:
            raise ToolError("shape must be square, landscape or portrait.")
        try:
            count = int(a.get("count") or 1)
        except (TypeError, ValueError) as e:
            raise ToolError("count must be a number.") from e
        return dict(
            entry=entry,
            prompt=prompt.strip(),
            size=(TURBO if entry.get("turbo") else SHAPES)[shape],
            count=max(1, min(LIMIT, count)),
            negative=str(a.get("negative") or ""),
        )

    def read_flow(self, a):
        from workflows import cost, problem, takes_picture

        flows, name = self.flows(), str(a.get("workflow") or "")
        if name not in flows:
            raise ToolError("Unknown workflow. Choose one of: " + ", ".join(flows))
        flow, prompt = flows[name], str(a.get("prompt") or "").strip()
        source = raw = None
        if takes_picture(flow):
            wanted = a.get("image") or ("attached" if self.attached else "")
            if not wanted:
                raise ToolError("This workflow needs a picture. Give its name as image.")
            source, raw = self.find(wanted)
        if problem(self.window, flow, prompt):
            raise ToolError("Describe the image in prompt.")
        return dict(flow=flow, prompt=prompt, source=source, raw=raw, count=cost(flow))

    def preview(self, item, arguments):
        job = self.read(item["name"], arguments)
        if item["name"] == "run_workflow":
            from workflows import draws, titles

            names = titles()
            text = f"{job['flow']['name']}\n{'  →  '.join(names[n['type']] for n in draws(job['flow']))}"
            return text + (f"\n\n{job['prompt']}" if job["prompt"] else "")
        if item["name"] == "save_image":
            return tr("새 파일: {0}\n\n{1}", job["target"], job["source"].name)
        if item["name"] == "edit_image":
            name = job["source"].name if job["source"] else tr("첨부한 이미지")
            return f"{job['entry']['name']}  ·  {name}\n\n{job['prompt']}"
        head = "{}  ·  {} × {}  ·  ".format(job["entry"]["name"], *job["size"])
        text = head + tr("{0}장", job["count"]) + "\n\n" + job["prompt"]
        if job["negative"]:
            text += "\n\n" + tr("제외할 요소") + ": " + job["negative"]
        return text

    def call(self, name, arguments, cancel=None):
        self.made = []
        if not self.spec["enabled"] or name not in [t["name"] for t in self.tools]:
            raise ToolError("This action is turned off.")
        job = self.read(name, arguments)
        if name == "save_image":
            try:
                job["target"].parent.mkdir(parents=True, exist_ok=True)
                with job["source"].open("rb") as a, job["target"].open("xb") as b:
                    shutil.copyfileobj(a, b)
            except OSError as e:
                raise ToolError(f"File error: {e.strerror or e}") from e
            return f"Saved: {job['target']}", [], True
        if self.left < 1:
            raise ToolError(
                f"The limit of {LIMIT} images per reply is reached. Tell the user what you have so far."
            )
        if name == "run_workflow":
            from workflows import run

            if job["count"] > self.left:
                raise ToolError(
                    f"This workflow makes {job['count']} images, but only {self.left} are left in this reply."
                )
            self.left -= job["count"]
            w = self.window
            sees, w.swapped = w.has_vision, True  # The chat model is loaded again after.
            w.translateKey = w.active or w.translateKey
            try:
                made = run(self.window, job["flow"], job["prompt"], job["source"], job["raw"])
            except InterruptedError:
                raise
            except (RuntimeError, ValueError, OSError) as e:
                raise ToolError(str(e)) from e
            finally:
                w.has_vision = sees
            self.made = made
            return (
                f"Made: {', '.join(p.name for p in made)}\nImages left in this reply: {self.left}",
                [self.small(p) for p in made],
                True,
            )
        source = original = None
        if name == "edit_image":
            source, job["size"] = self.reference(job)
            original = source.copy()
            if job["colors"]:
                source, share = recolor(source, *job["colors"])
                if share < 0.003:
                    raise ToolError(
                        f"The picture has almost no {job['colors'][0]}. "
                        "Choose another old_color, or leave both out and use change."
                    )
        for _ in range(min(job["count"], self.left)):
            seed = secrets.randbelow(2147483647)
            out = self.out / f"{time.strftime('%Y%m%d-%H%M%S')}-{seed}.png"
            if out.exists():
                raise ToolError("Output file already exists.")
            self.left -= 1
            started = self.draw(
                job["entry"], job["prompt"], [str(x) for x in job["size"]], seed,
                job.get("negative", ""), source, out, cancel, job.get("strength", 0),
            )  # fmt: skip
            result = QImage(str(out))
            if result.isNull():
                raise ToolError(tr("결과 이미지가 없거나 읽을 수 없습니다."))
            if (
                original is not None
                and result.size() == original.size()
                and (
                    result.convertToFormat(QImage.Format_RGBA8888)
                    == original.convertToFormat(QImage.Format_RGBA8888)
                )
            ):
                raise ToolError(
                    tr("결과가 원본과 동일합니다. 수정 강도나 지시를 바꿔 보세요.")
                )
            self.describe(job, out, seed)
            self.made.append(out)
            if self.usage is not None and started is not None:
                self.usage.image(job["entry"]["name"], started, source is not None)
        names = ", ".join(p.name for p in self.made)
        return (
            f"Made: {names}\nImages left in this reply: {self.left}",
            [self.small(p) for p in self.made],
            True,
        )

    def reference(self, job):
        """Return the picture to edit at a size the model can work with."""
        img = (
            QImage(str(job["source"])) if job["source"] else QImage.fromData(job["raw"])
        )
        if img.isNull():
            raise ToolError("The image could not be read.")
        scale = min(1, (1024 * 1024 / (img.width() * img.height())) ** 0.5)
        w, h = (
            max(256, min(1536, round(x * scale / 16) * 16))
            for x in (img.width(), img.height())
        )
        img = img.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        img = img.copy((img.width() - w) // 2, (img.height() - h) // 2, w, h)
        return img, (w, h)

    def describe(self, job, out, seed):
        """Write the same notes as Image Studio, so Results can reuse them."""
        entry = job["entry"]
        anime = not entry.get("turbo") and not entry.get("krea")
        size = [str(x) for x in job["size"]]
        negative = job.get("negative", "") if anime else ""
        negative = " ".join(negative.split())
        out.with_suffix(".txt").write_text(
            f"{job['prompt']}\nSeed {seed}\n{size}\nAnime={anime}\nNegative={negative}",
            "utf8",
        )
        out.with_suffix(".model").write_text(entry["name"], "utf8")
        if "source" in job:
            out.with_suffix(".edit").write_text(
                json.dumps(
                    {"source": str(job["source"] or ""), "strength": job["strength"]},
                    ensure_ascii=False,
                ),
                "utf8",
            )

    @staticmethod
    def small(p):
        """A copy the chat model can look at without filling its context."""
        buffer = QBuffer()
        buffer.open(QIODevice.WriteOnly)
        read_image(p, 768).save(buffer, "PNG")
        return "image/png", base64.b64encode(bytes(buffer.data())).decode("ascii")
