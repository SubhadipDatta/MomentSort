"""Adaptive multi-CPU & hardware telemetry engine targeting >=70% available capacity."""

from __future__ import annotations

import ctypes
import math
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Optional


class PerformanceMode(str, Enum):
    """User-selectable resource utilization policies."""

    AUTO_TURBO = "auto_70"
    BALANCED = "balanced_50"
    FULL_BOOST = "max_90"


class StorageKind(str, Enum):
    """Storage medium & bus classes used to tune copy/move concurrency and buffer size."""

    NVME_SSD = "nvme_ssd"
    INTERNAL_SSD = "internal_ssd"
    EXTERNAL_SSD = "external_ssd"
    INTERNAL_HDD = "internal_hdd"
    EXTERNAL_HDD = "external_hdd"
    SD_OR_USB_FLASH = "sd_usb_flash"
    PHONE_OR_NETWORK = "phone_network"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class StorageProfile:
    """Detected hardware characteristics and safe transfer bounds for a storage path."""

    kind: StorageKind
    label: str
    bus: str
    is_external: bool
    is_hdd: Optional[bool]
    ideal_workers: int
    min_workers: int
    max_workers: int
    buffer_bytes: int


@dataclass(frozen=True)
class TransferStrategy:
    """Storage-aware copy/move concurrency & dynamic pacing parameters."""

    src_profile: StorageProfile
    dst_profile: StorageProfile
    same_volume: bool
    is_move: bool
    initial_workers: int
    min_workers: int
    max_workers: int
    buffer_bytes: int
    summary_label: str


@dataclass(frozen=True)
class HardwareProfile:
    """Point-in-time snapshot of system CPU, RAM, and GPU capacity."""

    cpu_count: int
    cpu_busy_pct: float
    cpu_available_pct: float
    ram_total_mb: int
    ram_avail_mb: int
    gpu_name: Optional[str] = None
    gpu_vendor: Optional[str] = None
    gpu_busy_pct: Optional[float] = None
    gpu_vram_total_mb: Optional[int] = None
    gpu_vram_free_mb: Optional[int] = None
    gpu_hw_decode_ready: bool = False


@dataclass(frozen=True)
class AllocationDecision:
    """Worker allocation computed for a workload and hardware snapshot."""

    workers: int
    max_pool_workers: int
    cpu_count: int
    target_pct: float
    cpu_busy_pct: float
    ram_avail_mb: int
    gpu_busy_pct: Optional[float]
    reason: str


