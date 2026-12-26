"""High-throughput cross-platform parallel execution engine preserving metadata."""

from __future__ import annotations

import ctypes
import json
import os
import queue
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


def _choose_transfer_strategy(
    work_items: list[SortPlanItem],
    config: SortConfig,
    resource_manager: AdaptiveResourceManager,
    max_workers: Optional[int],
):
    """Build storage-aware transfer strategy across active Input directory(ies) and Output."""
    from dataclasses import replace

    from momentsort.core.resource_manager import TransferStrategy, plan_transfer_strategy

    cpu_workers = resource_manager.plan_allocation("transfer", max(1, len(work_items))).workers
    roots = list(
        dict.fromkeys((it.source_file.source_root or config.input_dir) for it in work_items)
    ) or config.effective_input_dirs

    root0_move = config.mode_for_root(roots[0]) == OperationMode.MOVE
    strategy = plan_transfer_strategy(roots[0], config.output_dir, root0_move, cpu_workers)
    has_mixed_modes = len({config.mode_for_root(r) for r in roots}) > 1
    for extra_root in roots[1:]:
        sub_move = config.mode_for_root(extra_root) == OperationMode.MOVE
        sub = plan_transfer_strategy(extra_root, config.output_dir, sub_move, cpu_workers)
        mode_tag = "Copy + Move" if has_mixed_modes else ("Move" if sub_move else "Copy")
        strategy = TransferStrategy(
            src_profile=sub.src_profile
            if sub.src_profile.ideal_workers < strategy.src_profile.ideal_workers
            else strategy.src_profile,
            dst_profile=strategy.dst_profile,
            same_volume=strategy.same_volume and sub.same_volume,
            is_move=root0_move and sub_move,
            initial_workers=min(strategy.initial_workers, sub.initial_workers),
            min_workers=min(strategy.min_workers, sub.min_workers),
            max_workers=min(strategy.max_workers, sub.max_workers),
            buffer_bytes=min(strategy.buffer_bytes, sub.buffer_bytes),
            summary_label=f"{mode_tag}: {len(roots)} Input Folders → {strategy.dst_profile.label}",
        )
    if max_workers is not None:
        forced = max(1, max_workers)
        strategy = replace(
            strategy,
            initial_workers=forced,
            min_workers=min(forced, strategy.min_workers),
            max_workers=forced,
        )
    return strategy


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
            item_mode = config.mode_for_root(item.source_file.source_root or config.input_dir)
            _increment_summary(summary, item.action, item_mode)
            log_entries.append(
                {
                    "action": f"dry_run:{item.action}",
                    "mode": item_mode.value,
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
    strategy = _choose_transfer_strategy(work_items, config, mgr, max_workers)
    pool_workers = max(1, min(strategy.max_workers, len(work_items)))

    lock = threading.Lock()
    pacer_cond = threading.Condition(lock)
    created_dirs: set[Path] = set()
    done_count = total - len(work_items)
    completed_work_items = 0
    bytes_transferred = 0
    t_start = time.monotonic()

    # Dynamic throughput-paced concurrency controller for smooth, constant speed
    active_limit = min(pool_workers, max(1, strategy.initial_workers))
    win_start = t_start
    win_bytes = 0
    prev_mbps = 0.0
    last_step_dir = 0  # +1 stepped up, -1 stepped down
    hold_windows = 0

    def _tune_pacer_locked() -> int:
        nonlocal active_limit, win_start, win_bytes, prev_mbps, last_step_dir, hold_windows
        if max_workers is not None or strategy.same_volume or pool_workers <= 1:
            return active_limit
        now = time.monotonic()
        dt = now - win_start
        if dt < 2.0 or win_bytes <= 0:
            return active_limit

        cur_mbps = (win_bytes / (1024 * 1024)) / dt
        win_start = now
        win_bytes = 0

        if hold_windows > 0:
            hold_windows -= 1
            prev_mbps = cur_mbps
            return active_limit

        if prev_mbps > 0.0:
            if cur_mbps < prev_mbps * 0.88 and last_step_dir > 0 and active_limit > strategy.min_workers:
                # Stepping up caused storage/USB contention -> step back and stabilize
                active_limit -= 1
                last_step_dir = -1
                hold_windows = 2
                pacer_cond.notify_all()
            elif cur_mbps >= prev_mbps * 1.06 and active_limit < pool_workers:
                active_limit += 1
                last_step_dir = 1
                pacer_cond.notify_all()
            elif last_step_dir == 0 and active_limit < pool_workers:
                active_limit += 1
                last_step_dir = 1
                pacer_cond.notify_all()
        prev_mbps = cur_mbps
        return active_limit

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

    chain_q: queue.Queue[list[SortPlanItem]] = queue.Queue()
    for ch in dest_chains:
        chain_q.put(ch)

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
        item_mode = config.mode_for_root(item.source_file.source_root or config.input_dir)
        is_move = item_mode == OperationMode.MOVE
        newly_created_dir = False
        target_parent = dst.parent
        buf = strategy.buffer_bytes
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
                _transfer_file(
                    src, dst, move=is_move, preserve_ts=config.preserve_timestamps, buffer_bytes=buf
                )
                return item, dst, None, False
            if item.action == "rename":
                with lock:
                    final_dst = next_available_name(dst, set()) if dst.exists() else dst
                target_parent = final_dst.parent
                newly_created_dir = _ensure_parent(target_parent)
                _transfer_file(
                    src, final_dst, move=is_move, preserve_ts=config.preserve_timestamps, buffer_bytes=buf
                )
                return item, final_dst, None, False
            newly_created_dir = _ensure_parent(target_parent)
            _transfer_file(
                src, dst, move=is_move, preserve_ts=config.preserve_timestamps, buffer_bytes=buf
            )
            return item, dst, None, False
        except Exception as exc:
            if newly_created_dir:
                try:
                    target_parent.rmdir()  # Only removes if still empty after failed write
                except OSError:
                    pass
            return item, None, f"{src.name} -> {dst}: {exc}", False

    def _slot_worker(slot_id: int) -> None:
        nonlocal completed_work_items, done_count, bytes_transferred, win_bytes
        while True:
            if controller is not None and not controller.wait_if_paused():
                summary.stopped = True
                return
            with pacer_cond:
                cur_lim = _tune_pacer_locked()
                while (
                    slot_id >= cur_lim
                    and not chain_q.empty()
                    and not (controller is not None and controller.is_stopped)
                ):
                    pacer_cond.wait(timeout=0.35)
                    cur_lim = _tune_pacer_locked()
                if controller is not None and controller.is_stopped:
                    summary.stopped = True
                    return
            try:
                chain = chain_q.get_nowait()
            except queue.Empty:
                with pacer_cond:
                    pacer_cond.notify_all()
                return

            for it in chain:
                item, final_dst, err, was_stopped = _run_one(it)
                if was_stopped:
                    with lock:
                        summary.stopped = True
                    break
                with lock:
                    completed_work_items += 1
                    done_count += 1
                    if err is not None:
                        summary.errors.append(err)
                    else:
                        sz = max(0, item.source_file.size_bytes)
                        bytes_transferred += sz
                        win_bytes += sz
                        it_mode = config.mode_for_root(item.source_file.source_root or config.input_dir)
                        _increment_summary(summary, item.action, it_mode)
                        log_entries.append(
                            {
                                "action": item.action,
                                "mode": it_mode.value,
                                "source": str(item.source_file.path),
                                "destination": str(final_dst),
                                "date_source": item.date_source,
                            }
                        )
                    cur_done = done_count
                    cur_total_bytes = bytes_transferred
                    cur_streams = _tune_pacer_locked()
                if progress_cb:
                    elapsed = max(0.05, time.monotonic() - t_start)
                    mbps = (cur_total_bytes / (1024 * 1024)) / elapsed
                    speed_tag = (
                        f" ({mbps:.1f} MB/s • {cur_streams}x {strategy.dst_profile.bus})"
                        if cur_total_bytes > 0
                        else ""
                    )
                    progress_cb(
                        cur_done,
                        total,
                        f"{item.action}: {item.source_file.path.name}{speed_tag}",
                    )

    actual_pool = min(pool_workers, max(1, len(dest_chains)))
    with ThreadPoolExecutor(max_workers=actual_pool) as pool:
        futs = [pool.submit(_slot_worker, slot_id) for slot_id in range(actual_pool)]
        for fut in futs:
            fut.result()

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

            # Merge any known file hashes into the persistent timestamped SHA index cleanly
            from momentsort.core.hash_index import (
                load_latest_hash_index,
                save_timestamped_hash_index,
                update_hash_entry,
            )

            hash_idx = load_latest_hash_index(config.output_dir)
            for it in work_items:
                if it.source_file.sha256:
                    update_hash_entry(
                        hash_idx, config.output_dir, it.dest_path, sha256=it.source_file.sha256
                    )
                    if it.source_file.path.exists():
                        src_root = it.source_file.source_root or config.input_dir
                        update_hash_entry(
                            hash_idx, src_root, it.source_file.path, sha256=it.source_file.sha256
                        )
            save_timestamped_hash_index(config.output_dir, hash_idx)
        except OSError:
            pass

    return summary


def _fast_copy_with_metadata(
    src: Path,
    dst: Path,
    preserve_ts: bool,
    buffer_bytes: int = _COPY_BUFFER_BYTES,
) -> None:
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
            if src.stat().st_dev == dst.parent.stat().st_dev:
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
                shutil.copyfileobj(fsrc, fdst, length=max(65536, buffer_bytes))

    if preserve_ts:
        try:
            shutil.copystat(src, dst, follow_symlinks=True)
        except OSError:
            # FAT32 / exFAT / SMB / MTP mounts can reject chmod/xattr while allowing mtime updates
            try:
                st = src.stat()
                os.utime(dst, ns=(st.st_atime_ns, st.st_mtime_ns))
            except OSError:
                pass


def _transfer_file(
    src: Path,
    dst: Path,
    move: bool,
    preserve_ts: bool,
    buffer_bytes: int = _COPY_BUFFER_BYTES,
) -> None:
    if move:
        if dst.exists():
            tmp_dst = dst.with_name(f".momentsort_tmp_{dst.name}")
            _fast_copy_with_metadata(src, tmp_dst, preserve_ts=preserve_ts, buffer_bytes=buffer_bytes)
            os.replace(tmp_dst, dst)
            src.unlink()
        else:
            try:
                # Same-drive atomic O(1) rename — zero byte copy, preserves 100% metadata
                os.replace(src, dst)
            except OSError:
                # Cross-drive move fallback
                _fast_copy_with_metadata(src, dst, preserve_ts=preserve_ts, buffer_bytes=buffer_bytes)
                src.unlink()
    else:
        _fast_copy_with_metadata(src, dst, preserve_ts=preserve_ts, buffer_bytes=buffer_bytes)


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
