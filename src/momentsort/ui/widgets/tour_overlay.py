"""Interactive live spotlight tour overlay walking through real MomentSort controls."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from PySide6.QtCore import QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


@dataclass
class TourStep:
    title: str
    description: str
    target_fn: Callable[[], Optional[QWidget]]
    before_show: Optional[Callable[[], None]] = None


class TourOverlay(QWidget):
    """Full-window translucent spotlight overlay highlighting live UI controls."""

    def __init__(self, parent: QWidget, steps: list[TourStep]):
        super().__init__(parent)
        self._steps = steps
        self._index = 0
        self._target_rect: Optional[QRect] = None

        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setGeometry(parent.rect())

        # Floating callout card
        self._card = QFrame(self)
        self._card.setObjectName("card")
        self._card.setFixedWidth(350)
        lay = QVBoxLayout(self._card)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(8)

        top = QHBoxLayout()
        self._step_badge = QLabel()
        self._step_badge.setObjectName("badgeInfo")
        top.addWidget(self._step_badge)
        top.addStretch()
        lay.addLayout(top)

        self._title_lbl = QLabel()
        self._title_lbl.setObjectName("sectionTitle")
        self._title_lbl.setWordWrap(True)
        self._desc_lbl = QLabel()
        self._desc_lbl.setWordWrap(True)
        self._desc_lbl.setObjectName("subheading")
        lay.addWidget(self._title_lbl)
        lay.addWidget(self._desc_lbl)

        btns = QHBoxLayout()
        self._skip_btn = QPushButton("Close")
        self._skip_btn.clicked.connect(self.finish)
        self._back_btn = QPushButton("Back")
        self._back_btn.clicked.connect(self._prev)
        self._next_btn = QPushButton("Next")
        self._next_btn.setObjectName("primary")
        self._next_btn.clicked.connect(self._next)
        btns.addWidget(self._skip_btn)
        btns.addStretch()
        btns.addWidget(self._back_btn)
        btns.addWidget(self._next_btn)
        lay.addLayout(btns)

        self._show_step(0)

    def _show_step(self, idx: int) -> None:
        self._index = idx
        step = self._steps[idx]
        if step.before_show:
            step.before_show()

        self._step_badge.setText(f"Tour {idx + 1} of {len(self._steps)}")
        self._title_lbl.setText(step.title)
        self._desc_lbl.setText(step.description)
        self._back_btn.setEnabled(idx > 0)
        self._next_btn.setText("Finish" if idx == len(self._steps) - 1 else "Next")

        target = step.target_fn()
        if target is not None and target.isVisible():
            top_left = target.mapTo(self.parentWidget(), QPoint(0, 0))
            self._target_rect = QRect(top_left, target.size()).adjusted(-6, -6, 6, 6)
        else:
            self._target_rect = None

        self._card.adjustSize()
        self._position_card()
        self.update()

    def _position_card(self) -> None:
        pw, ph = self.width(), self.height()
        cw, ch = self._card.width(), self._card.height()
        if self._target_rect is None:
            self._card.move((pw - cw) // 2, (ph - ch) // 2)
            return

        tr = self._target_rect
        # Try below target, else above, else right/left
        if tr.bottom() + 14 + ch < ph - 16:
            x = min(max(16, tr.left()), pw - cw - 16)
            y = tr.bottom() + 14
        elif tr.top() - 14 - ch > 16:
            x = min(max(16, tr.left()), pw - cw - 16)
            y = tr.top() - 14 - ch
        elif tr.right() + 14 + cw < pw - 16:
            x = tr.right() + 14
            y = min(max(16, tr.top()), ph - ch - 16)
        else:
            x = max(16, tr.left() - cw - 14)
            y = min(max(16, tr.top()), ph - ch - 16)
        self._card.move(x, y)

    def _prev(self) -> None:
        if self._index > 0:
            self._show_step(self._index - 1)

    def _next(self) -> None:
        if self._index < len(self._steps) - 1:
            self._show_step(self._index + 1)
        else:
            self.finish()

    def finish(self) -> None:
        self.hide()
        self.deleteLater()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        full = QPainterPath()
        full.addRect(QRectF(self.rect()))

        if self._target_rect is not None:
            hole = QPainterPath()
            hole.addRoundedRect(QRectF(self._target_rect), 12, 12)
            masked = full.subtracted(hole)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(12, 16, 15, 170))
            p.drawPath(masked)

            p.setPen(QPen(QColor("#34a882"), 2.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(hole)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(12, 16, 15, 170))
            p.drawPath(full)
