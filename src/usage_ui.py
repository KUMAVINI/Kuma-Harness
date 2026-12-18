"""Local inference metrics. No message text, paths, tool arguments or images."""

import math
import sqlite3
import time
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen, QPolygonF, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QTabBar,
    QTableWidget,
    QTableWidgetItem,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from interface import Combo, btn, frame, icon, label
from lang import tr
from monitor import Performance, Trend, memory


def number(value):
    if type(value) in (int, float) and 0 <= value < 10**15 and math.isfinite(value):
        return value


def count(value):
    return value if type(value) is int and 0 <= value < 10**12 else None


class UsageLog:
    def __init__(self, app):
        self.path = app / "usage.sqlite3"
        self.failed = False

    def language(self, model, kind, started, usage, timings, first=None):
        usage = usage if isinstance(usage, dict) else {}
        timings = timings if isinstance(timings, dict) else {}
        details = usage.get("prompt_tokens_details")
        cached = (
            count(details.get("cached_tokens")) if isinstance(details, dict) else None
        )
        elapsed = number(timings.get("predicted_ms"))
        speed = number(timings.get("predicted_per_second"))
        # Strata excludes the first token from decode speed. Use its reported
        # rate and duration together, rather than counting network chunks.
        decoded = seconds = None
        if elapsed and speed:
            seconds = elapsed / 1000
            decoded = seconds * speed
        self.add(
            model,
            kind,
            started,
            count(usage.get("prompt_tokens")),
            count(usage.get("completion_tokens")),
            cached,
            decoded,
            seconds,
            first,
        )

    def image(self, model, started, edit):
        self.add(model, "modify" if edit else "image", started)

    def add(
        self,
        model,
        kind,
        started,
        inp=None,
        out=None,
        cached=None,
        decoded=None,
        seconds=None,
        first=None,
    ):
        duration = max(0, time.monotonic() - started)
        try:
            with closing(sqlite3.connect(self.path, timeout=0.4)) as db, db:
                db.execute("""CREATE TABLE IF NOT EXISTS calls(
                    day TEXT, model TEXT, kind TEXT, duration REAL,
                    inp INTEGER, out INTEGER, cached INTEGER,
                    decoded REAL, seconds REAL, first REAL)""")
                db.execute(
                    "INSERT INTO calls VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (
                        date.today().isoformat(),
                        model,
                        kind,
                        duration,
                        inp,
                        out,
                        cached,
                        decoded,
                        seconds,
                        first,
                    ),
                )
        except sqlite3.Error:
            self.failed = True  # A full disk must not discard a completed response.

    def summary(self, days=0, group="model", model=None, *, installed=None):
        if not self.path.exists():
            return [], [], None
        column = {"model": "model", "day": "day", "kind": "kind"}[group]
        start = (date.today() - timedelta(days=days - 1)).isoformat() if days else ""
        with closing(sqlite3.connect(self.path, timeout=0.5)) as db:
            db.execute("BEGIN")
            db.row_factory = sqlite3.Row
            models = [
                r[0]
                for r in db.execute("SELECT DISTINCT model FROM calls ORDER BY model")
            ]
            if installed is not None:
                models = [name for name in models if name in installed]
                if not models:
                    return [], [], None
                if model not in models:
                    model = None
            query = """COUNT(*) AS calls, SUM(inp) AS inp, SUM(out) AS out, SUM(inp+out) AS tokens,
                SUM(cached) AS cached, SUM(decoded)/SUM(seconds) AS speed,
                AVG(first) AS first, SUM(duration) AS duration,
                SUM(kind IN ('image','modify')) AS pictures,
                AVG(CASE WHEN kind IN ('image','modify') THEN duration END) AS image_time,
                COUNT(seconds) AS timed, COUNT(inp + out) AS metered
                FROM calls WHERE day>=? AND (? IS NULL OR model=?)"""
            args = (start, model, model)
            if installed is not None:
                query += " AND model IN (" + ",".join("?" for _ in models) + ")"
                args += tuple(models)
            total = db.execute("SELECT " + query, args).fetchone()
            order = "day DESC" if group == "day" else "calls DESC, 1"
            rows = db.execute(
                f"SELECT {column} AS name, {query} GROUP BY {column} ORDER BY {order}",
                args,
            ).fetchall()
            return models, rows, total


