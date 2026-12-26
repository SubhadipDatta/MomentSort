"""Persistent ExifTool wrapper with pure-Python fallback and GPS date capture."""

from __future__ import annotations

import json
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Optional

from PIL import Image, UnidentifiedImageError

from momentsort.core.date_parser import parse_metadata_date

if TYPE_CHECKING:
    from momentsort.core.resource_manager import AdaptiveResourceManager

# Priority-ordered human-readable names for ExifTool group-qualified tags
TAG_FRIENDLY_NAMES: dict[str, str] = {
    "EXIF:DateTimeOriginal": "Date Taken (Camera EXIF)",
    "ExifIFD:DateTimeOriginal": "Date Taken (Camera EXIF)",
    "IFD0:DateTimeOriginal": "Date Taken (Camera EXIF)",
    "EXIF:CreateDate": "Date Created (EXIF)",
    "ExifIFD:CreateDate": "Date Created (EXIF)",
    "IFD0:CreateDate": "Date Created (EXIF)",
    "EXIF:ModifyDate": "Date Modified (EXIF)",
    "IFD0:ModifyDate": "File Edit Date (EXIF)",
    "QuickTime:MediaCreateDate": "Video Recorded (QuickTime/MP4)",
    "QuickTime:CreationDate": "Video Creation Date (Apple/MOV)",
    "QuickTime:CreateDate": "Media Created (QuickTime)",
    "QuickTime:ModifyDate": "Media Modified (QuickTime)",
    "QuickTime:TrackCreateDate": "Track Created (QuickTime)",
    "XMP:DateCreated": "Date Created (XMP)",
    "XMP-photoshop:DateCreated": "Date Created (Photoshop XMP)",
    "XMP-xmp:CreateDate": "Create Date (XMP)",
    "XMP:CreateDate": "Create Date (XMP)",
    "XMP-xmp:MetadataDate": "Metadata Date (XMP)",
    "XMP-xmp:ModifyDate": "Modify Date (XMP)",
    "XMP:ModifyDate": "Modify Date (XMP)",
    "IPTC:DateCreated": "Date Created (IPTC)",
    "IPTC:DigitalCreationDate": "Digital Creation Date (IPTC)",
    "Composite:DateTimeCreated": "Combined Date Created",
    "Composite:DigitalCreationDateTime": "Combined Digital Creation",
    "Matroska:DateUTC": "Recording Date (MKV)",
    "RIFF:DateTimeOriginal": "Date Original (AVI)",
    "PNG:CreationTime": "Creation Time (PNG)",
    "PDF:CreateDate": "Document Created (PDF)",
    "PDF:ModifyDate": "Document Modified (PDF)",
    "File:FileModifyDate": "File System Modified Date",
    "System:FileModifyDate": "File System Modified Date",
    "File:FileCreateDate": "File System Created Date",
    "System:FileCreateDate": "File System Created Date",
}

# Tags extracted exclusively to cross-check GPS date alignment
GPS_DATE_TAGS = {
    "EXIF:GPSDateStamp",
    "GPS:GPSDateStamp",
    "Composite:GPSDateTime",
}

# Noisy tags excluded from capture date selection
_IGNORED_DATE_TAGS = {
    "File:FileAccessDate",
    "System:FileAccessDate",
    "File:FileInodeChangeDate",
    "System:FileInodeChangeDate",
    "ICC_Profile:ProfileDateTime",
    "ICC-header:ProfileDateTime",
    "Composite:SubSecDateTimeOriginal",
    "Composite:SubSecCreateDate",
    "Composite:SubSecModifyDate",
}

_PILLOW_EXIF_DATE_IDS: dict[int, str] = {
    36867: "EXIF:DateTimeOriginal",
    36868: "EXIF:CreateDate",
    306: "EXIF:ModifyDate",
}


