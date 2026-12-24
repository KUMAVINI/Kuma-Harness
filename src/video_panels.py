"""Local video controls. Resource paths and prompts stay in the current session."""

from datetime import datetime
import seedvr2
from pathlib import Path
from PySide6.QtCore import QProcess, Qt
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QFormLayout,
    QLabel,
    QPushButton,
    QLineEdit,
    QPlainTextEdit,
    QCheckBox,
    QComboBox,
    QSpinBox,
    QDoubleSpinBox,
    QTabWidget,
    QScrollArea,
    QWidget,
    QFileDialog,
    QMessageBox,
)
from interface import Combo, Switch
from video_local import SAMPLERS, SCHEDULES, aligned, save_profile, media_jobs, ffmpeg
from video import index_video
from model_store import EROS, is_turbo
from lang import tr


def button(title, fn):
    b = QPushButton(title)
    b.setObjectName(
        "primary"
        if title
        in (tr("저장 및 적용"), tr("별도 폴더에 내보내기"), tr("DGL 실행"), tr("로컬 명령 실행"))
        else "soft"
    )
    b.setAutoDefault(False)
    b.clicked.connect(fn)
    return b


def note(text):
    w = QLabel(text)
    w.setWordWrap(True)
    w.setTextFormat(Qt.PlainText)
    return w


class Files(QWidget):
    def __init__(self, multi, filters):
        super().__init__()
        self.multi, self.filters = multi, filters
        self.paths = []
        box = QHBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        self.name = QLineEdit()
        self.name.setReadOnly(True)
        self.name.setPlaceholderText(tr("선택 안 함"))
        box.addWidget(self.name)
        box.addWidget(button(tr("찾기"), self.pick))
        box.addWidget(button(tr("비우기"), lambda: self.set([])))

    def pick(self):
        f = QFileDialog.getOpenFileNames if self.multi else QFileDialog.getOpenFileName
        paths, _ = f(self, tr("로컬 파일 선택"), "", self.filters)
        if paths:
            self.set(paths)

    def set(self, paths):
        self.paths = paths if isinstance(paths, list) else ([paths] if paths else [])
        self.name.setText(", ".join(Path(p).name for p in self.paths))
        self.name.setToolTip("\n".join(self.paths))

    def value(self):
        return self.paths if self.multi else next(iter(self.paths), "")


class Panel(QDialog):
    def __init__(self, page, title):
        super().__init__(page)
        self.page = page
        self.setWindowTitle(title)
        self.resize(760, 640)
        self.box = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.box.addWidget(self.tabs)
        self.fields = {}

    def tab(self, title, hint):
        area = QScrollArea()
        area.setWidgetResizable(True)
        w = QWidget()
        self.form = QFormLayout(w)
        self.form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.form.setVerticalSpacing(10)
        self.form.addRow(note(hint))
        area.setWidget(w)
        self.tabs.addTab(area, title)

    def add(self, k, title, kind, default=None):
        if isinstance(kind, list):
            w = Combo()
            for x in kind:
                w.addItem(str(x) if x != "" else tr("자동"), x)
        elif isinstance(kind, tuple):
            w = QSpinBox() if len(kind) == 2 else QDoubleSpinBox()
            w.setRange(*kind[:2])
            if len(kind) > 2:
                w.setSingleStep(kind[2])
        elif kind == "bool":
            w = Switch("")
        elif kind == "long":
            w = QPlainTextEdit()
            w.setFixedHeight(90)
            w.setStyleSheet(
                "QPlainTextEdit{background:#1c1f27;border:1px solid #383d49;border-radius:8px;padding:6px;}"
            )
        elif isinstance(kind, Files):
            w = kind
        else:
            w = QLineEdit()
        self.fields[k] = w
        self.form.addRow(title, w)
        if default is not None:
            self.set(k, default)
        return w

    def set(self, k, v):
        w = self.fields[k]
        if isinstance(w, QComboBox):
            w.setCurrentIndex(max(0, w.findData(v)))
        elif isinstance(w, QCheckBox):
            w.setChecked(bool(v))
        elif isinstance(w, QLineEdit):
            w.setText(str(v))
        elif isinstance(w, QPlainTextEdit):
            w.setPlainText(str(v))
        elif isinstance(w, Files):
            w.set(v)
        else:
            w.setValue(v)

    def values(self):
        def val(w):
            if isinstance(w, QComboBox):
                return w.currentData()
            if isinstance(w, QCheckBox):
                return w.isChecked()
            if isinstance(w, QLineEdit):
                return w.text().strip()
            if isinstance(w, QPlainTextEdit):
                return w.toPlainText().strip()
            return w.value()

        return {k: val(w) for k, w in self.fields.items()}


