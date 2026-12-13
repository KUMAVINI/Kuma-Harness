"""On-demand Windows hardware telemetry. Never reads project or process contents."""

import ctypes as ct
from ctypes import wintypes as wt
import time
import winreg
from collections import deque

import psutil
from lang import CODE, LANGUAGES, tr
from PySide6.QtCore import Qt, QTimer, QThread, Signal, QSettings, QPointF
from PySide6.QtGui import QColor, QPainter, QPen, QPainterPath, QLinearGradient
from PySide6.QtWidgets import *
from interface import Combo, frame, label, btn, icon

GIB = 1024**3
MIB = 1024**2
INTERVALS = (1, 2, 5)
# Readable whichever language is active.
LANGUAGE_LABEL = "Language · 언어 · 语言"


def prefs():
    return QSettings("kuma-harness", "Desktop")


def interval():
    n = prefs().value("interval", 2, type=int)
    return n if n in INTERVALS else 2


def reg(path, key, default):
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as h:
            return winreg.QueryValueEx(h, key)[0]
    except OSError:
        return default


def drive_number(letter):
    # IOCTL_STORAGE_GET_DEVICE_NUMBER maps a volume to psutil's PhysicalDriveN.
    api = ct.WinDLL("kernel32", use_last_error=True)
    api.CreateFileW.restype = wt.HANDLE
    api.CreateFileW.argtypes = [
        wt.LPCWSTR,
        wt.DWORD,
        wt.DWORD,
        ct.c_void_p,
        wt.DWORD,
        wt.DWORD,
        wt.HANDLE,
    ]
    api.CloseHandle.argtypes = [wt.HANDLE]
    h = api.CreateFileW("\\\\.\\" + letter, 0, 7, None, 3, 0, None)
    if h == ct.c_void_p(-1).value:
        return None
    try:
        info = (wt.DWORD * 3)()
        returned = wt.DWORD()
        if api.DeviceIoControl(
            wt.HANDLE(h),
            0x2D1080,
            None,
            0,
            ct.byref(info),
            ct.sizeof(info),
            ct.byref(returned),
            None,
        ):
            return "PhysicalDrive" + str(info[1])
    finally:
        api.CloseHandle(h)


def gpu_read():
    try:
        import pynvml as nv

        nv.nvmlInit()
    except Exception:
        return {}
    try:
        h = nv.nvmlDeviceGetHandleByIndex(0)
        mem = nv.nvmlDeviceGetMemoryInfo(h)
        result = dict(name=nv.nvmlDeviceGetName(h), used=mem.used, total=mem.total)
        try:
            result["load"] = nv.nvmlDeviceGetUtilizationRates(h).gpu
        except nv.NVMLError:
            pass
        try:
            result["temp"] = nv.nvmlDeviceGetTemperature(h, nv.NVML_TEMPERATURE_GPU)
        except nv.NVMLError:
            pass
        return result
    except nv.NVMLError:
        return {}
    finally:
        nv.nvmlShutdown()


def cpu_delta(a, b):
    total = (b.user - a.user) + (b.system - a.system) + (b.idle - a.idle)
    return (
        max(0, min(100, 100 * (1 - (b.idle - a.idle) / total))) if total > 0 else None
    )


class Sampler(QThread):
    ready = Signal(object)
    error = Signal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.previous = None
        self.mapping = {}

    def run(self):
        try:
            if not self.previous:
                self.previous = self.counts()
                self.msleep(300)
            now, cpu, io = self.counts()
            t0, last, old = self.previous
            self.previous = (now, cpu, io)
            drives = []
            for disk in psutil.disk_partitions():
                if "fixed" not in disk.opts:
                    continue
                try:
                    usage = psutil.disk_usage(disk.mountpoint)
                except OSError:
                    continue
                letter = disk.device[:2]
                if letter not in self.mapping:
                    self.mapping[letter] = drive_number(letter)
                key = self.mapping[letter]
                read = write = None
                if key in io and key in old and now > t0:
                    read = (
                        max(0, io[key].read_bytes - old[key].read_bytes)
                        / (now - t0)
                        / MIB
                    )
                    write = (
                        max(0, io[key].write_bytes - old[key].write_bytes)
                        / (now - t0)
                        / MIB
                    )
                drives.append((letter, usage, read, write))
            self.ready.emit(
                (
                    cpu_delta(last, cpu),
                    psutil.virtual_memory(),
                    psutil.swap_memory(),
                    gpu_read(),
                    drives,
                )
            )
        except Exception as e:
            self.error.emit(str(e))

    def counts(self):
        return (
            time.monotonic(),
            psutil.cpu_times(),
            psutil.disk_io_counters(perdisk=True) or {},
        )