def find_exiftool_executable(custom_path: Optional[str] = None) -> Optional[str]:
    """Locate exiftool across custom path, bundled vendor dir, or system PATH."""
    candidates: list[Path] = []
    if custom_path:
        candidates.append(Path(custom_path))

    exe_name = "exiftool.exe" if os.name == "nt" else "exiftool"

    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "vendor" / "exiftool" / exe_name)
        candidates.append(Path(meipass) / exe_name)

    repo_root = Path(__file__).resolve().parents[3]
    candidates.append(repo_root / "vendor" / "exiftool" / exe_name)
    candidates.append(Path.cwd() / "vendor" / "exiftool" / exe_name)

    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)

    found = shutil.which("exiftool")
    if found:
        return found

    if os.name != "nt":
        # Finder/desktop-launched apps on macOS ARM64/Intel and Linux may lack Homebrew/local PATH
        for sys_cand in (
            Path("/opt/homebrew/bin/exiftool"),
            Path("/usr/local/bin/exiftool"),
            Path("/usr/bin/exiftool"),
        ):
            if sys_cand.is_file():
                return str(sys_cand)
    return None


def friendly_tag_name(tag_key: str) -> str:
    """Return a clean human-readable label for a metadata tag key without breaking acronyms."""
    if tag_key in TAG_FRIENDLY_NAMES:
        return TAG_FRIENDLY_NAMES[tag_key]
    if ":" in tag_key:
        group, name = tag_key.split(":", 1)
        spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", name).strip()
        return f"{spaced} ({group})"
    return tag_key


