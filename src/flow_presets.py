"""Workflow templates and per-step video settings."""

import uuid
import seedvr2
from pathlib import Path
from PySide6.QtWidgets import QFileDialog, QSpinBox
from interface import btn, Switch
from lang import tr
from workflows import link, inputs
from workflow_video import RATES, FORMATS
from video_local import aligned
from video_panels import Advanced

PRESETS = {
    "minute": (
        "이야기 → 1분 영상 → MP4",
        "아래에 이야기를 적고 실행하세요. LLM이 14장면으로 나누고, 장면을 이어 붙여 약 1분짜리 영상을 만듭니다. 멈춰도 다시 실행하면 이어서 만듭니다.",
    ),
    "novel": (
        "아이디어 → 장편소설",
        "아래에 소설 아이디어를 적고 실행하세요. 줄거리를 짠 뒤 한 장씩 써서 TXT로 저장합니다. 멈춰도 다시 실행하면 이어서 씁니다.",
    ),
    "story": (
        "이야기 → 장편 영상 → MP4",
        "아래에 이야기를 적고 실행하세요. LLM이 장면을 나누고, 장면을 앞 장면의 끝에서 이어 만든 뒤 MP4로 저장합니다.",
    ),
    "movie": (
        "글 → 영상 → MP4",
        "아래에 장면을 적고 실행하세요. 원본 AVI와 MP4가 모두 남습니다.",
    ),
    "animate": ("사진 → 영상 → MP4", "첫 사진을 선택하고 아래에 움직임을 적으세요."),
    "seedvr2": ("SeedVR2 · 영상 2배 확대", "Kuma AVI를 선택하세요. SeedVR2 3B FP8로 확대하고 MP4로 저장합니다."),
    "smooth": (
        "기존 영상 → 60 FPS",
        "영상 추가 상자에서 Kuma AVI를 선택하세요. AI 재생성 없이 변환합니다.",
    ),
    "pair": (
        "두 장면 이어 만들기",
        "첫 장면의 마지막 화면을 두 번째 장면에 연결합니다. 아래는 공통 설명, 각 영상 상자는 개별 움직임입니다.",
    ),
    "hires": (
        "2단계 확대 → MP4",
        "작은 영상으로 시작해 가로와 세로를 두 배로 만듭니다. 소리도 함께 생성됩니다.",
    ),
    "still": (
        "영상 → 장면 추출",
        "원본 AVI를 선택하고 첫 장면, 중간, 끝 또는 번호를 고르세요.",
    ),
    "audio": ("영상 → WAV 추출", "소리가 들어 있는 Kuma AVI를 선택하세요."),
    "merge": (
        "두 영상 합치기",
        "위에서 아래 순서로 합칩니다. 크기와 소리 유무가 같은 AVI 두 개를 선택하세요.",
    ),
    "picture": ("이미지 생성 → 확대", "아래에 그릴 대상을 적고 실행하세요."),
}


def template(d, key):
    page = d.w.videos
    name, tip = (tr(x) for x in PRESETS[key])
    existing = {x["name"] for x in d.store.items}
    base = name
    i = 2
    while name in existing:
        name = f"{base} {i}"
        i += 1
    flow = dict(name=name, id=uuid.uuid4().hex, nodes=[], links=[])

    def add(kind, x, y=0, **values):
        n = d.make_node(kind, x * 245, y)
        n.update(values)
        flow["nodes"].append(n)
        return n

    def wire(a, b, kind="video"):
        flow["links"].append(link(a, b, kind))

    def output(src, x):
        n = add(
            "export",
            x,
            fmt="wav" if key == "audio" else "mp4",
            fps=60 if key == "smooth" else 24,
        )
        wire(src, n)
        return n

    if key in ("smooth", "still", "audio", "merge", "seedvr2"):
        src = add("clip", 0, path=str(page.result or ""))
        if key == "still":
            dest = add("frame", 1, at="middle")
            wire(src, dest)
        else:
            dest = output(src, 1)
            if key == "seedvr2":
                dest["scale"] = "seedvr2x2"
            if key == "merge":
                wire(add("clip", 0, 145), dest)
        select = dest if src["path"] and key != "merge" else src
    else:
        ask = add("ask", 0)
        if key == "novel":
            select = add("novel", 1)
            wire(ask, select, "text")
        elif key in ("story", "minute"):
            minute = key == "minute"
            writer = add("write", 1, count=14 if minute else 6)
            select = add("long_video", 2, frames=124 if minute else 90)
            from model_store import is_wan
            if is_wan(select["model"]):
                select["frames"] = 105 if minute else 81
                if page.source is not None:
                    wire(add("open", 1, 190), select, "image")
                else:
                    tip += " Wan은 장면별 기준 이미지에서 1번 장면에 이미지를 지정하세요."
            wire(ask, writer, "text")
            wire(writer, select, "text")
            output(select, 3)
        elif key == "picture":
            select = add("make", 1)
            wire(ask, select, "text")
            wire(select, add("enlarge", 2), "image")
        else:
            first = add("hires_video" if key == "hires" else "video", 1)
            select = first
            wire(ask, first, "text")
            if key == "animate":
                select = add("open", 0, 140)
                wire(select, first, "image")
            if key == "pair":
                ask["y"] = 120
                still = add("frame", 1, 225, at="last")
                two = add("video", 2, 225)
                wire(first, still)
                wire(still, two, "image")
                wire(ask, two, "text")
                out = output(first, 3)
                out["y"] = 85
                wire(two, out)
                select = two
            else:
                output(first, 2)
    return flow, select, tip


