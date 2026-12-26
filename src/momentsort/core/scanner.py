"""Fast os.scandir folder scanner, mutually-exclusive date waterfall, and tag discovery."""

from __future__ import annotations

import fnmatch
import os
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from typing import Callable, Optional

from momentsort.core.date_parser import FILENAME_TAG_KEY, parse_date_from_filename
from momentsort.core.exiftool_client import extract_dates_for_files, friendly_tag_name
from momentsort.core.media_types import DEFAULT_IGNORE_PATTERNS
from momentsort.core.models import (
    DateTagEntry,
    DateTier,
    DateTierSummary,
    ScanResult,
    ScannedFile,
)

# Priority-ordered tag keys within each mutually exclusive date tier
CAMERA_TAKEN_TAGS = (
    "EXIF:DateTimeOriginal",
    "ExifIFD:DateTimeOriginal",
    "QuickTime:MediaCreateDate",
    "QuickTime:CreationDate",
    "RIFF:DateTimeOriginal",
    "Matroska:DateUTC",
    "PNG:CreationTime",
)

DATE_CREATED_TAGS = (
    "EXIF:CreateDate",
    "ExifIFD:CreateDate",
    "IPTC:DateCreated",
    "XMP:DateCreated",
    "XMP-photoshop:DateCreated",
    "XMP:CreateDate",
    "XMP-xmp:CreateDate",
    "QuickTime:CreateDate",
    "QuickTime:TrackCreateDate",
    "Composite:DateTimeCreated",
    "Composite:DigitalCreationDateTime",
    "IPTC:DigitalCreationDate",
    "PDF:CreateDate",
)

FILE_MODIFIED_TAGS = (
    "EXIF:ModifyDate",
    "IFD0:ModifyDate",
    "QuickTime:ModifyDate",
    "XMP:ModifyDate",
    "XMP-xmp:ModifyDate",
    "XMP-xmp:MetadataDate",
    "PDF:ModifyDate",
    "File:FileCreateDate",
    "System:FileCreateDate",
    "File:FileModifyDate",
    "System:FileModifyDate",
)

_DEFAULT_TAG_ORDER = list(CAMERA_TAKEN_TAGS) + list(DATE_CREATED_TAGS) + [FILENAME_TAG_KEY] + list(FILE_MODIFIED_TAGS)


def parse_semicolon_list(raw: str, strip_leading_dots: bool = False) -> list[str]:
    """Parse a `;`-separated user string into deduplicated lowercase tokens."""
    seen: set[str] = set()
    items: list[str] = []
    for part in raw.split(";"):
        token = part.strip().lower()
        if strip_leading_dots:
            token = token.lstrip(".")
        if token and token not in seen:
            seen.add(token)
            items.append(token)
    return items


def format_semicolon_list(items: list[str]) -> str:
    """Format a token list back into a clean `; `-separated string."""
    return "; ".join(items)


def matches_ignore_pattern(rel_path: Path, patterns: list[str]) -> bool:
    """Return True if filename or relative path matches any ignore pattern."""
    if not patterns:
        return False
    name_lower = rel_path.name.lower()
    rel_lower = rel_path.as_posix().lower()
    for pat in patterns:
        if any(ch in pat for ch in ("*", "?", "[")):
            if fnmatch.fnmatch(name_lower, pat) or fnmatch.fnmatch(rel_lower, pat):
                return True
        else:
            if pat in name_lower or pat in rel_lower:
                return True
    return False


def classify_file_best_date(
    metadata_dates: dict[str, datetime],
    filename_date: Optional[datetime],
    gps_date: Optional[date] = None,
) -> tuple[DateTier, Optional[datetime], str, bool]:
    """
    Pick the single best capture date tier for a file via smart waterfall:
    Camera Date Taken -> Date Created -> Filename Date -> File Modified Date.
    """
    for tag in CAMERA_TAKEN_TAGS:
        if tag in metadata_dates:
            dt = metadata_dates[tag]
            gps_match = gps_date is not None and abs((dt.date() - gps_date).days) <= 1
            return DateTier.CAMERA_TAKEN, dt, friendly_tag_name(tag), gps_match

    for tag in DATE_CREATED_TAGS:
        if tag in metadata_dates:
            dt = metadata_dates[tag]
            gps_match = gps_date is not None and abs((dt.date() - gps_date).days) <= 1
            return DateTier.DATE_CREATED, dt, friendly_tag_name(tag), gps_match

    if filename_date is not None:
        return DateTier.FILENAME, filename_date, "Filename Date", False

    for tag in FILE_MODIFIED_TAGS:
        if tag in metadata_dates:
            return DateTier.FILE_MODIFIED, metadata_dates[tag], friendly_tag_name(tag), False

    return DateTier.NO_DATE, None, "No Date Found", False


