"""Unit tests for date parsing, filename extraction, and folder templates."""

from datetime import datetime
from pathlib import Path

from momentsort.core.date_parser import (
    format_relative_folder,
    parse_date_from_filename,
    parse_metadata_date,
    validate_folder_template,
)


def test_parse_metadata_date_variants():
    assert parse_metadata_date("2025:08:19 14:22:05") == datetime(2025, 8, 19, 14, 22, 5)
    assert parse_metadata_date("2025-08-19T14:22:05.123+05:30") == datetime(2025, 8, 19, 14, 22, 5)
    assert parse_metadata_date("2025-08-19 14:22:05Z") == datetime(2025, 8, 19, 14, 22, 5)
    assert parse_metadata_date("0000:00:00 00:00:00") is None
    assert parse_metadata_date("") is None


def test_parse_date_from_filename_patterns():
    assert parse_date_from_filename("IMG_20240512_143022.jpg") == datetime(2024, 5, 12, 14, 30, 22)
    assert parse_date_from_filename("PXL_20231103_091500123.mp4") == datetime(2023, 11, 3, 9, 15, 0)
    assert parse_date_from_filename("IMG-20220704-WA0001.jpg") == datetime(2022, 7, 4, 0, 0, 0)
    assert parse_date_from_filename("2021-12-25 18.05.33.mov") == datetime(2021, 12, 25, 18, 5, 33)
    assert parse_date_from_filename("Shot_25-01-2024.jpg") == datetime(2024, 1, 25, 0, 0, 0)
    assert parse_date_from_filename("random_vacation_pic.jpg") is None


def test_parse_date_from_filename_epoch():
    dt = parse_date_from_filename("1704067200000.jpg")
    assert dt is not None
    assert dt.year in (2023, 2024)


def test_format_relative_folder_and_sanitization():
    dt = datetime(2026, 6, 15, 10, 0, 0)
    assert format_relative_folder(dt, "{YYYY}/{MMMM}") == Path("2026", "June")
    assert format_relative_folder(dt, "{YYYY}/{MM}") == Path("2026", "06")
    assert format_relative_folder(dt, "{YYYY}/{MM} - {MMMM}") == Path("2026", "06 - June")
    assert format_relative_folder(dt, "{YYYY}/{YYYY}-{MM}") == Path("2026", "2026-06")
    assert format_relative_folder(dt, "../../{YYYY}/{MMMM}") == Path("2026", "June")
    assert format_relative_folder(None, "{YYYY}/{MMMM}", "NoDate") == Path("NoDate")

    ok, preview = validate_folder_template("{YYYY}/{MMM}")
    assert ok is True
    assert preview == "2026/Jun"
