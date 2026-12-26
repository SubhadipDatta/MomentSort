"""Application entry point for MomentSort."""

from __future__ import annotations

import sys

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from momentsort import __app_name__, __version__
from momentsort.core.app_logger import configure_logging
from momentsort.ui.main_window import MainWindow
from momentsort.ui.theme import DARK_STYLESHEET, OFFWHITE_STYLESHEET, get_app_icon


def main() -> int:
    logger = configure_logging()
    logger.info("Starting %s v%s", __app_name__, __version__)

    app = QApplication(sys.argv)
    app.setApplicationName(__app_name__)
    app.setOrganizationName("MomentSort")
    app.setStyle("Fusion")
    app.setWindowIcon(get_app_icon())

    settings = QSettings("MomentSort", "MomentSort")
    theme = settings.value("ui_theme_v2", "offwhite")
    app.setStyleSheet(DARK_STYLESHEET if theme == "dark" else OFFWHITE_STYLESHEET)

    window = MainWindow()
    window.show()
    return app.exec()
