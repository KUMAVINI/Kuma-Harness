"""Standalone local CLI and bundled recipe editor. No server process or downloads."""

import re
import subprocess
from pathlib import Path
from datetime import datetime
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QComboBox,
    QPlainTextEdit,
    QFileDialog,
    QMessageBox,
    QTabWidget,
    QWidget,
    QLineEdit,
)
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from interface import Combo
from video_panels import button, note, Runner, Panel
from video_local import local, aligned
from video import engine_size
from model_store import MODELS, EROS, is_turbo, supports_ref2va
from lang import tr

EXCLUDE = {
    "rpc-servers",
    "allow-download-dir",
    "allow-download-host",
    "autodl",
    "download-threads",
    "mode",
    "help",
    "script",
    "dgl-arg",
    "dgl-input",
    "check",
    "list-builtins",
    "write-builtins",
    "check-builtins",
    "list-devices",
}
MODES = {
    tr("이미지 생성 · 편집"): "img_gen",
    tr("영상 생성"): "vid_gen",
    tr("모델 변환 · 양자화"): "convert",
    tr("ESRGAN 확대"): "upscale",
    tr("메타데이터"): "metadata",
}


def recipes(exe):
    if not exe.is_file():
        return {}
    data = exe.read_bytes()
    return {
        m[1].decode(): m[2].decode("utf8", "replace")
        for m in re.finditer(rb"([a-zA-Z0-9_./-]+[.]dgl)\x00+(# version: [^\0]+)", data)
    }


def helptext(exe, *args):
    return subprocess.check_output(
        [str(exe), *args],
        cwd=exe.parent,
        timeout=8,
        creationflags=subprocess.CREATE_NO_WINDOW,
        stderr=subprocess.STDOUT,
    ).decode("utf8", "replace")


def catalog(text):
    result = {}
    key = None
    for line in text.splitlines():
        m = re.match(r"^  (?:-\w, )?--([\w_-]+)\s+(.*)", line)
        if m:
            key = m[1]
            if key not in EXCLUDE:
                result[key] = m[2].strip()
        elif key in result and line.startswith(" "):
            result[key] += " " + line.strip()
    return result


def cli_args(mode, options, spec):
    args = ["-M", mode]
    for line in options.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        k, _, v = line.strip().partition("=")
        k = k.strip().removeprefix("--")
        v = v.strip()
        if k not in spec or k in EXCLUDE:
            raise ValueError(tr("로컬 옵션을 확인하세요 · {0}", k))
        if v.startswith("--") or "\x00" in v:
            raise ValueError(tr("옵션 값을 확인하세요."))
        args.append("--" + k)
        if v:
            args.append(local(v))
    if mode != "metadata" and "--output" not in args:
        args += [
            "--output",
            {"vid_gen": "result.avi", "convert": "model.gguf"}.get(mode, "result.png"),
        ]
    return args


def h3_script(page, name, text):
    if not name.startswith("minimax_h3/"):
        return text
    return render_h3(
        page.w.store.root,
        page.model.currentText(),
        name,
        text,
        page.options(),
        engine_size(page.requested_size() or (512, 288)),
        page.duration.currentData(),
        page.seed.value(),
        page.prompt.toPlainText().strip(),
        page.source is not None,
    )


def render_h3(root, model, name, text, o, size, frames, seed, prompt, first):
    paths = [(root / f["dest"]).as_posix() for f in MODELS[model]["files"]]
    w, h = size
    n = o.get("frames", 0)
    fields = dict(
        model_path=Path(o.get("checkpoint") or paths[0]).as_posix(),
        text_path=paths[4],
        vae_path=paths[1],
        audio_vae_path=paths[2],
        width=w,
        height=h,
        frames=aligned(n) if n else frames,
        steps=o.get("steps", 8 if is_turbo(model) else 20),
        hires_target_width=w * 2,
        hires_target_height=h * 2,
    )
    if seed >= 0:
        fields["seed"] = seed
    if o.get("sampling-method"):
        fields["method"] = o["sampling-method"]
    if o.get("scheduler"):
        fields["scheduler"] = o["scheduler"]
    if prompt:
        fields["prompt"] = fields["prompt_a"] = prompt
    if o.get("jobs"):
        fields["prompt_b"] = o["jobs"].splitlines()[0]
    if o.get("ref-image"):
        fields["h3_image_0_path"] = fields["reference_path"] = Path(
            o["ref-image"][0]
        ).as_posix()
    if o.get("ref-audio"):
        fields["guide_audio_path"] = Path(o["ref-audio"][0]).as_posix()
    if o.get("end"):
        fields["last_frame_path"] = Path(o["end"]).as_posix()
    if first:
        fields["first_frame_path"] = "first.png"
    if "reference" in name and not o.get("checkpoint") and not supports_ref2va(model):
        fields.pop("model_path")
    import json

    for k, v in fields.items():
        text = re.sub(
            r"(?m)^    " + k + r" = .+$",
            lambda _: f"    {k} = " + json.dumps(v, ensure_ascii=False),
            text,
            count=1,
        )
    text = text.replace(
        'load_text_encoder(text_path, family = "minimax_h3",',
        'load_text_encoder(text_path, family = "minimax_h3", connectors_path = "'
        + paths[3]
        + '", vision_path = "'
        + paths[5]
        + '",',
    )
    # Forced CPU weights disable automatic memory fitting for these templates.
    return text.replace(', params_backend = "cpu"', "")


