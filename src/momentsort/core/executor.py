"""High-throughput parallel execution engine preserving original file metadata."""

from __future__ import annotations

import json
import os
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Optional

from momentsort.core.models import (
    ConflictDecision,
    ExecutionSummary,
    OperationMode,
    SortConfig,
    SortPlanItem,
)
from momentsort.core.planner import next_available_name

if TYPE_CHECKING:
    from momentsort.core.resource_manager import AdaptiveResourceManager

_COPY_BUFFER_BYTES = 4 * 1024 * 1024  # 4 MiB stream buffer for large videos/RAWs


def apply_conflict_decisions(plan: list[SortPlanItem]) -> list[SortPlanItem]:
    """Resolve `conflict_pending` items based on user decisions in `ConflictItem`."""
    reserved: set[Path] = {
        item.dest_path
        for item in plan
        if item.action in ("copy", "move", "overwrite", "rename")
    }

    for item in plan:
        if item.action != "conflict_pending" or item.conflict is None:
            continue
        decision = item.conflict.decision
        if decision == ConflictDecision.KEEP_INCOMING:
            item.action = "overwrite"
            reserved.add(item.dest_path)
        elif decision == ConflictDecision.KEEP_BOTH:
            item.dest_path = next_available_name(item.dest_path, reserved)
            item.action = "rename"
            reserved.add(item.dest_path)
        else:
            item.action = "skip_conflict"

    return plan


def execute_sort_plan(
    plan: list[SortPlanItem],
    config: SortConfig,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    max_workers: Optional[int] = None,
    resource_manager: Optional[AdaptiveResourceManager] = None,
) -> ExecutionSummary:
    """Execute a resolved sort plan across adaptive CPU workers while preserving metadata."""
    from momentsort.core.resource_manager import AdaptiveResourceManager
    summary = ExecutionSummary()
    log_entries: list[dict[str, str]] = []
    total = len(plan)

    work_items: list[SortPlanItem] = []
    for item in plan:
        if not item.included:
            summary.skipped_conflict += 1
            continue
        if item.action == "skip_identical":
            summary.skipped_identical += 1
            continue
        if item.action in ("skip_conflict", "conflict_pending"):
            summary.skipped_conflict += 1
            continue
        work_items.append(item)

    if config.dry_run:
        for idx, item in enumerate(work_items, start=1):
            _increment_summary(summary, item.action, config.operation_mode)
            log_entries.append(
                {
                    "action": f"dry_run:{item.action}",
                    "source": str(item.source_file.path),
                    "destination": str(item.dest_path),
                    "date_source": item.date_source,
                }
            )
            if progress_cb:
                progress_cb(idx, len(work_items), f"Test: {item.source_file.path.name}")
        return summary

    # Pre-create destination parent folders safely before parallel file I/O
    for item in work_items:
        item.dest_path.parent.mkdir(parents=True, exist_ok=True)

    lock = threading.Lock()
    done_count = total - len(work_items)
    if max_workers is not None:
        workers = max(1, max_workers)
    else:
        mgr = resource_manager or AdaptiveResourceManager()
        workers = mgr.plan_allocation("transfer", max(1, len(work_items))).workers

    # Group items by destination path so duplicate-destination chains (e.g., copy + overwrite
    # from different input subfolders) execute in strict plan order while distinct paths run in parallel.
    dest_chains: list[list[SortPlanItem]] = []
    chain_index: dict[str, int] = {}
    for item in work_items:
        try:
            key = os.path.normcase(str(item.dest_path.resolve()))
        except OSError:
            key = os.path.normcase(str(item.dest_path))
        if key not in chain_index:
            chain_index[key] = len(dest_chains)
            dest_chains.append([item])
        else:
            dest_chains[chain_index[key]].append(item)

    def _run_one(item: SortPlanItem) -> tuple[SortPlanItem, Optional[Path], Optional[str]]:
        src = item.source_file.path
        dst = item.dest_path
        is_move = config.operation_mode == OperationMode.MOVE
        try:
            if item.action == "overwrite":
                _transfer_file(src, dst, move=is_move, preserve_ts=config.preserve_timestamps)
                return item, dst, None
            if item.action == "rename":
                with lock:
                    final_dst = next_available_name(dst, set()) if dst.exists() else dst
                    final_dst.parent.mkdir(parents=True, exist_ok=True)
                _transfer_file(src, final_dst, move=is_move, preserve_ts=config.preserve_timestamps)
                return item, final_dst, None
            _transfer_file(src, dst, move=is_move, preserve_ts=config.preserve_timestamps)
            return item, dst, None
        except Exception as exc:
            return item, None, f"{src.name} -> {dst}: {exc}"

    def _run_chain(chain: list[SortPlanItem]) -> list[tuple[SortPlanItem, Optional[Path], Optional[str]]]:
        return [_run_one(it) for it in chain]

    with ThreadPoolExecutor(max_workers=min(workers, max(1, len(dest_chains)))) as pool:
        futures = [pool.submit(_run_chain, ch) for ch in dest_chains]
        for fut in as_completed(futures):
            for item, final_dst, err in fut.result():
                done_count += 1
                if err is not None:
                    summary.errors.append(err)
                else:
                    _increment_summary(summary, item.action, config.operation_mode)
                    log_entries.append(
                        {
                            "action": item.action,
                            "mode": config.operation_mode.value,
                            "source": str(item.source_file.path),
                            "destination": str(final_dst),
                            "date_source": item.date_source,
                        }
                    )
                if progress_cb:
                    progress_cb(done_count, total, f"{item.action}: {item.source_file.path.name}")

    if log_entries:
        try:
            logs_dir = config.output_dir / ".momentsort_logs"
            logs_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            manifest = logs_dir / f"momentsort_{stamp}.json"
            manifest.write_text(
                json.dumps(
                    {
                        "timestamp": datetime.now().isoformat(),
                        "operation_mode": config.operation_mode.value,
                        "folder_template": config.folder_template,
                        "entries": log_entries,
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            summary.manifest_path = manifest
        except OSError:
            pass

    return summary


def _fast_copy_with_metadata(src: Path, dst: Path, preserve_ts: bool) -> None:
    """Copy full file bytes (all embedded EXIF/XMP/QuickTime metadata intact) with 4 MiB buffer."""
    with src.open("rb") as fsrc, dst.open("wb") as fdst:
        shutil.copyfileobj(fsrc, fdst, length=_COPY_BUFFER_BYTES)
    if preserve_ts:
        shutil.copystat(src, dst, follow_symlinks=True)


def _transfer_file(src: Path, dst: Path, move: bool, preserve_ts: bool) -> None:
    if move:
        if dst.exists():
            tmp_dst = dst.with_name(f".momentsort_tmp_{dst.name}")
            _fast_copy_with_metadata(src, tmp_dst, preserve_ts=preserve_ts)
            os.replace(tmp_dst, dst)
            src.unlink()
        else:
            try:
                # Same-drive atomic O(1) rename — zero byte copy, preserves 100% metadata
                os.replace(src, dst)
            except OSError:
                # Cross-drive move fallback
                _fast_copy_with_metadata(src, dst, preserve_ts=preserve_ts)
                src.unlink()
    else:
        _fast_copy_with_metadata(src, dst, preserve_ts=preserve_ts)


def _increment_summary(summary: ExecutionSummary, action: str, mode: OperationMode) -> None:
    if action == "overwrite":
        summary.overwritten += 1
    elif action == "rename":
        summary.renamed += 1
    elif mode == OperationMode.MOVE:
        summary.moved += 1
    else:
        summary.copied += 1