class ExifToolSession:
    """Context manager running ExifTool in fast `-stay_open` JSON batch mode."""

    def __init__(self, executable: str):
        self.executable = executable
        self._proc: Optional[subprocess.Popen[bytes]] = None
        self._seq = 0

    def __enter__(self) -> ExifToolSession:
        creationflags = 0
        if os.name == "nt":
            creationflags = subprocess.CREATE_NO_WINDOW  # type: ignore[attr-defined]
        self._proc = subprocess.Popen(
            [
                self.executable,
                "-stay_open",
                "True",
                "-@",
                "-",
                "-common_args",
                "-charset",
                "filename=utf8",
                "-charset",
                "exif=utf8",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=creationflags,
        )
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def close(self) -> None:
        if self._proc is None:
            return
        try:
            if self._proc.stdin and not self._proc.stdin.closed:
                self._proc.stdin.write(b"-stay_open\nFalse\n")
                self._proc.stdin.flush()
                self._proc.stdin.close()
            self._proc.wait(timeout=3)
        except Exception:
            self._proc.kill()
        finally:
            self._proc = None

    def get_version(self) -> Optional[str]:
        output = self._run_command(["-ver"])
        return output.strip() if output else None

    def read_metadata_batch(
        self, paths: list[Path]
    ) -> tuple[dict[Path, dict[str, datetime]], dict[Path, date]]:
        """Read capture/creation date tags and optional GPS dates for a batch of paths."""
        if not paths:
            return {}, {}

        args = [
            "-j",
            "-G1",
            "-s",
            "-fast",
            "-api",
            "QuickTimeUTC=1",
            "-DateTimeOriginal",
            "-CreateDate",
            "-ModifyDate",
            "-MediaCreateDate",
            "-CreationDate",
            "-TrackCreateDate",
            "-DateCreated",
            "-DigitalCreationDate",
            "-DateUTC",
            "-CreationTime",
            "-MetadataDate",
            "-GPSDateStamp",
            "-GPSDateTime",
            "-FileModifyDate",
            "-FileCreateDate",
        ] + [str(p) for p in paths]

        raw_json = self._run_command(args)
        dates_result: dict[Path, dict[str, datetime]] = {}
        gps_result: dict[Path, date] = {}
        if not raw_json.strip():
            return dates_result, gps_result

        try:
            records = json.loads(raw_json)
        except json.JSONDecodeError:
            return dates_result, gps_result

        path_lookup = {os.path.normcase(str(p)): p for p in paths}
        for rec in records:
            src = rec.get("SourceFile")
            if not src:
                continue
            matched_path = path_lookup.get(os.path.normcase(str(Path(src))), Path(src))
            dates: dict[str, datetime] = {}
            for key, val in rec.items():
                if key == "SourceFile" or key in _IGNORED_DATE_TAGS:
                    continue
                if key in GPS_DATE_TAGS:
                    parsed_gps = parse_metadata_date(val)
                    if parsed_gps is not None:
                        gps_result[matched_path] = parsed_gps.date()
                    continue
                if not any(token in key.lower() for token in ("date", "time")):
                    continue
                parsed = parse_metadata_date(val)
                if parsed is not None:
                    dates[key] = parsed
            dates_result[matched_path] = dates
        return dates_result, gps_result

    def _run_command(self, args: list[str]) -> str:
        if self._proc is None or self._proc.stdin is None or self._proc.stdout is None:
            raise RuntimeError("ExifTool process is not running.")

        self._seq += 1
        sentinel = f"{{ready{self._seq}}}"
        payload = "\n".join(args + [f"-execute{self._seq}"]) + "\n"
        self._proc.stdin.write(payload.encode("utf-8"))
        self._proc.stdin.flush()

        chunks: list[bytes] = []
        sentinel_bytes = sentinel.encode("utf-8")
        while True:
            line = self._proc.stdout.readline()
            if not line:
                break
            if line.strip() == sentinel_bytes:
                break
            chunks.append(line)
        return b"".join(chunks).decode("utf-8", errors="replace")


def read_dates_python_fallback(path: Path) -> dict[str, datetime]:
    """Lightweight fallback reader using Pillow EXIF + filesystem timestamps."""
    dates: dict[str, datetime] = {}

    try:
        with Image.open(path) as img:
            exif = img.getexif()
            if exif:
                for tag_id, tag_key in _PILLOW_EXIF_DATE_IDS.items():
                    if tag_id in exif:
                        parsed = parse_metadata_date(exif[tag_id])
                        if parsed is not None:
                            dates[tag_key] = parsed
                sub_ifd = exif.get_ifd(0x8769) if hasattr(exif, "get_ifd") else {}
                for tag_id, tag_key in _PILLOW_EXIF_DATE_IDS.items():
                    if tag_id in sub_ifd and tag_key not in dates:
                        parsed = parse_metadata_date(sub_ifd[tag_id])
                        if parsed is not None:
                            dates[tag_key] = parsed
    except (UnidentifiedImageError, OSError, ValueError):
        pass

    try:
        stat = path.stat()
        dates["File:FileModifyDate"] = datetime.fromtimestamp(stat.st_mtime)
        if hasattr(stat, "st_birthtime"):
            dates["File:FileCreateDate"] = datetime.fromtimestamp(stat.st_birthtime)
        elif os.name == "nt":
            dates["File:FileCreateDate"] = datetime.fromtimestamp(stat.st_ctime)
    except OSError:
        pass

    return dates


def _read_python_fallback_parallel(
    paths: list[Path],
    workers: int,
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> dict[Path, dict[str, datetime]]:
    """Run Pillow EXIF + file timestamp extraction concurrently across worker threads."""
    total = len(paths)
    results: dict[Path, dict[str, datetime]] = {}
    if total == 0:
        return results

    if workers <= 1 or total <= 8:
        for idx, p in enumerate(paths, start=1):
            results[p] = read_dates_python_fallback(p)
            if progress_cb and (idx % 25 == 0 or idx == total):
                progress_cb(idx, total)
        return results

    lock = threading.Lock()
    done = 0

    def _job(batch: list[Path]) -> None:
        nonlocal done
        local = {p: read_dates_python_fallback(p) for p in batch}
        with lock:
            results.update(local)
            done += len(batch)
            cur_done = done
        if progress_cb:
            progress_cb(cur_done, total)

    chunk_sz = max(4, min(32, math.ceil(total / (workers * 2))))
    chunks = [paths[i : i + chunk_sz] for i in range(0, total, chunk_sz)]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = [pool.submit(_job, ch) for ch in chunks]
        for fut in futs:
            fut.result()
    return results


def extract_dates_for_files(
    paths: list[Path],
    exiftool_path: Optional[str] = None,
    chunk_size: int = 32,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    resource_manager: Optional[AdaptiveResourceManager] = None,
    max_workers: Optional[int] = None,
    telemetry_out: Optional[dict[str, object]] = None,
    status_cb: Optional[Callable[[int, int, int, int, float], None]] = None,
    controller: Optional[Any] = None,
) -> tuple[dict[Path, dict[str, datetime]], dict[Path, date], bool, Optional[str], Optional[str]]:
    """
    Extract date metadata and GPS dates for all paths using an adaptive multi-CPU pool.

    Returns (path_to_dates, path_to_gps_date, exiftool_available, exiftool_version, resolved_exe).
    """
    from momentsort.core.resource_manager import AdaptiveResourceManager

    mgr = resource_manager or AdaptiveResourceManager()
    exe = find_exiftool_executable(exiftool_path)
    total = len(paths)
    results: dict[Path, dict[str, datetime]] = {}
    gps_dates: dict[Path, date] = {}

    if total == 0:
        snap = mgr.snapshot(refresh_gpu=False)
        if telemetry_out is not None:
            telemetry_out.update(
                {"workers_used": 1, "worker_peak": 1, "cpu_count": snap.cpu_count}
            )
        return results, gps_dates, bool(exe), None, exe

    if exe:
        alloc = mgr.plan_allocation("exiftool", total, refresh_gpu=True)
        initial_workers = (
            max(1, min(max_workers, total)) if max_workers is not None else alloc.workers
        )
        pool_size = initial_workers if max_workers is not None else alloc.max_pool_workers

        if pool_size <= 1 or total <= 8:
            try:
                single_chunk = max(32, chunk_size)
                with ExifToolSession(exe) as et:
                    version = et.get_version()
                    for idx in range(0, total, single_chunk):
                        if controller is not None and not controller.wait_if_paused():
                            return results, gps_dates, True, version, exe
                        chunk = paths[idx : idx + single_chunk]
                        batch_map, gps_map = et.read_metadata_batch(chunk)
                        for p in chunk:
                            results[p] = batch_map.get(p) or read_dates_python_fallback(p)
                            if p in gps_map:
                                gps_dates[p] = gps_map[p]
                        done_now = min(idx + len(chunk), total)
                        if status_cb:
                            status_cb(done_now, total, 1, alloc.cpu_count, alloc.cpu_busy_pct)
                        if progress_cb:
                            progress_cb(done_now, total)
                if telemetry_out is not None:
                    telemetry_out.update(
                        {
                            "workers_used": 1,
                            "worker_peak": 1,
                            "cpu_count": alloc.cpu_count,
                        }
                    )
                return results, gps_dates, True, version, exe
            except Exception:
                results.clear()
                gps_dates.clear()

        else:
            # Adaptive dynamic chunk queue across parallel persistent ExifTool workers
            target_chunk = max(16, min(64, math.ceil(total / max(1, initial_workers * 3))))
            chunk_q: queue.Queue[list[Path]] = queue.Queue()
            for idx in range(0, total, target_chunk):
                chunk_q.put(paths[idx : idx + target_chunk])

            cond = threading.Condition()
            active_limit = initial_workers
            peak_workers = initial_workers
            done_count = 0
            last_sample_ts = time.monotonic()
            last_cpu_busy = alloc.cpu_busy_pct
            version_holder: list[Optional[str]] = [None]
            fatal_errors: list[Exception] = []
            stop_all = False

            def _maybe_rebalance() -> tuple[int, float]:
                nonlocal active_limit, peak_workers, last_sample_ts, last_cpu_busy
                now = time.monotonic()
                if max_workers is not None or (now - last_sample_ts) < 1.0:
                    return active_limit, last_cpu_busy
                last_sample_ts = now
                remaining = max(1, total - done_count)
                new_alloc = mgr.plan_allocation("exiftool", remaining, refresh_gpu=False)
                new_limit = max(1, min(pool_size, new_alloc.workers))
                last_cpu_busy = new_alloc.cpu_busy_pct
                if new_limit != active_limit:
                    active_limit = new_limit
                    if active_limit > peak_workers:
                        peak_workers = active_limit
                    cond.notify_all()
                return active_limit, last_cpu_busy

            def _worker(slot_id: int) -> None:
                nonlocal done_count, stop_all
                with cond:
                    while not stop_all and slot_id >= active_limit and not chunk_q.empty():
                        cond.wait(timeout=0.35)
                        _maybe_rebalance()
                    if stop_all or chunk_q.empty():
                        return

                try:
                    with ExifToolSession(exe) as et:
                        if slot_id == 0:
                            version_holder[0] = et.get_version()
                        while True:
                            if controller is not None and not controller.wait_if_paused():
                                with cond:
                                    stop_all = True
                                    cond.notify_all()
                                return
                            with cond:
                                if stop_all:
                                    return
                                cur_lim, cur_busy = _maybe_rebalance()
                                while not stop_all and slot_id >= cur_lim and not chunk_q.empty():
                                    cond.wait(timeout=0.35)
                                    cur_lim, cur_busy = _maybe_rebalance()
                                if stop_all:
                                    return
                            try:
                                chunk = chunk_q.get_nowait()
                            except queue.Empty:
                                with cond:
                                    cond.notify_all()
                                return

                            batch_map, gps_map = et.read_metadata_batch(chunk)
                            local_dates: dict[Path, dict[str, datetime]] = {}
                            for p in chunk:
                                local_dates[p] = batch_map.get(p) or read_dates_python_fallback(p)

                            with cond:
                                results.update(local_dates)
                                gps_dates.update(gps_map)
                                done_count += len(chunk)
                                cur_done = done_count
                                cur_active, cur_busy = _maybe_rebalance()
                                cur_workers = min(cur_active, max(1, pool_size))
                            if status_cb:
                                status_cb(cur_done, total, cur_workers, alloc.cpu_count, cur_busy)
                            if progress_cb:
                                progress_cb(cur_done, total)
                except Exception as exc:
                    with cond:
                        fatal_errors.append(exc)
                        stop_all = True
                        cond.notify_all()

            with ThreadPoolExecutor(max_workers=pool_size) as pool:
                futures = [pool.submit(_worker, s) for s in range(pool_size)]
                for fut in futures:
                    fut.result()

            stopped = controller is not None and controller.is_stopped
            if not fatal_errors and (len(results) == total or stopped):
                if telemetry_out is not None:
                    telemetry_out.update(
                        {
                            "workers_used": active_limit,
                            "worker_peak": peak_workers,
                            "cpu_count": alloc.cpu_count,
                        }
                    )
                return results, gps_dates, True, version_holder[0], exe
            results.clear()
            gps_dates.clear()

    py_alloc = mgr.plan_allocation("python_meta", total, refresh_gpu=False)
    py_workers = (
        max(1, min(max_workers, total)) if max_workers is not None else py_alloc.workers
    )
    results = _read_python_fallback_parallel(paths, workers=py_workers, progress_cb=progress_cb)
    if status_cb:
        status_cb(total, total, py_workers, py_alloc.cpu_count, py_alloc.cpu_busy_pct)
    if telemetry_out is not None:
        telemetry_out.update(
            {
                "workers_used": py_workers,
                "worker_peak": py_workers,
                "cpu_count": py_alloc.cpu_count,
            }
        )
    return results, gps_dates, False, None, None