class Advanced(Panel):
    def __init__(self, page, step=None):
        self.step = step
        self.model = step["model"] if step else page.model.currentText()
        super().__init__(page, tr("영상 고급 설정  ·  ") + self.model)
        self.tab(
            tr("생성"),
            tr("0은 엔진 기본값입니다. CFG 1에서는 네거티브 프롬프트의 효과가 없을 수 있습니다. 지원 여부는 체크포인트마다 다릅니다."),
        )
        if is_turbo(self.model):
            self.form.addRow(
                button(tr("10Eros 실험 설정 적용 · LCM / Simple / 8"), self.turbo)
            )
        self.add("steps", tr("생성 단계"), (1, 200), 8 if is_turbo(self.model) else 20)
        self.add("sampling-method", tr("샘플러"), [""] + SAMPLERS)
        self.add("scheduler", tr("스케줄러"), [""] + SCHEDULES)
        self.add("cfg-scale", tr("CFG 강도"), (0.0, 50.0, 0.1), 1)
        self.add("negative", tr("제외할 내용"), "long")
        for k, t in [
            ("flow-shift", "Flow shift"),
            ("eta", "Eta"),
            ("guidance", "Guidance"),
            ("img-cfg-scale", tr("이미지 CFG")),
            ("strength", tr("이미지 강도")),
        ]:
            self.add(k, t, (0.0, 1.0 if k == "strength" else 50.0, 0.05))
        self.add("sigmas", tr("사용자 시그마"), "text").setPlaceholderText(
            tr("쉼표로 구분 · 예시 1,0.5,0")
        )
        self.add("rng", tr("난수 방식"), ["cpu", "cuda", "std_default"])
        self.add("sampler-rng", tr("샘플러 난수"), ["", "cpu", "cuda", "std_default"])
        self.add("compression-quality", tr("AVI 압축 품질"), (1, 100), 90)
        self.tab(
            tr("길이 · 대기열"),
            tr("영상은 24 FPS로 생성합니다. 직접 입력하면 5 + 17n 프레임으로 올림합니다. 긴 영상은 메모리 부족으로 실패할 수 있습니다."),
        )
        n = self.add("frames", tr("직접 입력 · 0은 기본 목록"), (0, 10000))
        self.duration = note("")
        self.form.addRow(self.duration)
        n.valueChanged.connect(self.length)
        self.add("repeat", tr("장면별 반복 횟수"), (1, 100), 1)
        self.add("jobs", tr("다음 장면 · 한 줄씩"), "long").setPlaceholderText(
            tr("기본 프롬프트 다음에 실행합니다. 지정한 시드는 작업마다 1씩 증가합니다.")
        )
        self.add("chain", tr("마지막 프레임으로 다음 장면 시작"), "bool")
        self.add("join", tr("완료 후 MP4로 합치기"), "bool")
        self.form.addRow(
            note(
                tr("중지하면 대기 중인 작업도 취소됩니다. 완료된 원본은 남습니다. 잠재 데이터로 두 장면을 연결하려면 엔진 도구의 av-continuation을 사용하세요.")
            )
        )
        self.tab(
            tr("참조 · LoRA"),
            tr("첫 이미지는 메인 화면에서 선택하세요. 시작·종료 프레임과 다중 참조는 별도 모드입니다. 참조는 Ref2VA 가중치가 필요하며 10Eros 하이브리드 호환성은 실험적입니다."),
        )
        image = "Images (*.png *.jpg *.jpeg *.bmp *.webp)"
        self.add("end", tr("마지막 이미지"), Files(False, image))
        self.add(
            "checkpoint", tr("대체 H3 모델"), Files(False, "Model (*.gguf *.safetensors)")
        )
        self.add("ref-image", tr("참조 이미지"), Files(True, image))
        self.add("ref-video", tr("참조 영상"), Files(True, "Video (*.avi *.webm *.webp)"))
        self.add("ref-video-audio", tr("영상별 대체 소리"), Files(True, "Audio (*.wav)"))
        self.add("ref-audio", tr("별도 참조 음성"), Files(True, "Audio (*.wav)"))
        self.add(
            "lora", tr("H3용 LoRA 여러 개"), Files(True, "LoRA (*.safetensors *.gguf)")
        )
        self.add("weight", tr("LoRA 공통 강도"), (-4.0, 4.0, 0.05), 1)
        self.add("lora-apply-mode", tr("LoRA 방식"), ["", "auto", "merge", "forward"])
        self.tab(
            tr("메모리"),
            tr("현재 장치에 맞춰 기본값으로 시작하세요. VRAM -1은 기존 하네스 설정입니다. GPU 전용 최적화는 백엔드에 따라 지원되지 않을 수 있습니다."),
        )
        self.add("max-vram", tr("VRAM 예산 · GiB"), (-1, 256), -1)
        self.add("max-ram", tr("RAM 예산 · GiB"), (0, 1024))
        self.add("threads", tr("CPU 스레드 · 0 자동"), (0, 512))
        for k, t in [
            ("mmap", tr("메모리 매핑")),
            ("offload-to-cpu", tr("CPU로 가중치 이동")),
            ("disable-prefetch", tr("미리 읽기 끄기")),
            ("disable-segmented-compute", tr("분할 연산 끄기")),
            ("eager-load", tr("즉시 로딩")),
        ]:
            self.add(k, t, "bool", k == "mmap")
        self.add(
            "backend", tr("연산 장치"), ["", "vulkan0", "cpu", "vae=cpu", "te=cpu,vae=cpu"]
        )
        self.add("params-backend", tr("가중치 위치"), ["", "cpu", "disk", "vulkan0"])
        self.add("auto-fit", tr("자동 배치"), ["", "on", "off"])
        self.add(
            "attn-type", tr("어텐션"), ["", "flash", "int8", "sage", "sol", "spark", "off"]
        )
        self.add("linear-type", tr("선형 연산"), ["", "i8", "raw"])
        for k in ("conv-direct", "batched-cfg"):
            self.add(k, k, ["", "on", "off"])
        self.tab(
            tr("타일 · 캐시"),
            tr("VAE 타일은 메모리 사용을 줄입니다. 시간 타일 및 캐시는 지원하는 모델에서만 적용됩니다."),
        )
        self.add("vae-tiling", tr("공간 타일"), "bool")
        self.add("tile", tr("타일 한 변 · px"), [128, 192, 256, 384, 512, 768, 1024], 256)
        self.add("overlap", tr("공간 겹침"), (0.0, 0.95, 0.05), 0.5)
        self.add("temporal-tiling", tr("시간 타일"), "bool")
        self.add("temporal", tr("시간 타일 크기"), (2, 512), 4)
        self.add("toverlap", tr("시간 겹침"), (0, 511), 1)
        self.add(
            "cache-mode",
            tr("캐시"),
            [
                "",
                "easycache",
                "dbcache",
                "taylorseer",
                "cache-dit",
                "spectrum",
                "ucache",
            ],
        )
        for k, t in [
            ("cache-option", tr("캐시 인자")),
            ("extra-sample-args", tr("샘플러 인자")),
            ("model-args", tr("모델 인자")),
        ]:
            self.add(k, t, "text").setPlaceholderText("key=value,key=value")
        self.tab(
            tr("미리보기"),
            tr("생성 중 엔진이 중간 AVI를 출력할 때 표시합니다. VAE는 추가 메모리를 사용합니다. 미리보기를 지원하지 않으면 자동으로 장면이 표시되지 않습니다."),
        )
        self.add("preview", tr("미리보기 방식"), ["", "proj", "vae", "tae"])
        self.add("tae", tr("TAE 모델"), Files(False, "TAE (*.safetensors *.gguf)"))
        self.add("interval", tr("갱신 간격 · 단계"), (1, 200), 2)
        self.add("noisy", tr("노이즈 포함"), "bool")
        self.defaults = self.values()
        if step:
            self.tabs.setTabVisible(1, False)
            self.tabs.setTabVisible(5, False)
        for k, v in (step["options"] if step else page.options()).items():
            if k in self.fields:
                try:
                    self.set(k, v)
                except (TypeError, ValueError):
                    pass
        self.length()
        self.box.addWidget(
            note(
                tr("선택한 파일 경로와 설정은 이 영상 단계에만 저장합니다. 길이는 오른쪽 단계 설정에서 바꿉니다.")
                if step
                else tr("모델별 설정을 이 PC에 저장합니다. 파일 경로, 프롬프트, 길이, 대기열은 현재 세션에만 유지됩니다.")
            )
        )
        row = QHBoxLayout()
        row.addWidget(button(tr("기본값 복원"), self.reset))
        row.addStretch()
        row.addWidget(button(tr("취소"), self.reject))
        row.addWidget(button(tr("저장 및 적용"), self.accept))
        self.box.addLayout(row)

    def length(self):
        n = self.fields["frames"].value()
        self.duration.setText(
            tr("{0} 프레임 · {1:.2f}초", aligned(n), aligned(n) / 24)
            if n
            else tr("메인 화면의 길이 사용")
        )

    def turbo(self):
        for k, v in (("steps", 8), ("sampling-method", "lcm"), ("scheduler", "simple")):
            self.set(k, v)

    def reset(self):
        for k, v in self.defaults.items():
            self.set(k, v)

    def accept(self):
        o = self.values()
        if self.step:
            self.selection = {
                k: v
                for k, v in o.items()
                if k
                not in (
                    "frames",
                    "jobs",
                    "repeat",
                    "join",
                    "chain",
                    "preview",
                    "tae",
                    "interval",
                    "noisy",
                )
            }
            QDialog.accept(self)
            return
        if o.get("preview") == "tae" and not o.get("tae"):
            QMessageBox.warning(self, tr("설정 확인"), tr("TAE 모델 파일을 선택하세요."))
            return
        try:
            save_profile(self.page.profile_path, self.model, o)
        except OSError as exc:
            QMessageBox.warning(self, tr("저장 실패"), str(exc))
            return
        self.page.profiles[self.model] = o
        self.page.refresh()
        super().accept()


