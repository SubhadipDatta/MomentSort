"""Sorting plan builder, fast partial-edge + SHA-256 check, and collision rules."""

from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Optional

from momentsort.core.date_parser import FILENAME_TAG_KEY, format_relative_folder
from momentsort.core.models import (
    ConflictItem,
    ConflictPolicy,
    DateTagEntry,
    DateTier,
    ExactMatchPolicy,
    OperationMode,
    ScannedFile,
    SortConfig,
    SortPlanItem,
)
from momentsort.core.scanner import matches_ignore_pattern

if TYPE_CHECKING:
    from momentsort.core.resource_manager import AdaptiveResourceManager


def _safe_edge(path: Path) -> Optional[bytes]:
    try:
        return quick_edge_fingerprint(path)
    except OSError:
        return None


def _safe_sha256(path: Path) -> Optional[str]:
    try:
        return compute_sha256(path)
    except OSError:
        return None


def quick_edge_fingerprint(path: Path, edge_bytes: int = 65536) -> bytes:
    """Read first + last 64 KB to rapidly rule out non-matching same-size files."""
    size = path.stat().st_size
    with path.open("rb") as fh:
        if size <= edge_bytes * 2:
            return fh.read()
        head = fh.read(edge_bytes)
        fh.seek(size - edge_bytes)
        tail = fh.read(edge_bytes)
        return head + tail


