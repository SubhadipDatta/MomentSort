"""Premium Warm Stone Off-White and Graphite Sage (Gray-Green) themes for MomentSort."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

from PySide6.QtGui import QIcon, QPixmap


def find_asset_path(filename: str) -> Optional[Path]:
    """Locate a bundled asset in PyInstaller _MEIPASS or repository assets/."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "assets" / filename)
    repo_root = Path(__file__).resolve().parents[3]
    candidates.append(repo_root / "assets" / filename)
    for c in candidates:
        if c.is_file():
            return c
    return None


def find_doc_path(filename: str) -> Optional[Path]:
    """Locate a bundled doc file in PyInstaller _MEIPASS or repository docs/."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "docs" / filename)
    repo_root = Path(__file__).resolve().parents[3]
    candidates.append(repo_root / "docs" / filename)
    for c in candidates:
        if c.is_file():
            return c
    return None


def get_app_icon() -> QIcon:
    """Return the application QIcon using OS-native crisp format preference."""
    order = (
        ("momentsort.ico", "logo.png", "logo.svg")
        if sys.platform.startswith("win")
        else ("logo.png", "logo.svg", "momentsort.ico")
    )
    for name in order:
        path = find_asset_path(name)
        if path:
            return QIcon(str(path))
    return QIcon()


def get_logo_pixmap(size: int = 64) -> Optional[QPixmap]:
    """Return a crisp scaled QPixmap of the MomentSort logo."""
    for name in ("logo.png", "logo.svg"):
        path = find_asset_path(name)
        if path:
            pix = QPixmap(str(path))
            if not pix.isNull():
                return pix.scaled(size, size)
    return None


def build_stylesheet(theme_name: str = "offwhite") -> str:
    """Return theme stylesheet with resolved checkmark asset path."""
    raw = DARK_STYLESHEET if theme_name == "dark" else OFFWHITE_STYLESHEET
    chk = find_asset_path("check.svg")
    if chk is not None:
        raw = raw.replace("__CHECK_SVG__", chk.resolve().as_posix())
    else:
        raw = raw.replace("image: url(__CHECK_SVG__);", "")
    return raw


OFFWHITE_STYLESHEET = """
QWidget {
    color: #141a17;
    font-family: "Segoe UI", "Inter", "SF Pro Text", "Noto Sans", sans-serif;
    font-size: 13px;
}

QDialog {
    background-color: #f4f6f4;
}

QWidget#windowShell {
    background-color: #f4f6f4;
    border: 1px solid #d5dcd8;
    border-radius: 12px;
}

QFrame#titlebar {
    background-color: #ffffff;
    border-bottom: 1px solid #e2e7e4;
    border-top-left-radius: 12px;
    border-top-right-radius: 12px;
}

QPushButton#titleBtn {
    background-color: transparent;
    border: none;
    border-radius: 7px;
    color: #54615b;
    font-weight: 600;
}

QPushButton#titleBtn:hover {
    background-color: #edf1ef;
    color: #141a17;
}

QPushButton#titleCloseBtn {
    background-color: transparent;
    border: none;
    border-radius: 7px;
    color: #54615b;
    font-weight: 700;
}

QPushButton#titleCloseBtn:hover {
    background-color: #dc2626;
    color: #ffffff;
}

QMenu {
    background-color: #ffffff;
    color: #141a17;
    border: 1px solid #d5dcd8;
    border-radius: 10px;
    padding: 6px;
}

QMenu::item {
    padding: 7px 22px;
    border-radius: 6px;
}

QMenu::item:selected {
    background-color: #eaf5f0;
    color: #145942;
}

QFrame#sidebar {
    background-color: #ffffff;
    border-right: 1px solid #e2e7e4;
    border-bottom-left-radius: 12px;
}

QFrame#footerbar {
    background-color: #ffffff;
    border-top: 1px solid #e2e7e4;
    border-bottom-right-radius: 12px;
}

QFrame#card, QGroupBox {
    background-color: #ffffff;
    border: 1px solid #e0e6e2;
    border-radius: 12px;
}

QLabel {
    background-color: transparent;
}

QLabel#heading {
    font-size: 18px;
    font-weight: 700;
    color: #141a17;
}

QLabel#pageTitle {
    font-size: 19px;
    font-weight: 700;
    color: #141a17;
}

QLabel#subheading {
    font-size: 12px;
    color: #626e68;
}

QLabel#sectionTitle {
    font-size: 14px;
    font-weight: 700;
    color: #141a17;
}

QLabel#badgeInfo {
    background-color: #eaf5f0;
    color: #145942;
    border: 1px solid #9bd3be;
    border-radius: 12px;
    padding: 4px 12px;
    font-weight: 600;
    font-size: 12px;
}