def check_local(text):
    source = "\n".join(x for x in text.splitlines() if not x.lstrip().startswith("#"))
    local(source)
    if re.search(r"(?i)\brpc\b|\\\\\\\\", source):
        raise ValueError(tr("원격 연산 및 공유 경로는 사용할 수 없습니다."))


class Variables(Panel):
    """Edit only simple assignments declared in the script's var block."""

    def __init__(self, work):
        super().__init__(work, tr("예제 설정"))
        self.tab(
            tr("입력값"),
            tr("파일을 선택하거나 입력값을 바꾼 뒤 적용하세요. 출력 파일 이름의 %05d는 엔진이 연속 번호로 바꿉니다."),
        )
        self.work = work
        self.lines = work.code.toPlainText().splitlines()
        self.keys = {}
        import json

        inside = False
        for i, line in enumerate(self.lines):
            if re.match(r"^var\s*\{", line):
                inside = True
                continue
            if not inside:
                continue
            if line.strip() == "}":
                break
            m = re.match(r"^\s*(\w+)\s*=\s*(.+)$", line)
            if not m:
                continue
            k, raw = m.groups()
            try:
                v = json.loads(raw)
            except ValueError:
                continue
            if isinstance(v, (list, dict, bool)) or v is None:
                continue
            self.keys[k] = (i, type(v))
            title = {
                "prompt_a": tr("첫 장면"),
                "prompt_b": tr("다음 장면"),
                "prompt": tr("프롬프트"),
                "hires_steps": tr("2차 생성 단계"),
                "hires_target_width": tr("확대 너비"),
                "hires_target_height": tr("확대 높이"),
                "overlap_frames": tr("겹치는 프레임"),
                "hires_model_path": tr("확대 모델"),
                "model_path": tr("모델"),
                "width": tr("너비"),
                "height": tr("높이"),
                "frames": tr("프레임 수"),
                "steps": tr("단계"),
                "first_frame_path": tr("시작 이미지"),
                "last_frame_path": tr("종료 이미지"),
            }.get(k, k)
            if (
                k.endswith("_path")
                and "output" not in k
                and not str(v).startswith("output/")
            ):
                row = QHBoxLayout()
                inp = self.fields[k] = QLineEdit(str(v))
                row.addWidget(inp)
                row.addWidget(button(tr("선택"), lambda checked=False, x=inp: self.pick(x)))
                self.form.addRow(title, row)
            else:
                self.add(k, title, "long" if k.startswith("prompt") else "text", v)
        self.box.addWidget(button(tr("스크립트에 적용"), self.accept))

    def pick(self, field):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("로컬 파일 선택"), str(self.work.exe.parent)
        )
        if path:
            field.setText(path)

    def accept(self):
        import json

        lines = self.lines.copy()
        for k, value in self.values().items():
            i, cast = self.keys[k]
            try:
                v = cast(value)
                if (
                    k == "fps"
                    and 'family = "minimax_h3"' in self.work.code.toPlainText()
                    and v != 24
                ):
                    raise ValueError
                lines[i] = (
                    "    "
                    + k
                    + " = "
                    + json.dumps(v, ensure_ascii=False, allow_nan=False)
                )
            except ValueError:
                QMessageBox.warning(self, tr("입력값 확인"), k)
                return
        self.work.code.setPlainText("\n".join(lines) + "\n")
        super().accept()


