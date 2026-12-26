"""Date parsing, filename timestamp extraction, and output path formatting."""

from __future__ import annotations

import calendar
import re
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Optional

FILENAME_TAG_KEY = "__FILENAME__"

FOLDER_PRESETS: dict[str, str] = {
    "Year / Number-Month (2026/06-June) — Default": "{YYYY}/{MM}-{MMMM}",
    "Year / Month Name (2026/June)": "{YYYY}/{MMMM}",
    "Year / Month Number (2026/01)": "{YYYY}/{MM}",
    "Year / Short Month (2026/Jun)": "{YYYY}/{MMM}",
    "Year / Number - Month (2026/06 - June)": "{YYYY}/{MM} - {MMMM}",
    "Year / Year-Month (2026/2026-06)": "{YYYY}/{YYYY}-{MM}",
    "Year-Month Flat (2026-06)": "{YYYY}-{MM}",
    "Year / Month / Day (2026/June/25)": "{YYYY}/{MMMM}/{DD}",
}

# Reasonable bounds for camera/phone media timestamps
_MIN_YEAR = 1970
_MAX_YEAR = datetime.now().year + 2

_EXIF_DATE_PATTERNS = (
    "%Y:%m:%d %H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%Y:%m:%d %H:%M",
    "%Y-%m-%d %H:%M",
    "%Y/%m/%d %H:%M:%S",
    "%Y:%m:%d",
    "%Y-%m-%d",
)

# Filename date patterns ordered from highest specificity to lowest
_FILENAME_REGEXES = (
    # YYYYMMDD_HHMMSS (with optional fractional/ms digits like Pixel PXL_20231103_091500123)
    re.compile(
        r"(?<!\d)(?P<y>(?:19|20)\d{2})[-_.]?(?P<m>0[1-9]|1[0-2])[-_.]?(?P<d>0[1-9]|[12]\d|3[01])"
        r"[-_. T](?P<H>[01]\d|2[0-3])[-_.:]?(?P<M>[0-5]\d)[-_.:]?(?P<S>[0-5]\d)(?:\d{1,6})?(?!\d)"
    ),
    # YYYYMMDD (e.g., IMG-20240512-WA0001, 20240512_photo)
    re.compile(
        r"(?<!\d)(?P<y>(?:19|20)\d{2})(?P<m>0[1-9]|1[0-2])(?P<d>0[1-9]|[12]\d|3[01])(?!\d)"
    ),
    # YYYY-MM-DD or YYYY_MM_DD or YYYY.MM.DD
    re.compile(
        r"(?<!\d)(?P<y>(?:19|20)\d{2})[-_.](?P<m>0[1-9]|1[0-2])[-_.](?P<d>0[1-9]|[12]\d|3[01])(?!\d)"
    ),
    # Unambiguous DD-MM-YYYY (when day is 13..31 so it cannot be confused with MM-DD-YYYY)
    re.compile(
        r"(?<!\d)(?P<d>1[3-9]|2\d|3[01])[-_.](?P<m>0[1-9]|1[0-2])[-_.](?P<y>(?:19|20)\d{2})(?!\d)"
    ),
    # Unambiguous MM-DD-YYYY (when day is 13..31 so it cannot be confused with DD-MM-YYYY)
    re.compile(
        r"(?<!\d)(?P<m>0[1-9]|1[0-2])[-_.](?P<d>1[3-9]|2\d|3[01])[-_.](?P<y>(?:19|20)\d{2})(?!\d)"
    ),
)

# 10-digit seconds or 13-digit milliseconds Unix epoch in filename (years ~2000-2035)
_EPOCH_MS_REGEX = re.compile(r"(?<!\d)(?P<ts>(?:9[5-9]\d{11}|1\d{12}|20\d{11}))(?!\d)")
_EPOCH_S_REGEX = re.compile(r"(?<!\d)(?P<ts>(?:9[5-9]\d{8}|1\d{9}|20\d{8}))(?!\d)")

_INVALID_PATH_CHARS = re.compile(r'[<>:"|?*\x00-\x1f]')


def is_valid_media_datetime(dt: Optional[datetime]) -> bool:
    """Verify parsed datetime falls inside sensible media bounds."""
    if dt is None:
        return False
    return _MIN_YEAR <= dt.year <= _MAX_YEAR