def compute_sha256(path: Path, chunk_size: int = 1024 * 1024) -> str:
    """Compute hex SHA-256 digest of a file incrementally."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def resolve_file_date(
    scanned_file: ScannedFile,
    tag_priority: list[DateTagEntry],
) -> tuple[Optional[datetime], str]:
    """Resolve date using custom tag priority if given, else smart waterfall tier."""
    if not tag_priority:
        return scanned_file.best_date, scanned_file.best_source

    for entry in tag_priority:
        if not entry.enabled:
            continue
        if entry.tag_key == FILENAME_TAG_KEY:
            if scanned_file.filename_date is not None:
                return scanned_file.filename_date, "Filename Date"
        else:
            dt = scanned_file.metadata_dates.get(entry.tag_key)
            if dt is not None:
                return dt, entry.tag_key
    return None, "No Date Found"


def next_available_name(dest_path: Path, reserved: set[Path]) -> Path:
    """Return a non-colliding `stem_N.ext` path considering disk and planned paths."""
    stem = dest_path.stem
    suffix = dest_path.suffix
    parent = dest_path.parent
    counter = 1
    while True:
        candidate = parent / f"{stem}_{counter}{suffix}"
        if not candidate.exists() and candidate not in reserved:
            return candidate
        counter += 1


def build_sort_plan(
    files: list[ScannedFile],
    config: SortConfig,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    resource_manager: Optional[AdaptiveResourceManager] = None,
) -> list[SortPlanItem]:
    """Build a deterministic execution plan using parallel edge + SHA-256 verification."""
    from momentsort.core.resource_manager import AdaptiveResourceManager

    allowed_exts = {e.strip().lower().lstrip(".") for e in config.included_extensions if e.strip()}
    ignore_pats = [p.strip().lower() for p in config.ignore_patterns if p.strip()]

    filtered: list[ScannedFile] = []
    for f in files:
        if allowed_exts and f.extension.lower() not in allowed_exts:
            continue
        if ignore_pats and matches_ignore_pattern(f.relative_path, ignore_pats):
            continue
        if config.enabled_tiers and not config.tag_priority and f.best_tier not in config.enabled_tiers:
            continue
        filtered.append(f)

    # Precompute date resolution + target destinations to enable parallel collision hashing
    resolved_candidates: list[tuple[ScannedFile, Optional[datetime], str, Path, Path]] = []
    edge_paths: set[Path] = set()
    same_size_pairs: list[tuple[Path, Path]] = []
    conflict_hash_paths: set[Path] = set()
    first_seen_target: dict[Path, ScannedFile] = {}

    for f in filtered:
        resolved_dt, date_source = resolve_file_date(f, config.tag_priority)
        if resolved_dt is None:
            if not config.include_undated:
                continue
        elif config.date_from is not None or config.date_to is not None:
            d_only = resolved_dt.date()
            if config.date_from is not None and d_only < config.date_from:
                continue
            if config.date_to is not None and d_only > config.date_to:
                continue

        rel_folder = format_relative_folder(
            resolved_dt,
            config.folder_template,
            config.unknown_folder,
        )
        target_dir = config.output_dir / rel_folder
        dest_path = target_dir / f.path.name
        resolved_candidates.append((f, resolved_dt, date_source, target_dir, dest_path))

        compare_p: Optional[Path] = None
        if dest_path.exists():
            compare_p = dest_path
        elif dest_path in first_seen_target:
            compare_p = first_seen_target[dest_path].path
        else:
            first_seen_target[dest_path] = f

        if compare_p is not None and compare_p != f.path:
            try:
                if f.size_bytes == compare_p.stat().st_size and f.size_bytes >= 0:
                    edge_paths.add(f.path)
                    edge_paths.add(compare_p)
                    same_size_pairs.append((f.path, compare_p))
                elif config.conflict_policy == ConflictPolicy.DECISION_QUEUE:
                    conflict_hash_paths.add(f.path)
                    conflict_hash_paths.add(compare_p)
            except OSError:
                pass

    edge_cache: dict[Path, bytes] = {}
    hash_cache: dict[Path, str] = {}

    if edge_paths or conflict_hash_paths:
        mgr = resource_manager or AdaptiveResourceManager()
        hash_workers = mgr.plan_allocation(
            "hash", len(edge_paths) + len(conflict_hash_paths), refresh_gpu=False
        ).workers

        if edge_paths:
            with ThreadPoolExecutor(max_workers=min(hash_workers, len(edge_paths))) as pool:
                for p, edge_val in zip(
                    list(edge_paths),
                    pool.map(
                        lambda pt: _safe_edge(pt),
                        list(edge_paths),
                    ),
                ):
                    if edge_val is not None:
                        edge_cache[p] = edge_val

        sha_targets = set(conflict_hash_paths)
        for src_p, dst_p in same_size_pairs:
            e1 = edge_cache.get(src_p)
            e2 = edge_cache.get(dst_p)
            if e1 is not None and e2 is not None and e1 == e2:
                sha_targets.add(src_p)
                sha_targets.add(dst_p)
            elif config.conflict_policy == ConflictPolicy.DECISION_QUEUE:
                sha_targets.add(src_p)
                sha_targets.add(dst_p)

        if sha_targets:
            sha_list = list(sha_targets)
            with ThreadPoolExecutor(max_workers=min(hash_workers, len(sha_list))) as pool:
                for p, sha_val in zip(sha_list, pool.map(_safe_sha256, sha_list)):
                    if sha_val is not None:
                        hash_cache[p] = sha_val

    plan: list[SortPlanItem] = []
    planned_targets: dict[Path, ScannedFile] = {}
    reserved_paths: set[Path] = set()

    def _get_edge(p: Path) -> bytes:
        if p not in edge_cache:
            edge_cache[p] = quick_edge_fingerprint(p)
        return edge_cache[p]

    def _get_hash(p: Path) -> str:
        if p not in hash_cache:
            hash_cache[p] = compute_sha256(p)
        return hash_cache[p]

    total = len(resolved_candidates)
    base_action = "move" if config.operation_mode == OperationMode.MOVE else "copy"

    for idx, (f, resolved_dt, date_source, target_dir, dest_path) in enumerate(
        resolved_candidates, start=1
    ):
        if progress_cb and (idx % 25 == 0 or idx == total):
            progress_cb(idx, total)

        try:
            if f.path.resolve() == dest_path.resolve():
                plan.append(
                    SortPlanItem(
                        source_file=f,
                        target_dir=target_dir,
                        dest_path=dest_path,
                        action="skip_identical",
                        resolved_date=resolved_dt,
                        date_source="Already in place",
                    )
                )
                continue
        except OSError:
            pass

        disk_exists = dest_path.exists()
        batch_existing = planned_targets.get(dest_path)

        if not disk_exists and batch_existing is None:
            planned_targets[dest_path] = f
            reserved_paths.add(dest_path)
            plan.append(
                SortPlanItem(
                    source_file=f,
                    target_dir=target_dir,
                    dest_path=dest_path,
                    action=base_action,
                    resolved_date=resolved_dt,
                    date_source=date_source,
                )
            )
            continue

        compare_path = dest_path if disk_exists else batch_existing.path  # type: ignore[union-attr]
        try:
            dest_stat = compare_path.stat()
            dest_size = dest_stat.st_size
            dest_mtime = datetime.fromtimestamp(dest_stat.st_mtime)
        except OSError:
            dest_size = -1
            dest_mtime = datetime.now()

        # Fast path: size + 64KB edge bytes before full SHA-256
        if f.size_bytes == dest_size and dest_size >= 0:
            if _get_edge(f.path) == _get_edge(compare_path):
                src_hash = _get_hash(f.path)
                dst_hash = _get_hash(compare_path)
                same_hash = src_hash == dst_hash
            else:
                src_hash = ""
                dst_hash = ""
                same_hash = False
        else:
            src_hash = ""
            dst_hash = ""
            same_hash = False

        if same_hash and config.exact_match_policy == ExactMatchPolicy.AUTO_SKIP:
            plan.append(
                SortPlanItem(
                    source_file=f,
                    target_dir=target_dir,
                    dest_path=dest_path,
                    action="skip_identical",
                    resolved_date=resolved_dt,
                    date_source=date_source,
                )
            )
            continue

        if same_hash and config.exact_match_policy == ExactMatchPolicy.DELETE_SOURCE_DUPLICATE:
            plan.append(
                SortPlanItem(
                    source_file=f,
                    target_dir=target_dir,
                    dest_path=dest_path,
                    action="delete_duplicate",
                    resolved_date=resolved_dt,
                    date_source=date_source,
                )
            )
            continue

        if same_hash and config.exact_match_policy == ExactMatchPolicy.OVERWRITE:
            effective_policy = ConflictPolicy.OVERWRITE
        else:
            effective_policy = config.conflict_policy

        if effective_policy == ConflictPolicy.SKIP:
            plan.append(
                SortPlanItem(
                    source_file=f,
                    target_dir=target_dir,
                    dest_path=dest_path,
                    action="skip_conflict",
                    resolved_date=resolved_dt,
                    date_source=date_source,
                )
            )
        elif effective_policy == ConflictPolicy.OVERWRITE:
            planned_targets[dest_path] = f
            reserved_paths.add(dest_path)
            plan.append(
                SortPlanItem(
                    source_file=f,
                    target_dir=target_dir,
                    dest_path=dest_path,
                    action="overwrite",
                    resolved_date=resolved_dt,
                    date_source=date_source,
                )
            )
        elif effective_policy == ConflictPolicy.RENAME:
            renamed_dest = next_available_name(dest_path, reserved_paths)
            planned_targets[renamed_dest] = f
            reserved_paths.add(renamed_dest)
            plan.append(
                SortPlanItem(
                    source_file=f,
                    target_dir=target_dir,
                    dest_path=renamed_dest,
                    action="rename",
                    resolved_date=resolved_dt,
                    date_source=date_source,
                )
            )
        else:
            if not src_hash:
                src_hash = _get_hash(f.path)
            if not dst_hash:
                dst_hash = _get_hash(compare_path)
            conflict = ConflictItem(
                source_file=f,
                dest_path=dest_path if disk_exists else compare_path,
                same_sha256=same_hash,
                source_sha256=src_hash,
                dest_sha256=dst_hash,
                source_size=f.size_bytes,
                dest_size=dest_size,
                source_mtime=f.mtime,
                dest_mtime=dest_mtime,
                resolved_date=resolved_dt,
                date_source=date_source,
            )
            plan.append(
                SortPlanItem(
                    source_file=f,
                    target_dir=target_dir,
                    dest_path=dest_path,
                    action="conflict_pending",
                    resolved_date=resolved_dt,
                    date_source=date_source,
                    conflict=conflict,
                )
            )

    return plan
