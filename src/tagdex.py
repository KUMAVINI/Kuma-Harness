"""Offline, read-only adapter for the local tag taxonomy."""

import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path

CATEGORIES = {
    "general": "일반",
    "artist": "작가",
    "character": "캐릭터",
    "copyright": "작품",
    "meta": "메타",
}
TAGS = "단부루 DB"


def connect(path):
    return closing(
        sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.5)
    )


def normalize(s):
    return s.strip().lower().replace("\\", "").replace(" ", "_")


def entry(path, key, name, prompt, book, category, section, initial, extra=""):
    return {
        "file": path,
        "si": 0,
        "ri": key,
        "tag": name,
        "desc": prompt,
        "desc2": "",
        "img": "",
        "section": section,
        "category": category,
        "book": book,
        "initial": initial(name),
        "words": f"{name} {prompt} {category} {section} {extra}".lower()
        .replace("_", " ")
        .replace("\\", ""),
        "readonly": True,
    }


@lru_cache(maxsize=1)
def taxonomy(path, mtime, original, stamp, initial):
    from tag_search import read_book

    existing = (
        {normalize(r["desc"]): r for r in read_book(original)["rows"]}
        if original
        else {}
    )
    rows = []
    with connect(path) as db:
        aliases = dict(
            db.execute(
                "select target_tag_id,group_concat(alias_name,' ') from tag_aliases where status='active' group by target_tag_id"
            )
        )
        sections = dict(
            db.execute(
                "select m.tag_id,coalesce(n.title_ko,n.title_en) from taxonomy_tag_memberships m join taxonomy_nodes n on n.id=m.taxonomy_node_id"
            )
        )
        for key, name, ko, kind in db.execute(
            "select id,name,name_ko,category_name from tags where not is_deprecated order by post_count desc"
        ):
            category = CATEGORIES.get(kind, kind)
            extra = aliases.get(key, "")
            old = existing.get(normalize(name))
            if old:
                additions = " ".join((ko or "", extra)).lower().replace("_", " ")
                if additions.strip() and not old["words"].endswith(additions):
                    old["words"] += " " + additions
            prompt = name.replace("_", " ").replace("(", r"\(").replace(")", r"\)")
            rows.append(
                entry(
                    path,
                    key,
                    ko or name.replace("_", " "),
                    prompt,
                    TAGS,
                    category,
                    sections.get(key) or category,
                    initial,
                    extra,
                )
            )
            if old:
                rows[-1]["duplicate"] = True
    return {
        "name": TAGS,
        "path": path,
        "rows": rows,
        "source": "danbooru",
        "readonly": True,
    }


def extend(folder, found, problems, initial):
    root = Path(folder).parent.parent / "data" / "tagdex"
    original = next((b["path"] for b in found if b["name"] == "단부루 태그"), None)
    path = (
        max(
            (
                p
                for p in root.rglob("*danbooru*")
                if p.suffix.lower() in {".sqlite", ".db", ".sqlite3"} and p.is_file()
            ),
            key=lambda p: p.stat().st_mtime_ns,
            default=None,
        )
        if root.is_dir()
        else None
    )
    if path:
        try:
            found.append(
                taxonomy(
                    path,
                    path.stat().st_mtime_ns,
                    original,
                    original.stat().st_mtime_ns if original else None,
                    initial,
                )
            )
        except (OSError, sqlite3.Error, ValueError) as e:
            problems.append(f"{TAGS} · {e}")