def compute_tier_summaries(files: list[ScannedFile]) -> list[DateTierSummary]:
    """
    Return mutually exclusive non-zero date tier buckets across `files`.
    If all files have Camera Date Taken, only that row appears!
    """
    tier_meta = {
        DateTier.CAMERA_TAKEN: (
            "Camera Date Taken",
            "Genuine shutter / recording timestamp from camera EXIF or video metadata",
        ),
        DateTier.DATE_CREATED: (
            "Date Created (Metadata)",
            "Only files missing Camera Date Taken that have creation metadata",
        ),
        DateTier.FILENAME: (
            "Filename Date",
            "Only files without embedded metadata whose date was parsed from filename",
        ),
        DateTier.FILE_MODIFIED: (
            "File Modified Date (Fallback)",
            "Only files lacking capture/filename dates, using last modified timestamp",
        ),
        DateTier.NO_DATE: (
            "No Date Found",
            "Files with no detectable date (routed to No-Date folder)",
        ),
    }

    counts: Counter[DateTier] = Counter()
    gps_counts: Counter[DateTier] = Counter()
    for f in files:
        counts[f.best_tier] += 1
        if f.gps_matches_best:
            gps_counts[f.best_tier] += 1

    summaries: list[DateTierSummary] = []
    for tier in (
        DateTier.CAMERA_TAKEN,
        DateTier.DATE_CREATED,
        DateTier.FILENAME,
        DateTier.FILE_MODIFIED,
        DateTier.NO_DATE,
    ):
        cnt = counts.get(tier, 0)
        if cnt == 0:
            continue
        title, desc = tier_meta[tier]
        summaries.append(
            DateTierSummary(
                tier=tier,
                display_name=title,
                description=desc,
                file_count=cnt,
                gps_matched_count=gps_counts.get(tier, 0),
                enabled=True,
            )
        )
    return summaries


def compute_tags_for_files(files: list[ScannedFile]) -> list[DateTagEntry]:
    """Compute sorted DateTagEntry list dynamically for a subset of scanned files."""
    tag_counts: Counter[str] = Counter()
    filename_matches = 0
    for f in files:
        for tag_key in f.metadata_dates:
            tag_counts[tag_key] += 1
        if f.filename_date is not None:
            filename_matches += 1

    def _sort_key(tag_key: str) -> tuple[int, str]:
        if tag_key in _DEFAULT_TAG_ORDER:
            return (_DEFAULT_TAG_ORDER.index(tag_key), tag_key)
        if tag_key.startswith(("File:", "System:")):
            return (len(_DEFAULT_TAG_ORDER) + 10, tag_key)
        return (len(_DEFAULT_TAG_ORDER) - 3, tag_key)

    discovered_tags: list[DateTagEntry] = []
    for tag_key in sorted(tag_counts.keys(), key=_sort_key):
        if tag_key == FILENAME_TAG_KEY:
            continue
        discovered_tags.append(
            DateTagEntry(
                tag_key=tag_key,
                display_name=friendly_tag_name(tag_key),
                file_count=tag_counts[tag_key],
                enabled=True,
            )
        )

    filename_entry = DateTagEntry(
        tag_key=FILENAME_TAG_KEY,
        display_name="Filename Date Pattern",
        file_count=filename_matches,
        enabled=True,
    )
    insert_idx = len(discovered_tags)
    for i, entry in enumerate(discovered_tags):
        if entry.tag_key.startswith(("File:", "System:")):
            insert_idx = i
            break
    discovered_tags.insert(insert_idx, filename_entry)
    return discovered_tags


