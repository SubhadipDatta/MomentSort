"""Interactive live spotlight tour overlay with auto-scroll & Esc navigation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent, QKeySequence, QPainter, QPainterPath, QPaintEvent, QPen, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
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

    closed = Signal()

    def __init__(self, parent: QWidget, steps: list[TourStep]):
        super().__init__(parent)
        self._steps = steps
        self._index = 0
        self._target_rect: Optional[QRect] = None

        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setGeometry(parent.rect())

        # Cross-platform Esc + arrow keyboard shortcuts bound to active window context
        self._esc_sc = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self._esc_sc.setContext(Qt.ShortcutContext.WindowShortcut)
        self._esc_sc.activated.connect(self.finish)

        self._next_sc = QShortcut(QKeySequence(Qt.Key.Key_Right), self)
        self._next_sc.setContext(Qt.ShortcutContext.WindowShortcut)
        self._next_sc.activated.connect(self._next)

        self._prev_sc = QShortcut(QKeySequence(Qt.Key.Key_Left), self)
        self._prev_sc.setContext(Qt.ShortcutContext.WindowShortcut)
        self._prev_sc.activated.connect(self._prev)

        # Floating callout card
        self._card = QFrame(self)
        self._card.setObjectName("card")
        self._card.setFixedWidth(370)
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
        self._skip_btn = QPushButton("Close (Esc)")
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
        self.setFocus()

    @staticmethod
    def _ensure_ancestor_scroll_visible(target: QWidget) -> None:
        """Scroll any parent QScrollArea so `target` sits cleanly inside the visible viewport."""
        cur: Optional[QWidget] = target.parentWidget()
        while cur is not None:
            if isinstance(cur, QScrollArea):
                cur.ensureWidgetVisible(target, 24, 36)
            cur = cur.parentWidget()

    def _show_step(self, idx: int) -> None:
        self._index = idx
        step = self._steps[idx]
        if step.before_show:
            step.before_show()
            QApplication.processEvents()

        self._step_badge.setText(f"Tour {idx + 1} of {len(self._steps)}")
        self._title_lbl.setText(step.title)
        self._desc_lbl.setText(step.description)
        self._back_btn.setEnabled(idx > 0)
        self._next_btn.setText("Finish" if idx == len(self._steps) - 1 else "Next")

        target = step.target_fn()
        if target is not None and target.isVisible():
            self._ensure_ancestor_scroll_visible(target)
            QApplication.processEvents()
            top_left = target.mapTo(self.parentWidget(), QPoint(0, 0))
            raw_rect = QRect(top_left, target.size()).adjusted(-6, -6, 6, 6)
            # Clip highlight strictly inside visible window bounds so tall scrolled cards stay neat
            safe_bounds = self.rect().adjusted(4, 4, -4, -4)
            clipped = raw_rect.intersected(safe_bounds)
            self._target_rect = clipped if clipped.isValid() and not clipped.isEmpty() else None
        else:
            self._target_rect = None

        self._card.adjustSize()
        self._position_card()
        self._card.raise_()
        self.update()

    def _position_card(self) -> None:
        pw, ph = self.width(), self.height()
        cw, ch = self._card.width(), self._card.height()
        if self._target_rect is None:
            self._card.move(max(12, (pw - cw) // 2), max(12, (ph - ch) // 2))
            return

        tr = self._target_rect
        # Try below target, else above, else right/left, then safely clamp inside overlay bounds
        if tr.bottom() + 14 + ch < ph - 16:
            x = tr.left()
            y = tr.bottom() + 14
        elif tr.top() - 14 - ch > 16:
            x = tr.left()
            y = tr.top() - 14 - ch
        elif tr.right() + 14 + cw < pw - 16:
            x = tr.right() + 14
            y = tr.top()
        elif tr.left() - 14 - cw > 16:
            x = tr.left() - cw - 14
            y = tr.top()
        else:
            # Target occupies nearly the whole viewport (e.g. Preview panel) -> dock cleanly top-right
            x = pw - cw - 24
            y = 24

        x = max(12, min(x, max(12, pw - cw - 12)))
        y = max(12, min(y, max(12, ph - ch - 12)))
        self._card.move(x, y)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.finish()
            return
        if event.key() in (Qt.Key.Key_Right, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._next()
            return
        if event.key() == Qt.Key.Key_Left:
            self._prev()
            return
        super().keyPressEvent(event)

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
        self.closed.emit()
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
            p.setBrush(QColor(12, 16, 15, 175))
            p.drawPath(masked)

            p.setPen(QPen(QColor("#34a882"), 2.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(hole)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(12, 16, 15, 175))
            p.drawPath(full)