class Runner(QDialog):
    """Modal so a second GPU job can't start in the same window."""

    def __init__(self, parent, commands, folder, title):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(740, 450)
        self.jobs = list(commands)
        self.folder = folder
        self.total = len(commands)
        self.proc = None
        self.success = False
        self.box = QVBoxLayout(self)
        self.status = note("")
        self.box.addWidget(self.status)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(2000)
        self.box.addWidget(self.log)
        self.stop = button(tr("중지"), self.reject)
        self.box.addWidget(self.stop)
        self.next()

    def next(self):
        cmd = self.jobs.pop(0)
        self.status.setText(
            f"{self.total - len(self.jobs)} / {self.total}  ·  {Path(cmd[0]).name}  ·  {self.folder}"
        )
        p = self.proc = QProcess(self)
        p.setWorkingDirectory(str(self.folder))
        p.setProcessChannelMode(QProcess.MergedChannels)
        p.readyReadStandardOutput.connect(self.read)
        p.finished.connect(self.done)
        p.errorOccurred.connect(self.error)
        p.start(cmd[0], cmd[1:])

    def read(self):
        if self.proc:
            self.log.appendPlainText(
                bytes(self.proc.readAllStandardOutput())
                .decode("utf8", "replace")
                .strip()
            )

    def error(self, e):
        if e == QProcess.FailedToStart:
            self.log.appendPlainText(self.proc.errorString())
            self.done(-1)

    def done(self, code, status=QProcess.NormalExit):
        self.read()
        self.proc.deleteLater()
        self.proc = None
        self.success = code == 0 and status == QProcess.NormalExit
        if self.success and self.jobs:
            self.next()
            return
        self.status.setText(
            (tr("완료") if self.success else tr("실패 · {0}", code)) + "  ·  " + str(self.folder)
        )
        self.stop.setText(tr("닫기"))

    def reject(self):
        if self.proc:
            self.jobs.clear()
            self.proc.kill()
            self.stop.setEnabled(False)
            self.proc.finished.connect(lambda *_: QDialog.reject(self))
        else:
            super().reject()