QLabel#badgeWarn {
    background-color: #fef6e7;
    color: #9a5b13;
    border: 1px solid #f3cf8a;
    border-radius: 12px;
    padding: 4px 12px;
    font-weight: 600;
    font-size: 12px;
}

QLabel#badgeOk {
    background-color: #e6f6ee;
    color: #116244;
    border: 1px solid #8bd0b4;
    border-radius: 12px;
    padding: 4px 12px;
    font-weight: 600;
    font-size: 12px;
}

QLineEdit, QComboBox, QListWidget, QPlainTextEdit, QTextBrowser {
    background-color: #f8faf9;
    color: #141a17;
    border: 1px solid #cfd8d3;
    border-radius: 8px;
    padding: 7px 10px;
    selection-background-color: #1f7a5c;
    selection-color: #ffffff;
}

QLineEdit:focus, QComboBox:focus, QListWidget:focus {
    background-color: #ffffff;
    border: 1px solid #1f7a5c;
}

QComboBox QAbstractItemView {
    background-color: #ffffff;
    color: #141a17;
    border: 1px solid #cfd8d3;
    selection-background-color: #eaf5f0;
    selection-color: #145942;
}

QRadioButton, QCheckBox {
    spacing: 8px;
    color: #141a17;
}

QRadioButton::indicator {
    width: 16px;
    height: 16px;
    border-radius: 9px;
    border: 2px solid #96a59e;
    background-color: #ffffff;
}

QRadioButton::indicator:checked {
    border: 2px solid #1f7a5c;
    background-color: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5, stop:0 #1f7a5c, stop:0.48 #1f7a5c, stop:0.55 #ffffff, stop:1 #ffffff);
}

QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 5px;
    border: 1.5px solid #96a59e;
    background-color: #ffffff;
}

QCheckBox::indicator:checked {
    border: 1.5px solid #1f7a5c;
    background-color: #1f7a5c;
    image: url(__CHECK_SVG__);
}

QPushButton {
    background-color: #eef2f0;
    color: #1d2622;
    border: 1px solid #d1dad5;
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 600;
}

QPushButton:hover {
    background-color: #e2e8e5;
}

QPushButton:disabled {
    background-color: #f6f8f7;
    color: #9ba7a1;
    border-color: #e4e9e6;
}

QPushButton#primary, QPushButton#success {
    background-color: #1f7a5c;
    border: 1px solid #18634a;
    color: #ffffff;
}

QPushButton#primary:hover, QPushButton#success:hover {
    background-color: #18634a;
}

QPushButton#primary:disabled, QPushButton#success:disabled {
    background-color: #a9d5c5;
    border-color: #a9d5c5;
    color: #ffffff;
}

QPushButton#danger {
    background-color: #c94a4a;
    border: 1px solid #b03a3a;
    color: #ffffff;
}

QPushButton#danger:hover {
    background-color: #b03a3a;
}

QPushButton#warning {
    background-color: #fef6e7;
    border: 1px solid #d97706;
    color: #9a5b13;
}

QPushButton#warning:hover {
    background-color: #fdebd0;
}

QPushButton#optionCard {
    background-color: #f8faf9;
    color: #1d2622;
    border: 1.5px solid #dce3df;
    border-radius: 10px;
    padding: 12px 14px;
    text-align: left;
    font-weight: 600;
    min-height: 46px;
}

QPushButton#optionCard:hover {
    background-color: #eff5f2;
    border-color: #9bd3be;
}

QPushButton#optionCard:checked {
    background-color: #eaf5f0;
    color: #145942;
    border: 2px solid #1f7a5c;
}

QToolButton#navRailBtn {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 10px;
    padding: 8px 6px;
    color: #626e68;
    font-weight: 600;
    font-size: 11px;
}

QToolButton#navRailBtn:hover {
    background-color: #eef2f0;
    color: #141a17;
}

QToolButton#navRailBtn[active="true"] {
    background-color: #eaf5f0;
    border: 1px solid #9bd3be;
    color: #145942;
    font-weight: 700;
}

QToolButton#navRailBtn:disabled {
    color: #c2cbc6;
}

QPushButton#chip {
    background-color: #eef2f0;
    color: #4b5751;
    border: 1px solid #cfd8d3;
    border-radius: 14px;
    padding: 5px 12px;
    font-size: 12px;
    font-weight: 600;
}

QPushButton#chip:checked {
    background-color: #eaf5f0;
    color: #145942;
    border: 1px solid #1f7a5c;
}

QPushButton#chipIgnore {
    background-color: #eef2f0;
    color: #626e68;
    border: 1px solid #cfd8d3;
    border-radius: 14px;
    padding: 5px 12px;
    font-size: 12px;
    font-weight: 600;
}

