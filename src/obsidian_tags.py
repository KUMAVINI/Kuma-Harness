"""Read a local Obsidian vault without running plugins or fetching remote media."""

import json
import re
from itertools import zip_longest
from pathlib import Path
from urllib.parse import unquote

EMBED = re.compile(r"!\[\[([^\]]+)\]\]|!\[[^\]]*\]\(([^)]+)\)")
KOREAN = re.compile("[가-힣ㄱ-ㅎㅏ-ㅣ]")
RULE = re.compile(r"[-|:\s]{3,}")
IMAGE_TYPES = {".png", ".webp", ".jpg", ".jpeg", ".gif", ".bmp"}


def extract(text):
    """Return each table column or plain tag pair with its heading."""
    heading = ""
    table = []
    plain = []

    def flush():
        if table:
            for column in zip_longest(*table, fillvalue=""):
                raw = "\n".join(c.strip() for c in column if c.strip())
                if raw:
                    yield heading, raw
            table.clear()
        if plain:
            yield from pairs(plain, heading)
            plain.clear()

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#") or RULE.fullmatch(line):
            if not line.startswith("|"):
                yield from flush()
                if line.startswith("#"):
                    heading = line.lstrip("# ").strip()
            continue
        if line.startswith("|") and line.endswith("|"):
            if plain or EMBED.search(line):
                yield from flush()
            table.append(
                [
                    c.replace(r"\|", "|")
                    for c in re.split(
                        r"(?<!\\)\|",
                        re.sub(
                            r"!\[\[[^\]]+\]\]",
                            lambda m: m[0].replace("|", r"\|"),
                            line[1:-1],
                        ),
                    )
                ]
            )
        else:
            if table:
                yield from flush()
            plain.append(line)
    yield from flush()


def pairs(lines, heading):
    # Some lists have Korean first, others put the explanation below the tag.
    first = next((s for s in lines if not EMBED.search(s)), "")
    label_first = bool(KOREAN.search(first))
    i = 0
    while i < len(lines):
        chunk = [lines[i]]
        i += 1
        if i < len(lines) and EMBED.search(lines[i]):
            chunk.append(lines[i])
            i += 1
        if (
            i < len(lines)
            and not EMBED.search(lines[i])
            and (
                EMBED.search(chunk[-1])
                or (
                    bool(KOREAN.search(chunk[0])) == label_first
                    and bool(KOREAN.search(lines[i])) != label_first
                )
            )
        ):
            chunk.append(lines[i])
            i += 1
        yield heading, "\n".join(chunk)


def describe(raw):
    text = EMBED.sub("", raw)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = text.replace("**", "").strip()
    labels = []
    prompts = []
    for line in text.splitlines():
        line = line.strip()
        if not line or RULE.fullmatch(line):
            continue
        if line.startswith("||") and not line.endswith("||"):
            line = line.lstrip("|")
        if KOREAN.search(line):
            labels.append(line)
            # A tag followed by a Korean explanation on the same line.
            m = re.match(r"^([A-Za-z0-9_:;!><() -]+?)\s+[\uac00-\ud7a3]", line)
            if m and len(text.splitlines()) == 1:
                prompts.append(m[1].strip())
        elif not re.fullmatch(r"\d+[.)]?", line):
            prompts.append(line)
    if not prompts and labels:
        first = labels[0]
        clean = re.sub(r"^\[[^\]]*[가-힣][^\]]*\]\s*", "", first)
        clean = re.split(r"\s*\([가-힣]|\s{2,}(?=\S)", clean)[0].strip()
        if clean and not KOREAN.search(clean) and clean != first:
            prompts.append(clean)
    return " · ".join(labels), "\n".join(prompts), text


