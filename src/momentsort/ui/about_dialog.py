"""About dialog displaying MomentSort branding, developers, version, and bundled runtime info."""

from __future__ import annotations

import platform
import sys
from typing import Optional

from PySide6 import __version__ as PYSIDE_VERSION
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from momentsort import __app_name__, __version__
from momentsort.core.exiftool_client import find_exiftool_executable
from momentsort.core.resource_manager import AdaptiveResourceManager
from momentsort.ui.theme import get_logo_pixmap

PORTFOLIO_URL = "https://subhadipdatta.github.io/"
GITHUB_URL = "https://github.com/SubhadipDatta/MomentSort"


class AboutDialog(QDialog):
    """Software About page with logo, developer credits, version, and bundled diagnostics."""

    def __init__(
        self,
        exiftool_custom_path: Optional[str] = None,
        exiftool_version: Optional[str] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle(f"About {__app_name__}")
        self.resize(580, 500)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setSpacing(12)

        hero = QFrame()
        hero.setObjectName("card")
        hero_row = QHBoxLayout(hero)
        hero_row.setSpacing(16)

        logo_lbl = QLabel()
        pix = get_logo_pixmap(76)
        if pix:
            logo_lbl.setPixmap(pix)
        logo_lbl.setFixedSize(80, 80)
        logo_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        title_col = QVBoxLayout()
        name_lbl = QLabel(f"{__app_name__}  v{__version__}")
        name_lbl.setObjectName("heading")
        desc_lbl = QLabel(
            "Smart cross-platform photo & video organizer with camera metadata intelligence, "
            "timeline filtering, SHA-256 verification, and inline media playback."
        )
        desc_lbl.setWordWrap(True)
        desc_lbl.setObjectName("subheading")
        title_col.addWidget(name_lbl)
        title_col.addWidget(desc_lbl)

        hero_row.addWidget(logo_lbl)
        hero_row.addLayout(title_col, stretch=1)
        root.addWidget(hero)

        detected_exif = find_exiftool_executable(exiftool_custom_path)
        exif_str = (
            f"v{exiftool_version} (Bundled)"
            if detected_exif and exiftool_version
            else (detected_exif or "Built-in Pillow EXIF + File Stat Fallback")
        )
        hw = AdaptiveResourceManager().snapshot(refresh_gpu=True)
        gpu_str = hw.gpu_name or "Standard Display Adapter"
        if hw.gpu_vram_total_mb:
            gpu_str += f" ({hw.gpu_vram_total_mb:,} MB VRAM)"

        browser = QTextBrowser()
        browser.setOpenExternalLinks(True)
        browser.setHtml(
            f"""
            <h3 style="margin-top:4px;">Developers</h3>
            <ul>
              <li><b>Subhadip Datta</b> — Creator &amp; Lead Developer &nbsp;•&nbsp;
                  <a href="{PORTFOLIO_URL}">{PORTFOLIO_URL}</a></li>
              <li><b>Antigravity</b> — AI Architecture &amp; Engineering Partner</li>
            </ul>
            <h3>Bundled Runtime &amp; Hardware</h3>
            <ul>
              <li><b>App Version:</b> {__version__}</li>
              <li><b>Operating System:</b> {platform.system()} {platform.release()} ({platform.machine()})</li>
              <li><b>CPU / Parallel Pool:</b> {hw.cpu_count} Logical Cores (Adaptive ≥70% Scaling)</li>
              <li><b>GPU Hardware Decode:</b> {gpu_str}</li>
              <li><b>Bundled Python:</b> {sys.version.split()[0]} (Isolated)</li>
              <li><b>Qt / PySide6:</b> {PYSIDE_VERSION}</li>
              <li><b>ExifTool Engine:</b> {exif_str}</li>
            </ul>
            <h3>Open Source &amp; Licenses</h3>
            <p>
              <b>License:</b> MIT License &nbsp;|&nbsp;
              <b>Repository:</b> <a href="{GITHUB_URL}">{GITHUB_URL}</a>
            </p>
            <p style="font-size:11px;">
              Powered by Qt for Python (LGPLv3), Phil Harvey's ExifTool, and Pillow.
            </p>
            """
        )
        root.addWidget(browser, stretch=1)

        btn_row = QHBoxLayout()
        site_btn = QPushButton("Subhadip Datta Website")
        site_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(PORTFOLIO_URL)))
        gh_btn = QPushButton("GitHub Repo")
        gh_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(GITHUB_URL)))
        close_btn = QPushButton("Close")
        close_btn.setObjectName("primary")
        close_btn.clicked.connect(self.accept)

        btn_row.addWidget(site_btn)
        btn_row.addWidget(gh_btn)
        btn_row.addStretch()
        btn_row.addWidget(close_btn)
        root.addLayout(btn_row)
