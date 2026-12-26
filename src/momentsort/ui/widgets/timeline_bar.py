"""Graphical Timeline Histogram + Dual-Handle Date Range Slider widget."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class _TimelineCanvas(QWidget):
    """Paints a date-bucketed histogram with interactive left/right range handles."""

    rangeChanged = Signal(object, object)  # (date_from, date_to) or (None, None)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setMinimumHeight(92)
        self.setMouseTracking(True)

        self._min_date: Optional[date] = None
        self._max_date: Optional[date] = None
        self._sel_from: Optional[date] = None
        self._sel_to: Optional[date] = None
        self._buckets: list[int] = []
        self._dragging: Optional[str] = None  # "left" | "right" | None
        self._is_dark = False

    def set_dark_mode(self, is_dark: bool) -> None:
        self._is_dark = is_dark
        self.update()

    def set_dates(self, dates: list[date]) -> None:
        if not dates:
            self._min_date = None
            self._max_date = None
            self._sel_from = None
            self._sel_to = None
            self._buckets = []
            self.update()
            return

        self._min_date = min(dates)
        self._max_date = max(dates)
        self._sel_from = self._min_date
        self._sel_to = self._max_date

        num_buckets = 48
        span = max(1, (self._max_date - self._min_date).days)
        counts = [0] * num_buckets
        for d in dates:
            idx = min(num_buckets - 1, int(((d - self._min_date).days / span) * (num_buckets - 1)))
            counts[idx] += 1
        self._buckets = counts
        self.update()

    def reset_range(self) -> None:
        if self._min_date and self._max_date:
            self._sel_from = self._min_date
            self._sel_to = self._max_date
            self.update()
            self.rangeChanged.emit(None, None)

    def selected_range(self) -> tuple[Optional[date], Optional[date]]:
        if not self._min_date or not self._max_date:
            return None, None
        if self._sel_from == self._min_date and self._sel_to == self._max_date:
            return None, None
        return self._sel_from, self._sel_to

    def _track_rect(self) -> QRect:
        return QRect(16, 10, max(20, self.width() - 32), max(20, self.height() - 34))

    def _date_to_x(self, d: date) -> int:
        tr = self._track_rect()
        if not self._min_date or not self._max_date or self._min_date == self._max_date:
            return tr.left()
        ratio = (d - self._min_date).days / max(1, (self._max_date - self._min_date).days)
        return int(tr.left() + ratio * tr.width())

    def _x_to_date(self, x: int) -> date:
        assert self._min_date is not None and self._max_date is not None
        tr = self._track_rect()
        ratio = min(1.0, max(0.0, (x - tr.left()) / max(1, tr.width())))
        days = round(ratio * (self._max_date - self._min_date).days)
        return self._min_date + timedelta(days=days)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        tr = self._track_rect()
        track_y = tr.bottom() + 10

        if not self._min_date or not self._max_date or not self._buckets:
            painter.setPen(QColor("#94a3b8"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Scan files to view date timeline")
            return

        assert self._sel_from is not None and self._sel_to is not None
        x_left = self._date_to_x(self._sel_from)
        x_right = self._date_to_x(self._sel_to)
        if self._min_date == self._max_date:
            x_left = tr.left()
            x_right = tr.right()

        # Draw histogram bars
        max_cnt = max(self._buckets) or 1
        bar_w = max(2.0, tr.width() / len(self._buckets))
        for i, cnt in enumerate(self._buckets):
            bx = tr.left() + i * bar_w
            bh = 4.0 if cnt == 0 else max(6.0, (cnt / max_cnt) * (tr.height() - 4))
            by = tr.bottom() - bh
            in_range = (bx + bar_w * 0.5) >= x_left and (bx + bar_w * 0.5) <= x_right
            muted_bar = QColor("#2b3631") if self._is_dark else QColor("#d1dad5")
            active_bar = QColor("#34a882") if self._is_dark else QColor("#1f7a5c")
            color = active_bar if (cnt > 0 and in_range) else muted_bar
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(int(bx + 1), int(by), max(2, int(bar_w - 2)), int(bh), 2, 2)

        # Draw slider track
        track_col = QColor("#2b3631") if self._is_dark else QColor("#d1dad5")
        painter.setPen(QPen(track_col, 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(tr.left(), track_y, tr.right(), track_y)

        # Highlighted active span
        painter.setPen(QPen(active_bar, 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(x_left, track_y, x_right, track_y)

        # Left and Right handles
        for hx in (x_left, x_right):
            painter.setPen(QPen(active_bar, 2.5))
            painter.setBrush(QColor("#ffffff"))
            painter.drawEllipse(QPoint(hx, track_y), 7, 7)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if not self._min_date or not self._max_date or self._min_date == self._max_date:
            return
        assert self._sel_from is not None and self._sel_to is not None
        x = int(event.position().x())
        x_left = self._date_to_x(self._sel_from)
        x_right = self._date_to_x(self._sel_to)
        if abs(x - x_left) <= abs(x - x_right):
            self._dragging = "left"
        else:
            self._dragging = "right"
        self._update_drag(x)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._dragging:
            self._update_drag(int(event.position().x()))

    def mouseReleaseEvent(self, _event: QMouseEvent) -> None:  # noqa: N802
        self._dragging = None

    def _update_drag(self, x: int) -> None:
        if not self._min_date or not self._max_date:
            return
        assert self._sel_from is not None and self._sel_to is not None
        picked = self._x_to_date(x)
        if self._dragging == "left":
            self._sel_from = min(picked, self._sel_to)
        elif self._dragging == "right":
            self._sel_to = max(picked, self._sel_from)
        self.update()
        f, t = self.selected_range()
        self.rangeChanged.emit(f, t)


class TimelineRangeWidget(QFrame):
    """Card wrapping the date histogram slider, selected date label, and reset button."""

    rangeChanged = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("card")
        self._all_dates: list[date] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(6)

        hdr = QHBoxLayout()
        title = QLabel("Timeline Date Range Filter")
        title.setObjectName("sectionTitle")
        self._range_lbl = QLabel("All dates included")
        self._range_lbl.setObjectName("badgeInfo")
        self._reset_btn = QPushButton("Reset Range")
        self._reset_btn.setStyleSheet("padding: 4px 10px; font-size: 11px;")
        self._reset_btn.clicked.connect(self._on_reset)
        hdr.addWidget(title)
        hdr.addStretch()
        hdr.addWidget(self._range_lbl)
        hdr.addWidget(self._reset_btn)
        root.addLayout(hdr)

        self._canvas = _TimelineCanvas()
        self._canvas.rangeChanged.connect(self._on_canvas_changed)
        root.addWidget(self._canvas)

        foot = QHBoxLayout()
        self._min_lbl = QLabel("—")
        self._min_lbl.setObjectName("subheading")
        self._max_lbl = QLabel("—")
        self._max_lbl.setObjectName("subheading")
        self._include_undated_chk = QCheckBox("Keep files with no detected date")
        self._include_undated_chk.setChecked(True)
        self._include_undated_chk.toggled.connect(lambda _v: self.rangeChanged.emit())
        foot.addWidget(self._min_lbl)
        foot.addStretch()
        foot.addWidget(self._include_undated_chk)
        foot.addStretch()
        foot.addWidget(self._max_lbl)
        root.addLayout(foot)

    def set_dark_mode(self, is_dark: bool) -> None:
        self._canvas.set_dark_mode(is_dark)

    def set_dates(self, dates: list[date], undated_count: int = 0) -> None:
        self._all_dates = dates
        self._canvas.set_dates(dates)
        noun = "file" if undated_count == 1 else "files"
        self._include_undated_chk.setText(f"Keep files with no detected date ({undated_count:,} {noun})")
        if dates:
            self._min_lbl.setText(min(dates).isoformat())
            self._max_lbl.setText(max(dates).isoformat())
            self._range_lbl.setText(f"All Dates ({len(dates)} dated files)")
        else:
            self._min_lbl.setText("—")
            self._max_lbl.setText("—")
            self._range_lbl.setText("No dated files")

    def selected_range(self) -> tuple[Optional[date], Optional[date]]:
        f, t = self._canvas.selected_range()
        if f is None and t is None:
            return None, None
        return f, t

    def include_undated(self) -> bool:
        return self._include_undated_chk.isChecked()

    def _on_reset(self) -> None:
        self._canvas.reset_range()

    def _on_canvas_changed(self, d_from: Optional[date], d_to: Optional[date]) -> None:
        if d_from is None or d_to is None:
            self._range_lbl.setText(f"All Dates ({len(self._all_dates)} dated files)")
        else:
            count = sum(1 for d in self._all_dates if d_from <= d <= d_to)
            self._range_lbl.setText(f"{d_from.isoformat()} → {d_to.isoformat()} ({count} files)")
        self.rangeChanged.emit()
