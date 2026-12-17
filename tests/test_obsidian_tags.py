"""Local tag vault, using only synthetic note data."""

import app_path
import tempfile
from pathlib import Path

from obsidian_tags import read_vault
from tag_search import initial, literal_span, remove_prompt, prompt_of

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    photos = root / "photos"
    photos.mkdir()
    for name in ["sun.png", "sky.webp", "other.png"]:
        (photos / name).touch()
    note = root / "weather.md"
    note.write_text(
        "# weather\n| ![[sun.png|100]] | ![[sky.webp]] |\n|---|---|\n"
        "| sunshine<br><br>햇살 | 하늘<br><br>blue sky, (clouds, clouds:1.2), a\\|b |\n"
        "## nature\nrain\n비\nsnow\n눈\n",
        encoding="utf8",
    )
    book = read_vault(root, initial)
    assert not book["missing"]
    a, b, c, d, e = book["rows"]
    assert a["img"].name == "sun.png" and a["tag"] == "햇살" and a["desc"] == "sunshine"
    assert b["img"].name == "sky.webp" and b["tag"] == "하늘"
    assert prompt_of(b) == "blue sky, (clouds, clouds:1.2), a|b"
    assert (c["desc"], d["desc"]) == ("rain", "snow")
    assert e["category"] == "미연결 이미지" and not prompt_of(e)
    assert remove_prompt("clouds, " + b["desc"], b["desc"], (), True) == "clouds"
    assert not literal_span("cart, seal", "art, sea")
    # As a tag file of the app: whole prompts, notes and small pictures kept.
    import json
    from PySide6.QtGui import QGuiApplication, QImage, QColor
    from obsidian_tags import to_book
    from tag_search import image_data, read_book
    app = QGuiApplication.instance() or QGuiApplication([])
    big = QImage(900, 600, QImage.Format_RGB32)
    big.fill(QColor("#336699"))
    big.save(str(photos / "sun.png"))
    data, missing = to_book(root, initial, lambda p: image_data(p, 256))
    assert not missing and data["source"] == "obsidian"
    out = root / "out" / "weather.json"
    out.parent.mkdir()
    out.write_text(json.dumps(data, ensure_ascii=False), "utf8")
    rows = read_book(out)["rows"]
    assert [r["tag"] for r in rows] == [x["tag"] for x in book["rows"]]
    sun = rows[0]
    assert sun["img"].startswith("data:image/") and sun["literal"] and "sunshine" in sun["note"]
    assert QImage.fromData(__import__("base64").b64decode(sun["img"].split(",", 1)[1])).width() == 256
    assert rows[1]["img"] == ""  # An empty file is no picture.
    assert prompt_of(rows[1]) == "blue sky, (clouds, clouds:1.2), a|b"
    assert rows[-1]["category"] == "미연결 이미지" and not prompt_of(rows[-1])
    assert "nature" in rows[2]["words"] and rows[2]["heading"] == "nature"
    note.write_text("산\nmountain\n바다\nsea", encoding="utf8")
    assert [x["desc"] for x in read_vault(root, initial)["rows"] if x["desc"]] == [
        "mountain",
        "sea",
    ]
print("obsidian tags OK")