QPushButton#chipIgnore:checked {
    background-color: #fef2f2;
    color: #b91c1c;
    border: 1px solid #fca5a5;
}

QPushButton#perfPill {
    background-color: #eaf5f0;
    color: #145942;
    border: 1px solid #9bd3be;
    border-radius: 11px;
    padding: 4px 10px;
    font-size: 11px;
    font-weight: 600;
}

QPushButton#perfPill:hover {
    background-color: #dff0e8;
}

QProgressBar {
    background-color: #e2e7e4;
    border: none;
    border-radius: 6px;
    text-align: center;
    height: 12px;
    color: #141a17;
    font-size: 10px;
    font-weight: 600;
}

QProgressBar::chunk {
    background-color: #1f7a5c;
    border-radius: 6px;
}

QScrollArea, QScrollArea > QWidget > QWidget {
    border: none;
    background-color: transparent;
}

QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 4px 0;
}

QScrollBar::handle:vertical {
    background: #c2cbc6;
    border-radius: 4px;
    min-height: 28px;
}

QScrollBar::handle:vertical:hover {
    background: #9aa7a0;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
"""


DARK_STYLESHEET = """
QWidget {
    color: #eef2ef;
    font-family: "Segoe UI", "Inter", "SF Pro Text", "Noto Sans", sans-serif;
    font-size: 13px;
}

QDialog {
    background-color: #121615;
}

QWidget#windowShell {
    background-color: #121615;
    border: 1px solid #28312d;
    border-radius: 12px;
}

QFrame#titlebar {
    background-color: #161c1a;
    border-bottom: 1px solid #262f2b;
    border-top-left-radius: 12px;
    border-top-right-radius: 12px;
}

QPushButton#titleBtn {
    background-color: transparent;
    border: none;
    border-radius: 7px;
    color: #9ba8a1;
    font-weight: 600;
}

QPushButton#titleBtn:hover {
    background-color: #242d29;
    color: #f1f5f2;
}

QPushButton#titleCloseBtn {
    background-color: transparent;
    border: none;
    border-radius: 7px;
    color: #9ba8a1;
    font-weight: 700;
}

QPushButton#titleCloseBtn:hover {
    background-color: #c94a4a;
    color: #ffffff;
}

QMenu {
    background-color: #1d2421;
    color: #eef2ef;
    border: 1px solid #2e3834;
    border-radius: 10px;
    padding: 6px;
}

QMenu::item {
    padding: 7px 22px;
    border-radius: 6px;
}

QMenu::item:selected {
    background-color: #234237;
    color: #b7ebd6;
}

QFrame#sidebar {
    background-color: #161c1a;
    border-right: 1px solid #262f2b;
    border-bottom-left-radius: 12px;
}

QFrame#footerbar {
    background-color: #161c1a;
    border-top: 1px solid #262f2b;
    border-bottom-right-radius: 12px;
}

QFrame#card, QGroupBox {
    background-color: #1b221f;
    border: 1px solid #2a3430;
    border-radius: 12px;
}

QLabel {
    background-color: transparent;
}

QLabel#heading {
    font-size: 18px;
    font-weight: 700;
    color: #f2f5f3;
}

QLabel#pageTitle {
    font-size: 19px;
    font-weight: 700;
    color: #f2f5f3;
}

QLabel#subheading {
    font-size: 12px;
    color: #95a39c;
}

QLabel#sectionTitle {
    font-size: 14px;
    font-weight: 700;
    color: #f2f5f3;
}

QLabel#badgeInfo {
    background-color: #1b3129;
    color: #a7e3ce;
    border: 1px solid #2f6b56;
    border-radius: 12px;
    padding: 4px 12px;
    font-weight: 600;
    font-size: 12px;
}

QLabel#badgeWarn {
    background-color: #362a16;
    color: #f4d38c;
    border: 1px solid #755925;
    border-radius: 12px;
    padding: 4px 12px;
    font-weight: 600;
    font-size: 12px;
}

QLabel#badgeOk {
    background-color: #18362a;
    color: #9de4c6;
    border: 1px solid #2e8b6e;
    border-radius: 12px;
    padding: 4px 12px;
    font-weight: 600;
    font-size: 12px;
}

QLineEdit, QComboBox, QListWidget, QPlainTextEdit, QTextBrowser {
    background-color: #121615;
    color: #eef2ef;
    border: 1px solid #2b3631;
    border-radius: 8px;
    padding: 7px 10px;
    selection-background-color: #2e8b6e;
    selection-color: #ffffff;
}

QLineEdit:focus, QComboBox:focus, QListWidget:focus {
    border: 1px solid #38a381;
}

QComboBox QAbstractItemView {
    background-color: #1b221f;
    color: #eef2ef;
    border: 1px solid #34413b;
    selection-background-color: #234237;
    selection-color: #b7ebd6;
}