def loopback_args(root, folder, keyfile, options):
    return [
        str(root / "sd-server.exe"),
        "--listen-ip",
        "127.0.0.1",
        "--listen-port",
        str(options["port"]),
        "--autodl",
        "off",
        "--api-key-file",
        str(keyfile),
        "--output-dir",
        str(folder),
        "--model-dir",
        str(root),
        "--dgl-dir",
        str(folder / "scripts"),
        "--max-pending-jobs",
        str(options["pending"]),
        "--completed-ttl-seconds",
        str(options["ttl"]),
        "--weight-residency-ttl",
        str(options["idle"]),
        "--mmap",
        "--max-vram",
        "-1",
    ]


class LocalServer(Panel):
    def __init__(self, work):
        super().__init__(work, tr("이 PC 전용 API · 웹 UI"))
        self.work = work
        self.tab(
            tr("수동 실행"),
            tr("선택 기능입니다. 인터넷 없이 127.0.0.1에서만 실행합니다. 실행 중에는 같은 PC의 프로그램이 키로 접속할 수 있습니다. 중지하면 대기열도 사라집니다."),
        )
        self.add("port", tr("로컬 포트"), (1024, 65535), 1234)
        self.add("pending", tr("최대 대기 작업"), (1, 1024), 8)
        self.add("ttl", tr("완료 기록 유지 · 초"), (1, 86400), 600)
        self.add("idle", tr("유휴 모델 유지 · 초"), (0, 86400), 60)
        self.box.addWidget(button(tr("이 PC에서만 시작"), self.start))

    def start(self):
        from tempfile import TemporaryDirectory
        import secrets

        try:
            root = self.work.exe.parent
            if not (root / "sd-server.exe").is_file():
                raise ValueError(tr("sd-server.exe 없음"))
            folder = self.work.folder / "LocalAPI"
            (folder / "scripts").mkdir(parents=True, exist_ok=True)
            opts = self.values()
            url = "http://127.0.0.1:" + str(opts["port"]) + "/"
            with TemporaryDirectory() as temp:
                keyfile = Path(temp) / "session.key"
                secret = secrets.token_urlsafe(32)
                keyfile.write_text(secret + "\n", "ascii")
                w = self.work.page.w
                if w.server or w.painter.running():
                    w.release()
                runner = Runner(
                    self,
                    [loopback_args(root, folder, keyfile, opts)],
                    folder,
                    tr("이 PC 전용 API"),
                )
                field = QLineEdit(secret)
                field.setReadOnly(True)
                field.setEchoMode(QLineEdit.Password)
                runner.box.insertWidget(0, note(url + tr("  ·  이 세션의 API 키")))
                runner.box.insertWidget(1, field)
                runner.box.insertWidget(
                    2,
                    button(
                        tr("키 표시 전환"),
                        lambda: field.setEchoMode(
                            QLineEdit.Normal
                            if field.echoMode() == QLineEdit.Password
                            else QLineEdit.Password
                        ),
                    ),
                )
                runner.box.insertWidget(
                    3,
                    button(
                        tr("로컬 웹 UI 열기"),
                        lambda: (
                            QDesktopServices.openUrl(QUrl(url)) if runner.proc else None
                        ),
                    ),
                )
                runner.exec()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("로컬 API"), str(exc))


