"""Custom frameless draggable titlebar with menu popover and zero version clutter."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QWidget,
)

from momentsort import __app_name__
from momentsort.ui.theme import get_logo_pixmap
from momentsort.ui.widgets.icons import svg_icon


class ModernTitleBar(QFrame):
    """Unified frameless header with branding, tour trigger, theme toggle, and window controls."""

    themeToggleRequested = Signal()
    tourRequested = Signal()

    def __init__(self, window: QWidget, menu: QMenu, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._window = window
        self._menu = menu
        self._drag_origin: Optional[QPoint] = None
        self.setObjectName("titlebar")
        self.setFixedHeight(52)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 0, 10, 0)
        lay.setSpacing(10)

        self._logo_lbl = QLabel()
        pix = get_logo_pixmap(30)
        if pix:
            self._logo_lbl.setPixmap(pix)
        self._logo_lbl.setFixedSize(32, 32)

        self._title_lbl = QLabel(__app_name__)
        self._title_lbl.setStyleSheet("font-size: 16px; font-weight: 700;")

        self._step_hint = QLabel("")
        self._step_hint.setObjectName("subheading")

        lay.addWidget(self._logo_lbl)
        lay.addWidget(self._title_lbl)
        lay.addSpacing(8)
        lay.addWidget(self._step_hint)
        lay.addStretch()

        self._tour_btn = QPushButton("Interactive Tour")
        self._tour_btn.setObjectName("titleBtn")
        self._tour_btn.setFixedHeight(32)
        self._tour_btn.setToolTip("Launch interactive UI tour of all buttons and options")
        self._tour_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._tour_btn.clicked.connect(self.tourRequested.emit)
        lay.addWidget(self._tour_btn)

        self._theme_btn = QPushButton()
        self._theme_btn.setObjectName("titleBtn")
        self._theme_btn.setFixedSize(34, 32)
        self._theme_btn.setToolTip("Switch Off-White / Graphite Sage Dark Theme")
        self._theme_btn.clicked.connect(self.themeToggleRequested.emit)

        self._menu_btn = QPushButton()
        self._menu_btn.setObjectName("titleBtn")
        self._menu_btn.setFixedSize(34, 32)
        self._menu_btn.setToolTip("Menu, Profiles, Logs & About")
        self._menu_btn.clicked.connect(self._show_menu)

        self._min_btn = QPushButton("—")
        self._min_btn.setObjectName("titleBtn")
        self._min_btn.setFixedSize(36, 32)
        self._min_btn.setToolTip("Minimize")
        self._min_btn.clicked.connect(self._window.showMinimized)

        self._max_btn = QPushButton("□")
        self._max_btn.setObjectName("titleBtn")
        self._max_btn.setFixedSize(36, 32)
        self._max_btn.setToolTip("Maximize / Restore")
        self._max_btn.clicked.connect(self._toggle_maximize)

        self._close_btn = QPushButton("✕")
        self._close_btn.setObjectName("titleCloseBtn")
        self._close_btn.setFixedSize(38, 32)
        self._close_btn.setToolTip("Close")
        self._close_btn.clicked.connect(self._window.close)

        for btn in (self._theme_btn, self._menu_btn, self._min_btn, self._max_btn, self._close_btn):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            lay.addWidget(btn)

        self.update_theme_icons(is_dark=False)

    def set_step_hint(self, text: str) -> None:
        self._step_hint.setText(text)

    def update_theme_icons(self, is_dark: bool) -> None:
        fg = "#a7b4ae" if is_dark else "#4b5751"
        self._theme_btn.setIcon(svg_icon("sun" if is_dark else "moon", fg, 17))
        self._theme_btn.setIconSize(QSize(17, 17))
        self._menu_btn.setIcon(svg_icon("menu", fg, 17))
        self._menu_btn.setIconSize(QSize(17, 17))
        self._tour_btn.setIcon(svg_icon("spark", "#34a882" if is_dark else "#1f7a5c", 15))
        self._tour_btn.setIconSize(QSize(15, 15))

    def _show_menu(self) -> None:
        pos = self._menu_btn.mapToGlobal(QPoint(0, self._menu_btn.height() + 4))
        self._menu.exec(pos)

    def sync_maximize_icon(self) -> None:
        self._max_btn.setText("❐" if self._window.isMaximized() else "□")

    def _toggle_maximize(self) -> None:
        if self._window.isMaximized():
            self._window.showNormal()
        else:
            self._window.showMaximized()
        self.sync_maximize_icon()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._toggle_maximize()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            # Prefer OS-native window dragging for Aero Snap (drag-to-top maximize / side snap)
            wh = self._window.windowHandle()
            if wh is not None and wh.startSystemMove():
                self._drag_origin = None
                return
            self._drag_origin = event.globalPosition().toPoint()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_origin is not None:
            if self._window.isMaximized():
                self._window.showNormal()
                self._max_btn.setText("□")
            delta = event.globalPosition().toPoint() - self._drag_origin
            self._window.move(self._window.pos() + delta)
            self._drag_origin = event.globalPosition().toPoint()

    def mouseReleaseEvent(self, _event: QMouseEvent) -> None:  # noqa: N802
        self._drag_origin = None