class Trend(QWidget):
    def __init__(self, color):
        super().__init__()
        self.color = QColor(color)
        self.values = deque()
        self.setFixedHeight(43)

    def add(self, value):
        now = time.monotonic()
        while self.values and now - self.values[0][0] > 60:
            self.values.popleft()
        if value is not None:
            self.values.append((now, min(100, max(0, value))))
        self.update()

    def paintEvent(self, e):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        w = self.width() - 6
        h = self.height() - 6
        painter.setPen(QColor("#353a45"))
        for y in (3, h // 2 + 3, h + 3):
            painter.drawLine(3, y, w + 3, y)
        if not self.values:
            return
        end = self.values[-1][0]
        points = [
            QPointF(3 + w * (1 - (end - t) / 60), 3 + h * (1 - v / 100))
            for t, v in self.values
        ]
        line = QPainterPath(points[0])
        for pt in points[1:]:
            line.lineTo(pt)
        area = QPainterPath(line)
        area.lineTo(w + 3, h + 3)
        area.lineTo(points[0].x(), h + 3)
        area.closeSubpath()
        grad = QLinearGradient(0, 0, 0, h + 3)
        top = QColor(self.color)
        top.setAlpha(85)
        grad.setColorAt(0, top)
        grad.setColorAt(1, Qt.transparent)
        painter.fillPath(area, grad)
        painter.setPen(QPen(self.color, 2))
        painter.drawPath(line)
        painter.setBrush(self.color)
        painter.drawEllipse(points[-1], 2, 2)


class Meter(QFrame):
    def __init__(self, name, color):
        super().__init__()
        self.setObjectName("settings")
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 12, 16, 12)
        v.addWidget(label(name, "cardtitle"))
        self.number = label("—", "hero")
        self.number.setStyleSheet("color:" + color)
        self.detail = label(tr("측정 중"))
        self.graph = Trend(color)
        for x in (self.number, self.detail, self.graph):
            v.addWidget(x)

    def set(self, n, detail):
        self.number.setText(f"{n:.0f}%" if n is not None else "—")
        self.detail.setText(detail)
        self.graph.add(n)


def memory(used, total):
    return f"{used / GIB:.1f} / {total / GIB:.1f} GiB"