class Workbench(QDialog):
    def __init__(self, page):
        super().__init__(page)
        self.setWindowTitle(tr("로컬 엔진 도구"))
        self.resize(940, 730)
        self.page = page
        root = page.w.store.root / "Image"
        self.exe = root / "sd-cli.exe"
        self.folder = page.folder / "Engine"
        self.recipes = recipes(root / "sd-server.exe")
        self.spec = {}
        box = QVBoxLayout(self)
        box.addWidget(
            note(
                tr("기본 실행은 서버와 자동 다운로드를 사용하지 않습니다. 신뢰하는 로컬 스크립트만 실행하세요. 작업마다 새 결과 폴더가 생깁니다.")
            )
        )
        tabs = self.tabs = QTabWidget()
        box.addWidget(tabs)

        def tab(title):
            w = QWidget()
            tabs.addTab(w, title)
            return QVBoxLayout(w)

        d = tab(tr("DGL 작업"))
        d.addWidget(
            note(
                tr("H3 예제에는 현재 설정과 4B 인코더 경로를 반영합니다. 모델에 따라 수정이 필요합니다. 연속 생성은 prompt_a와 prompt_b, 2단계 확대는 hires_target 크기를 확인하세요.")
            )
        )
        row = QHBoxLayout()
        self.recipe = Combo()
        self.recipe.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.recipe.setMaxVisibleItems(18)
        labels = {
            "minimax-h3-av-continuation": tr("두 장면 연속 생성"),
            "minimax-h3-latent-hires": tr("2단계 잠재 공간 확대"),
            "minimax-h3-learned-hires": tr("3D 모델 확대 · 가중치 필요"),
            "minimax-h3-first-last-frame": tr("시작 · 종료 이미지"),
            "minimax-h3-reference-guides": tr("이미지 · 음성 가이드"),
            "minimax-h3-reference-to-av": tr("참조 영상 생성"),
            "minimax-h3-text-to-av": tr("텍스트 영상"),
        }
        for key in sorted(
            self.recipes, key=lambda k: (not k.startswith("minimax_h3/"), k)
        ):
            prefix = labels.get(Path(key).stem, "")
            self.recipe.addItem((prefix + "  ·  " if prefix else "") + key, key)
        row.addWidget(self.recipe, 1)
        row.addWidget(button(tr("예제 불러오기"), self.populate))
        row.addWidget(button(tr("파일 열기"), self.open_script))
        row.addWidget(button(tr("다른 이름으로 저장"), self.save_script))
        d.addLayout(row)
        d.addWidget(
            note(
                tr("편집한 내용은 실행 폴더에 함께 저장됩니다. 예제를 다시 불러오면 편집 내용은 교체됩니다.")
            )
        )
        self.code = QPlainTextEdit()
        self.setStyleSheet(
            "QPlainTextEdit{background:#1c1f27;border:1px solid #383d49;border-radius:8px;padding:8px;}"
        )
        d.addWidget(self.code, 1)
        self.inputs = QLineEdit()
        self.inputs.setPlaceholderText(tr("fn main 입력 · 예시 prompt=blue sky"))
        d.addWidget(self.inputs)
        row = QHBoxLayout()
        row.addWidget(
            button(tr("예제 설정 · 모델 · 입력값"), lambda: Variables(self).exec())
        )
        row.addWidget(button(tr("모델 없이 문법 검사"), lambda: self.run(True)))
        row.addWidget(button(tr("DGL 실행"), lambda: self.run(False)))
        d.addLayout(row)
        c = tab(tr("이미지 · 영상 · 모델 도구"))
        self.mode = Combo()
        self.mode.addItems(list(MODES))
        c.addWidget(self.mode)
        c.addWidget(
            note(
                tr("옵션을 한 줄에 하나씩 넣으세요. 값이 없는 스위치는 이름만 적습니다. 경로는 따옴표 없이 입력합니다. output을 생략하면 새 작업 폴더에 저장합니다.")
            )
        )
        row = QHBoxLayout()
        self.key = Combo()
        self.key.setEditable(True)
        row.addWidget(self.key, 1)
        row.addWidget(button(tr("옵션 추가"), lambda: self.add(False)))
        row.addWidget(button(tr("파일 선택 후 추가"), lambda: self.add(True)))
        row.addWidget(button(tr("현재 영상 설정 가져오기"), self.import_video))
        c.addLayout(row)
        self.desc = note("")
        c.addWidget(self.desc)
        self.key.currentTextChanged.connect(
            lambda k: self.desc.setText(self.spec.get(k, ""))
        )
        self.args = QPlainTextEdit()
        self.args.setPlaceholderText(
            "model=F:/Strata/Image/waiIllustriousSDXL_v170.safetensors\nprompt=blue sky\nsteps=20\nwidth=512\nheight=512"
        )
        c.addWidget(self.args)
        c.addWidget(button(tr("로컬 명령 실행"), lambda: self.run(False)))
        ref = tab(tr("옵션 · 함수 검색"))
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("예시  audio, upscale, lora, tiling, cache"))
        ref.addWidget(self.search)
        self.manual = QPlainTextEdit()
        self.manual.setReadOnly(True)
        ref.addWidget(self.manual)
        self.lines = []
        try:
            self.spec = catalog(helptext(self.exe, "--help"))
            self.key.addItems(sorted(self.spec))
            self.lines = [
                "--" + k + "  " + v for k, v in sorted(self.spec.items())
            ] + helptext(self.exe, "-M", "dgl", "--list-builtins").splitlines()
        except (OSError, subprocess.SubprocessError) as exc:
            self.lines = [str(exc)]
        self.search.textChanged.connect(self.filter)
        self.filter("")
        self.populate()
        row = QHBoxLayout()
        row.addWidget(note(tr("내장 예제 {0}개  ·  {1}", len(self.recipes), self.folder)), 1)
        row.addWidget(button(tr("로컬 API · 선택"), lambda: LocalServer(self).exec()))
        row.addWidget(button(tr("결과 폴더"), self.browse))
        row.addWidget(button(tr("닫기"), self.reject))
        box.addLayout(row)

    def filter(self, s):
        self.manual.setPlainText(
            "\n\n".join(x for x in self.lines if s.lower() in x.lower())
        )

    def add(self, pick):
        k = self.key.currentText()
        if k not in self.spec:
            return
        v = ""
        if pick:
            v, _ = QFileDialog.getOpenFileName(
                self, tr("로컬 파일 선택"), str(self.exe.parent)
            )
            if not v:
                return
        self.args.appendPlainText(k + "=" + v)

    def populate(self):
        name = self.recipe.currentData()
        if name:
            self.code.setPlainText(h3_script(self.page, name, self.recipes[name]))

    def browse(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder)))

    def open_script(self):
        p, _ = QFileDialog.getOpenFileName(self, tr("스크립트 열기"), "", "DGL (*.dgl)")
        if p:
            try:
                self.code.setPlainText(Path(local(p)).read_text("utf-8-sig"))
            except (ValueError, OSError) as exc:
                QMessageBox.warning(self, tr("파일 열기"), str(exc))

    def save_script(self):
        p, _ = QFileDialog.getSaveFileName(
            self, tr("스크립트 저장"), "workflow.dgl", "DGL (*.dgl)"
        )
        if p:
            try:
                Path(local(p)).write_text(self.code.toPlainText(), "utf8")
            except (ValueError, OSError) as exc:
                QMessageBox.warning(self, tr("파일 저장"), str(exc))

    def import_video(self):
        page = self.page
        o = page.options()
        model = page.model.currentText()
        paths = [
            (page.w.store.root / f["dest"]).as_posix() for f in MODELS[model]["files"]
        ]
        w, h = engine_size(page.requested_size() or (512, 288))
        n = o.get("frames", 0)
        pairs = [
            ("diffusion-model", o.get("checkpoint") or paths[0]),
            ("vae", paths[1]),
            ("embeddings-connectors", paths[3]),
            ("llm", paths[4]),
            ("prompt", page.prompt.toPlainText().replace("\n", " ")),
            ("width", w),
            ("height", h),
            ("steps", o.get("steps", 8 if is_turbo(model) else 20)),
            ("cfg-scale", o.get("cfg-scale", 1)),
            ("video-frames", aligned(n) if n else page.duration.currentData()),
            ("seed", page.seed.value()),
            ("rng", "cpu"),
            ("mmap", ""),
            ("max-vram", -1),
        ]
        if page.audio.isChecked():
            pairs.append(("audio-vae", paths[2]))
        self.mode.setCurrentIndex(1)
        self.args.setPlainText("\n".join(f"{k}={v}" for k, v in pairs))

    def run(self, check):
        folder = self.folder / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        try:
            if not self.exe.is_file():
                raise ValueError(tr("sd-cli.exe가 없습니다."))
            folder.mkdir(parents=True)
            (folder / "output").mkdir()
            if self.tabs.currentIndex() == 0:
                text = self.code.toPlainText()
                check_local(text)
                script = folder / "workflow.dgl"
                script.write_text(text, "utf8")
                if self.page.source is not None:
                    self.page.initial.save(str(folder / "first.png"))
                args = [
                    "-M",
                    "dgl",
                    "--script",
                    str(script),
                    "--autodl",
                    "off",
                    "--mmap",
                    "--max-vram",
                    str(self.page.options().get("max-vram", -1)),
                ]
                if check:
                    args.append("--check")
                if self.inputs.text().strip():
                    args += ["--dgl-input", local(self.inputs.text().strip())]
                if not check:
                    missing = []
                    for k, p in re.findall(r'(?m)^\s*(\w+_path)\s*=\s*"([^"]+)"', text):
                        if "output" in k or p.startswith("output/"):
                            continue
                        if not (folder / p).exists():
                            missing.append(f"{k} · {p}")
                    if missing:
                        raise ValueError(
                            tr("스크립트에서 파일 경로를 수정하세요.\n")
                            + "\n".join(missing[:10])
                        )
            else:
                args = cli_args(
                    MODES[self.mode.currentText()], self.args.toPlainText(), self.spec
                )
                for i, x in enumerate(args[:-1]):
                    if (
                        x in ("--output", "--preview-path", "--imat-out")
                        and (folder / args[i + 1]).exists()
                    ):
                        raise ValueError(tr("이미 있는 출력 파일을 바꿀 수 없습니다."))
            w = self.page.w
            if not check and (w.server or w.painter.running()):
                w.release()
            Runner(self, [[str(self.exe)] + args], folder, tr("로컬 엔진")).exec()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("로컬 엔진"), str(exc))
