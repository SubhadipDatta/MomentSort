"""Responsive wrapping FlowLayout and clickable Toggle Pill Chip widgets."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLayout,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)


class FlowLayout(QLayout):
    """Qt FlowLayout that wraps child widgets cleanly across rows."""

    def __init__(self, parent: Optional[QWidget] = None, margin: int = 0, spacing: int = 6):
        super().__init__(parent)
        self.setContentsMargins(margin, margin, margin, margin)
        self._spacing = spacing
        self._items = []

    def __del__(self):
        while self._items:
            self.takeAt(0)

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        # Prevent phantom narrow-width vertical stacking when off-screen before page switch
        max_right = eff.right() if rect.width() >= 220 else (eff.x() + 860)
        x = eff.x()
        y = eff.y()
        line_height = 0

        for item in self._items:
            widget = item.widget()
            hint = item.sizeHint()
            if widget is not None:
                widget.ensurePolished()
                font = widget.font()
                font.setWeight(font.Weight.DemiBold)
                from PySide6.QtGui import QFontMetrics
                fm = QFontMetrics(font)
                text_w = fm.horizontalAdvance(getattr(widget, "text", lambda: "")()) + 34
                w = max(hint.width(), item.minimumSize().width(), text_w)
            else:
                w = max(hint.width(), item.minimumSize().width())
            h = max(hint.height(), item.minimumSize().height(), 28)
            next_x = x + w + self._spacing
            if next_x - self._spacing > max_right and line_height > 0:
                x = eff.x()
                y = y + line_height + self._spacing
                next_x = x + w + self._spacing
                line_height = 0

            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), QSize(w, h)))

            x = next_x
            line_height = max(line_height, h)

        return y + line_height - rect.y() + m.bottom()


class ChipGroupWidget(QWidget):
    """Collection of clickable toggle pill buttons with an optional '+ Add' input."""

    selectionChanged = Signal()

    def __init__(
        self,
        chip_object_name: str = "chip",
        add_placeholder: str = "Add custom...",
        normalize_strip_dot: bool = False,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self._chip_object_name = chip_object_name
        self._normalize_strip_dot = normalize_strip_dot
        self._chips: dict[str, QPushButton] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        self._flow_host = QWidget()
        self._flow_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self._flow = FlowLayout(self._flow_host, margin=0, spacing=6)
        root.addWidget(self._flow_host)

        add_row = QHBoxLayout()
        add_row.setSpacing(6)
        self._add_edit = QLineEdit()
        self._add_edit.setPlaceholderText(add_placeholder)
        self._add_edit.returnPressed.connect(self._on_add_clicked)
        self._add_btn = QPushButton("+ Add")
        self._add_btn.setFixedWidth(74)
        self._add_btn.clicked.connect(self._on_add_clicked)
        add_row.addWidget(self._add_edit, stretch=1)
        add_row.addWidget(self._add_btn)
        root.addLayout(add_row)

    def clear_chips(self) -> None:
        for btn in list(self._chips.values()):
            self._flow.removeWidget(btn)
            btn.hide()
            btn.setParent(None)
            btn.deleteLater()
        self._chips.clear()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._flow.invalidate()
        self._flow_host.updateGeometry()

    def set_items(self, items: list[tuple[str, str, bool]]) -> None:
        """Populate chips from [(key, label, checked), ...]."""
        self.clear_chips()
        for key, label, checked in items:
            self.add_chip(key, label, checked, emit_signal=False)
        self._flow_host.updateGeometry()
        self.selectionChanged.emit()

    def add_chip(
        self,
        key: str,
        label: str,
        checked: bool = True,
        emit_signal: bool = True,
    ) -> None:
        norm = key.strip().lower()
        if self._normalize_strip_dot:
            norm = norm.lstrip(".")
        if not norm:
            return
        if norm in self._chips:
            self._chips[norm].setChecked(checked)
            if emit_signal:
                self.selectionChanged.emit()
            return

        btn = QPushButton(label)
        btn.setObjectName(self._chip_object_name)
        btn.setCheckable(True)
        btn.setChecked(checked)
        btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.ensurePolished()
        btn.adjustSize()
        btn.toggled.connect(lambda _on: self.selectionChanged.emit())
        self._chips[norm] = btn
        self._flow.addWidget(btn)
        self._flow.invalidate()
        self._flow_host.updateGeometry()
        if emit_signal:
            self.selectionChanged.emit()

    def selected_keys(self) -> list[str]:
        return [key for key, btn in self._chips.items() if btn.isChecked()]

    def has_any_selected(self) -> bool:
        return any(btn.isChecked() for btn in self._chips.values())

    def are_all_selected(self) -> bool:
        return bool(self._chips) and all(btn.isChecked() for btn in self._chips.values())

    def set_selected_keys(self, keys: set[str]) -> None:
        norm_set = {k.strip().lower() for k in keys}
        for key, btn in self._chips.items():
            btn.blockSignals(True)
            btn.setChecked(key in norm_set)
            btn.blockSignals(False)
        self.selectionChanged.emit()

    def select_all(self, checked: bool = True) -> None:
        for btn in self._chips.values():
            btn.blockSignals(True)
            btn.setChecked(checked)
            btn.blockSignals(False)
        self.selectionChanged.emit()

    def _on_add_clicked(self) -> None:
        raw = self._add_edit.text().strip()
        if not raw:
            return
        for part in raw.split(";"):
            token = part.strip().lower()
            if self._normalize_strip_dot:
                token = token.lstrip(".")
            if token:
                self.add_chip(token, token.upper() if self._normalize_strip_dot else token, True)
        self._add_edit.clear()