def settings_window(w):
    dlg = QDialog(w)
    dlg.setWindowTitle(tr("kuma-harness · 설정"))
    dlg.setMinimumWidth(525)
    v = QVBoxLayout(dlg)
    v.setContentsMargins(24, 22, 24, 22)
    v.setSpacing(15)
    v.addWidget(label(tr("설정"), "title"))
    box, f = frame("settings", 16, 12)
    v.addWidget(box)

    def line(k, val):
        r = QHBoxLayout()
        r.addWidget(label(k))
        r.addStretch()
        if isinstance(val, str):
            val = label(val, "author")
        r.addWidget(val)
        f.addLayout(r)

    ram = psutil.virtual_memory()
    swap = psutil.swap_memory()
    g = gpu_read()
    path = r"SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management"
    active = ", ".join(
        x.removeprefix("\\??\\") for x in reg(path, "ExistingPageFiles", [])
    )
    configured = reg(path, "PagingFiles", [])
    line(tr("물리 RAM 사용"), memory(ram.total - ram.available, ram.total))
    line(tr("사용 가능한 RAM"), f"{ram.available / GIB:.1f} GiB")
    if g:
        line(tr("VRAM 사용"), memory(g["used"], g["total"]))
    line(tr("활성 페이지 파일"), active or tr("없음"))
    line(tr("페이지 파일 사용"), memory(swap.used, swap.total))
    for value in configured:
        parts = value.rsplit(" ", 2)
        if len(parts) == 3 and parts[1].isdigit() and parts[2].isdigit():
            text = (
                f"{parts[0]}   ·   {int(parts[2]) / 1024:g} GiB"
                if int(parts[2])
                else parts[0] + tr("  ·  자동")
            )
        else:
            text = value
        line(tr("Windows 저장 설정"), text)
    if (
        configured
        and active
        and all(x.split()[0].lower() not in active.lower() for x in configured)
    ):
        v.addWidget(
            label(
                tr("활성 파일과 저장된 설정이 다릅니다. 재부팅 후 다시 확인하세요."),
                "language",
            )
        )
    form = QFormLayout()
    form.setVerticalSpacing(12)
    v.addLayout(form)
    default = Combo()
    default.addItems([w.model.itemText(i) for i in range(w.model.count())])
    default.setCurrentText(prefs().value("default_model", "Compact"))
    period = Combo()
    period.addItems([tr("{0}초", n) for n in INTERVALS])
    period.setCurrentIndex(INTERVALS.index(interval()))
    language = Combo()
    for code, name in LANGUAGES.items():
        language.addItem(name, code)
    saved_language = prefs().value("language", CODE)
    if saved_language not in LANGUAGES:
        saved_language = CODE
    language.setCurrentIndex(language.findData(saved_language))
    form.addRow(LANGUAGE_LABEL, language)
    form.addRow(tr("시작할 때 선택할 모델"), default)
    form.addRow(tr("성능 분석 갱신 간격"), period)
    buttons = QHBoxLayout()

    def permissions():
        w.open_tools()

    access = btn(tr("파일·도구 권한"), permissions, "plug", "soft")
    access.setEnabled(not w.busy)
    buttons.addWidget(access)
    buttons.addStretch()
    cancel = btn(tr("취소"), dlg.reject)
    save = btn(tr("설정 저장"), dlg.accept, kind="primary")
    for button in (access, cancel, save):
        button.setAutoDefault(False)
    buttons.addWidget(cancel)
    buttons.addWidget(save)
    note = label(tr("시작 모델과 언어는 다음 실행부터 적용됩니다."), "language")
    note.setWordWrap(True)
    v.addWidget(note)
    v.addLayout(buttons)

    def values():
        return {
            "default_model": default.currentText(),
            "interval": INTERVALS[period.currentIndex()],
            "language": language.currentData(),
        }

    original = values()
    save.setEnabled(False)
    for box in (default, period, language):
        box.currentIndexChanged.connect(lambda _: save.setEnabled(values() != original))
    while dlg.exec():
        config = prefs()
        changes = {k: v for k, v in values().items() if v != original[k]}
        if not changes:
            return
        previous = {k: config.value(k) for k in changes}
        for key, value in changes.items():
            config.setValue(key, value)
        config.sync()
        if config.status() != QSettings.NoError:
            for key, value in previous.items():
                if value is None:
                    config.remove(key)
                else:
                    config.setValue(key, value)
            config.sync()
            QMessageBox.warning(
                w,
                tr("설정 저장"),
                tr("설정을 저장하지 못했습니다. 쓰기 권한을 확인하세요."),
            )
            continue
        break
    else:
        return
    if w.metrics and w.metrics.timer.isActive():
        w.metrics.set_rate()
    w.status.setText(tr("설정을 저장했습니다."))
    if (
        "language" in changes
        and language.currentData() != CODE
        and not w.busy
        and QMessageBox.question(
            w,
            tr("언어 변경"),
            tr("언어를 바꾸려면 다시 시작해야 합니다. 지금 다시 시작할까요?"),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        == QMessageBox.Yes
    ):
        w.restart = True
        w.close()


class Performance(QWidget):
    sampled = Signal(object)

    def __init__(self, w):
        super().__init__(w)
        self.paused = False
        self.worker = Sampler(self)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.request)
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 18, 22, 20)
        v.setSpacing(12)
        h = QHBoxLayout()
        h.addWidget(label(tr("성능 분석"), "title"))
        h.addStretch()
        self.info = label("")
        h.addWidget(self.info)
        self.pause = btn(tr("일시 정지"), self.toggle, kind="soft")
        h.addWidget(self.pause)
        v.addLayout(h)
        self.hardware = label(tr("시스템 정보를 확인하고 있습니다."))
        self.hardware.setWordWrap(True)
        v.addWidget(self.hardware)
        cards = QHBoxLayout()
        cards.setSpacing(10)
        v.addLayout(cards)
        self.meters = []
        for name, color in zip(
            ("CPU", "GPU", "RAM", "VRAM"), ("#8cc6ff", "#ffb36d", "#86dabd", "#d8acff")
        ):
            card = Meter(name, color)
            cards.addWidget(card, 1)
            self.meters.append(card)
        self.detail = label("")
        v.addWidget(self.detail)
        v.addWidget(label(tr("저장 공간과 디스크 입출력"), "cardtitle"))
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            [
                tr("드라이브"),
                tr("공간 사용률"),
                tr("사용 / 전체"),
                tr("읽기 MiB/s"),
                tr("쓰기 MiB/s"),
            ]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeToContents
        )
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setShowGrid(False)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setStyleSheet(
            "QHeaderView::section{background:#252933;color:#bec7d6;border:0;padding:9px} QTableWidget{background:#1c1f27;border-radius:8px} QTableWidget::item{border-bottom:1px solid #2b2e37}"
        )
        v.addWidget(self.table, 1)
        self.note = label(
            tr(
                "PC 전체 기준입니다. 입출력은 물리 디스크 단위이며 같은 디스크의 파티션에는 같은 속도가 표시됩니다."
            )
        )
        self.note.setWordWrap(True)
        v.addWidget(self.note)
        self.worker.ready.connect(self.update_data)
        self.worker.error.connect(self.note.setText)

    def request(self):
        if not self.worker.isRunning():
            self.worker.start()

    def set_rate(self):
        self.timer.setInterval(interval() * 1000)
        self.info.setText(tr("최근 60초   ·   {0}초 간격", interval()))

    def toggle(self):
        self.paused = self.timer.isActive()
        if self.paused:
            self.timer.stop()
            self.pause.setText(tr("계속 측정"))
        else:
            self.begin()

    def begin(self):
        if not self.worker.isRunning():
            self.worker.previous = None
        for m in self.meters:
            m.graph.values.clear()
        self.pause.setText(tr("일시 정지"))
        self.set_rate()
        self.timer.start()
        self.request()

    def set_active(self, active):
        """The overview and the full monitor share one sampling session."""
        if not active:
            self.timer.stop()
        elif not self.paused and not self.timer.isActive():
            self.begin()

    def update_data(self, sample):
        if not self.timer.isActive():
            return
        load, ram, swap, g, drives = sample
        processor = reg(
            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            "ProcessorNameString",
            "CPU",
        )
        self.hardware.setText(
            processor.strip() + "   /   " + g.get("name", tr("NVIDIA 정보 없음"))
        )
        self.meters[0].set(load, tr("{0}개 논리 프로세서", psutil.cpu_count()))
        self.meters[1].set(
            g.get("load"), f"{g['temp']} °C" if "temp" in g else tr("온도 정보 없음")
        )
        self.meters[2].set(ram.percent, memory(ram.total - ram.available, ram.total))
        self.meters[3].set(
            100 * g["used"] / g["total"] if g else None,
            memory(g["used"], g["total"]) if g else tr("측정 불가"),
        )
        self.detail.setText(
            tr(
                "사용 가능 RAM  {0:.1f} GiB     ·     페이지 파일  {1}     ·     {2} 갱신",
                ram.available / GIB,
                memory(swap.used, swap.total),
                time.strftime("%H:%M:%S"),
            )
        )
        self.sampled.emit(drives)
        self.table.setRowCount(len(drives))
        for i, (letter, usage, read, write) in enumerate(drives):
            for j, val in enumerate(
                [
                    letter,
                    None,
                    memory(usage.used, usage.total),
                    f"{read:.2f}" if read is not None else "—",
                    f"{write:.2f}" if write is not None else "—",
                ]
            ):
                if j == 1:
                    bar = self.table.cellWidget(i, j)
                    if not bar:
                        bar = QProgressBar()
                        bar.setAlignment(Qt.AlignCenter)
                        bar.setStyleSheet(
                            "QProgressBar{margin:8px 4px;color:white;font-weight:700}QProgressBar::chunk{background:#396d63}"
                        )
                        self.table.setCellWidget(i, j, bar)
                    bar.setValue(round(usage.percent))
                    bar.setToolTip(tr("여유 공간 {0:.1f} GiB", usage.free / GIB))
                else:
                    item = QTableWidgetItem(val)
                    item.setTextAlignment(Qt.AlignCenter)
                    self.table.setItem(i, j, item)
