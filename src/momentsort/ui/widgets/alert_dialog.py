"""Modern themed alert and confirmation dialogs replacing native OS QMessageBox."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


_BADGE_SVGS: dict[str, tuple[str, str, str]] = {
    "info": (
        "#1f7a5c",
        "#e6f4ee",
        '<svg viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="2.1" stroke-linecap="round">'
        '<circle cx="12" cy="12" r="9"/><line x1="12" y1="16" x2="12" y2="11"/>'
        '<circle cx="12" cy="8" r="0.9" fill="{c}"/></svg>',
    ),
    "question": (
        "#1f7a5c",
        "#e6f4ee",
        '<svg viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="2.1" stroke-linecap="round">'
        '<circle cx="12" cy="12" r="9"/>'
        '<path d="M9.6 9.2a2.5 2.5 0 0 1 4.8.8c0 1.6-2.4 2.1-2.4 3.5"/>'
        '<circle cx="12" cy="17" r="0.9" fill="{c}"/></svg>',
    ),
    "warning": (
        "#d97706",
        "#fef3c7",
        '<svg viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M12 3L2.5 19.5h19L12 3z"/><line x1="12" y1="10" x2="12" y2="14"/>'
        '<circle cx="12" cy="17" r="0.9" fill="{c}"/></svg>',
    ),
    "error": (
        "#dc2626",
        "#fee2e2",
        '<svg viewBox="0 0 24 24" fill="none" stroke="{c}" stroke-width="2.1" stroke-linecap="round">'
        '<circle cx="12" cy="12" r="9"/><line x1="15" y1="9" x2="9" y2="15"/>'
        '<line x1="9" y1="9" x2="15" y2="15"/></svg>',
    ),
}


def _render_badge(kind: str, size: int = 26) -> QPixmap:
    stroke, _bg, tmpl = _BADGE_SVGS.get(kind, _BADGE_SVGS["info"])
    svg_bytes = QByteArray(tmpl.format(c=stroke).encode("utf-8"))
    renderer = QSvgRenderer(svg_bytes)
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    renderer.render(painter)
    painter.end()
    return pix


class ModernAlertDialog(QDialog):
    """Frameless-clean themed modal dialog matching MomentSort's design language."""

    def __init__(
        self,
        title: str,
        message: str,
        kind: str = "info",
        confirm_text: str = "OK",
        cancel_text: Optional[str] = None,
        destructive: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(440)
        self.setMaximumWidth(560)

        app = QApplication.instance()
        qss = (app.styleSheet() if isinstance(app, QApplication) else "") or ""
        is_dark = "#121615" in qss
        if not is_dark and parent is not None:
            is_dark = "18, 22, 21" in parent.palette().window().color().name()

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(14)

        card = QFrame()
        card.setObjectName("card")
        cl = QHBoxLayout(card)
        cl.setContentsMargins(16, 16, 16, 16)
        cl.setSpacing(14)

        stroke, light_bg, _tmpl = _BADGE_SVGS.get(kind, _BADGE_SVGS["info"])
        dark_bg = {
            "info": "#19332a",
            "question": "#19332a",
            "warning": "#362712",
            "error": "#3a191c",
        }.get(kind, "#19332a")
        badge_bg = dark_bg if is_dark else light_bg

        icon_wrap = QLabel()
        icon_wrap.setFixedSize(44, 44)
        icon_wrap.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_wrap.setPixmap(_render_badge(kind, 24))
        icon_wrap.setStyleSheet(
            f"background-color: {badge_bg}; border: 1px solid {stroke}; border-radius: 22px;"
        )

        text_col = QVBoxLayout()
        text_col.setSpacing(6)
        title_lbl = QLabel(title)
        title_lbl.setStyleSheet("font-size: 15px; font-weight: 700;")
        title_lbl.setWordWrap(True)

        msg_lbl = QLabel(message)
        msg_lbl.setWordWrap(True)
        msg_lbl.setStyleSheet("font-size: 13px; line-height: 1.4;")
        msg_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        text_col.addWidget(title_lbl)
        text_col.addWidget(msg_lbl)

        cl.addWidget(icon_wrap, alignment=Qt.AlignmentFlag.AlignTop)
        cl.addLayout(text_col, stretch=1)
        root.addWidget(card)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        btn_row.addStretch()

        if cancel_text:
            cancel_btn = QPushButton(cancel_text)
            cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            cancel_btn.setMinimumWidth(96)
            cancel_btn.clicked.connect(self.reject)
            btn_row.addWidget(cancel_btn)

        ok_btn = QPushButton(confirm_text)
        ok_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ok_btn.setMinimumWidth(116)
        if destructive:
            ok_btn.setStyleSheet(
                "QPushButton { background-color: #dc2626; color: #ffffff; border: 1px solid #b91c1c; "
                "border-radius: 8px; padding: 8px 16px; font-weight: 700; }"
                "QPushButton:hover { background-color: #b91c1c; }"
            )
        else:
            ok_btn.setObjectName("primary")
        ok_btn.setDefault(True)
        ok_btn.clicked.connect(self.accept)
        btn_row.addWidget(ok_btn)

        root.addLayout(btn_row)


def ask_confirm(
    parent: Optional[QWidget],
    title: str,
    message: str,
    confirm_text: str = "Yes, Continue",
    cancel_text: str = "No, Cancel",
    destructive: bool = False,
) -> bool:
    """Show a modern themed confirmation modal and return True if accepted."""
    dlg = ModernAlertDialog(
        title=title,
        message=message,
        kind="warning" if destructive else "question",
        confirm_text=confirm_text,
        cancel_text=cancel_text,
        destructive=destructive,
        parent=parent,
    )
    return dlg.exec() == QDialog.DialogCode.Accepted


def show_info(parent: Optional[QWidget], title: str, message: str) -> None:
    ModernAlertDialog(title=title, message=message, kind="info", confirm_text="OK", parent=parent).exec()


def show_warning(parent: Optional[QWidget], title: str, message: str) -> None:
    ModernAlertDialog(title=title, message=message, kind="warning", confirm_text="OK", parent=parent).exec()


def show_error(parent: Optional[QWidget], title: str, message: str) -> None:
    ModernAlertDialog(
        title=title, message=message, kind="error", confirm_text="OK", destructive=True, parent=parent
    ).exec()
