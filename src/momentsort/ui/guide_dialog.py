"""Video-style animated visual walkthrough guide with option to start interactive tour."""

from __future__ import annotations

import math
from typing import Optional

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


_SLIDES = [
    (
        "1. Multi-Folder Input, Per-Folder Copy/Move & Output Archive",
        "Add multiple folders across drives with Copy (safe) or Move toggled per folder, pick your separate Output Archive "
        "(default: 2026/06-June), simulate in Test Mode, or Reset Defaults anytime.",
    ),
    (
        "2. Smart Camera Dates, Dynamic Filters & Calendar Range",
        "MomentSort focuses on Camera Date Taken first, only showing fallback tiers if needed. "
        "Open the Calendar Picker to click or type exact Start & End dates, drag the timeline, and toggle formats or detected junk.",
    ),
    (
        "3. Card Preview, Built-in Video Player & Fast Duplicate Guard",
        "Browse clean media cards instead of spreadsheets, watch videos inside the app, and spot identical copies rapidly using "
        "64 KB edge digests plus compact cached SHA-256 history in .momentsort_logs.",
    ),
    (
        "4. Safe Conflict Compare, Live Mode Sync & Graphical Summary",
        "Switch Copy or Move per folder right on Step 4 without re-scanning, pick Match Folder Mode so Copy folders auto-skip safely "
        "while Move folders remove verified duplicates, compare conflicts side-by-side, and review graphical charts.",
    ),
]


