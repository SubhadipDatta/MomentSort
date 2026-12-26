"""Sorting plan builder, fast partial-edge + SHA-256 check, and collision rules."""

from __future__ import annotations

import hashlib
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Optional

from momentsort.core.date_parser import FILENAME_TAG_KEY, format_relative_folder
from momentsort.core.hash_index import (
    load_latest_hash_index,
    lookup_cached_hashes,
    save_timestamped_hash_index,
    update_hash_entry,
)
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


def _root_for_path(p: Path, input_dir: Path, output_dir: Path) -> Path:
    try:
        p.resolve().relative_to(output_dir.resolve())
        return output_dir
    except Exception:
        return input_dir


def build_sort_plan(
    files: list[ScannedFile],
    config: SortConfig,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    resource_manager: Optional[AdaptiveResourceManager] = None,
    controller: Optional[Any] = None,
    status_cb: Optional[Callable[[int, int, str], None]] = None,
) -> list[SortPlanItem]:
    """Build a deterministic execution plan using incremental cached SHA-256 + multi-CPU hashing."""
    from momentsort.core.resource_manager import AdaptiveResourceManager

    def _emit_progress(done: int, total_items: int, msg: str) -> None:
        if status_cb:
            status_cb(done, total_items, msg)
        elif progress_cb:
            progress_cb(done, total_items)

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

    _emit_progress(0, max(1, len(filtered)), "Resolving target folders...")

    for f in filtered:
        if controller is not None and not controller.wait_if_paused():
            return []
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
    hash_index = load_latest_hash_index(config.output_dir)

    # Seed caches immediately from attached ScannedFile hashes and prior timestamped JSON index
    for f, _dt, _ds, _td, _dp in resolved_candidates:
        if f.sha256:
            hash_cache[f.path] = f.sha256

    all_candidate_paths = edge_paths | conflict_hash_paths
    cached_hits = 0
    for p in all_candidate_paths:
        root_dir = _root_for_path(p, config.input_dir, config.output_dir)
        e_cached, s_cached = lookup_cached_hashes(hash_index, root_dir, p)
        if e_cached is not None and p in edge_paths:
            edge_cache[p] = e_cached
        if s_cached is not None and p not in hash_cache:
            hash_cache[p] = s_cached
            cached_hits += 1

    mgr = resource_manager or AdaptiveResourceManager()
    uncached_edges = [p for p in edge_paths if p not in edge_cache and p not in hash_cache]
    total_work = max(1, len(uncached_edges) + len(same_size_pairs) + len(resolved_candidates))
    done_work = 0

    if uncached_edges:
        hash_workers = mgr.plan_allocation("hash", len(uncached_edges), refresh_gpu=False).workers
        _emit_progress(
            0,
            total_work,
            f"Checking fast file fingerprints (0/{len(uncached_edges)}, {cached_hits} cached)...",
        )
        with ThreadPoolExecutor(max_workers=min(hash_workers, len(uncached_edges))) as pool:
            futs = {pool.submit(_safe_edge, p): p for p in uncached_edges}
            for fut in as_completed(futs):
                p = futs[fut]
                edge_val = fut.result()
                done_work += 1
                if edge_val is not None:
                    edge_cache[p] = edge_val
                    update_hash_entry(
                        hash_index,
                        _root_for_path(p, config.input_dir, config.output_dir),
                        p,
                        edge_bytes=edge_val,
                    )
                if done_work % 10 == 0 or done_work == len(uncached_edges):
                    _emit_progress(
                        done_work,
                        total_work,
                        f"Fingerprinting collisions ({done_work}/{len(uncached_edges)}, {cached_hits} from history)...",
                    )
                if controller is not None and not controller.wait_if_paused():
                    for rem in futs:
                        rem.cancel()
                    if not config.dry_run and config.output_dir.is_dir():
                        save_timestamped_hash_index(config.output_dir, hash_index)
                    return []

    sha_targets: set[Path] = set()
    for p in conflict_hash_paths:
        if p not in hash_cache:
            sha_targets.add(p)
    for src_p, dst_p in same_size_pairs:
        e1 = edge_cache.get(src_p)
        e2 = edge_cache.get(dst_p)
        edges_match = (e1 is not None and e2 is not None and e1 == e2) or (
            src_p in hash_cache and dst_p in hash_cache
        )
        if edges_match or config.conflict_policy == ConflictPolicy.DECISION_QUEUE:
            if src_p not in hash_cache:
                sha_targets.add(src_p)
            if dst_p not in hash_cache:
                sha_targets.add(dst_p)

    if sha_targets:
        sha_list = list(sha_targets)
        hash_workers = mgr.plan_allocation("hash", len(sha_list), refresh_gpu=False).workers
        sha_done = 0
        sha_total = len(sha_list)
        total_work = max(1, done_work + sha_total + len(resolved_candidates))
        _emit_progress(
            done_work,
            total_work,
            f"Computing SHA-256 hashes across {min(hash_workers, sha_total)} CPU threads (0/{sha_total}, {cached_hits} cached)...",
        )
        with ThreadPoolExecutor(max_workers=min(hash_workers, sha_total)) as pool:
            futs = {pool.submit(_safe_sha256, p): p for p in sha_list}
            for fut in as_completed(futs):
                p = futs[fut]
                sha_val = fut.result()
                sha_done += 1
                done_work += 1
                if sha_val is not None:
                    hash_cache[p] = sha_val
                    update_hash_entry(
                        hash_index,
                        _root_for_path(p, config.input_dir, config.output_dir),
                        p,
                        sha256=sha_val,
                    )
                if sha_done % 5 == 0 or sha_done == sha_total:
                    _emit_progress(
                        done_work,
                        total_work,
                        f"Hashing SHA-256 ({sha_done}/{sha_total}, {cached_hits} cached)...",
                    )
                if controller is not None and not controller.wait_if_paused():
                    for rem in futs:
                        rem.cancel()
                    if not config.dry_run and config.output_dir.is_dir():
                        save_timestamped_hash_index(config.output_dir, hash_index)
                    return []

    # Attach freshly computed SHA-256 onto ScannedFile objects & persist index
    for f, _dt, _ds, _td, _dp in resolved_candidates:
        if f.path in hash_cache and not f.sha256:
            f.sha256 = hash_cache[f.path]
    if not config.dry_run and config.output_dir.is_dir() and hash_index.dirty:
        save_timestamped_hash_index(config.output_dir, hash_index)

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

    total_cands = len(resolved_candidates)
    base_action = "move" if config.operation_mode == OperationMode.MOVE else "copy"

    for idx, (f, resolved_dt, date_source, target_dir, dest_path) in enumerate(
        resolved_candidates, start=1
    ):
        if controller is not None and not controller.wait_if_paused():
            return []
        if idx % 50 == 0 or idx == total_cands:
            _emit_progress(done_work + idx, done_work + total_cands, f"Finalizing preview ({idx}/{total_cands})...")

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