def export(page, clips, opts):
    folder = page.folder / "Exports" / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    frames = sum(len(index_video(p)[1]) for p in clips)
    cmds, dest = media_jobs(page.w.store.root, clips, folder, frames=frames, **opts)
    if any(seedvr2.is_job(cmd) for cmd in cmds):
        seedvr2.prepare(page.w)
    try:
        runner = Runner(page, cmds, folder, tr("로컬 내보내기"))
        runner.exec()
    finally:
        seedvr2.clean_intermediates(folder)
    if runner.success and any(
        p.stat().st_size for p in folder.glob(dest.name.replace("%06d", "*"))
    ):
        page.info.setText(tr("내보내기 완료 · ") + str(folder))
        return True
    page.info.setText(tr("내보내기 중지 또는 실패 · 원본은 유지됩니다."))
    return False


class Export(Panel):
    def __init__(self, page):
        super().__init__(page, tr("영상 내보내기"))
        self.tab(
            tr("변환 · 보간"),
            tr("최근 영상에서 선택한 원본을 유지합니다. 여러 영상을 선택하면 아래에 표시된 순서로 합칩니다. 같은 해상도와 오디오 구성을 사용하세요."),
        )
        self.form.addRow(note(str(page.result or tr("아래에서 영상을 선택하세요."))))
        self.add("clips", tr("대신 사용할 AVI"), Files(True, "AVI (*.avi)"))
        self.add(
            "fmt", tr("저장 형식"), ["mp4", "webm", "webp", "avi", "png", "jpg", "wav"]
        )
        self.add("fps", tr("출력 FPS"), [24, 30, 48, 60, 120])
        method = self.add("method", tr("프레임 처리"), ["motion", "repeat", "RIFE"])
        for i, t in enumerate(
            [tr("FFmpeg 움직임 보간 · CPU"), tr("프레임 복제"), tr("RIFE · 로컬 모델 필요")]
        ):
            method.setItemText(i, t)
        scale = self.add("scale", tr("해상도 키우기 (배)"), [1, 2, 3, 4])
        for key, factor in seedvr2.SCALES.items():
            scale.addItem(f"SeedVR2 · {factor}× (CUDA)", key)
        self.add("quality", tr("MP4 / WebM CRF · 낮을수록 고품질"), (0, 51), 18)
        self.add(
            "audio",
            tr("교체 오디오"),
            Files(False, "Audio (*.wav *.mp3 *.aac *.m4a *.flac *.ogg)"),
        )
        self.add("mute", tr("음소거"), "bool")
        try:
            self.form.addRow(note("FFmpeg · " + str(ffmpeg(page.w.store.root))))
        except ValueError as e:
            self.form.addRow(note(str(e)))
        if (
            not (page.w.store.root / "Image/rife/rife-ncnn-vulkan.exe").is_file()
            or not (page.w.store.root / "Image/rife/rife-v4.6").is_dir()
        ):
            method.model().item(2).setEnabled(False)
            method.setItemText(2, tr("RIFE · 미설치"))
        self.form.addRow(
            note(
                tr("RIFE는 Image/rife/rife-ncnn-vulkan.exe 및 rife-v4.6 폴더가 필요합니다. 이미지 시퀀스와 WebP는 무음입니다.")
            )
        )
        self.box.addWidget(button(tr("별도 폴더에 내보내기"), self.run))

    def run(self):
        opts = self.values()
        clips = opts.pop("clips") or ([self.page.result] if self.page.result else [])
        try:
            if not clips:
                raise ValueError(tr("원본 영상을 선택하세요."))
            if len({index_video(Path(p))[::2] for p in clips}) > 1:
                raise ValueError(tr("화면 크기와 소리 구성이 같은 AVI를 선택하세요."))
            if export(self.page, [Path(p) for p in clips], opts):
                self.accept()
        except (ValueError, OSError) as e:
            QMessageBox.warning(
                self, tr("내보내기"), str(e) or tr("24 FPS MJPEG AVI 영상을 선택하세요.")
            )