QRadioButton, QCheckBox {
    spacing: 8px;
    color: #e6ece8;
}

QRadioButton::indicator {
    width: 16px;
    height: 16px;
    border-radius: 9px;
    border: 2px solid #596962;
    background-color: #121615;
}

QRadioButton::indicator:hover {
    border-color: #82968d;
}

QRadioButton::indicator:checked {
    border: 2px solid #34a882;
    background-color: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5, stop:0 #34a882, stop:0.48 #34a882, stop:0.55 #121615, stop:1 #121615);
}

QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 5px;
    border: 1.5px solid #596962;
    background-color: #121615;
}

QCheckBox::indicator:hover {
    border-color: #82968d;
}

QCheckBox::indicator:checked {
    border: 1.5px solid #34a882;
    background-color: #2e8b6e;
    image: url(__CHECK_SVG__);
}

QPushButton {
    background-color: #222a27;
    color: #eef2ef;
    border: 1px solid #323e39;
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 600;
}

QPushButton:hover {
    background-color: #2b3531;
}

QPushButton:disabled {
    background-color: #181e1c;
    color: #53605a;
    border-color: #232b28;
}

QPushButton#primary, QPushButton#success {
    background-color: #277d62;
    border: 1px solid #34a882;
    color: #ffffff;
}

QPushButton#primary:hover, QPushButton#success:hover {
    background-color: #216a53;
}

QPushButton#primary:disabled, QPushButton#success:disabled {
    background-color: #1c3a30;
    border-color: #244b3e;
    color: #6b877d;
}

QPushButton#danger {
    background-color: #b93838;
    border: 1px solid #d45050;
    color: #ffffff;
}

QPushButton#danger:hover {
    background-color: #9e2d2d;
}

QPushButton#warning {
    background-color: #362a16;
    border: 1px solid #d97706;
    color: #f4d38c;
}

QPushButton#warning:hover {
    background-color: #4a391e;
}

QPushButton#optionCard {
    background-color: #161c1a;
    color: #d6dfda;
    border: 1.5px solid #2a3430;
    border-radius: 10px;
    padding: 12px 14px;
    text-align: left;
    font-weight: 600;
    min-height: 46px;
}

QPushButton#optionCard:hover {
    background-color: #1f2824;
    border-color: #3f594f;
}

QPushButton#optionCard:checked {
    background-color: #1a332a;
    color: #b7ebd6;
    border: 2px solid #34a882;
}

QToolButton#navRailBtn {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 10px;
    padding: 8px 6px;
    color: #92a099;
    font-weight: 600;
    font-size: 11px;
}

QToolButton#navRailBtn:hover {
    background-color: #222a27;
    color: #f2f5f3;
}

QToolButton#navRailBtn[active="true"] {
    background-color: #1b332b;
    border: 1px solid #34a882;
    color: #b7ebd6;
    font-weight: 700;
}

QToolButton#navRailBtn:disabled {
    color: #3d4843;
}

QPushButton#chip {
    background-color: #161c1a;
    color: #95a39c;
    border: 1px solid #2c3732;
    border-radius: 14px;
    padding: 5px 12px;
    font-size: 12px;
    font-weight: 600;
}

QPushButton#chip:checked {
    background-color: #1b332b;
    color: #a7e3ce;
    border: 1px solid #34a882;
}

QPushButton#chipIgnore {
    background-color: #161c1a;
    color: #95a39c;
    border: 1px solid #2c3732;
    border-radius: 14px;
    padding: 5px 12px;
    font-size: 12px;
    font-weight: 600;
}

QPushButton#chipIgnore:checked {
    background-color: #3b1d1f;
    color: #f8b4b4;
    border: 1px solid #b94a4a;
}

QPushButton#perfPill {
    background-color: #1b332b;
    color: #a7e3ce;
    border: 1px solid #2e6b54;
    border-radius: 11px;
    padding: 4px 10px;
    font-size: 11px;
    font-weight: 600;
}

QPushButton#perfPill:hover {
    background-color: #224136;
}

QProgressBar {
    background-color: #121615;
    border: 1px solid #2a3430;
    border-radius: 6px;
    text-align: center;
    height: 12px;
    color: #eef2ef;
}

QProgressBar::chunk {
    background-color: #2e8b6e;
    border-radius: 5px;
}

QScrollArea, QScrollArea > QWidget > QWidget {
    border: none;
    background-color: transparent;
}

QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 4px 0;
}

QScrollBar::handle:vertical {
    background: #2f3b36;
    border-radius: 4px;
    min-height: 28px;
}

QScrollBar::handle:vertical:hover {
    background: #42534c;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
"""

LIGHT_STYLESHEET = OFFWHITE_STYLESHEET
