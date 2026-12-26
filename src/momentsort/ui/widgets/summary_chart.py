"""Interactive graphical donut chart and breakdown dashboard for the Organize page."""

from __future__ import annotations

import math
from typing import Optional

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget


class _InteractiveDonutCanvas(QWidget):
    """Paints an interactive ring chart with hover slice inspection."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setMinimumSize(136, 136)
        self.setMaximumHeight(144)
        self.setMouseTracking(True)
        self._slices: list[tuple[str, int, QColor]] = []
        self._center_title = "0"
        self._center_sub = "Files"
        self._hovered_idx: Optional[int] = None
        self._is_dark = False

    def set_dark_mode(self, is_dark: bool) -> None:
        self._is_dark = is_dark
        self.update()

    def set_data(self, slices: list[tuple[str, int, QColor]], center_title: str, center_sub: str) -> None:
        self._slices = [s for s in slices if s[1] > 0]
        self._center_title = center_title
        self._center_sub = center_sub
        self._hovered_idx = None
        self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        total = sum(v for _n, v, _c in self._slices)
        if total <= 0:
            return
        center = QPointF(self.width() / 2.0, self.height() / 2.0)
        pos = event.position()
        dx = pos.x() - center.x()
        dy = center.y() - pos.y()  # mathematical Y-up for angle matching Qt 90deg start
        dist = math.hypot(dx, dy)
        radius = min(self.width(), self.height()) / 2.0 - 16
        inner_r = radius * 0.56
        if not (inner_r <= dist <= radius + 6):
            if self._hovered_idx is not None:
                self._hovered_idx = None
                self.setToolTip("")
                self.update()
            return

        # Angle from top (90 deg) clockwise in degrees [0, 360)
        angle_ccw = (math.degrees(math.atan2(dy, dx)) + 360.0) % 360.0
        angle_cw_from_top = (90.0 - angle_ccw + 360.0) % 360.0

        cur_deg = 0.0
        found = None
        for idx, (name, val, _col) in enumerate(self._slices):
            span = (val / total) * 360.0
            if cur_deg <= angle_cw_from_top <= cur_deg + span:
                found = idx
                pct = (val / total) * 100.0
                self.setToolTip(f"{name}: {val} files ({pct:.1f}%)")
                break
            cur_deg += span

        if found != self._hovered_idx:
            self._hovered_idx = found
            self.update()

    def leaveEvent(self, _event) -> None:  # noqa: N802
        self._hovered_idx = None
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        side = min(self.width(), self.height()) - 28
        rect = QRectF((self.width() - side) / 2.0, (self.height() - side) / 2.0, side, side)
        ring_w = max(16.0, side * 0.16)

        total = sum(v for _n, v, _c in self._slices)
        if total <= 0:
            painter.setPen(QPen(QColor("#2c3732" if self._is_dark else "#dfe5e1"), ring_w))
            painter.drawEllipse(rect)
        else:
            start_16 = 90 * 16
            for idx, (_name, val, color) in enumerate(self._slices):
                span_16 = -round((val / total) * 360.0 * 16)
                pen_w = ring_w + 5 if idx == self._hovered_idx else ring_w
                painter.setPen(QPen(color, pen_w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
                painter.drawArc(rect, start_16, span_16)
                start_16 += span_16

        # Center text
        fg_main = QColor("#f2f5f3" if self._is_dark else "#141a17")
        fg_sub = QColor("#95a39c" if self._is_dark else "#626e68")
        if self._hovered_idx is not None and 0 <= self._hovered_idx < len(self._slices):
            name, val, _col = self._slices[self._hovered_idx]
            title_txt = str(val)
            sub_txt = name
        else:
            title_txt = self._center_title
            sub_txt = self._center_sub

        painter.setPen(fg_main)
        painter.setFont(QFont("Segoe UI", 17, QFont.Weight.Bold))
        painter.drawText(rect.adjusted(0, -10, 0, -10), Qt.AlignmentFlag.AlignCenter, title_txt)

        painter.setPen(fg_sub)
        painter.setFont(QFont("Segoe UI", 9))
        painter.drawText(rect.adjusted(0, 22, 0, 22), Qt.AlignmentFlag.AlignCenter, sub_txt)


class _MetricRowBar(QWidget):
    """Single horizontal visual bar with label, exact count, and % share."""

    def __init__(self, label: str, color_hex: str, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._color = QColor(color_hex)
        self._ratio = 0.0
        self._is_dark = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(4)

        top = QHBoxLayout()
        self._lbl = QLabel(label)
        self._val_lbl = QLabel("0")
        self._val_lbl.setStyleSheet(f"font-weight: 700; color: {color_hex};")
        top.addWidget(self._lbl)
        top.addStretch()
        top.addWidget(self._val_lbl)
        lay.addLayout(top)

        self._bar_host = QWidget()
        self._bar_host.setFixedHeight(8)
        lay.addWidget(self._bar_host)
        self._bar_host.paintEvent = self._paint_bar  # type: ignore[method-assign]

    def set_dark_mode(self, is_dark: bool) -> None:
        self._is_dark = is_dark
        self._bar_host.update()

    def set_value(self, count: int, total: int) -> None:
        pct = (count / total * 100.0) if total > 0 else 0.0
        self._ratio = min(1.0, max(0.0, count / total)) if total > 0 else 0.0
        self._val_lbl.setText(f"{count}  ({pct:.0f}%)")
        self._bar_host.update()

    def _paint_bar(self, _event) -> None:
        p = QPainter(self._bar_host)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self._bar_host.rect()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#26302c" if self._is_dark else "#e3e8e5"))
        p.drawRoundedRect(r, 4, 4)
        if self._ratio > 0:
            w = max(8, int(r.width() * self._ratio))
            p.setBrush(self._color)
            p.drawRoundedRect(0, 0, w, r.height(), 4, 4)


class OrganizeSummaryDashboard(QFrame):
    """Graphical summary dashboard showing date span, KPIs, interactive donut, and bars."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("card")
        from PySide6.QtWidgets import QSizePolicy

        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(8)

        hdr = QHBoxLayout()
        title = QLabel("Graphical Summary")
        title.setObjectName("sectionTitle")
        self._date_span_lbl = QLabel("Date Span: —")
        self._date_span_lbl.setObjectName("badgeInfo")
        hdr.addWidget(title)
        hdr.addStretch()
        hdr.addWidget(self._date_span_lbl)
        root.addLayout(hdr)

        # KPI Tiles Row
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(10)
        self._kpi_input = self._make_kpi("Input Scanned", "0", "")
        self._kpi_excluded = self._make_kpi("Excluded", "0", "#788680")
        self._kpi_transfer = self._make_kpi("Copy / Move", "0", "#2e8b6e")
        self._kpi_identical = self._make_kpi("Identical", "0", "#0f766e")
        self._kpi_conflicts = self._make_kpi("Conflicts", "0", "#d97706")
        for box, _lbl in (
            self._kpi_input,
            self._kpi_excluded,
            self._kpi_transfer,
            self._kpi_identical,
            self._kpi_conflicts,
        ):
            kpi_row.addWidget(box, stretch=1)
        root.addLayout(kpi_row)

        # Donut + Breakdown Bars
        viz_row = QHBoxLayout()
        viz_row.setSpacing(20)

        self._donut = _InteractiveDonutCanvas()
        viz_row.addWidget(self._donut)

        bars_col = QVBoxLayout()
        bars_col.setSpacing(8)
        self._bar_transfer = _MetricRowBar("Will Copy / Move", "#2e8b6e")
        self._bar_identical = _MetricRowBar("Identical (SHA-256 Match)", "#0f766e")
        self._bar_conflicts = _MetricRowBar("Conflicts to Resolve", "#d97706")
        self._bar_excluded = _MetricRowBar("Excluded (Filtered / Deselected)", "#788680")
        for b in (
            self._bar_transfer,
            self._bar_identical,
            self._bar_conflicts,
            self._bar_excluded,
        ):
            bars_col.addWidget(b)
        bars_col.addStretch()
        viz_row.addLayout(bars_col, stretch=1)
        root.addLayout(viz_row)

    def set_dark_mode(self, is_dark: bool) -> None:
        self._donut.set_dark_mode(is_dark)
        for b in (
            self._bar_transfer,
            self._bar_identical,
            self._bar_conflicts,
            self._bar_excluded,
        ):
            b.set_dark_mode(is_dark)

    def _make_kpi(self, title: str, initial: str, color_hex: str) -> tuple[QFrame, QLabel]:
        box = QFrame()
        box.setObjectName("kpiTile")
        box.setStyleSheet(
            "QFrame#kpiTile { border: 1px solid rgba(128,140,134,0.22); border-radius: 10px; padding: 4px; }"
            "QFrame#kpiTile QLabel { border: none; padding: 0px; background: transparent; }"
        )
        lay = QVBoxLayout(box)
        lay.setContentsMargins(8, 4, 8, 4)
        lay.setSpacing(1)
        val = QLabel(initial)
        col = f" color: {color_hex};" if color_hex else ""
        val.setStyleSheet(f"font-size: 18px; font-weight: 700;{col}")
        lbl = QLabel(title)
        lbl.setObjectName("subheading")
        lay.addWidget(val)
        lay.addWidget(lbl)
        return box, val

    def update_summary(
        self,
        total_input: int,
        excluded: int,
        copied_or_moved: int,
        identical: int,
        conflicts: int,
        action_label: str,
        date_span_text: str,
    ) -> None:
        self._date_span_lbl.setText(f"Date Range: {date_span_text}")
        self._kpi_input[1].setText(str(total_input))
        self._kpi_excluded[1].setText(str(excluded))
        self._kpi_transfer[1].setText(str(copied_or_moved))
        self._kpi_identical[1].setText(str(identical))
        self._kpi_conflicts[1].setText(str(conflicts))
        self._bar_transfer._lbl.setText(f"Will {action_label}")

        denom = max(1, total_input)
        self._bar_transfer.set_value(copied_or_moved, denom)
        self._bar_identical.set_value(identical, denom)
        self._bar_conflicts.set_value(conflicts, denom)
        self._bar_excluded.set_value(excluded, denom)

        self._donut.set_data(
            [
                (action_label, copied_or_moved, QColor("#2e8b6e")),
                ("Identical", identical, QColor("#0f766e")),
                ("Conflicts", conflicts, QColor("#d97706")),
                ("Excluded", excluded, QColor("#788680")),
            ],
            center_title=str(total_input),
            center_sub="Total Input",
        )
