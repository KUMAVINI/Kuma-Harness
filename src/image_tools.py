"""Image making for the chat model, as a built-in tool the user can turn off."""

import base64
import json
import secrets
import shutil
import time
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage

from file_tools import tool
from lang import tr
from library import KREA
from mcp_tools import ToolError
from vision import read_image

LIMIT = 4  # Images per reply, so a model that keeps retrying has to stop.
SHAPES = {
    "square": (1024, 1024),
    "landscape": (1216, 832),
    "portrait": (832, 1216),
}
TURBO = {"square": (768, 768), "landscape": (896, 640), "portrait": (640, 896)}


class ImageServer:
    """Looks like an MCP server to the app. The window does the GPU work."""

    error = ""

    def __init__(self, app, out, catalog, files, draw):
        self.path = app / "image-tools.json"
        self.out = out
        self.catalog = catalog
        self.files = files
        self.draw = (
            draw  # draw(entry, prompt, size, seed, negative, source, out, cancel)
        )
        self.spec = {"id": "images", "name": "Images", "enabled": False}
        self.confirm = True
        self.model = ""
        self.attached = ()
        self.left = LIMIT
        self.made = []
        try:
            saved = json.loads(self.path.read_text("utf-8-sig"))
            self.spec["enabled"] = saved.get("enabled") is True
            self.confirm = saved.get("confirm") is not False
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
            name: dict(
                path=path, name=name, turbo=name == "SDXL Turbo", krea=name == KREA
            )
            for name, path in self.catalog.images.items()
        }
        found.update(
            (e["name"], e) for e in self.catalog.items.values() if e["kind"] == "image"
        )
        return found

    def default(self):
        names = list(self.entries())
        if self.model in names:
            return self.model
        return KREA if KREA in names else names[0] if names else ""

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
        fields["model"]["enum"] = list(entries)
        fields["shape"]["enum"] = list(SHAPES)
        if KREA in entries:
            found.append(
                tool(
                    "edit_image",
                    "redraw",
                    "Change an existing image by instruction and save it as a new file.",
                    ["image", "instruction"],
                    image=(
                        "string",
                        "File name returned by an image tool, or 'attached' for the picture the user attached",
                    ),
                    instruction=(
                        "string",
                        "What to change, in English. Say what must stay the same. Put text to write in quotes.",
                    ),
                )
            )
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
        entries = self.entries()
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
        prompt = str(a.get("instruction" if name == "edit_image" else "prompt") or "")
        if not prompt.strip():
            raise ToolError("Describe the image.")
        entries = self.entries()
        if name == "edit_image":
            source, raw = self.find(a.get("image"))
            return dict(
                entry=entries[KREA],
                prompt=prompt.strip(),
                source=source,
                raw=raw,
                count=1,
            )
        model = str(a.get("model") or "") or self.default()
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

    def preview(self, item, arguments):
        job = self.read(item["name"], arguments)
        if item["name"] == "save_image":
            return tr("새 파일: {0}\n\n{1}", job["target"], job["source"].name)
        if item["name"] == "edit_image":
            name = job["source"].name if job["source"] else tr("첨부한 이미지")
            return f"{KREA}  ·  {name}\n\n{job['prompt']}"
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
        source = None
        if name == "edit_image":
            source, job["size"] = self.reference(job)
        for _ in range(min(job["count"], self.left)):
            seed = secrets.randbelow(2147483647)
            out = self.out / f"{time.strftime('%Y%m%d-%H%M%S')}-{seed}.png"
            self.left -= 1
            self.draw(
                job["entry"], job["prompt"], [str(x) for x in job["size"]], seed,
                job.get("negative", ""), source, out, cancel,
            )  # fmt: skip
            self.describe(job, out, seed)
            self.made.append(out)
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
                    {"source": str(job["source"] or ""), "strength": 0.55},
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