class CpuLoadSampler:
    """Thread-safe cross-platform OS CPU busy percentage sampler."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._prev_win: Optional[tuple[int, int, int]] = None
        self._prev_proc: Optional[tuple[int, int]] = None
        self._last_pct: float = 15.0

    @staticmethod
    def _read_win_times() -> Optional[tuple[int, int, int]]:
        if os.name != "nt":
            return None
        try:
            import ctypes.wintypes as wt

            idle = wt.FILETIME()
            kernel = wt.FILETIME()
            user = wt.FILETIME()
            ok = ctypes.windll.kernel32.GetSystemTimes(
                ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
            )
            if not ok:
                return None

            def _ft_int(ft: wt.FILETIME) -> int:
                return (ft.dwHighDateTime << 32) | ft.dwLowDateTime

            return _ft_int(idle), _ft_int(kernel), _ft_int(user)
        except Exception:
            return None

    @staticmethod
    def _read_linux_proc_stat() -> Optional[tuple[int, int]]:
        stat_path = Path("/proc/stat")
        if not stat_path.is_file():
            return None
        try:
            first_line = stat_path.read_text(encoding="utf-8", errors="ignore").splitlines()[0]
            parts = first_line.split()
            if not parts or parts[0] != "cpu":
                return None
            nums = [int(x) for x in parts[1:]]
            idle = nums[3] + (nums[4] if len(nums) > 4 else 0)
            total = sum(nums)
            return idle, total
        except Exception:
            return None

    def sample_busy_pct(self) -> float:
        """Return recent system-wide CPU busy percentage in [0.0, 100.0]."""
        with self._lock:
            if os.name == "nt":
                cur = self._read_win_times()
                if cur is None:
                    return self._last_pct
                if self._prev_win is None:
                    self._prev_win = cur
                    time.sleep(0.05)
                    cur2 = self._read_win_times()
                    if cur2 is None:
                        return self._last_pct
                    prev, self._prev_win = self._prev_win, cur2
                else:
                    prev, self._prev_win = self._prev_win, cur

                d_idle = self._prev_win[0] - prev[0]
                d_kern = self._prev_win[1] - prev[1]
                d_user = self._prev_win[2] - prev[2]
                total = d_kern + d_user
                if total > 0:
                    busy = max(0, total - d_idle)
                    self._last_pct = round(min(100.0, max(0.0, 100.0 * busy / total)), 1)
                return self._last_pct

            linux_cur = self._read_linux_proc_stat()
            if linux_cur is not None:
                if self._prev_proc is None:
                    self._prev_proc = linux_cur
                    time.sleep(0.05)
                    linux_cur2 = self._read_linux_proc_stat()
                    if linux_cur2 is None:
                        return self._last_pct
                    prev_p, self._prev_proc = self._prev_proc, linux_cur2
                else:
                    prev_p, self._prev_proc = self._prev_proc, linux_cur
                d_idle = self._prev_proc[0] - prev_p[0]
                d_total = self._prev_proc[1] - prev_p[1]
                if d_total > 0:
                    self._last_pct = round(min(100.0, max(0.0, 100.0 * (d_total - d_idle) / d_total)), 1)
                return self._last_pct

            if hasattr(os, "getloadavg"):
                try:
                    cpus = max(1, os.cpu_count() or 2)
                    load1 = os.getloadavg()[0]
                    self._last_pct = round(min(100.0, max(0.0, (load1 / cpus) * 100.0)), 1)
                except OSError:
                    pass
            return self._last_pct


def get_memory_mb() -> tuple[int, int]:
    """Return `(total_mb, available_mb)` physical RAM cleanly across platforms."""
    if os.name == "nt":
        try:
            import ctypes.wintypes as wt

            class _MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", wt.DWORD),
                    ("dwMemoryLoad", wt.DWORD),
                    ("ullTotalPhys", ctypes.c_uint64),
                    ("ullAvailPhys", ctypes.c_uint64),
                    ("ullTotalPageFile", ctypes.c_uint64),
                    ("ullAvailPageFile", ctypes.c_uint64),
                    ("ullTotalVirtual", ctypes.c_uint64),
                    ("ullAvailVirtual", ctypes.c_uint64),
                    ("ullAvailExtendedVirtual", ctypes.c_uint64),
                ]

            stat = _MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return (
                    int(stat.ullTotalPhys // (1024 * 1024)),
                    int(stat.ullAvailPhys // (1024 * 1024)),
                )
        except Exception:
            pass

    meminfo = Path("/proc/meminfo")
    if meminfo.is_file():
        try:
            vals: dict[str, int] = {}
            for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    num = v.strip().split()[0]
                    if num.isdigit():
                        vals[k.strip()] = int(num) // 1024
            if "MemTotal" in vals:
                total = vals["MemTotal"]
                avail = vals.get("MemAvailable", vals.get("MemFree", total // 2))
                return total, avail
        except Exception:
            pass

    if platform.system() == "Darwin":
        try:
            tot_bytes = int(
                subprocess.check_output(
                    ["sysctl", "-n", "hw.memsize"], text=True, timeout=0.6, stderr=subprocess.DEVNULL
                ).strip()
            )
            tot_mb = max(512, tot_bytes // (1024 * 1024))
            avail_mb = tot_mb // 2
            vm = subprocess.check_output(["vm_stat"], text=True, timeout=0.6, stderr=subprocess.DEVNULL)
            page_m = re.search(r"page size of (\d+) bytes", vm)
            page_sz = int(page_m.group(1)) if page_m else 4096
            free_pages = 0
            for key in ("Pages free", "Pages inactive", "Pages speculative"):
                m = re.search(rf"{key}:\s+(\d+)", vm)
                if m:
                    free_pages += int(m.group(1))
            if free_pages > 0:
                avail_mb = max(256, min(tot_mb, (free_pages * page_sz) // (1024 * 1024)))
            return tot_mb, avail_mb
        except Exception:
            pass

    return 8192, 4096


def _storage_defaults(kind: StorageKind, bus: str, is_external: bool, is_hdd: Optional[bool]) -> StorageProfile:
    """Return tuned worker bounds & stream buffer sizes for a storage class."""
    specs = {
        StorageKind.NVME_SSD: ("Internal NVMe SSD", 10, 4, 12, 4 * 1024 * 1024),
        StorageKind.INTERNAL_SSD: ("Internal SSD", 8, 3, 10, 4 * 1024 * 1024),
        StorageKind.EXTERNAL_SSD: ("External SSD", 4, 2, 6, 2 * 1024 * 1024),
        StorageKind.INTERNAL_HDD: ("Internal HDD", 2, 1, 3, 2 * 1024 * 1024),
        StorageKind.EXTERNAL_HDD: ("External USB HDD / Drive", 2, 2, 4, 1024 * 1024),
        StorageKind.SD_OR_USB_FLASH: ("SD Card / USB Flash", 2, 1, 3, 512 * 1024),
        StorageKind.PHONE_OR_NETWORK: ("Phone MTP / Network", 1, 1, 2, 512 * 1024),
        StorageKind.UNKNOWN: ("Local Storage", 4, 2, 6, 2 * 1024 * 1024),
    }
    label, ideal_w, min_w, max_w, buf = specs[kind]
    return StorageProfile(
        kind=kind,
        label=label,
        bus=bus,
        is_external=is_external,
        is_hdd=is_hdd,
        ideal_workers=ideal_w,
        min_workers=min_w,
        max_workers=max_w,
        buffer_bytes=buf,
    )


def _win_bus_and_removable(drive_letter: str) -> tuple[Optional[str], Optional[bool]]:
    """Read Windows storage BusType and RemovableMedia flag via IOCTL_STORAGE_QUERY_PROPERTY."""
    if os.name != "nt":
        return None, None
    try:
        import ctypes.wintypes as wt

        class _STORAGE_PROPERTY_QUERY(ctypes.Structure):
            _fields_ = [
                ("PropertyId", wt.DWORD),
                ("QueryType", wt.DWORD),
                ("AdditionalParameters", ctypes.c_byte * 1),
            ]

        class _STORAGE_DEVICE_DESCRIPTOR(ctypes.Structure):
            _fields_ = [
                ("Version", wt.DWORD),
                ("Size", wt.DWORD),
                ("DeviceType", ctypes.c_ubyte),
                ("DeviceTypeModifier", wt.DWORD if False else ctypes.c_ubyte),
                ("RemovableMedia", ctypes.c_ubyte),
                ("CommandQueueing", ctypes.c_ubyte),
                ("VendorIdOffset", wt.DWORD),
                ("ProductIdOffset", wt.DWORD),
                ("ProductRevisionOffset", wt.DWORD),
                ("SerialNumberOffset", wt.DWORD),
                ("BusType", wt.DWORD),
                ("RawPropertiesLength", wt.DWORD),
                ("RawDeviceProperties", ctypes.c_byte * 512),
            ]

        bus_map = {
            7: "USB",
            8: "RAID",
            10: "SAS",
            11: "SATA",
            12: "SD",
            13: "MMC",
            17: "NVMe",
        }
        vol = f"\\\\.\\{drive_letter.upper()}:"
        k32 = ctypes.windll.kernel32
        handle = k32.CreateFileW(vol, 0, 3, None, 3, 0, None)
        invalid = wt.HANDLE(-1).value
        if handle == -1 or handle == invalid:
            return None, None
        try:
            q = _STORAGE_PROPERTY_QUERY(0, 0)
            d = _STORAGE_DEVICE_DESCRIPTOR()
            br = wt.DWORD(0)
            ok = k32.DeviceIoControl(
                handle,
                0x002D1400,
                ctypes.byref(q),
                ctypes.sizeof(q),
                ctypes.byref(d),
                ctypes.sizeof(d),
                ctypes.byref(br),
                None,
            )
            if not ok:
                return None, None
            return bus_map.get(d.BusType, "Unknown"), bool(d.RemovableMedia)
        finally:
            k32.CloseHandle(handle)
    except Exception:
        return None, None


def _linux_block_device_info(path: Path) -> tuple[Optional[bool], Optional[bool], str]:
    """Read Linux `(is_hdd, is_removable, bus_or_fs)` from `/proc/mounts` and `/sys/block`."""
    try:
        target = os.path.abspath(str(path))
        best_mount = ""
        best_dev = ""
        best_fs = ""
        for line in Path("/proc/mounts").read_text(encoding="utf-8", errors="ignore").splitlines():
            parts = line.split()
            if len(parts) < 3:
                continue
            dev, mnt, fstype = parts[0], parts[1], parts[2]
            if target == mnt or target.startswith(mnt.rstrip("/") + "/") or mnt == "/":
                if len(mnt) > len(best_mount):
                    best_mount, best_dev, best_fs = mnt, dev, fstype

        if best_fs in ("cifs", "smb3", "nfs", "nfs4", "fuse.gvfsd-fuse", "fuse.mtpfs", "fuse.sshfs"):
            return None, True, "Network/MTP"
        if not best_dev.startswith("/dev/"):
            return None, None, best_fs or "Unknown"

        dev_name = Path(best_dev).name
        # Normalize /dev/nvme0n1p1 -> nvme0n1, /dev/sda1 -> sda, /dev/mmcblk0p1 -> mmcblk0
        for prefix in ("nvme", "mmcblk"):
            if dev_name.startswith(prefix) and "p" in dev_name[len(prefix) :]:
                base_idx = dev_name.rfind("p")
                if dev_name[base_idx + 1 :].isdigit():
                    dev_name = dev_name[:base_idx]
        if not dev_name.startswith(("nvme", "mmcblk")):
            dev_name = dev_name.rstrip("0123456789")

        sys_dev = Path("/sys/block") / dev_name
        rotational: Optional[bool] = None
        removable: Optional[bool] = None
        bus = "Unknown"
        if (sys_dev / "queue" / "rotational").is_file():
            rotational = (sys_dev / "queue" / "rotational").read_text().strip() == "1"
        if (sys_dev / "removable").is_file():
            removable = (sys_dev / "removable").read_text().strip() == "1"
        if dev_name.startswith("nvme"):
            bus = "NVMe"
        elif dev_name.startswith("mmcblk"):
            bus = "SD"
        else:
            try:
                real = str((sys_dev / "device").resolve()).lower()
                if "usb" in real:
                    bus = "USB"
                elif "ata" in real or "sata" in real:
                    bus = "SATA"
            except OSError:
                pass
        return rotational, removable, bus
    except Exception:
        return None, None, "Unknown"


_MACOS_VOL_CACHE: dict[str, StorageProfile] = {}
_MACOS_CACHE_LOCK = threading.Lock()


def _macos_volume_info(path: Path) -> StorageProfile:
    """Inspect macOS volume mount point & `diskutil info` (cached per volume, zero repeat overhead)."""
    abs_str = os.path.realpath(str(path))
    parts = Path(abs_str).parts
    vol_key = str(Path("/Volumes") / parts[2]) if len(parts) >= 3 and parts[1] == "Volumes" else "/"

    with _MACOS_CACHE_LOCK:
        cached = _MACOS_VOL_CACHE.get(vol_key)
    if cached is not None:
        return cached

    prof: Optional[StorageProfile] = None
    try:
        out = subprocess.check_output(
            ["diskutil", "info", vol_key],
            text=True,
            timeout=0.8,
            stderr=subprocess.DEVNULL,
        )
        low = out.lower()
        is_internal = bool(
            re.search(r"internal:\s*yes", low) or re.search(r"device\s+location:\s*internal", low)
        )
        is_hdd = bool(re.search(r"solid\s+state:\s*no", low))
        is_rem = bool(re.search(r"removable\s+media:\s*removable", low))
        if re.search(r"protocol:\s*secure\s+digital", low) or (is_rem and not is_internal):
            prof = _storage_defaults(StorageKind.SD_OR_USB_FLASH, "SD/USB", True, False)
        elif re.search(r"protocol:\s*usb", low) or "usb" in low:
            if is_hdd:
                prof = _storage_defaults(StorageKind.EXTERNAL_HDD, "USB", True, True)
            else:
                prof = _storage_defaults(StorageKind.EXTERNAL_SSD, "USB", True, False)
        elif is_internal and not is_hdd:
            prof = _storage_defaults(StorageKind.NVME_SSD, "Apple Fabric/NVMe", False, False)
        elif not is_internal:
            prof = _storage_defaults(StorageKind.EXTERNAL_SSD, "Thunderbolt/Ext", True, is_hdd if is_hdd else None)
    except Exception:
        pass

    if prof is None:
        if vol_key != "/":
            prof = _storage_defaults(StorageKind.EXTERNAL_SSD, "USB/TB", True, None)
        else:
            prof = _storage_defaults(StorageKind.NVME_SSD, "APFS/NVMe", False, False)

    with _MACOS_CACHE_LOCK:
        _MACOS_VOL_CACHE[vol_key] = prof
    return prof


def classify_storage(path: Path) -> StorageProfile:
    """Classify a folder path into NVMe SSD, Internal SSD/HDD, External USB, SD, or Phone/Network."""
    raw_str = str(path)
    low = raw_str.lower().replace("\\", "/")

    if "gvfs/mtp" in low or low.startswith(("mtp:/", "gphoto2:/")):
        return _storage_defaults(StorageKind.PHONE_OR_NETWORK, "MTP", True, None)

    if os.name == "nt":
        abs_str = os.path.abspath(raw_str)
        if abs_str.startswith("\\\\") or "::{" in raw_str:
            return _storage_defaults(StorageKind.PHONE_OR_NETWORK, "Network/MTP", True, None)
        drive, _ = os.path.splitdrive(abs_str)
        if not drive or not drive[0].isalpha():
            return _storage_defaults(StorageKind.UNKNOWN, "Unknown", False, None)

        drv_root = f"{drive[0].upper()}:\\"
        dtype = ctypes.windll.kernel32.GetDriveTypeW(drv_root)
        if dtype == 4:  # DRIVE_REMOTE
            return _storage_defaults(StorageKind.PHONE_OR_NETWORK, "Network", True, None)

        is_hdd = detect_drive_is_hdd(path)
        bus, rem_media = _win_bus_and_removable(drive[0])
        bus = bus or "Unknown"
        is_removable = (dtype == 2) or bool(rem_media)

        if bus in ("SD", "MMC") or (is_removable and bus in ("USB", "Unknown")):
            return _storage_defaults(StorageKind.SD_OR_USB_FLASH, bus, True, False)
        if bus == "USB":
            if is_hdd is False:
                return _storage_defaults(StorageKind.EXTERNAL_SSD, "USB", True, False)
            return _storage_defaults(StorageKind.EXTERNAL_HDD, "USB", True, is_hdd)
        if bus == "NVMe":
            return _storage_defaults(StorageKind.NVME_SSD, "NVMe", False, False)
        if is_hdd is True:
            return _storage_defaults(StorageKind.INTERNAL_HDD, bus, False, True)
        return _storage_defaults(StorageKind.INTERNAL_SSD, bus, False, False)

    if sys.platform.startswith("linux"):
        rotational, removable, bus = _linux_block_device_info(path)
        if bus == "Network/MTP":
            return _storage_defaults(StorageKind.PHONE_OR_NETWORK, "Network/MTP", True, None)
        if bus == "SD" or (removable and bus in ("USB", "Unknown")):
            return _storage_defaults(StorageKind.SD_OR_USB_FLASH, bus, True, rotational)
        if bus == "USB":
            if rotational is False:
                return _storage_defaults(StorageKind.EXTERNAL_SSD, "USB", True, False)
            return _storage_defaults(StorageKind.EXTERNAL_HDD, "USB", True, rotational)
        if bus == "NVMe":
            return _storage_defaults(StorageKind.NVME_SSD, "NVMe", False, False)
        if rotational is True:
            return _storage_defaults(StorageKind.INTERNAL_HDD, bus, False, True)
        return _storage_defaults(StorageKind.INTERNAL_SSD, bus, False, rotational)

    # macOS: inspect volume bus, solid-state, removable & external status (cached per mount)
    if platform.system() == "Darwin":
        return _macos_volume_info(path)

    return _storage_defaults(StorageKind.UNKNOWN, "Unknown", False, None)


def plan_transfer_strategy(
    src_dir: Path,
    dst_dir: Path,
    is_move: bool,
    cpu_workers: int,
) -> TransferStrategy:
    """Choose optimal concurrency bounds and buffer sizes from `(Input, Output)` storage profiles."""
    src_prof = classify_storage(src_dir)
    dst_prof = classify_storage(dst_dir)
    same_vol = detect_same_volume(src_dir, dst_dir)

    if is_move and same_vol:
        # O(1) atomic directory rename does zero byte copying
        w_max = min(16, max(2, cpu_workers))
        w_init = min(12, w_max)
        return TransferStrategy(
            src_profile=src_prof,
            dst_profile=dst_prof,
            same_volume=True,
            is_move=True,
            initial_workers=w_init,
            min_workers=min(4, w_init),
            max_workers=w_max,
            buffer_bytes=src_prof.buffer_bytes,
            summary_label=f"Same-Volume Instant Move ({src_prof.label})",
        )

    # Copy or cross-volume Move is bottlenecked by the slower medium
    ideal = min(src_prof.ideal_workers, dst_prof.ideal_workers)
    w_min = min(src_prof.min_workers, dst_prof.min_workers)
    w_max = min(src_prof.max_workers, dst_prof.max_workers)
    buf = min(src_prof.buffer_bytes, dst_prof.buffer_bytes)

    # Both drives on USB share USB host controller bandwidth -> keep controller saturated without thrashing
    if src_prof.bus == "USB" and dst_prof.bus == "USB":
        ideal = min(ideal, 3)
        w_max = min(w_max, 4)
        w_min = min(w_min, 2)

    w_max = max(1, min(cpu_workers, w_max))
    w_min = max(1, min(w_min, w_max))
    w_init = max(w_min, min(w_max, ideal))

    mode_name = "Cross-Drive Move" if is_move else "Copy"
    return TransferStrategy(
        src_profile=src_prof,
        dst_profile=dst_prof,
        same_volume=False,
        is_move=is_move,
        initial_workers=w_init,
        min_workers=w_min,
        max_workers=w_max,
        buffer_bytes=buf,
        summary_label=f"{mode_name}: {src_prof.label} → {dst_prof.label}",
    )


def detect_drive_is_hdd(path: Path) -> Optional[bool]:
    """Return True if path resides on a spinning HDD, False for SSD/NVMe, None if unknown."""
    if os.name != "nt":
        return None
    try:
        import ctypes.wintypes as wt

        resolved = os.path.abspath(str(path))
        drive, _rest = os.path.splitdrive(resolved)
        if not drive or not drive[0].isalpha():
            return None
        vol = f"\\\\.\\{drive[0].upper()}:"
        k32 = ctypes.windll.kernel32
        handle = k32.CreateFileW(vol, 0, 3, None, 3, 0, None)
        invalid = wt.HANDLE(-1).value
        if handle == -1 or handle == invalid:
            return None
        try:
            class _STORAGE_PROPERTY_QUERY(ctypes.Structure):
                _fields_ = [
                    ("PropertyId", wt.DWORD),
                    ("QueryType", wt.DWORD),
                    ("AdditionalParameters", ctypes.c_byte * 1),
                ]

            class _DEVICE_SEEK_PENALTY_DESCRIPTOR(ctypes.Structure):
                _fields_ = [
                    ("Version", wt.DWORD),
                    ("Size", wt.DWORD),
                    ("IncursSeekPenalty", ctypes.c_ubyte),
                ]

            query = _STORAGE_PROPERTY_QUERY(7, 0)  # StorageDeviceSeekPenaltyProperty
            desc = _DEVICE_SEEK_PENALTY_DESCRIPTOR()
            bytes_ret = wt.DWORD(0)
            ok = k32.DeviceIoControl(
                handle,
                0x002D1400,  # IOCTL_STORAGE_QUERY_PROPERTY
                ctypes.byref(query),
                ctypes.sizeof(query),
                ctypes.byref(desc),
                ctypes.sizeof(desc),
                ctypes.byref(bytes_ret),
                None,
            )
            return bool(desc.IncursSeekPenalty) if ok else None
        finally:
            k32.CloseHandle(handle)
    except Exception:
        return None


def detect_same_volume(src: Path, dst: Path) -> bool:
    """Return True if `src` and `dst` reside on the same filesystem/volume (O(1) rename)."""
    try:
        if os.name == "nt":
            d1, _ = os.path.splitdrive(os.path.abspath(str(src)))
            d2, _ = os.path.splitdrive(os.path.abspath(str(dst)))
            return bool(d1 and d2 and d1.upper() == d2.upper())

        def _nearest_stat(p: Path) -> os.stat_result:
            cur = p
            while not cur.exists() and cur != cur.parent:
                cur = cur.parent
            return cur.stat()

        return _nearest_stat(src).st_dev == _nearest_stat(dst).st_dev
    except OSError:
        return False


def _infer_gpu_vendor(name: str) -> str:
    low = name.lower()
    if "nvidia" in low or "geforce" in low or "rtx" in low or "quadro" in low:
        return "NVIDIA"
    if "amd" in low or "radeon" in low:
        return "AMD"
    if "intel" in low or "arc" in low or "uhd" in low or "iris" in low:
        return "Intel"
    if "apple" in low or "m1" in low or "m2" in low or "m3" in low or "m4" in low:
        return "Apple"
    return "GPU"


def _win32_display_gpu_name() -> Optional[str]:
    """Read primary display adapter name via zero-overhead Win32 EnumDisplayDevicesW."""
    if os.name != "nt":
        return None
    try:
        import ctypes.wintypes as wt

        class _DISPLAY_DEVICEW(ctypes.Structure):
            _fields_ = [
                ("cb", wt.DWORD),
                ("DeviceName", wt.WCHAR * 32),
                ("DeviceString", wt.WCHAR * 128),
                ("StateFlags", wt.DWORD),
                ("DeviceID", wt.WCHAR * 128),
                ("DeviceKey", wt.WCHAR * 128),
            ]

        user32 = ctypes.windll.user32
        idx = 0
        fallback: Optional[str] = None
        while idx < 16:
            dd = _DISPLAY_DEVICEW()
            dd.cb = ctypes.sizeof(_DISPLAY_DEVICEW)
            if not user32.EnumDisplayDevicesW(None, idx, ctypes.byref(dd), 0):
                break
            name = dd.DeviceString.strip()
            if name:
                if "microsoft" not in name.lower():
                    return name
                if fallback is None:
                    fallback = name
            idx += 1
        return fallback
    except Exception:
        return None


def _query_nvidia_smi() -> Optional[tuple[str, Optional[float], Optional[int], Optional[int]]]:
    """Query `nvidia-smi` for GPU name, utilization %, free VRAM MB, and total VRAM MB."""
    exe = shutil.which("nvidia-smi")
    if not exe and os.name == "nt":
        sys_root = os.environ.get("SystemRoot", r"C:\Windows")
        candidate = Path(sys_root) / "System32" / "nvidia-smi.exe"
        if candidate.is_file():
            exe = str(candidate)
    if not exe:
        return None
    try:
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0  # type: ignore[attr-defined]
        out = subprocess.check_output(
            [
                exe,
                "--query-gpu=name,utilization.gpu,memory.free,memory.total",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=2.5,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )
        first = out.strip().splitlines()[0]
        parts = [p.strip() for p in first.split(",")]
        if len(parts) < 4:
            return None
        name = parts[0]
        util = float(parts[1]) if parts[1].replace(".", "", 1).isdigit() else None
        v_free = int(float(parts[2])) if parts[2].replace(".", "", 1).isdigit() else None
        v_tot = int(float(parts[3])) if parts[3].replace(".", "", 1).isdigit() else None
        return name, util, v_free, v_tot
    except Exception:
        return None


def compute_adaptive_workers(
    snapshot: HardwareProfile,
    workload: str = "exiftool",
    total_items: int = 100,
    mode: PerformanceMode = PerformanceMode.AUTO_TURBO,
) -> AllocationDecision:
    """
    Calculate optimal worker concurrency dynamically targeting >=70% of available capacity.

    - In `AUTO_TURBO` mode (default):
      - When external load is light/moderate (>=70% CPU headroom free), reserves at least 70%
        of logical CPUs (`ceil(0.70 * cpu_count)`) and scales cleanly up to ~80-88% of free cores.
      - When background apps heavily occupy CPU or GPU, scales smoothly to ~75% of the remaining
        free capacity so the desktop stays responsive without stalling background work.
      - Guards RAM availability (~48 MB reserved per ExifTool Perl process) and tiny workloads.
    """
    cpu = max(1, int(snapshot.cpu_count))
    free_frac = max(0.15, min(1.0, (100.0 - snapshot.cpu_busy_pct) / 100.0))

    # Account for shared laptop GPU thermal pressure only under heavy GPU contention
    if snapshot.gpu_busy_pct is not None and snapshot.gpu_busy_pct >= 75.0:
        effective_frac = max(0.20, free_frac * 0.85)
    else:
        effective_frac = free_frac

    if mode == PerformanceMode.FULL_BOOST:
        raw_target = math.ceil(cpu * min(0.92, max(0.75, effective_frac * 0.94)))
        base_workers = min(cpu, max(1, raw_target))
        pool_ceiling = cpu
    elif mode == PerformanceMode.BALANCED:
        raw_target = math.ceil(cpu * effective_frac * 0.50)
        base_workers = min(max(1, cpu - 1), max(1, raw_target))
        pool_ceiling = min(max(1, cpu - 1), max(2, math.ceil(cpu * 0.60)))
    else:
        # AUTO_TURBO: guarantee >=70% when >=70% headroom is available, else >=75% of available
        if effective_frac >= 0.70:
            min_seventy = math.ceil(cpu * 0.70)
            desired = math.ceil(cpu * effective_frac * 0.88)
            raw_target = max(min_seventy, desired)
        else:
            raw_target = max(2, math.ceil((cpu * effective_frac) * 0.78))

        ui_cap = cpu if cpu <= 3 else cpu - 1
        base_workers = min(ui_cap, max(1, raw_target))
        pool_ceiling = min(ui_cap, max(base_workers, math.ceil(cpu * 0.85)))

    # Enforce safe RAM headroom
    if workload == "exiftool":
        # Each persistent Perl exiftool process uses ~35-48 MB; keep 512 MB OS reserve
        mem_cap = max(2, (snapshot.ram_avail_mb - 512) // 48) if snapshot.ram_avail_mb > 512 else 2
        base_workers = min(base_workers, mem_cap)
        pool_ceiling = min(pool_ceiling, mem_cap)
    elif workload == "transfer":
        # Keep parallel disk stream count bounded to avoid extreme NTFS/HDD thrash
        base_workers = min(base_workers, 16)
        pool_ceiling = min(pool_ceiling, 16)

    # Scale smoothly by workload item count so tiny batches avoid unnecessary spawn latency
    items = max(1, int(total_items))
    if workload == "exiftool":
        if items <= 4:
            workers = 1
        elif items <= 24:
            workers = min(base_workers, max(2, math.ceil(items / 6)))
        else:
            workers = min(base_workers, max(2, math.ceil(items / 4)))
        max_pool = min(pool_ceiling, max(workers, math.ceil(items / 4)))
    elif workload == "scandir":
        workers = min(base_workers, items)
        max_pool = pool_ceiling
    elif workload == "hash":
        workers = 1 if items <= 2 else min(base_workers, items)
        max_pool = pool_ceiling
    elif workload == "transfer":
        workers = 1 if items <= 2 else min(base_workers, max(2, math.ceil(items / 2)))
        max_pool = min(16, pool_ceiling)
    else:
        workers = min(base_workers, items)
        max_pool = pool_ceiling

    workers = max(1, workers)
    max_pool = max(workers, max_pool)
    pct = round(100.0 * workers / cpu, 1)

    mode_lbl = {
        PerformanceMode.AUTO_TURBO: "Auto ≥70%",
        PerformanceMode.BALANCED: "Balanced 50%",
        PerformanceMode.FULL_BOOST: "Max 90%",
    }[mode]
    reason = f"{workers}/{cpu} CPUs ({pct:.0f}% • {mode_lbl} • OS busy {snapshot.cpu_busy_pct:.0f}%)"

    return AllocationDecision(
        workers=workers,
        max_pool_workers=max_pool,
        cpu_count=cpu,
        target_pct=pct,
        cpu_busy_pct=snapshot.cpu_busy_pct,
        ram_avail_mb=snapshot.ram_avail_mb,
        gpu_busy_pct=snapshot.gpu_busy_pct,
        reason=reason,
    )


class AdaptiveResourceManager:
    """Thread-safe controller tracking live CPU/RAM/GPU headroom for worker scaling."""

    def __init__(
        self,
        mode: PerformanceMode = PerformanceMode.AUTO_TURBO,
        gpu_cache_ttl_sec: float = 2.0,
    ) -> None:
        self._lock = threading.Lock()
        self._mode = mode
        self._sampler = CpuLoadSampler()
        self._gpu_cache_ttl = gpu_cache_ttl_sec
        self._last_gpu_ts = 0.0
        self._cached_gpu: Optional[tuple[Optional[str], Optional[str], Optional[float], Optional[int], Optional[int]]] = None

    @property
    def mode(self) -> PerformanceMode:
        with self._lock:
            return self._mode

    @mode.setter
    def mode(self, value: PerformanceMode) -> None:
        with self._lock:
            self._mode = value

    def _get_gpu_details(
        self, refresh: bool = True
    ) -> tuple[Optional[str], Optional[str], Optional[float], Optional[int], Optional[int]]:
        now = time.monotonic()
        with self._lock:
            if not refresh:
                if self._cached_gpu is not None:
                    return self._cached_gpu
                disp_only = _win32_display_gpu_name()
                return (disp_only, _infer_gpu_vendor(disp_only), None, None, None) if disp_only else (None, None, None, None, None)
            if self._cached_gpu is not None and (now - self._last_gpu_ts) < self._gpu_cache_ttl:
                return self._cached_gpu

        nv = _query_nvidia_smi()
        if nv is not None:
            name, util, v_free, v_tot = nv
            res: tuple[Optional[str], Optional[str], Optional[float], Optional[int], Optional[int]] = (
                name,
                "NVIDIA",
                util,
                v_tot,
                v_free,
            )
        else:
            disp_name = _win32_display_gpu_name()
            if disp_name:
                res = (disp_name, _infer_gpu_vendor(disp_name), None, None, None)
            elif platform.system() == "Darwin":
                res = ("Apple Metal GPU", "Apple", None, None, None)
            else:
                res = (None, None, None, None, None)

        with self._lock:
            self._cached_gpu = res
            self._last_gpu_ts = time.monotonic()
        return res

    def snapshot(self, refresh_gpu: bool = True) -> HardwareProfile:
        """Capture a live hardware capacity snapshot."""
        cpus = max(1, os.cpu_count() or 2)
        busy = self._sampler.sample_busy_pct()
        ram_tot, ram_avail = get_memory_mb()
        gpu_name, gpu_vendor, gpu_busy, vram_tot, vram_free = self._get_gpu_details(refresh=refresh_gpu)
        return HardwareProfile(
            cpu_count=cpus,
            cpu_busy_pct=busy,
            cpu_available_pct=round(max(0.0, 100.0 - busy), 1),
            ram_total_mb=ram_tot,
            ram_avail_mb=ram_avail,
            gpu_name=gpu_name,
            gpu_vendor=gpu_vendor,
            gpu_busy_pct=gpu_busy,
            gpu_vram_total_mb=vram_tot,
            gpu_vram_free_mb=vram_free,
            gpu_hw_decode_ready=gpu_name is not None,
        )

    def plan_allocation(
        self,
        workload: str = "exiftool",
        total_items: int = 100,
        refresh_gpu: bool = False,
    ) -> AllocationDecision:
        """Compute an adaptive concurrency allocation for `workload` and `total_items`."""
        snap = self.snapshot(refresh_gpu=refresh_gpu)
        return compute_adaptive_workers(snap, workload=workload, total_items=total_items, mode=self.mode)