def read_vault(root, initial):
    root = Path(root).resolve(strict=True)
    notes = []
    assets = {}
    names = {}
    for file in sorted(root.rglob("*")):
        if file.suffix.lower() not in IMAGE_TYPES | {".md"}:
            continue
        if not file.is_file() or not file.resolve().is_relative_to(root):
            continue
        rel = file.relative_to(root)
        if any(part.startswith(".") for part in rel.parts):
            continue
        if file.suffix.lower() == ".md":
            notes.append(file)
        else:
            assets[rel.as_posix().casefold()] = file
            names.setdefault(file.name.casefold(), []).append(file)

    def locate(note, name):
        target = (
            unquote(name.split("|")[0].split("#")[0].strip().strip("<>"))
            .replace("\\", "/")
            .casefold()
        )
        for key in ((note.parent.relative_to(root) / target).as_posix(), target):
            if key.casefold() in assets:
                return assets[key.casefold()]
        matches = names.get(target.split("/")[-1], [])
        return matches[0] if len(matches) == 1 else None

    rows = []
    used = set()
    missing = []

    def add(note, category, section, heading, raw, img):
        label, prompt, original = describe(raw)
        title = label or prompt or (img.stem if img else note.stem)
        title = " ".join(title.split())
        if len(title) > 64:
            title = title[:61] + "…"
        words = (
            " ".join((original, category, section, heading, img.name if img else ""))
            .lower()
            .replace("_", " ")
        )
        rows.append(
            {
                "file": note,
                "si": 0,
                "ri": len(rows),
                "book": root.name,
                "category": category,
                "section": section,
                "tag": title,
                "desc": prompt,
                "desc2": "",
                "img": img or "",
                "initial": initial(title),
                "words": words,
                "readonly": True,
                "obsidian": True,
                "heading": heading,
                "original": original,
            }
        )

    for note in notes:
        parts = note.relative_to(root).parts[:-1]
        category = (
            re.sub(r"-\d{8}T\d{6}Z-\d+-\d+$", "", parts[0]) if parts else "기타 노트"
        )
        section = " / ".join((*[x for x in parts[1:] if x != category], note.stem))
        for heading, raw in extract(note.read_text("utf-8-sig")):
            images = []
            for match in EMBED.finditer(raw):
                name = match[1] or match[2]
                img = locate(note, name)
                if img:
                    used.add(img)
                    images.append(img)
                else:
                    missing.append(name)
            for img in images or [None]:
                add(note, category, section, heading, raw, img)
    for img in assets.values():
        if img not in used:
            add(img, "미연결 이미지", img.parent.name, "", "", img)
    return {
        "name": root.name,
        "path": root,
        "rows": rows,
        "readonly": True,
        "missing": missing,
    }


def to_book(root, initial, image):
    """The vault as a tag file of this app. image(path) gives a small picture.
    Prompts go in whole (literal), since many hold commas inside brackets."""
    book = read_vault(root, initial)
    data = {"title": book["name"], "categories": [], "sections": [], "source": "obsidian"}
    where = {}
    for r in book["rows"]:
        key = (r["category"], r["section"])
        if key not in where:
            if r["category"] not in data["categories"]:
                data["categories"].append(r["category"])
            where[key] = len(data["sections"])
            data["sections"].append({"name": r["section"], "category": r["category"], "rows": []})
        try:
            img = image(r["img"]) if r["img"] else ""
        except ValueError:
            img = ""
        row = {"tag": r["tag"], "desc": r["desc"], "desc2": "", "img": img, "isSplit": False, "literal": True}
        if r["heading"]:
            row["heading"] = r["heading"]
        if r["original"]:
            row["note"] = r["original"]
        data["sections"][where[key]]["rows"].append(row)
    return data, book["missing"]


def extend(folder, found, problems, initial):
    config = Path(folder).parent.parent / "data" / "obsidian-tags.json"
    if not config.is_file():
        return
    try:
        root = Path(json.loads(config.read_text("utf-8-sig"))["vault"])
        book = read_vault(root, initial)
        found.append(book)
        if book["missing"]:
            problems.append(
                f"옵시디언 이미지 {len(book['missing'])}개를 찾지 못했습니다."
            )
    except (OSError, ValueError, TypeError, KeyError) as e:
        problems.append(f"옵시디언 태그 · {e}")
