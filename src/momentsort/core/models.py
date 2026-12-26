"""Core data models for MomentSort."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum
from pathlib import Path
from typing import Optional


class OperationMode(str, Enum):
    COPY = "copy"
    MOVE = "move"


class ConflictPolicy(str, Enum):
    DECISION_QUEUE = "decision_queue"
    OVERWRITE = "overwrite"
    SKIP = "skip"
    RENAME = "rename"


class ExactMatchPolicy(str, Enum):
    MATCH_FOLDER_MODE = "match_folder_mode"
    AUTO_SKIP = "auto_skip"
    FOLLOW_CONFLICT_POLICY = "follow_conflict_policy"
    OVERWRITE = "overwrite"
    DELETE_SOURCE_DUPLICATE = "delete_source_duplicate"


class ConflictDecision(str, Enum):
    KEEP_INCOMING = "overwrite"
    KEEP_EXISTING = "skip"
    KEEP_BOTH = "rename"


class DateTier(str, Enum):
    CAMERA_TAKEN = "tier_camera"
    DATE_CREATED = "tier_created"
    FILENAME = "tier_filename"
    FILE_MODIFIED = "tier_modified"
    NO_DATE = "tier_none"


@dataclass
class DateTierSummary:
    """Mutually exclusive best-available date tier bucket across scanned files."""

    tier: DateTier
    display_name: str
    description: str
    file_count: int = 0
    gps_matched_count: int = 0
    enabled: bool = True


@dataclass
class DateTagEntry:
    """Legacy/custom tag entry kept compatible for direct tag priority overrides."""

    tag_key: str
    display_name: str
    file_count: int = 0
    enabled: bool = True

    def label_with_count(self, total_files: int) -> str:
        if self.tag_key == "__FILENAME__":
            return f"{self.display_name}  ({self.file_count}/{total_files} matched)"
        return f"{self.display_name}  ({self.file_count}/{total_files} files)"


@dataclass
class ScannedFile:
    """Metadata and path info for a single scanned input file."""

    path: Path
    relative_path: Path
    extension: str
    size_bytes: int
    mtime: datetime
    metadata_dates: dict[str, datetime] = field(default_factory=dict)
    filename_date: Optional[datetime] = None
    gps_date: Optional[date] = None
    best_tier: DateTier = DateTier.NO_DATE
    best_date: Optional[datetime] = None
    best_source: str = "No Date Found"
    gps_matches_best: bool = False
    sha256: str = ""
    source_root: Optional[Path] = None


@dataclass
class ScanResult:
    """Complete result of scanning one or more input folders."""

    input_dir: Path
    total_files_seen: int
    ignored_files: list[Path]
    extension_counts: dict[str, int]
    discovered_tags: list[DateTagEntry]
    tier_summaries: list[DateTierSummary]
    files: list[ScannedFile]
    exiftool_available: bool
    exiftool_version: Optional[str] = None
    exiftool_path: Optional[str] = None
    scan_duration_sec: float = 0.0
    workers_used: int = 1
    worker_peak: int = 1
    cpu_count: int = 1
    hardware_summary: str = ""
    input_dirs: list[Path] = field(default_factory=list)
    stopped: bool = False


@dataclass
class ConflictItem:
    """A same-name collision requiring inspection or policy resolution."""

    source_file: ScannedFile
    dest_path: Path
    same_sha256: bool
    source_sha256: str
    dest_sha256: str
    source_size: int
    dest_size: int
    source_mtime: datetime
    dest_mtime: datetime
    resolved_date: Optional[datetime]
    date_source: str
    decision: Optional[ConflictDecision] = None


@dataclass
class SortPlanItem:
    """Planned operation for a single file."""

    source_file: ScannedFile
    target_dir: Path
    dest_path: Path
    action: str  # copy | move | overwrite | rename | skip_identical | skip_conflict | conflict_pending
    resolved_date: Optional[datetime]
    date_source: str
    conflict: Optional[ConflictItem] = None
    included: bool = True


@dataclass
class SortConfig:
    """User-configurable parameters for scanning and sorting."""

    input_dir: Path
    output_dir: Path
    recursive: bool = True
    operation_mode: OperationMode = OperationMode.COPY
    folder_template: str = "{YYYY}/{MM}-{MMMM}"
    unknown_folder: str = "Unknown_Date"
    included_extensions: list[str] = field(default_factory=list)
    ignore_patterns: list[str] = field(default_factory=list)
    enabled_tiers: set[DateTier] = field(
        default_factory=lambda: {
            DateTier.CAMERA_TAKEN,
            DateTier.DATE_CREATED,
            DateTier.FILENAME,
            DateTier.FILE_MODIFIED,
            DateTier.NO_DATE,
        }
    )
    tag_priority: list[DateTagEntry] = field(default_factory=list)
    conflict_policy: ConflictPolicy = ConflictPolicy.DECISION_QUEUE
    exact_match_policy: ExactMatchPolicy = ExactMatchPolicy.AUTO_SKIP
    date_from: Optional[date] = None
    date_to: Optional[date] = None
    include_undated: bool = True
    dry_run: bool = False
    preserve_timestamps: bool = True
    input_dirs: list[Path] = field(default_factory=list)
    input_modes: dict[str, OperationMode] = field(default_factory=dict)

    @property
    def effective_input_dirs(self) -> list[Path]:
        raw = self.input_dirs if self.input_dirs else [self.input_dir]
        out: list[Path] = []
        seen: set[str] = set()
        for d in raw:
            key = str(d)
            if key and key not in seen:
                seen.add(key)
                out.append(d)
        return out

    def mode_for_root(self, source_root: Optional[Path]) -> OperationMode:
        """Return Copy vs Move mode configured for `source_root`, falling back to `operation_mode`."""
        if not self.input_modes or source_root is None:
            return self.operation_mode
        import os

        for raw_key in (
            os.path.normcase(os.path.abspath(str(source_root))),
            str(source_root),
        ):
            if raw_key in self.input_modes:
                return self.input_modes[raw_key]
        return self.operation_mode


@dataclass
class ExecutionSummary:
    """Final execution summary after running a sort plan."""

    copied: int = 0
    moved: int = 0
    overwritten: int = 0
    renamed: int = 0
    skipped_identical: int = 0
    skipped_conflict: int = 0
    deleted_duplicates: int = 0
    stopped: bool = False
    remaining: int = 0
    errors: list[str] = field(default_factory=list)
    manifest_path: Optional[Path] = None
