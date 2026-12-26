"""Integration tests for scanner, mutually exclusive date tiers, SHA-256 checks, and metadata."""

from datetime import date, datetime
from pathlib import Path

from PIL import Image

from momentsort.core.date_parser import FILENAME_TAG_KEY
from momentsort.core.executor import apply_conflict_decisions, execute_sort_plan
from momentsort.core.exiftool_client import friendly_tag_name
from momentsort.core.models import (
    ConflictDecision,
    ConflictPolicy,
    DateTagEntry,
    DateTier,
    ExactMatchPolicy,
    OperationMode,
    SortConfig,
)
from momentsort.core.planner import build_sort_plan
from momentsort.core.scanner import (
    classify_file_best_date,
    compute_tier_summaries,
    parse_semicolon_list,
    scan_input_folder,
)


def test_semicolon_list_parsing():
    assert parse_semicolon_list(".JPG; jpeg ; ; .PNG ", strip_leading_dots=True) == [
        "jpg",
        "jpeg",
        "png",
    ]
    assert parse_semicolon_list("screenshot; .trush; .TRASH") == [
        "screenshot",
        ".trush",
        ".trash",
    ]


def test_waterfall_date_tiers_mutually_exclusive(tmp_path: Path):
    # File 1 has Camera Date Taken + GPS match -> ONLY Camera tier counted
    t1, d1, _s1, gps1 = classify_file_best_date(
        {
            "ExifIFD:DateTimeOriginal": datetime(2024, 6, 15, 10, 0),
            "ExifIFD:CreateDate": datetime(2024, 6, 15, 10, 0),
            "File:FileModifyDate": datetime(2025, 1, 1, 0, 0),
        },
        datetime(2024, 6, 15, 10, 0),
        date(2024, 6, 15),
    )
    assert t1 == DateTier.CAMERA_TAKEN
    assert d1 == datetime(2024, 6, 15, 10, 0)
    assert gps1 is True

    # File 2 has NO Camera Date Taken -> falls to Date Created
    t2, d2, _s2, _g2 = classify_file_best_date(
        {"XMP:DateCreated": datetime(2024, 7, 1, 9, 0), "File:FileModifyDate": datetime(2025, 1, 1, 0, 0)},
        None,
    )
    assert t2 == DateTier.DATE_CREATED
    assert d2 == datetime(2024, 7, 1, 9, 0)

    # File 3 has only Filename date + File Modified -> Filename wins
    t3, d3, _s3, _g3 = classify_file_best_date(
        {"File:FileModifyDate": datetime(2025, 1, 1, 0, 0)},
        datetime(2023, 8, 5, 12, 0),
    )
    assert t3 == DateTier.FILENAME
    assert d3 == datetime(2023, 8, 5, 12, 0)


def test_scan_ignore_and_extension_discovery(tmp_path: Path):
    in_dir = tmp_path / "input"
    out_dir = tmp_path / "output"
    in_dir.mkdir()
    out_dir.mkdir()

    (in_dir / "IMG_20240512_100000.jpg").write_bytes(b"photo1")
    (in_dir / "VID_20240601_120000.mp4").write_bytes(b"video1")
    (in_dir / "document.pdf").write_bytes(b"pdfdata")
    (in_dir / "Screenshot_20240512.png").write_bytes(b"ignored-screenshot")
    (in_dir / ".trush_999.jpg").write_bytes(b"ignored-trush")

    res = scan_input_folder(
        input_dir=in_dir,
        output_dir=out_dir,
        ignore_patterns=["screenshot", ".trush"],
    )

    assert len(res.ignored_files) == 2
    assert set(res.extension_counts.keys()) == {"jpg", "mp4", "pdf"}
    assert len(res.files) == 3
    summaries = compute_tier_summaries(res.files)
    assert sum(s.file_count for s in summaries) == 3


