"""Persistent ExifTool wrapper with pure-Python fallback and GPS date capture."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Callable, Optional

from PIL import Image, UnidentifiedImageError

from momentsort.core.date_parser import parse_metadata_date

# Priority-ordered human-readable names for ExifTool group-qualified tags
TAG_FRIENDLY_NAMES: dict[str, str] = {
    "EXIF:DateTimeOriginal": "Date Taken (Camera EXIF)",
    "ExifIFD:DateTimeOriginal": "Date Taken (Camera EXIF)",
    "EXIF:CreateDate": "Date Created (EXIF)",
    "ExifIFD:CreateDate": "Date Created (EXIF)",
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

    return shutil.which("exiftool")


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
            "-api",
            "QuickTimeUTC=1",
            "-time:all",
            "-DateTimeOriginal",
            "-CreateDate",
            "-ModifyDate",
            "-MediaCreateDate",
            "-CreationDate",
            "-TrackCreateDate",
            "-DateCreated",
            "-DateUTC",
            "-CreationTime",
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


def extract_dates_for_files(
    paths: list[Path],
    exiftool_path: Optional[str] = None,
    chunk_size: int = 120,
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> tuple[dict[Path, dict[str, datetime]], dict[Path, date], bool, Optional[str], Optional[str]]:
    """
    Extract date metadata and GPS dates for all paths.

    Returns (path_to_dates, path_to_gps_date, exiftool_available, exiftool_version, resolved_exe).
    """
    exe = find_exiftool_executable(exiftool_path)
    total = len(paths)
    results: dict[Path, dict[str, datetime]] = {}
    gps_dates: dict[Path, date] = {}

    if exe:
        try:
            with ExifToolSession(exe) as et:
                version = et.get_version()
                for idx in range(0, total, chunk_size):
                    chunk = paths[idx : idx + chunk_size]
                    batch_map, gps_map = et.read_metadata_batch(chunk)
                    for p in chunk:
                        results[p] = batch_map.get(p) or read_dates_python_fallback(p)
                        if p in gps_map:
                            gps_dates[p] = gps_map[p]
                    if progress_cb:
                        progress_cb(min(idx + len(chunk), total), total)
            return results, gps_dates, True, version, exe
        except Exception:
            pass

    for idx, p in enumerate(paths, start=1):
        results[p] = read_dates_python_fallback(p)
        if progress_cb and (idx % 25 == 0 or idx == total):
            progress_cb(idx, total)

    return results, gps_dates, False, None, None