def edit_number(d, n, key, title, low, high):
    box = QSpinBox()
    box.setRange(low, high)
    box.setValue(n[key])
    if key == "seed":
        box.setSpecialValueText(tr("무작위"))
    elif key == "steps":
        from long_video import default_steps

        box.setSpecialValueText(tr("자동 · {0}스텝", default_steps(n["model"])))
        from model_store import is_wan
        box.setToolTip("자동 또는 2~200스텝" if is_wan(n["model"]) else tr("1~200스텝을 입력하세요. 0은 모델 기본값입니다. 모든 장면과 재시도에 적용됩니다."))

    def update():
        value = box.value()
        if key == "frames":
            from video import wan_frames
            from model_store import is_wan
            value = wan_frames(value) if is_wan(n["model"]) else aligned(value)
        box.setValue(value)
        if value != n[key]:
            d.mark()
            n[key] = value
            d.canvas.boxes[n["id"]].changed()
            d.refresh()
            if key == "frames":
                from PySide6.QtCore import QTimer

                QTimer.singleShot(0, d, d.show_fields)

    box.editingFinished.connect(update)
    d.field(title, box)


def video_fields(d, n):
    from model_store import is_wan
    if is_wan(n["model"]):
        d.hint("Wan 2.2 I2V · 시작 이미지 필수 · 무음 · 24 FPS")
        edit_number(d, n, "frames", tr("프레임 직접 입력 · 자동 올림"), 5, 10001)
        edit_number(d, n, "seed", tr("시드"), -1, 2147483647)
        box = QSpinBox()
        box.setRange(2, 200)
        box.setValue(n["options"].get("steps", 4))
        def update_steps(value):
            d.mark()
            n["options"] = {"steps": value}
            d.refresh()
        box.valueChanged.connect(update_steps)
        d.field("High + Low 총 스텝", box)
        return
    edit_number(d, n, "frames", tr("프레임 직접 입력 · 자동 올림"), 22, 10001)
    edit_number(d, n, "seed", tr("시드"), -1, 2147483647)
    if n["type"] == "hires_video":
        from video import engine_size

        a, b = engine_size(tuple(map(int, n["size"].split("x"))))
        d.hint(tr("2단계 생성 후 {0} × {1} · 소리 포함", a * 2, b * 2))
        return

    def advanced():
        dialog = Advanced(d, n)
        if dialog.exec():
            d.mark()
            n["options"] = dialog.selection
            d.redraw(n["id"])

    d.fields.addWidget(btn(tr("생성 · 참조 · 메모리"), advanced, "settings", "soft"))

    def import_settings():
        from video import SIZES
        import copy

        page = d.w.videos
        opts = copy.deepcopy(page.options())
        size = page.requested_size()
        if size not in SIZES:
            d.refresh(tr("영상 스튜디오에서 목록에 있는 해상도를 선택한 후 가져오세요."))
            return
        d.mark()
        frames = (
            aligned(opts["frames"])
            if opts.get("frames")
            else page.duration.currentData()
        )
        for k in (
            "frames",
            "jobs",
            "repeat",
            "join",
            "chain",
            "preview",
            "tae",
            "interval",
            "noisy",
        ):
            opts.pop(k, None)
        n.update(
            model=page.model.currentText(),
            size=f"{size[0]}x{size[1]}",
            seed=page.seed.value(),
            frames=frames,
            audio=page.audio.isChecked() and not is_wan(page.model.currentText()),
            options=opts,
        )
        d.redraw(n["id"])
        d.refresh(
            tr("선택한 단계에 영상 설정을 복사했습니다. 프롬프트와 대기열은 유지됩니다.")
        )

    d.fields.addWidget(btn(tr("영상 스튜디오 설정 복사"), import_settings, kind="soft"))
    if n["options"]:
        o = n["options"]
        d.hint(
            tr("{0}단계 · {1} · {2}", o.get("steps", tr("기본")), o.get("sampling-method") or tr("자동"), o.get("scheduler") or tr("자동"))
        )


