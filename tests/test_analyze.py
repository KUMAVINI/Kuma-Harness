"""Any file can be read by its type, and the model is told which tool is for what."""

import app_path
import os
import tempfile

temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["KUMA_LANG"] = "ko"
os.environ["KUMA_STRATA_ROOT"] = temp.name
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import json
import sqlite3
import struct
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

import studio
from mcp_tools import ToolError

app = QApplication([])
root = Path(temp.name).resolve()
studio.APP = root / "app"
studio.APP.mkdir()
folder = root / "project"
folder.mkdir()


def pack(name, **parts):
    with zipfile.ZipFile(folder / name, "w") as z:
        for path, text in parts.items():
            z.writestr(path.replace("__", "/").replace("_xml", ".xml"), text)


pack("a.docx", word__document_xml='<d xmlns:w="w"><w:p><w:t>계약</w:t><w:t>서</w:t></w:p><w:p><w:t>둘째</w:t></w:p></d>')
pack("a.pptx", ppt__slides__slide1_xml='<d xmlns:a="a"><a:p><a:t>제목</a:t></a:p></d>')
pack("a.hwpx", Contents__section0_xml='<d xmlns:h="h"><h:p><h:run><h:t>한글 문서</h:t></h:run></h:p></d>')
pack(
    "a.xlsx",
    xl__workbook_xml='<w><sheet name="매출"/></w>',
    xl__sharedStrings_xml="<s><si><t>합계</t></si></s>",
    xl__worksheets__sheet1_xml='<w><row><c r="A1" t="s"><v>0</v></c><c r="B1"><v>42</v></c></row></w>',
)
pack("a.zip", inside__note_xml="hello")
db = sqlite3.connect(folder / "a.db")
db.execute("create table people (name, age)")
db.execute("insert into people values ('Kim', 30)")
db.commit()
db.close()
key = b"general.name"
(folder / "a.gguf").write_bytes(
    b"GGUF" + struct.pack("<IQQQ", 3, 5, 1, len(key)) + key + struct.pack("<IQ", 8, 4) + b"Test"
)
QImage(40, 30, QImage.Format_RGB32).save(str(folder / "a.png"))
(folder / "a.dat").write_bytes(b"\0\1\2save file version 3\0\0")
(folder / "a16.txt").write_bytes("유니코드 글".encode("utf-16"))
(folder / "bad.docx").write_bytes(b"PK\3\4" + bytes(100))
(folder / "a.pdf").write_bytes(b"%PDF-1.7\0\0")

w = studio.Studio()
w.open_project(folder)
files = w.files_access


def read(name):
    return files.read_file({"path": name}, None)


before = (folder / "a.db").read_bytes()
assert "계약서\n둘째" in read("a.docx") and "== Slide 1 ==\n제목" in read("a.pptx")
assert "한글 문서" in read("a.hwpx")
assert "== Sheet 매출 ==\nA1=합계\tB1=42" in read("a.xlsx")
assert "inside/note.xml\t5 bytes" in read("a.zip")
assert "people: name, age" in read("a.db") and "Kim | 30" in read("a.db")
assert (folder / "a.db").read_bytes() == before and not (folder / "a.db-journal").exists()
assert "general.name = Test" in read("a.gguf") and "40 x 30 pixels" in read("a.png")
assert "save file version 3" in read("a.dat") and "First bytes" in read("a.dat")
assert "유니코드 글" in read("a16.txt") and "cannot be read here" in read("a.pdf")
assert "damaged" in read("bad.docx")
assert "a.zip\t" in files.list_files({}, None)

# The same files can be dropped on the chat.
other = root / "other.docx"
other.write_bytes((folder / "a.docx").read_bytes())
w.input.add_paths([other])
assert "계약서" in w.input.docs[0][1]

# The model is told what each tool is for.
tools, routes = w.hub.functions()
text = studio.tool_map(routes)
assert "analyze" in text and "Files__read_file" in text
blender = SimpleNamespace(spec=dict(name="Blender", id="x", preset="blender"))
assert "never to read" in studio.tool_map({"Blender__look": (blender, {})})

# A call that failed twice is not run a third time.
w.misses = {}
calls = []
w.permit = lambda *a: calls.append(1) or True
call = dict(id="1", name="Files__read_file", arguments=json.dumps({"path": "none.txt"}))
results = [w.run_call(call, routes, set())[0] for _ in range(3)]
assert len(calls) == 2 and "File not found" in results[1] and "failed twice" in results[2]
call["arguments"] = json.dumps({"path": "a.docx"})
assert "계약서" in w.run_call(call, routes, set())[0]

# A closed Blender is not offered beside other tools.
server = w.hub.add_blender()
server.tools = [dict(name="look")]
with patch.object(type(server), "alive", lambda self: True):
    assert any(n.startswith("Blender") for n in w.hub.functions()[1])
    assert not any(n.startswith("Blender") for n in w.hub.functions([server])[1])
server.tools = []
w.close()
print("analyze OK")