def test_planner_preserves_metadata_and_handles_sha256(tmp_path: Path):
    in_dir = tmp_path / "input"
    out_dir = tmp_path / "output"
    in_dir.mkdir()
    (out_dir / "2024" / "May").mkdir(parents=True)

    # Create real JPEG with EXIF bytes so metadata preservation is verified
    img_with_exif = in_dir / "IMG_20240512_100000.jpg"
    im = Image.new("RGB", (20, 20), (10, 120, 80))
    exif = im.getexif()
    exif[36867] = "2024:05:12 10:00:00"
    im.save(img_with_exif, exif=exif)

    same_file = in_dir / "IMG_20240512_100001.jpg"
    same_file.write_bytes(b"identical-bytes")
    (out_dir / "2024" / "May" / "IMG_20240512_100001.jpg").write_bytes(b"identical-bytes")

    diff_file = in_dir / "IMG_20240513_100000.jpg"
    diff_file.write_bytes(b"new-bytes-v2")
    (out_dir / "2024" / "May" / "IMG_20240513_100000.jpg").write_bytes(b"old-bytes-v1")

    new_vid = in_dir / "VID_20240601_120000.mp4"
    new_vid.write_bytes(b"video-bytes")

    (in_dir / "notes.pdf").write_bytes(b"ignore-pdf")

    scan = scan_input_folder(in_dir, out_dir)
    cfg = SortConfig(
        input_dir=in_dir,
        output_dir=out_dir,
        operation_mode=OperationMode.COPY,
        folder_template="{YYYY}/{MMMM}",
        included_extensions=["jpg", "mp4"],
        conflict_policy=ConflictPolicy.DECISION_QUEUE,
        exact_match_policy=ExactMatchPolicy.AUTO_SKIP,
    )

    plan = build_sort_plan(scan.files, cfg)
    actions = {item.source_file.path.name: item for item in plan}

    assert "notes.pdf" not in actions
    assert actions["IMG_20240512_100001.jpg"].action == "skip_identical"
    assert actions["IMG_20240513_100000.jpg"].action == "conflict_pending"
    assert actions["VID_20240601_120000.mp4"].dest_path == out_dir / "2024" / "June" / "VID_20240601_120000.mp4"

    actions["IMG_20240513_100000.jpg"].conflict.decision = ConflictDecision.KEEP_BOTH
    apply_conflict_decisions(plan)
    summary = execute_sort_plan(plan, cfg)

    assert summary.copied == 2
    assert summary.renamed == 1
    assert summary.skipped_identical == 1
    # Verify EXIF bytes preserved verbatim on copied JPG
    copied_jpg = out_dir / "2024" / "May" / "IMG_20240512_100000.jpg"
    assert copied_jpg.read_bytes() == img_with_exif.read_bytes()
    assert summary.manifest_path is not None and summary.manifest_path.exists()


def test_timeline_date_range_and_friendly_acronyms(tmp_path: Path):
    assert friendly_tag_name("EXIF:GPSDateTime") == "GPS Date Time (EXIF)"

    in_dir = tmp_path / "in"
    out_dir = tmp_path / "out"
    in_dir.mkdir()
    out_dir.mkdir()

    (in_dir / "IMG_20230510_100000.jpg").write_bytes(b"2023")
    (in_dir / "IMG_20240615_100000.jpg").write_bytes(b"2024")
    (in_dir / "IMG_20250820_100000.jpg").write_bytes(b"2025")
    (in_dir / "undated.jpg").write_bytes(b"nodate")

    scan = scan_input_folder(in_dir, out_dir)
    cfg = SortConfig(
        input_dir=in_dir,
        output_dir=out_dir,
        folder_template="{YYYY}/{MMMM}",
        included_extensions=["jpg"],
        tag_priority=[DateTagEntry(tag_key=FILENAME_TAG_KEY, display_name="Filename", enabled=True)],
        date_from=date(2024, 1, 1),
        date_to=date(2024, 12, 31),
        include_undated=False,
    )

    plan = build_sort_plan(scan.files, cfg)
    assert len(plan) == 1
    assert plan[0].source_file.path.name == "IMG_20240615_100000.jpg"
    assert plan[0].dest_path == out_dir / "2024" / "June" / "IMG_20240615_100000.jpg"