def fmt(n, digits=0):
    return "—" if n is None else f"{n:,.{digits}f}"


def duration(n):
    if n is None:
        return "—"
    minutes, seconds = divmod(round(n), 60)
    return f"{minutes // 60:02}:{minutes % 60:02}:{seconds:02}"


class MetricItem(QTableWidgetItem):
    def __lt__(self, other):
        return self.data(Qt.UserRole) < other.data(Qt.UserRole)


class UsageChart(QWidget):
    """Plot local dates at their calendar distance and never invent missing speeds."""

    def __init__(self, timeline=False):
        super().__init__()
        self.timeline = timeline
        self.setMouseTracking(True)
        self.setMinimumHeight(190)
        self.points = []
        self.hits = []
        self.hover = -1
        self.digits = 0

    def set_data(self, rows, metric, names, days):
        self.digits = (
            2 if metric in ("first", "image_time") else 1 if metric == "speed" else 0
        )
        self.hover = -1
        self.hits = []
        self.points = [(names.get(r["name"], r["name"]), r[metric]) for r in rows]
        self.color = QColor(
            {
                "speed": "#8bc1ff",
                "pictures": "#c6a3ff",
                "out": "#ffbd80",
                "first": "#8bc1ff",
                "image_time": "#c6a3ff",
            }.get(metric, "#79e1bf")
        )
        if self.timeline:
            self.points.sort()
            today = date.today()
            self.start = (
                today - timedelta(days=days - 1)
                if days
                else (date.fromisoformat(self.points[0][0]) if self.points else today)
            )
            self.span = max(0, (today - self.start).days)
            self.title = tr("일별 추이")
        else:
            self.points = sorted(
                ((k, v) for k, v in self.points if v is not None),
                key=lambda pair: pair[1],
                reverse=True,
            )[:5]
            self.title = tr("사용량 비교 · 상위 5개")
        self.update()

    def mouseMoveEvent(self, event):
        if not self.hits:
            return
        pos = event.position()
        index = min(
            range(len(self.hits)),
            key=lambda i: (
                abs(self.hits[i].x() - pos.x())
                if self.timeline
                else abs(self.hits[i].y() - pos.y())
            ),
        )
        self.hover = index
        key, value = self.points[index]
        QToolTip.showText(
            event.globalPosition().toPoint(), f"{key}   {fmt(value, self.digits)}", self
        )
        self.update()

    def leaveEvent(self, event):
        self.hover = -1
        QToolTip.hideText()
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.setPen(QColor("#30343f"))
        p.setBrush(QColor("#22252e"))
        p.drawRoundedRect(1, 1, w - 2, h - 2, 12, 12)
        font = p.font()
        font.setPixelSize(13)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor("#e0e6ef"))
        p.drawText(18, 28, getattr(self, "title", ""))
        font.setBold(False)
        p.setFont(font)
        self.hits = []
        values = [v for _, v in self.points if v is not None]
        if not values:
            p.setPen(QColor("#a6b0c3"))
            p.drawText(self.rect(), Qt.AlignCenter, tr("측정된 값이 없습니다."))
        elif self.timeline:
            self.draw_days(p, w, h, max(values) or 1)
        else:
            self.draw_bars(p, w, h, max(values) or 1)
        p.end()

    def draw_bars(self, p, w, h, peak):
        font = p.font()
        font.setPixelSize(12)
        p.setFont(font)
        left = min(170, w // 3)
        right = w - max(
            72, p.fontMetrics().horizontalAdvance(fmt(peak, self.digits)) + 26
        )
        step = min(38, (h - 58) / len(self.points))
        for i, (key, value) in enumerate(self.points):
            y = 50 + step * (i + 0.5)
            self.hits.append(QPointF(left, y))
            p.setPen(QColor("#f6f8ff" if i == self.hover else "#c7cfdd"))
            p.drawText(
                18,
                int(y + 4),
                p.fontMetrics().elidedText(key, Qt.ElideMiddle, left - 30),
            )
            p.drawText(
                right,
                int(y - 10),
                w - right - 18,
                20,
                Qt.AlignRight | Qt.AlignVCenter,
                fmt(value, self.digits),
            )
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#373d49"))
            p.drawRoundedRect(QRectF(left, y - 5, right - left, 10), 5, 5)
            p.setBrush(self.color.lighter(120) if i == self.hover else self.color)
            if value:
                p.drawRoundedRect(
                    QRectF(left, y - 5, max(2, (right - left) * value / peak), 10), 5, 5
                )

    def draw_days(self, p, w, h, peak):
        font = p.font()
        font.setPixelSize(12)
        p.setFont(font)
        left = max(52, 26 + p.fontMetrics().horizontalAdvance(fmt(peak, self.digits)))
        right = w - 34
        bottom = h - 32
        height = bottom - 56
        for part in (0, 0.5, 1):
            y = round(bottom - height * part)
            p.setPen(QColor("#393e4a"))
            p.drawLine(left, y, right, y)
            p.setPen(QColor("#adb8ca"))
            if part != 0.5 or self.digits or peak % 2 == 0:
                p.drawText(
                    0,
                    y - 10,
                    left - 9,
                    20,
                    Qt.AlignRight | Qt.AlignVCenter,
                    fmt(peak * part, self.digits),
                )

        def x_at(day):
            return left + (right - left) * (day / self.span if self.span else 0.5)

        for i in sorted(
            {0, self.span // 2, self.span} if self.span > 1 else {0, self.span}
        ):
            d = self.start + timedelta(days=i)
            p.drawText(
                int(x_at(i)) - 33,
                bottom + 4,
                66,
                20,
                Qt.AlignCenter,
                d.strftime("%m/%d"),
            )
        shade = QColor(self.color)
        shade.setAlpha(95)
        fill = QLinearGradient(0, 56, 0, bottom)
        fill.setColorAt(0, shade)
        shade.setAlpha(10)
        fill.setColorAt(1, shade)
        prev = None
        for i, (key, value) in enumerate(self.points):
            day = (date.fromisoformat(key) - self.start).days
            x = x_at(day)
            point = QPointF(x, bottom - height * (value or 0) / peak)
            self.hits.append(point)
            if value is None:
                prev = None
                continue
            if prev and day == prev[0] + 1:
                p.setPen(Qt.NoPen)
                p.setBrush(fill)
                p.drawPolygon(
                    QPolygonF(
                        [
                            prev[1],
                            point,
                            QPointF(x, bottom),
                            QPointF(prev[1].x(), bottom),
                        ]
                    )
                )
                p.setPen(QPen(self.color, 2.3))
                p.drawLine(prev[1], point)
            elif (
                i + 1 == len(self.points)
                or self.points[i + 1][1] is None
                or (date.fromisoformat(self.points[i + 1][0]) - self.start).days
                != day + 1
            ):
                p.fillRect(QRectF(x - 9, point.y(), 18, bottom - point.y()), fill)
            if self.hover == i:
                p.setPen(QPen(QColor("#a5acb9"), 1, Qt.DashLine))
                p.drawLine(QPointF(x, 56), QPointF(x, bottom))
            prev = (day, point)
        for i, point in enumerate(self.hits):
            if self.points[i][1] is None:
                continue
            p.setPen(QPen(QColor("#22252e"), 1))
            p.setBrush(self.color)
            radius = 5 if i == self.hover else (3.7 if self.span < 40 else 2)
            p.drawEllipse(point, radius, radius)
        i = (
            self.hover
            if self.hover >= 0
            else max(j for j, (_, v) in enumerate(self.points) if v is not None)
        )
        key, value = self.points[i]
        p.setPen(self.color)
        p.drawText(
            4,
            12,
            w - 22,
            22,
            Qt.AlignRight | Qt.AlignVCenter,
            f"{key}    {fmt(value, self.digits)}",
        )


class LiveSummary(QWidget):
    """Compact readout of the same samples used in the performance page."""

    def __init__(self, performance):
        super().__init__()
        self.monitor = performance
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(9)
        line = QHBoxLayout()
        line.addWidget(label(tr("실시간 시스템"), "cardtitle"))
        self.info = label("")
        line.addWidget(self.info)
        line.addStretch()
        self.pause = btn("", self.toggle, kind="tiny")
        line.addWidget(self.pause)
        layout.addLayout(line)
        cards = QHBoxLayout()
        cards.setSpacing(12)
        layout.addLayout(cards)
        self.readings = []
        for name, meter in zip(("CPU", "GPU", "RAM", "VRAM"), performance.meters):
            panel, card = frame("settings", 0, 6)
            card.setContentsMargins(14, 10, 14, 10)
            top = QHBoxLayout()
            top.addWidget(label(name, "cardtitle"))
            detail = label("")
            detail.setAlignment(Qt.AlignCenter)
            detail.setStyleSheet("color:#bac5d6;font-size:12px")
            detail.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            top.addWidget(detail, 1)
            value = label("—", "cardtitle")
            value.setStyleSheet("color:" + meter.graph.color.name())
            top.addWidget(value)
            graph = Trend(meter.graph.color)
            graph.values = meter.graph.values
            graph.setFixedHeight(34)
            card.addLayout(top)
            card.addWidget(graph)
            cards.addWidget(panel, 1)
            self.readings.append((value, graph, detail))
        self.drives = label(tr("시스템 정보를 확인하고 있습니다."))
        self.drives.setStyleSheet("color:#8d97a9; font-size:12px")
        self.drives.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        layout.addWidget(self.drives)
        performance.sampled.connect(self.update_data)
        performance.worker.error.connect(self.drives.setText)

    def toggle(self):
        self.monitor.toggle()
        self.sync()

    def sync(self):
        self.pause.setText(self.monitor.pause.text())
        self.info.setText(
            tr("일시 정지") if self.monitor.paused else self.monitor.info.text()
        )

    def update_data(self, drives):
        self.sync()
        for i, ((value, graph, detail), meter) in enumerate(
            zip(self.readings, self.monitor.meters)
        ):
            text = meter.detail.text()
            if i >= 2:
                text = text.replace(" / ", "/")
            detail.setText(
                text
                if detail.fontMetrics().horizontalAdvance(text) <= detail.width()
                else text.split("/")[0] + " GiB"
                if "/" in text
                else ""
            )
            value.setText(meter.number.text())
            graph.parentWidget().setToolTip(meter.detail.text())
            graph.update()
        self.drive_text = (
            tr("공간 사용률")
            + "    "
            + "      ".join(
                f"{letter}  {usage.percent:.0f}%" for letter, usage, _, _ in drives
            )
        )
        self.drives.setToolTip(
            "\n".join(
                f"{letter}   {memory(usage.used, usage.total)}"
                for letter, usage, _, _ in drives
            )
        )
        self.drives.setText(self.drive_text)


CARD_COLORS = ("#ffcb96", "#8bc1ff", "#ffbd80", "#79e1bf", "#c6a3ff")
PERIODS = ((1, "오늘"), (7, "최근 7일"), (30, "최근 30일"), (0, "전체 기간"))


class UsageWindow(QDialog):
    """Two pages with one job each: the overview (cards, the trend, the PC now)
    and the models (a comparison and the full table)."""

    OVERVIEW, MODELS, PERFORMANCE = range(3)

    def __init__(self, w):
        super().__init__(w)
        self.log = w.usage
        self.catalog = w.catalog
        self.setWindowTitle(tr("kuma-harness · 사용 통계"))
        area = w.screen().availableGeometry()
        self.resize(min(1180, area.width() - 40), min(860, area.height() - 80))
        self.setMinimumSize(900, 730)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 16, 22, 18)
        outer.setSpacing(14)
        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.setDrawBase(False)
        self.tabs.setObjectName("usageTabs")
        self.tabs.setStyleSheet("""
            QTabBar#usageTabs {border-bottom:1px solid #393e48}
            QTabBar::tab {padding:10px 20px; margin-right:6px; border-bottom:3px solid transparent}
            QTabBar::tab:hover {background:#282b35}
            QTabBar::tab:selected {background:#302a27; color:#ffcc9f; border-bottom-color:#ffb473}
        """)
        outer.addWidget(self.tabs)
        self.usagePage = QWidget()
        self.performance = Performance(self)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.usagePage)
        self.pages.addWidget(self.performance)
        outer.addWidget(self.pages, 1)
        self.tabs.addTab(icon("overview", "#ffbc86"), tr("한눈에 보기"))
        self.tabs.addTab(icon("chart", "#80e3bf"), tr("모델 사용량"))
        self.tabs.addTab(icon("pulse", "#ffb36d"), tr("성능 분석"))
        self.tabs.setTabToolTip(self.OVERVIEW, tr("한눈에 보기") + " · Ctrl+Shift+U")
        self.tabs.setTabToolTip(self.PERFORMANCE, tr("실시간 성능 분석 · Ctrl+Shift+M"))
        QShortcut(
            "Ctrl+Shift+U",
            self,
            activated=lambda: self.tabs.setCurrentIndex(self.OVERVIEW),
        )
        QShortcut(
            "Ctrl+Shift+M",
            self,
            activated=lambda: self.tabs.setCurrentIndex(self.PERFORMANCE),
        )
        v = QVBoxLayout(self.usagePage)
        v.setContentsMargins(0, 2, 0, 0)
        v.setSpacing(16)

        # The period is one click: buttons, not a list.
        head = QHBoxLayout()
        head.setSpacing(8)
        self.period = Combo()  # Holds the choice; the buttons show it.
        self.period.hide()
        self.periodButtons = []
        segments = QHBoxLayout()
        segments.setSpacing(0)
        for i, (days, name) in enumerate(PERIODS):
            self.period.addItem(tr(name), days)
            b = QPushButton(tr(name))
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setObjectName("usagePeriod")
            b.clicked.connect(lambda _=False, i=i: self.period.setCurrentIndex(i))
            segments.addWidget(b)
            self.periodButtons.append(b)
        self.period.setCurrentIndex(1)
        self.period.currentIndexChanged.connect(self.show_period)
        self.show_period()
        head.addLayout(segments)
        head.addStretch()
        self.model = Combo()
        self.model.setMinimumWidth(170)
        self.model.setMaximumWidth(240)
        self.group = Combo()
        for name, key in [
            (tr("모델별"), "model"),
            (tr("작업별"), "kind"),
            (tr("날짜별"), "day"),
        ]:
            self.group.addItem(name, key)
        self.group.setMinimumWidth(110)
        for box in (self.period, self.model, self.group):
            box.currentIndexChanged.connect(self.refresh)
        head.addWidget(self.model)
        head.addWidget(self.group)
        refresh = btn(tr("새로고침"), self.refresh, kind="soft")
        head.addWidget(refresh)
        v.addLayout(head)

        # Five numbers, each with the detail that explains it.
        self.cardRow = QWidget()
        cards = QHBoxLayout(self.cardRow)
        cards.setContentsMargins(0, 0, 0, 0)
        cards.setSpacing(12)
        self.values, self.notes = [], []
        for caption, color in zip(
            (
                tr("모델 호출"),
                tr("입력 토큰"),
                tr("출력 토큰"),
                tr("평균 생성 속도"),
                tr("이미지 수"),
            ),
            CARD_COLORS,
        ):
            panel, layout = frame("settings", 0, 4)
            layout.setContentsMargins(16, 13, 16, 13)
            title = label(caption)
            title.setStyleSheet("color:#a3adbf; font-size:12px")
            layout.addWidget(title)
            value = label("—", "title")
            value.setStyleSheet(f"color:{color}; font-size:24px; font-weight:600")
            layout.addWidget(value)
            note = label("")
            note.setStyleSheet("color:#8d97a9; font-size:12px")
            note.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            layout.addWidget(note)
            self.values.append(value)
            self.notes.append(note)
            cards.addWidget(panel, 1)
        v.addWidget(self.cardRow)
        self.details = label("")  # Only when there is nothing to show.
        self.details.setWordWrap(True)
        self.details.setAlignment(Qt.AlignCenter)
        self.details.setStyleSheet("color:#a3adbf; padding:6px")
        v.addWidget(self.details)

        # The charts, with what they show next to them.
        chartHead = QHBoxLayout()
        chartHead.addWidget(label(tr("그래프"), "cardtitle"))
        chartHead.addStretch()
        self.metricBox = Combo()
        for caption, key in [
            (tr("모델 호출"), "calls"),
            (tr("총 토큰"), "tokens"),
            (tr("입력 토큰"), "inp"),
            (tr("출력 토큰"), "out"),
            (tr("평균 생성 속도") + " (t/s)", "speed"),
            (tr("첫 응답(초)"), "first"),
            (tr("이미지 수"), "pictures"),
            (tr("초/장"), "image_time"),
        ]:
            self.metricBox.addItem(caption, key)
        self.metricBox.setMinimumWidth(170)
        self.metricBox.currentIndexChanged.connect(self.refresh)
        chartHead.addWidget(self.metricBox)
        v.addLayout(chartHead)
        charts = QHBoxLayout()
        charts.setSpacing(12)
        self.trend = UsageChart(True)
        self.bars = UsageChart()
        charts.addWidget(self.trend, 3)
        charts.addWidget(self.bars, 2)
        v.addLayout(charts, 4)
        self.tokens = label("")  # Kept for older callers; the cards say it now.

        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setStyleSheet("""
            QTableWidget {background:#20232c; alternate-background-color:#23262f;
                border:1px solid #30343f; border-radius:10px}
            QHeaderView::section {background:#2a2e39; color:#c9d1e0; padding:8px 12px;
                border:none; border-bottom:1px solid #383d49; font-weight:600}
            QTableWidget::item {padding:6px 12px; border:none}
            QTableWidget::item:selected {background:#44372e; color:#ffdcbb}
        """)
        self.table.setColumnCount(9)
        self.table.setMinimumHeight(150)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeToContents)
        h.setMinimumSectionSize(84)
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        h.setHighlightSections(False)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        v.addWidget(self.table, 6)
        self.live = LiveSummary(self.performance)
        v.addWidget(self.live)
        self.note = label("")
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color:#7f899b; font-size:12px")
        v.addWidget(self.note)
        self.setStyleSheet("""
            QPushButton#usagePeriod {background:#252831; color:#b9c2d2; border:1px solid #363b47;
                padding:7px 16px; min-height:22px; border-radius:0}
            QPushButton#usagePeriod:hover {background:#2c303b}
            QPushButton#usagePeriod:checked {background:#3a2f27; color:#ffcc9f; border-color:#8a6243}
        """)
        self.periodButtons[0].setStyleSheet("border-top-left-radius:8px; border-bottom-left-radius:8px")
        self.periodButtons[-1].setStyleSheet("border-top-right-radius:8px; border-bottom-right-radius:8px")
        self.last_group = None
        self.tabs.currentChanged.connect(self.select_page)

    def show_period(self):
        for i, b in enumerate(self.periodButtons):
            b.setChecked(i == self.period.currentIndex())

    def showEvent(self, event):
        super().showEvent(event)
        self.select_page()

    def hideEvent(self, event):
        self.performance.set_active(False)
        super().hideEvent(event)

    def fit_columns(self):
        narrow = self.width() < 900
        self.table.setColumnHidden(8, narrow)
        self.table.setColumnHidden(5, narrow)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "table"):
            self.fit_columns()

    def select_page(self):
        page = self.tabs.currentIndex()
        overview = page == self.OVERVIEW
        self.pages.setCurrentWidget(
            self.performance if page == self.PERFORMANCE else self.usagePage
        )
        self.performance.set_active(self.isVisible() and page != self.MODELS)
        # The overview: cards, the trend, the PC now. The models: the comparison and the table.
        self.cardRow.setVisible(overview)
        self.trend.setVisible(overview)
        self.live.setVisible(overview)
        self.table.setVisible(not overview)
        self.live.sync()
        self.fit_columns()
        self.note.setVisible(not overview)
        self.refresh()

    def refresh(self):
        if self.tabs.currentIndex() == self.PERFORMANCE:
            return
        group = self.group.currentData()
        selected = self.model.currentData()
        self.catalog.scan()
        installed = set(self.catalog.base) | set(self.catalog.images)
        installed.update(
            entry["name"] for entry in self.catalog.items.values()
            if Path(entry["path"]).is_file()
        )
        try:
            models, rows, total = self.log.summary(
                self.period.currentData(), group, selected, installed=installed
            )
            days = self.period.currentData()
            daily = (
                rows if group == "day" else self.log.summary(days, "day", selected, installed=installed)[1]
            )
        except sqlite3.Error:
            self.note.show()
            self.note.setText(
                tr("사용 통계를 읽을 수 없습니다. 잠시 후 새로고침하세요.")
            )
            return
        self.model.blockSignals(True)
        self.model.clear()
        self.model.addItem(tr("전체 모델"), None)
        for name in models:
            self.model.addItem(name, name)
        if selected in models:
            self.model.setCurrentIndex(self.model.findData(selected))
        self.model.blockSignals(False)
        speed = total["speed"] if rows else None
        values = [
            fmt(total[k]) if rows else "—"
            for k in ("calls", "inp", "out", "speed", "pictures")
        ]
        if speed is not None:
            values[3] = fmt(speed, 1) + " t/s"
        for widget, text in zip(self.values, values):
            widget.setText(text)
        notes = (
            [
                tr("대화 {0} · 이미지 {1}", fmt(total["calls"] - total["pictures"]), fmt(total["pictures"])),
                tr("캐시 재사용 {0}", fmt(total["cached"])),
                tr("합계 {0} 토큰", fmt(total["tokens"])),
                tr("첫 응답 {0}초", fmt(total["first"], 2)),
                tr("장당 {0}초", fmt(total["image_time"], 1)),
            ]
            if rows
            else [""] * 5
        )
        for widget, text in zip(self.notes, notes):
            widget.setText(text)
            widget.setToolTip(text)
        self.details.setVisible(not rows)
        self.details.setText(
            ""
            if rows
            else tr("선택한 기간에 기록이 없습니다. 완료된 모델 호출부터 표시됩니다.")
        )
        names = {
            "chat": tr("대화"),
            "edit": tr("수정안"),
            "tools": tr("도구 대화"),
            "translate": tr("자동 번역"),
            "write": tr("글 쓰기"),
            "image": tr("이미지 생성"),
            "modify": tr("이미지 수정"),
        }
        metric = self.metricBox.currentData()
        self.tokens.setText(
            tr("총 토큰") + "   " + fmt(total["tokens"] if rows else None)
        )
        self.trend.set_data(daily, metric, {}, days)
        self.bars.setVisible(group != "day")
        self.bars.set_data(rows, metric, names if group == "kind" else {}, days)
        table = self.table
        table.setSortingEnabled(False)
        table.setHorizontalHeaderLabels(
            [
                self.group.currentText(),
                tr("호출"),
                tr("입력 토큰"),
                tr("출력 토큰"),
                "t/s",
                tr("첫 응답(초)"),
                tr("이미지 수"),
                tr("초/장"),
                tr("누적 시간"),
            ]
        )
        table.horizontalHeaderItem(0).setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            name = (
                names.get(row["name"], row["name"]) if group == "kind" else row["name"]
            )
            title = MetricItem(name)
            title.setData(Qt.UserRole, name)
            title.setToolTip(name)
            table.setItem(i, 0, title)
            for j, key in enumerate(
                (
                    "calls",
                    "inp",
                    "out",
                    "speed",
                    "first",
                    "pictures",
                    "image_time",
                    "duration",
                ),
                1,
            ):
                value = row[key]
                text = (
                    duration(value)
                    if key == "duration"
                    else fmt(
                        value, {"speed": 1, "first": 2, "image_time": 1}.get(key, 0)
                    )
                )
                item = MetricItem(text)
                item.setData(Qt.UserRole, value if value is not None else -1)
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if value is None:
                    item.setForeground(QColor("#5f6776"))
                table.setItem(i, j, item)
        if group != self.last_group:
            table.horizontalHeader().setSortIndicator(
                0 if group == "day" else 1, Qt.DescendingOrder
            )
            self.last_group = group
        table.setSortingEnabled(True)
        self.note.setVisible(
            self.log.failed or self.tabs.currentIndex() != self.OVERVIEW
        )
        self.note.setText(
            tr("일부 통계를 저장하지 못했습니다. 저장 공간과 권한을 확인하세요.")
            if self.log.failed
            else tr(
                "완료된 호출 기준입니다. 도구 대화는 여러 번 호출될 수 있습니다. t/s는 모델이 보고한 생성 속도를 생성 시간으로 가중 평균합니다. 첫 응답은 요청부터 첫 텍스트 또는 도구 호출까지입니다. —는 미측정입니다. 대화 내용과 이미지는 통계에 저장하지 않습니다."
            )
        )


def open_usage(w, performance=False):
    if w.usageWindow is None:
        w.usageWindow = UsageWindow(w)
        w.metrics = w.usageWindow.performance
    w.usageWindow.tabs.setCurrentIndex(
        UsageWindow.PERFORMANCE if performance else UsageWindow.OVERVIEW
    )
    w.usageWindow.showNormal()
    w.usageWindow.raise_()
    w.usageWindow.activateWindow()
