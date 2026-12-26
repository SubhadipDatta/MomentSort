"""Fast os.scandir folder scanner, mutually-exclusive date waterfall, and tag discovery."""

from __future__ import annotations

import fnmatch
import os
import threading
import time
from collections import Counter, deque
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Optional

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

if TYPE_CHECKING:
    from momentsort.core.resource_manager import AdaptiveResourceManager

# Priority-ordered tag keys within each mutually exclusive date tier
CAMERA_TAKEN_TAGS = (
    "EXIF:DateTimeOriginal",
    "ExifIFD:DateTimeOriginal",
    "IFD0:DateTimeOriginal",
    "QuickTime:MediaCreateDate",
    "QuickTime:CreationDate",
    "RIFF:DateTimeOriginal",
    "Matroska:DateUTC",
    "PNG:CreationTime",
)

DATE_CREATED_TAGS = (
    "EXIF:CreateDate",
    "ExifIFD:CreateDate",
    "IFD0:CreateDate",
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


def _scan_single_dir(
    current: Path,
    input_dir: Path,
    resolved_output: Optional[Path],
    patterns: list[str],
    recursive: bool,
) -> tuple[int, list[tuple[Path, int, int]], list[Path], list[Path]]:
    """Scan one directory with os.scandir and return `(seen, entries, ignored, child_dirs)`."""
    seen = 0
    entries: list[tuple[Path, int, int]] = []
    ignored: list[Path] = []
    child_dirs: list[Path] = []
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
                    child_dirs.append(entry_path)
                elif entry.is_file(follow_symlinks=False):
                    seen += 1
                    rel = entry_path.relative_to(input_dir)
                    if matches_ignore_pattern(rel, patterns):
                        ignored.append(entry_path)
                    else:
                        try:
                            st = entry.stat(follow_symlinks=False)
                            entries.append((entry_path, st.st_size, st.st_mtime_ns))
                        except OSError:
                            entries.append((entry_path, 0, int(datetime.now().timestamp() * 1_000_000_000)))
    except OSError:
        pass
    return seen, entries, ignored, child_dirs


def _fast_walk_scandir(
    root_dir: Path,
    input_dir: Path,
    resolved_output: Optional[Path],
    patterns: list[str],
    recursive: bool,
    candidate_entries: list[tuple[Path, int, int]],
    ignored_files: list[Path],
    scan_workers: int = 1,
    controller: Optional[Any] = None,
) -> int:
    """Parallel recursive os.scandir walker caching file size and mtime directly."""
    if controller is not None and not controller.wait_if_paused():
        return 0
    seen, root_entries, root_ignored, child_dirs = _scan_single_dir(
        root_dir, input_dir, resolved_output, patterns, recursive
    )
    candidate_entries.extend(root_entries)
    ignored_files.extend(root_ignored)

    if not recursive or not child_dirs:
        candidate_entries.sort(key=lambda item: str(item[0]))
        ignored_files.sort(key=lambda p: str(p))
        return seen

    if scan_workers <= 1:
        stack = list(child_dirs)
        while stack:
            if controller is not None and not controller.wait_if_paused():
                break
            cur = stack.pop()
            s, e, ign, ch = _scan_single_dir(
                cur, input_dir, resolved_output, patterns, recursive
            )
            seen += s
            candidate_entries.extend(e)
            ignored_files.extend(ign)
            stack.extend(ch)
        candidate_entries.sort(key=lambda item: str(item[0]))
        ignored_files.sort(key=lambda p: str(p))
        return seen

    dir_queue: deque[Path] = deque(child_dirs)
    active_dirs = 0
    cond = threading.Condition()
    total_lock = threading.Lock()
    workers = max(1, min(16, scan_workers))

    def _walk_worker() -> None:
        nonlocal seen, active_dirs
        local_seen = 0
        local_entries: list[tuple[Path, int, int]] = []
        local_ignored: list[Path] = []

        while True:
            if controller is not None and not controller.wait_if_paused():
                with cond:
                    cond.notify_all()
                break
            with cond:
                while not dir_queue and active_dirs > 0:
                    if controller is not None and controller.is_stopped:
                        break
                    cond.wait(timeout=0.05)
                if (controller is not None and controller.is_stopped) or (not dir_queue and active_dirs == 0):
                    break
                cur = dir_queue.popleft()
                active_dirs += 1

            s, e, ign, ch = _scan_single_dir(
                cur, input_dir, resolved_output, patterns, recursive
            )
            local_seen += s
            local_entries.extend(e)
            local_ignored.extend(ign)

            with cond:
                if ch:
                    dir_queue.extend(ch)
                active_dirs -= 1
                cond.notify_all()

        with total_lock:
            seen += local_seen
            candidate_entries.extend(local_entries)
            ignored_files.extend(local_ignored)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = [pool.submit(_walk_worker) for _ in range(workers)]
        for fut in futs:
            fut.result()

    candidate_entries.sort(key=lambda item: str(item[0]))
    ignored_files.sort(key=lambda p: str(p))
    return seen


def _norm_real_path(path: Path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def _dedupe_input_roots(raw_dirs: Path | Sequence[Path], recursive: bool) -> list[Path]:
    items = [raw_dirs] if isinstance(raw_dirs, Path) else list(raw_dirs)
    unique: list[tuple[Path, str]] = []
    seen_keys: set[str] = set()
    for p in items:
        if not p or not str(p).strip():
            continue
        norm = _norm_real_path(p)
        if norm not in seen_keys:
            seen_keys.add(norm)
            unique.append((p, norm))
    if not recursive or len(unique) <= 1:
        return [p for p, _ in unique]

    # Drop child folders that are already covered recursively by a parent input directory
    unique.sort(key=lambda it: len(Path(it[1]).parts))
    kept: list[Path] = []
    for cand, _norm in unique:
        if any(_is_subpath(cand, parent) for parent in kept):
            continue
        kept.append(cand)
    return kept


def scan_input_folder(
    input_dir: Path | Sequence[Path],
    output_dir: Optional[Path] = None,
    recursive: bool = True,
    ignore_patterns: Optional[list[str]] = None,
    exiftool_path: Optional[str] = None,
    progress_cb: Optional[Callable[[str, int, int], None]] = None,
    resource_manager: Optional[AdaptiveResourceManager] = None,
    controller: Optional[Any] = None,
) -> ScanResult:
    """Scan one or more input folders using adaptive multi-CPU concurrency and classify date tiers."""
    from momentsort.core.resource_manager import AdaptiveResourceManager

    raw_list = [input_dir] if isinstance(input_dir, Path) else list(input_dir)
    if not raw_list:
        raise FileNotFoundError("Please specify at least one Input Folder.")
    for d in raw_list:
        if not d.is_dir():
            raise FileNotFoundError(f"Input folder does not exist: {d}")

    input_roots = _dedupe_input_roots(raw_list, recursive=recursive)
    primary_root = input_roots[0]

    t_start = time.perf_counter()
    mgr = resource_manager or AdaptiveResourceManager()
    hw_snap = mgr.snapshot(refresh_gpu=True)
    walk_alloc = mgr.plan_allocation("scandir", max(16, hw_snap.cpu_count), refresh_gpu=False)

    patterns = [p.strip().lower() for p in (ignore_patterns or []) if p.strip()]
    resolved_output = output_dir.resolve() if output_dir else None

    all_candidates: list[tuple[Path, int, int, Path]] = []
    ignored_files: list[Path] = []
    seen_real_files: set[str] = set()
    total_seen = 0

    if progress_cb:
        noun = "folder" if len(input_roots) == 1 else f"{len(input_roots)} folders"
        progress_cb(
            f"Scanning {noun} ({walk_alloc.workers}/{hw_snap.cpu_count} CPU threads)...",
            0,
            0,
        )

    for root in input_roots:
        if controller is not None and not controller.wait_if_paused():
            break
        root_entries: list[tuple[Path, int, int]] = []
        root_ignored: list[Path] = []
        seen_here = _fast_walk_scandir(
            root_dir=root,
            input_dir=root,
            resolved_output=resolved_output,
            patterns=patterns,
            recursive=recursive,
            candidate_entries=root_entries,
            ignored_files=root_ignored,
            scan_workers=walk_alloc.workers,
            controller=controller,
        )
        total_seen += seen_here
        for p, sz, mt_ns in root_entries:
            rk = _norm_real_path(p)
            if rk not in seen_real_files:
                seen_real_files.add(rk)
                all_candidates.append((p, sz, mt_ns, root))
        ignored_files.extend(root_ignored)

    if controller is not None and controller.is_stopped:
        return ScanResult(
            input_dir=primary_root,
            input_dirs=input_roots,
            total_files_seen=total_seen,
            ignored_files=ignored_files,
            extension_counts={},
            discovered_tags=[],
            tier_summaries=[],
            files=[],
            exiftool_available=False,
            stopped=True,
        )

    candidate_paths = [p for p, _sz, _mt, _rt in all_candidates]
    ext_counts: Counter[str] = Counter()
    for p in candidate_paths:
        ext = p.suffix.lstrip(".").lower() or "(no_ext)"
        ext_counts[ext] += 1

    latest_status_msg = [f"Reading camera metadata (0/{len(candidate_paths)})..."]

    def _meta_status(done: int, total: int, active_w: int, cpus: int, busy: float) -> None:
        latest_status_msg[0] = (
            f"Reading metadata ({done:,}/{total:,}) — {active_w}/{cpus} CPU workers (CPU {busy:.0f}%)"
        )

    def _meta_progress(done: int, total: int) -> None:
        if progress_cb:
            progress_cb(latest_status_msg[0], done, total)

    et_telemetry: dict[str, object] = {}
    dates_map, gps_map, exiftool_ok, exiftool_ver, resolved_exe = extract_dates_for_files(
        candidate_paths,
        exiftool_path=exiftool_path,
        progress_cb=_meta_progress,
        resource_manager=mgr,
        telemetry_out=et_telemetry,
        status_cb=_meta_status,
        controller=controller,
    )
    if controller is not None and controller.is_stopped:
        return ScanResult(
            input_dir=primary_root,
            input_dirs=input_roots,
            total_files_seen=total_seen,
            ignored_files=ignored_files,
            extension_counts=dict(sorted(ext_counts.items(), key=lambda kv: (-kv[1], kv[0]))),
            discovered_tags=[],
            tier_summaries=[],
            files=[],
            exiftool_available=exiftool_ok,
            exiftool_version=exiftool_ver,
            exiftool_path=resolved_exe,
            stopped=True,
        )

    hash_idx = None
    _lookup_cached = None
    if output_dir and output_dir.is_dir():
        from momentsort.core.hash_index import load_latest_hash_index, lookup_cached_hashes

        hash_idx = load_latest_hash_index(output_dir)
        _lookup_cached = lookup_cached_hashes if (hash_idx is not None and hash_idx.roots) else None

    scanned_files: list[ScannedFile] = []
    for p, size, mtime_ns, src_root in all_candidates:
        meta_dates = dates_map.get(p, {})
        fn_date = parse_date_from_filename(p.name)
        gps_dt = gps_map.get(p)
        tier, best_dt, best_src, gps_match = classify_file_best_date(meta_dates, fn_date, gps_dt)
        ext = p.suffix.lstrip(".").lower() or "(no_ext)"
        cached_sha = ""
        if _lookup_cached is not None and hash_idx is not None:
            _e, s_hex = _lookup_cached(hash_idx, src_root, p, stat_info=(size, mtime_ns))
            if s_hex:
                cached_sha = s_hex
        scanned_files.append(
            ScannedFile(
                path=p,
                relative_path=p.relative_to(src_root),
                extension=ext,
                size_bytes=size,
                mtime=datetime.fromtimestamp(mtime_ns / 1_000_000_000),
                metadata_dates=meta_dates,
                filename_date=fn_date,
                gps_date=gps_dt,
                best_tier=tier,
                best_date=best_dt,
                best_source=best_src,
                gps_matches_best=gps_match,
                sha256=cached_sha,
                source_root=src_root,
            )
        )

    discovered_tags = compute_tags_for_files(scanned_files)
    tier_summaries = compute_tier_summaries(scanned_files)
    sorted_ext_counts = dict(sorted(ext_counts.items(), key=lambda kv: (-kv[1], kv[0])))

    elapsed = round(time.perf_counter() - t_start, 3)
    workers_used = int(et_telemetry.get("workers_used", 1) or 1)
    worker_peak = int(et_telemetry.get("worker_peak", workers_used) or workers_used)
    gpu_note = f" • GPU: {hw_snap.gpu_name}" if hw_snap.gpu_name else ""
    hw_summary = (
        f"{worker_peak}/{hw_snap.cpu_count} CPU workers • {hw_snap.ram_avail_mb:,} MB free RAM{gpu_note}"
    )

    return ScanResult(
        input_dir=primary_root,
        input_dirs=input_roots,
        total_files_seen=total_seen,
        ignored_files=ignored_files,
        extension_counts=sorted_ext_counts,
        discovered_tags=discovered_tags,
        tier_summaries=tier_summaries,
        files=scanned_files,
        exiftool_available=exiftool_ok,
        exiftool_version=exiftool_ver,
        exiftool_path=resolved_exe,
        scan_duration_sec=elapsed,
        workers_used=workers_used,
        worker_peak=worker_peak,
        cpu_count=hw_snap.cpu_count,
        hardware_summary=hw_summary,
    )
