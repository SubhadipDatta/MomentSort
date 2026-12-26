"""Local rotating diagnostic logger for MomentSort (no remote telemetry)."""

from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path


def get_log_file_path() -> Path:
    """Return OS-appropriate user-local path for MomentSort's diagnostic log."""
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    elif os.uname().sysname == "Darwin":  # type: ignore[attr-defined]
        base = Path.home() / "Library" / "Logs"
    else:
        base = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state"))
    log_dir = base / "MomentSort"
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir / "momentsort.log"


def configure_logging() -> logging.Logger:
    """Configure rotating local file logging and return the `momentsort` logger."""
    logger = logging.getLogger("momentsort")
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    log_path = get_log_file_path()
    handler = RotatingFileHandler(
        log_path,
        maxBytes=2 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    return logger