def media_fields(d, n):
    def pick():
        path, _ = QFileDialog.getOpenFileName(
            d, tr("Kuma 원본 선택"), str(d.w.videos.folder), "Kuma AVI (*.avi)"
        )
        if path:
            d.set_file(n, path)

    if n["type"] == "clip":
        d.hint(
            Path(n["path"]).name
            if n["path"]
            else tr("24 FPS로 저장한 Kuma AVI를 선택하세요.")
        )
        d.fields.addWidget(btn(tr("영상 파일 선택"), pick, "folder", "soft"))
        if d.w.videos.result:
            d.fields.addWidget(
                btn(
                    tr("현재 영상 사용"),
                    lambda: d.set_file(n, str(d.w.videos.result)),
                    kind="soft",
                )
            )
        return
    d.field(tr("저장 형식"), d.select(n, "fmt", [(k.upper(), k) for k in FORMATS]))
    if n["fmt"] == "gif":
        d.hint(tr("GIF는 12 FPS로, 이 영상에 맞춘 색으로 만듭니다. 소리는 빠집니다."))
    if n["fmt"] not in ("wav", "gif"):
        d.field(tr("출력 FPS"), d.select(n, "fps", [(f"{f} FPS", f) for f in RATES]))
        if n["fps"] != 24:
            d.field(
                tr("부드럽게 만들기"),
                d.select(
                    n,
                    "method",
                    [
                        (tr("움직임 보간"), "motion"),
                        (tr("프레임 복제"), "repeat"),
                        (tr("RIFE · 별도 설치"), "RIFE"),
                    ],
                ),
            )
        d.field(
            tr("해상도 키우기"),
            d.select(n, "scale", [(tr("그대로"), 1)] + [(tr("{0}배", x), x) for x in (2, 3, 4)]
                     + [(f"SeedVR2 · {f}×", key) for key, f in seedvr2.SCALES.items()]),
        )
    if n["fmt"] in ("mp4", "webm"):
        edit_number(d, n, "quality", tr("CRF · 낮을수록 고화질"), 0, 51)
    if n["fmt"] in ("mp4", "webm", "avi"):
        mute = Switch(tr("소리 제거"))
        mute.setChecked(n["mute"])

        def toggle(v):
            d.mark()
            n["mute"] = v
            d.refresh()

        mute.clicked.connect(toggle)
        d.fields.addWidget(mute)

        def audio():
            path, _ = QFileDialog.getOpenFileName(
                d, tr("대체 오디오"), "", "Audio (*.wav *.mp3 *.m4a *.flac)"
            )
            if path:
                d.mark()
                n.update(sound=path, mute=False)
                d.redraw(n["id"])

        d.fields.addWidget(btn(tr("오디오 교체"), audio, kind="soft"))
        if n["sound"]:

            def clear():
                d.mark()
                n["sound"] = ""
                d.redraw(n["id"])

            d.hint(Path(n["sound"]).name)
            d.fields.addWidget(btn(tr("원본 소리 사용"), clear))
    count = len(inputs(d.flow, n, "video"))
    d.hint(tr("연결된 영상 {0}개 · 여러 개를 연결하면 위에서 아래 순서로 합칩니다.", count))
