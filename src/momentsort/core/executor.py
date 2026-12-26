"""High-throughput cross-platform parallel execution engine preserving metadata."""

from __future__ import annotations

import ctypes
import json
import os
import shutil
import sys
import threading
import time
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

_COPY_BUFFER_BYTES = 4 * 1024 * 1024  # 4 MiB fallback stream buffer
_FICLONE_IOCTL = 0x40049409  # Linux Btrfs/XFS Copy-on-Write ioctl


def _win_extended_path(path: Path) -> str:
    """Convert path to Win32 extended-length path so paths > 260 chars never fail."""
    abs_str = os.path.abspath(str(path))
    if os.name == "nt" and not abs_str.startswith("\\\\?\\"):
        if abs_str.startswith("\\\\"):
            return "\\\\?\\UNC\\" + abs_str[2:]
        return "\\\\?\\" + abs_str
    return abs_str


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


class ExecutionController:
    """Thread-safe Pause / Resume / Stop gate checked before each file transfer."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._paused = False
        self._stopped = False

    @property
    def is_paused(self) -> bool:
        with self._cond:
            return self._paused

    @property
    def is_stopped(self) -> bool:
        with self._cond:
            return self._stopped

    def pause(self) -> None:
        with self._cond:
            if not self._stopped:
                self._paused = True

    def resume(self) -> None:
        with self._cond:
            self._paused = False
            self._cond.notify_all()

    def stop(self) -> None:
        with self._cond:
            self._stopped = True
            self._paused = False
            self._cond.notify_all()

    def wait_if_paused(self) -> bool:
        """Block cleanly while paused. Return False if stopped, True to proceed."""
        with self._cond:
            while self._paused and not self._stopped:
                self._cond.wait(timeout=0.25)
            return not self._stopped


def _choose_transfer_workers(
    work_items: list[SortPlanItem],
    config: SortConfig,
    resource_manager: AdaptiveResourceManager,
    max_workers: Optional[int],
) -> int:
    """Pick optimal worker count based on Copy vs Move mode and SSD vs HDD storage."""
    if max_workers is not None:
        return max(1, max_workers)

    from momentsort.core.resource_manager import detect_drive_is_hdd, detect_same_volume

    cpu_workers = resource_manager.plan_allocation("transfer", max(1, len(work_items))).workers
    if config.operation_mode == OperationMode.MOVE and detect_same_volume(
        config.input_dir, config.output_dir
    ):
        # Same-volume os.replace is O(1) metadata pointer move
        return min(16, max(1, cpu_workers))

    src_hdd = detect_drive_is_hdd(config.input_dir)
    dst_hdd = detect_drive_is_hdd(config.output_dir)
    if src_hdd is True or dst_hdd is True:
        # Spinning HDDs perform faster with low seek contention
        return min(3, max(1, cpu_workers))
    if src_hdd is None or dst_hdd is None:
        # External USB / unknown storage: balanced concurrency avoids USB bridge stalls
        return min(5, max(1, cpu_workers))
    # Confirmed SSD/NVMe <-> SSD/NVMe
    return min(10, max(1, cpu_workers))


def execute_sort_plan(
    plan: list[SortPlanItem],
    config: SortConfig,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    max_workers: Optional[int] = None,
    resource_manager: Optional[AdaptiveResourceManager] = None,
    controller: Optional[ExecutionController] = None,
) -> ExecutionSummary:
    """Execute a resolved sort plan across storage-tuned workers with just-in-time folders."""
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
            if controller is not None and not controller.wait_if_paused():
                summary.stopped = True
                summary.remaining = len(work_items) - idx + 1
                break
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

    if not work_items:
        return summary

    mgr = resource_manager or AdaptiveResourceManager()
    workers = _choose_transfer_workers(work_items, config, mgr, max_workers)
    lock = threading.Lock()
    created_dirs: set[Path] = set()
    done_count = total - len(work_items)
    completed_work_items = 0
    bytes_transferred = 0
    t_start = time.monotonic()

    # Group items by destination path so duplicate-destination chains execute in strict plan order
    # while distinct destination paths run in parallel.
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

    def _ensure_parent(parent: Path) -> bool:
        """Create target directory only when an actual file is ready to be written there."""
        with lock:
            if parent in created_dirs:
                return False
            existed = parent.exists()
            if not existed:
                parent.mkdir(parents=True, exist_ok=True)
            created_dirs.add(parent)
            return not existed

    def _run_one(item: SortPlanItem) -> tuple[SortPlanItem, Optional[Path], Optional[str], bool]:
        if controller is not None and not controller.wait_if_paused():
            return item, None, None, True  # Cancelled before touching destination/folder

        src = item.source_file.path
        dst = item.dest_path
        is_move = config.operation_mode == OperationMode.MOVE
        newly_created_dir = False
        target_parent = dst.parent
        try:
            if item.action == "delete_duplicate":
                # Delete source duplicate ONLY if a distinct verified matching copy exists at dst
                if src.resolve() == dst.resolve():
                    return item, dst, None, False
                if not dst.is_file() or dst.stat().st_size != item.source_file.size_bytes:
                    raise FileNotFoundError(
                        f"Refused duplicate delete because verified destination copy is missing: {dst}"
                    )
                src.unlink()
                return item, dst, None, False
            if item.action == "overwrite":
                newly_created_dir = _ensure_parent(target_parent)
                _transfer_file(src, dst, move=is_move, preserve_ts=config.preserve_timestamps)
                return item, dst, None, False
            if item.action == "rename":
                with lock:
                    final_dst = next_available_name(dst, set()) if dst.exists() else dst
                target_parent = final_dst.parent
                newly_created_dir = _ensure_parent(target_parent)
                _transfer_file(src, final_dst, move=is_move, preserve_ts=config.preserve_timestamps)
                return item, final_dst, None, False
            newly_created_dir = _ensure_parent(target_parent)
            _transfer_file(src, dst, move=is_move, preserve_ts=config.preserve_timestamps)
            return item, dst, None, False
        except Exception as exc:
            if newly_created_dir:
                try:
                    target_parent.rmdir()  # Only removes if still empty after failed write
                except OSError:
                    pass
            return item, None, f"{src.name} -> {dst}: {exc}", False

    def _run_chain(
        chain: list[SortPlanItem],
    ) -> list[tuple[SortPlanItem, Optional[Path], Optional[str], bool]]:
        out: list[tuple[SortPlanItem, Optional[Path], Optional[str], bool]] = []
        for it in chain:
            res = _run_one(it)
            out.append(res)
            if res[3]:  # Stopped
                break
        return out

    with ThreadPoolExecutor(max_workers=min(workers, max(1, len(dest_chains)))) as pool:
        futures = [pool.submit(_run_chain, ch) for ch in dest_chains]
        for fut in as_completed(futures):
            for item, final_dst, err, was_stopped in fut.result():
                if was_stopped:
                    summary.stopped = True
                    continue
                completed_work_items += 1
                done_count += 1
                if err is not None:
                    summary.errors.append(err)
                else:
                    bytes_transferred += max(0, item.source_file.size_bytes)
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
                    elapsed = max(0.05, time.monotonic() - t_start)
                    mbps = (bytes_transferred / (1024 * 1024)) / elapsed
                    speed_tag = f" ({mbps:.1f} MB/s)" if bytes_transferred > 0 else ""
                    progress_cb(
                        done_count,
                        total,
                        f"{item.action}: {item.source_file.path.name}{speed_tag}",
                    )

    if controller is not None and controller.is_stopped:
        summary.stopped = True
    summary.remaining = max(0, len(work_items) - completed_work_items)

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
    """Copy full file bytes using OS-native kernel acceleration while preserving all metadata."""
    copied = False
    if os.name == "nt":
        try:
            src_win = _win_extended_path(src)
            dst_win = _win_extended_path(dst)
            if ctypes.windll.kernel32.CopyFileW(src_win, dst_win, False):
                copied = True
        except Exception:
            copied = False
    elif sys.platform == "darwin" and not dst.exists():
        try:
            libc = ctypes.CDLL("libSystem.B.dylib", use_errno=True)
            if hasattr(libc, "clonefile"):
                rc = libc.clonefile(os.fsencode(src), os.fsencode(dst), 0)
                if rc == 0:
                    copied = True
        except Exception:
            copied = False
    elif sys.platform.startswith("linux"):
        try:
            import fcntl

            with src.open("rb") as fsrc, dst.open("wb") as fdst:
                fcntl.ioctl(fdst.fileno(), _FICLONE_IOCTL, fsrc.fileno())
            copied = True
        except Exception:
            copied = False

    if not copied:
        # Cross-volume fast copy (Python >=3.8 uses sendfile on Linux / fcopyfile on macOS)
        try:
            shutil.copyfile(src, dst, follow_symlinks=True)
        except OSError:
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
    elif action == "delete_duplicate":
        summary.deleted_duplicates += 1
    elif mode == OperationMode.MOVE:
        summary.moved += 1
    else:
        summary.copied += 1
