"""Graphical stacked distribution bar and KPI tiles in Sage-Slate colors."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget


class _StackedBarCanvas(QWidget):
    """Draws a smooth rounded horizontal stacked bar of file categories."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedHeight(14)
        self._segments: list[tuple[int, QColor]] = []
        self._is_dark = False

    def set_dark_mode(self, is_dark: bool) -> None:
        self._is_dark = is_dark
        self.update()

    def set_segments(self, segments: list[tuple[int, QColor]]) -> None:
        self._segments = segments
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = self.rect()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#26302c" if self._is_dark else "#e2e7e4"))
        painter.drawRoundedRect(rect, 7, 7)

        total = sum(cnt for cnt, _ in self._segments)
        if total <= 0:
            return

        x = 0.0
        width = float(rect.width())
        for idx, (cnt, color) in enumerate(self._segments):
            if cnt <= 0:
                continue
            seg_w = (cnt / total) * width
            if idx == len(self._segments) - 1:
                seg_w = width - x
            painter.setBrush(color)
            painter.drawRoundedRect(int(x), 0, max(4, int(seg_w + 1)), rect.height(), 5, 5)
            x += seg_w


class MediaChartCard(QFrame):
    """Modern KPI + graphical breakdown bar of Photos, Videos, Other, and Excluded."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("card")
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 10)
        root.setSpacing(6)

        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(12)
        self._kpi_total = self._make_kpi("Scanned Files", "0", "")
        self._kpi_photos = self._make_kpi("Photos", "0", "#2e8b6e")
        self._kpi_videos = self._make_kpi("Videos", "0", "#d97706")
        self._kpi_other = self._make_kpi("Other Files", "0", "#64748b")
        self._kpi_selected = self._make_kpi("Selected", "0", "#10b981")

        for w in (
            self._kpi_total[0],
            self._kpi_photos[0],
            self._kpi_videos[0],
            self._kpi_other[0],
            self._kpi_selected[0],
        ):
            kpi_row.addWidget(w, stretch=1)
        root.addLayout(kpi_row)

        self._bar = _StackedBarCanvas()
        root.addWidget(self._bar)

        self._legend_lbl = QLabel("Scan an input folder to inspect file types.")
        self._legend_lbl.setObjectName("subheading")
        root.addWidget(self._legend_lbl)

    def set_dark_mode(self, is_dark: bool) -> None:
        self._bar.set_dark_mode(is_dark)

    def _make_kpi(self, title: str, initial: str, color_hex: str) -> tuple[QWidget, QLabel]:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(6, 2, 6, 2)
        lay.setSpacing(1)
        val_lbl = QLabel(initial)
        color_rule = f" color: {color_hex};" if color_hex else ""
        val_lbl.setStyleSheet(f"font-size: 20px; font-weight: 700;{color_rule}")
        title_lbl = QLabel(title)
        title_lbl.setObjectName("subheading")
        lay.addWidget(val_lbl)
        lay.addWidget(title_lbl)
        return box, val_lbl

    def update_counts(
        self,
        total: int,
        photos: int,
        videos: int,
        other: int,
        selected: int,
        ignored: int,
    ) -> None:
        self._kpi_total[1].setText(str(total))
        self._kpi_photos[1].setText(str(photos))
        self._kpi_videos[1].setText(str(videos))
        self._kpi_other[1].setText(str(other))
        self._kpi_selected[1].setText(str(selected))

        self._bar.set_segments(
            [
                (photos, QColor("#2e8b6e")),
                (videos, QColor("#d97706")),
                (other, QColor("#788680")),
            ]
        )
        self._legend_lbl.setText(
            f"Sage: Photos ({photos})   •   Amber: Videos ({videos})   •   "
            f"Slate: Other ({other})   •   Excluded by Filter: {ignored}"
        )