def parse_metadata_date(raw: object) -> Optional[datetime]:
    """Parse an ExifTool or EXIF date value into a naive local-wall-clock datetime."""
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.replace(tzinfo=None) if is_valid_media_datetime(raw) else None

    text = str(raw).strip()
    if not text or text.startswith("0000"):
        return None

    # Strip fractional seconds and trailing timezone markers (e.g., .123+05:30 or Z)
    cleaned = re.sub(r"\.\d+", "", text)
    cleaned = re.sub(r"(Z|[+-]\d{2}:?\d{2})$", "", cleaned).strip()
    cleaned = cleaned.replace("T", " ")

    for fmt in _EXIF_DATE_PATTERNS:
        try:
            dt = datetime.strptime(cleaned, fmt)
            if is_valid_media_datetime(dt):
                return dt
        except ValueError:
            continue

    # Try ISO 8601 directly if anything remains
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        dt = dt.replace(tzinfo=None)
        if is_valid_media_datetime(dt):
            return dt
    except ValueError:
        pass

    return None


def parse_date_from_filename(filename: str) -> Optional[datetime]:
    """Extract a date/datetime from common camera, phone, WhatsApp, or epoch filenames."""
    stem = Path(filename).stem

    for pattern in _FILENAME_REGEXES:
        match = pattern.search(stem)
        if match:
            groups = match.groupdict()
            try:
                dt = datetime(
                    int(groups["y"]),
                    int(groups["m"]),
                    int(groups["d"]),
                    int(groups.get("H") or 0),
                    int(groups.get("M") or 0),
                    int(groups.get("S") or 0),
                )
                if is_valid_media_datetime(dt):
                    return dt
            except ValueError:
                continue

    for epoch_re, divisor in ((_EPOCH_MS_REGEX, 1000.0), (_EPOCH_S_REGEX, 1.0)):
        match = epoch_re.search(stem)
        if match:
            try:
                ts = int(match.group("ts")) / divisor
                dt = datetime.fromtimestamp(ts, tz=timezone.utc).astimezone().replace(tzinfo=None)
                if is_valid_media_datetime(dt):
                    return dt
            except (ValueError, OSError, OverflowError):
                continue

    return None


def format_relative_folder(
    dt: Optional[datetime],
    template: str,
    unknown_folder: str = "Unknown_Date",
) -> Path:
    """Format a safe relative folder path from a datetime and user template."""
    if dt is None:
        safe_unknown = _sanitize_segment(unknown_folder) or "Unknown_Date"
        return Path(safe_unknown)

    month_full = calendar.month_name[dt.month]
    month_abbr = calendar.month_abbr[dt.month]

    tokens = {
        "{YYYY}": f"{dt.year:04d}",
        "{YY}": f"{dt.year % 100:02d}",
        "{MM}": f"{dt.month:02d}",
        "{M}": str(dt.month),
        "{MMM}": month_abbr,
        "{MMMM}": month_full,
        "{DD}": f"{dt.day:02d}",
        "{D}": str(dt.day),
    }

    normalized = (template or "{YYYY}/{MM}").replace("\\", "/").strip("/")
    for token, value in tokens.items():
        normalized = normalized.replace(token, value)

    parts = [
        _sanitize_segment(part)
        for part in PurePosixPath(normalized).parts
        if part not in ("", ".", "..", "/")
    ]
    if not parts:
        return Path(f"{dt.year:04d}", f"{dt.month:02d}")
    return Path(*parts)


def validate_folder_template(template: str) -> tuple[bool, str]:
    """Validate a custom folder template and return (is_valid, preview_or_error)."""
    if not template or not template.strip():
        return False, "Template cannot be empty."
    sample = datetime(2026, 6, 15, 14, 30, 0)
    try:
        rel = format_relative_folder(sample, template)
        return True, str(rel).replace("\\", "/")
    except Exception as exc:  # pragma: no cover - defensive
        return False, str(exc)


def _sanitize_segment(segment: str) -> str:
    cleaned = _INVALID_PATH_CHARS.sub("_", segment).strip().strip(".")
    return cleaned