class _AnimatedGuideStage(QWidget):
    """Renders smooth 30fps animated motion-graphics diagrams for each walkthrough step."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setMinimumSize(600, 270)
        self._slide = 0
        self._phase = 0.0

    def set_slide(self, slide: int) -> None:
        self._slide = slide
        self._phase = 0.0
        self.update()

    def advance_phase(self, delta: float) -> None:
        self._phase = (self._phase + delta) % 1.0
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = self.rect().adjusted(4, 4, -4, -4)
        bg = QPainterPath()
        bg.addRoundedRect(QRectF(rect), 14, 14)
        p.setPen(QPen(QColor("#2c3732"), 1.2))
        p.setBrush(QColor("#141a18"))
        p.drawPath(bg)

        t = self._phase
        if self._slide == 0:
            self._paint_slide_folders(p, rect, t)
        elif self._slide == 1:
            self._paint_slide_timeline(p, rect, t)
        elif self._slide == 2:
            self._paint_slide_preview(p, rect, t)
        else:
            self._paint_slide_summary(p, rect, t)

    def _paint_slide_folders(self, p: QPainter, r, t: float) -> None:
        # Left messy folder -> animated flying photo/video cards -> Right Year/Month folder tree
        cx, cy = r.center().x(), r.center().y()
        left_box = QRectF(r.left() + 46, cy - 52, 130, 104)
        right_box = QRectF(r.right() - 196, cy - 64, 150, 128)

        p.setPen(QPen(QColor("#384741"), 1.5))
        p.setBrush(QColor("#1d2522"))
        p.drawRoundedRect(left_box, 12, 12)
        p.drawRoundedRect(right_box, 12, 12)

        p.setPen(QColor("#cbd5d0"))
        p.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        p.drawText(left_box, Qt.AlignmentFlag.AlignCenter, "Messy Input\nPhotos & Videos")

        p.setPen(QColor("#a7e3ce"))
        p.drawText(right_box.adjusted(14, 14, -10, -10), Qt.AlignmentFlag.AlignLeft, "Output/\n  2026/\n    June/\n    July/")

        # Flying media tiles along bezier-like arc
        for i in range(3):
            prog = (t + i * 0.33) % 1.0
            fx = left_box.right() + 18 + prog * (right_box.left() - left_box.right() - 60)
            fy = cy - 16 - math.sin(prog * math.pi) * 34
            tile = QRectF(fx, fy, 42, 30)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#2e8b6e") if i % 2 == 0 else QColor("#d97706"))
            p.drawRoundedRect(tile, 6, 6)
            p.setPen(QColor("#ffffff"))
            p.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
            p.drawText(tile, Qt.AlignmentFlag.AlignCenter, "JPG" if i % 2 == 0 else "MP4")

    def _paint_slide_timeline(self, p: QPainter, r, t: float) -> None:
        # Animated histogram bars + sliding handles
        base_x = r.left() + 60
        base_w = r.width() - 120
        base_y = r.center().y() + 28
        bars = [0.4, 0.7, 0.3, 0.9, 0.5, 0.2, 0.8, 1.0, 0.6, 0.4, 0.75, 0.5]
        left_cut = 0.15 + 0.15 * math.sin(t * math.pi * 2)
        right_cut = 0.85 - 0.12 * math.cos(t * math.pi * 2)

        bw = base_w / len(bars)
        for i, h_frac in enumerate(bars):
            pos = i / max(1, len(bars) - 1)
            active = left_cut <= pos <= right_cut
            bh = h_frac * 78
            col = QColor("#34a882") if active else QColor("#2c3732")
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawRoundedRect(QRectF(base_x + i * bw + 4, base_y - bh, bw - 8, bh), 4, 4)

        p.setPen(QPen(QColor("#2c3732"), 4))
        p.drawLine(int(base_x), int(base_y + 16), int(base_x + base_w), int(base_y + 16))
        x1 = base_x + left_cut * base_w
        x2 = base_x + right_cut * base_w
        p.setPen(QPen(QColor("#34a882"), 5))
        p.drawLine(int(x1), int(base_y + 16), int(x2), int(base_y + 16))
        for hx in (x1, x2):
            p.setPen(QPen(QColor("#34a882"), 2.5))
            p.setBrush(QColor("#ffffff"))
            p.drawEllipse(QRectF(hx - 7, base_y + 9, 14, 14))

        p.setPen(QColor("#a7e3ce"))
        p.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        p.drawText(QRectF(r.left(), r.top() + 18, r.width(), 24), Qt.AlignmentFlag.AlignCenter, "Drag Handles to Extract Exact Date Span")

    def _paint_slide_preview(self, p: QPainter, r, t: float) -> None:
        # Left card stack + Right media player with animated scrub bar
        left_area = QRectF(r.left() + 36, r.top() + 28, 250, r.height() - 56)
        for i in range(3):
            cy = left_area.top() + i * 66
            card = QRectF(left_area.left(), cy, left_area.width(), 54)
            sel = i == int(t * 3) % 3
            p.setPen(QPen(QColor("#34a882") if sel else QColor("#2a3430"), 1.6 if sel else 1.0))
            p.setBrush(QColor("#1f332c") if sel else QColor("#1b221f"))
            p.drawRoundedRect(card, 9, 9)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#2e8b6e"))
            p.drawRoundedRect(QRectF(card.left() + 12, card.top() + 17, 20, 20), 4, 4)
            p.setPen(QColor("#eef2ef"))
            p.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            p.drawText(card.adjusted(44, 0, -10, 0), Qt.AlignmentFlag.AlignVCenter, f"IMG_2026_0{i + 1}.mp4")

        player = QRectF(left_area.right() + 24, r.top() + 28, r.right() - left_area.right() - 60, r.height() - 56)
        p.setPen(QPen(QColor("#2c3732"), 1.2))
        p.setBrush(QColor("#0d1110"))
        p.drawRoundedRect(player, 10, 10)

        # Pulsing play icon
        pc = player.center()
        pulse = 1.0 + 0.08 * math.sin(t * math.pi * 4)
        pr = 26 * pulse
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#2e8b6e"))
        p.drawEllipse(pc, pr, pr)
        tri = QPainterPath()
        tri.moveTo(pc.x() - 7, pc.y() - 10)
        tri.lineTo(pc.x() - 7, pc.y() + 10)
        tri.lineTo(pc.x() + 12, pc.y())
        tri.closeSubpath()
        p.setBrush(QColor("#ffffff"))
        p.drawPath(tri)

        # Animated video timeline scrubber
        sx = player.left() + 20
        sw = player.width() - 40
        sy = player.bottom() - 20
        p.setPen(QPen(QColor("#2c3732"), 4))
        p.drawLine(int(sx), int(sy), int(sx + sw), int(sy))
        p.setPen(QPen(QColor("#34a882"), 4))
        p.drawLine(int(sx), int(sy), int(sx + sw * t), int(sy))

    def _paint_slide_summary(self, p: QPainter, r, t: float) -> None:
        # Animated growing donut chart + summary metrics
        side = 150
        donut = QRectF(r.left() + 80, r.center().y() - side / 2, side, side)
        sweep = int((0.25 + 0.75 * min(1.0, t * 1.4)) * 360 * 16)
        p.setPen(QPen(QColor("#2c3732"), 20))
        p.drawEllipse(donut)
        p.setPen(QPen(QColor("#2e8b6e"), 20, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        p.drawArc(donut, 90 * 16, -int(sweep * 0.68))
        p.setPen(QPen(QColor("#0f766e"), 20, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        p.drawArc(donut, 90 * 16 - int(sweep * 0.68), -int(sweep * 0.22))
        p.setPen(QPen(QColor("#d97706"), 20, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        p.drawArc(donut, 90 * 16 - int(sweep * 0.90), -int(sweep * 0.10))

        p.setPen(QColor("#f2f5f3"))
        p.setFont(QFont("Segoe UI", 14, QFont.Weight.Bold))
        p.drawText(donut, Qt.AlignmentFlag.AlignCenter, "SHA-256\nSafe")

        stats_x = donut.right() + 56
        labels = [
            ("Copied / Moved", "#2e8b6e"),
            ("Identical Auto-Skipped", "#0f766e"),
            ("Conflicts Reviewed", "#d97706"),
        ]
        for idx, (lbl, col) in enumerate(labels):
            by = r.top() + 56 + idx * 54
            p.setPen(QColor("#eef2ef"))
            p.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
            p.drawText(QRectF(stats_x, by, 230, 20), Qt.AlignmentFlag.AlignLeft, lbl)
            bar_w = max(24.0, (210 - idx * 45) * min(1.0, t * 1.6))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(col))
            p.drawRoundedRect(QRectF(stats_x, by + 24, bar_w, 9), 4, 4)


class GuideDialog(QDialog):
    """Animated visual guide dialog with playback controls and Interactive Tour launcher."""

    startInteractiveTour = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("MomentSort — Visual Guide")
        self.resize(700, 520)
        self._slide_idx = 0
        self._playing = True
        self._elapsed_ticks = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)

        self._stage = _AnimatedGuideStage()
        root.addWidget(self._stage, stretch=1)

        caption_card = QFrame()
        caption_card.setObjectName("card")
        cc = QVBoxLayout(caption_card)
        cc.setContentsMargins(16, 12, 16, 12)
        cc.setSpacing(4)
        self._slide_title = QLabel()
        self._slide_title.setObjectName("sectionTitle")
        self._slide_desc = QLabel()
        self._slide_desc.setWordWrap(True)
        self._slide_desc.setObjectName("subheading")
        cc.addWidget(self._slide_title)
        cc.addWidget(self._slide_desc)
        root.addWidget(caption_card)

        self._story_bar = QProgressBar()
        self._story_bar.setTextVisible(False)
        self._story_bar.setFixedHeight(6)
        self._story_bar.setRange(0, 135)
        root.addWidget(self._story_bar)

        ctrl = QHBoxLayout()
        self._prev_btn = QPushButton("Previous")
        self._prev_btn.clicked.connect(lambda: self._go_slide((self._slide_idx - 1) % len(_SLIDES)))
        self._play_btn = QPushButton("Pause")
        self._play_btn.clicked.connect(self._toggle_play)
        self._next_btn = QPushButton("Next")
        self._next_btn.clicked.connect(lambda: self._go_slide((self._slide_idx + 1) % len(_SLIDES)))

        self._tour_btn = QPushButton("Launch Interactive UI Tour")
        self._tour_btn.setObjectName("primary")
        self._tour_btn.clicked.connect(self._launch_tour)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)

        ctrl.addWidget(self._prev_btn)
        ctrl.addWidget(self._play_btn)
        ctrl.addWidget(self._next_btn)
        ctrl.addStretch()
        ctrl.addWidget(self._tour_btn)
        ctrl.addWidget(close_btn)
        root.addLayout(ctrl)

        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start()

        self._render_slide()

    def _go_slide(self, idx: int) -> None:
        self._slide_idx = idx
        self._elapsed_ticks = 0
        self._stage.set_slide(idx)
        self._render_slide()

    def _render_slide(self) -> None:
        title, desc = _SLIDES[self._slide_idx]
        self._slide_title.setText(title)
        self._slide_desc.setText(desc)
        self._story_bar.setValue(self._elapsed_ticks)

    def _toggle_play(self) -> None:
        self._playing = not self._playing
        self._play_btn.setText("Pause" if self._playing else "Play")

    def _on_tick(self) -> None:
        if not self._playing:
            return
        self._stage.advance_phase(0.012)
        self._elapsed_ticks += 1
        self._story_bar.setValue(self._elapsed_ticks)
        if self._elapsed_ticks >= 135:
            self._go_slide((self._slide_idx + 1) % len(_SLIDES))

    def _launch_tour(self) -> None:
        self._timer.stop()
        self.accept()
        self.startInteractiveTour.emit()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        super().closeEvent(event)