def _is_subpath(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _fast_walk_scandir(
    root_dir: Path,
    input_dir: Path,
    resolved_output: Optional[Path],
    patterns: list[str],
    recursive: bool,
    candidate_entries: list[tuple[Path, int, float]],
    ignored_files: list[Path],
) -> int:
    """Fast recursive os.scandir walker caching file size and mtime directly."""
    seen = 0
    stack = [root_dir]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    entry_path = Path(entry.path)
                    if entry.is_dir(follow_symlinks=False):
                        if not recursive:
                            continue
                        if resolved_output and _is_subpath(entry_path, resolved_output):
                            continue
                        rel_dir = entry_path.relative_to(input_dir)
                        if matches_ignore_pattern(rel_dir, patterns):
                            continue
                        stack.append(entry_path)
                    elif entry.is_file(follow_symlinks=False):
                        seen += 1
                        rel = entry_path.relative_to(input_dir)
                        if matches_ignore_pattern(rel, patterns):
                            ignored_files.append(entry_path)
                        else:
                            try:
                                st = entry.stat(follow_symlinks=False)
                                candidate_entries.append((entry_path, st.st_size, st.st_mtime))
                            except OSError:
                                candidate_entries.append((entry_path, 0, datetime.now().timestamp()))
        except OSError:
            continue
    return seen


def scan_input_folder(
    input_dir: Path,
    output_dir: Optional[Path] = None,
    recursive: bool = True,
    ignore_patterns: Optional[list[str]] = None,
    exiftool_path: Optional[str] = None,
    progress_cb: Optional[Callable[[str, int, int], None]] = None,
) -> ScanResult:
    """Scan `input_dir`, apply ignore filters, collect extensions, and classify date tiers."""
    if not input_dir.is_dir():
        raise FileNotFoundError(f"Input folder does not exist: {input_dir}")

    patterns = [p.strip().lower() for p in (ignore_patterns or []) if p.strip()]
    resolved_output = output_dir.resolve() if output_dir else None

    candidate_entries: list[tuple[Path, int, float]] = []
    ignored_files: list[Path] = []

    if progress_cb:
        progress_cb("Scanning folders...", 0, 0)

    total_seen = _fast_walk_scandir(
        root_dir=input_dir,
        input_dir=input_dir,
        resolved_output=resolved_output,
        patterns=patterns,
        recursive=recursive,
        candidate_entries=candidate_entries,
        ignored_files=ignored_files,
    )

    candidate_paths = [p for p, _sz, _mt in candidate_entries]
    ext_counts: Counter[str] = Counter()
    for p in candidate_paths:
        ext = p.suffix.lstrip(".").lower() or "(no_ext)"
        ext_counts[ext] += 1

    def _meta_progress(done: int, total: int) -> None:
        if progress_cb:
            progress_cb(f"Reading camera metadata ({done}/{total})...", done, total)

    dates_map, gps_map, exiftool_ok, exiftool_ver, resolved_exe = extract_dates_for_files(
        candidate_paths,
        exiftool_path=exiftool_path,
        progress_cb=_meta_progress,
    )

    scanned_files: list[ScannedFile] = []
    for p, size, mtime_ts in candidate_entries:
        meta_dates = dates_map.get(p, {})
        fn_date = parse_date_from_filename(p.name)
        gps_dt = gps_map.get(p)
        tier, best_dt, best_src, gps_match = classify_file_best_date(meta_dates, fn_date, gps_dt)
        ext = p.suffix.lstrip(".").lower() or "(no_ext)"
        scanned_files.append(
            ScannedFile(
                path=p,
                relative_path=p.relative_to(input_dir),
                extension=ext,
                size_bytes=size,
                mtime=datetime.fromtimestamp(mtime_ts),
                metadata_dates=meta_dates,
                filename_date=fn_date,
                gps_date=gps_dt,
                best_tier=tier,
                best_date=best_dt,
                best_source=best_src,
                gps_matches_best=gps_match,
            )
        )

    discovered_tags = compute_tags_for_files(scanned_files)
    tier_summaries = compute_tier_summaries(scanned_files)
    sorted_ext_counts = dict(sorted(ext_counts.items(), key=lambda kv: (-kv[1], kv[0])))

    return ScanResult(
        input_dir=input_dir,
        total_files_seen=total_seen,
        ignored_files=ignored_files,
        extension_counts=sorted_ext_counts,
        discovered_tags=discovered_tags,
        tier_summaries=tier_summaries,
        files=scanned_files,
        exiftool_available=exiftool_ok,
        exiftool_version=exiftool_ver,
        exiftool_path=resolved_exe,
    )
