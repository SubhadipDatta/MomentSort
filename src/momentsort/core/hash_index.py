"""Persistent timestamped SHA-256 & edge-fingerprint index stored under `.momentsort_logs/`."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional


@dataclass
class HashEntry:
    size: int
    mtime_ns: int
    sha256: str = ""
    edge_hex: str = ""


@dataclass
class HashIndex:
    """In-memory view of cached file hashes keyed by normalized root folder + relative POSIX path."""

    roots: dict[str, dict[str, HashEntry]] = field(default_factory=dict)
    dirty: bool = False


def _norm_root(root_dir: Path) -> str:
    try:
        return os.path.normcase(str(root_dir.resolve()))
    except OSError:
        return os.path.normcase(os.path.abspath(str(root_dir)))


def _rel_key(root_dir: Path, file_path: Path) -> str:
    try:
        return file_path.resolve().relative_to(root_dir.resolve()).as_posix()
    except Exception:
        try:
            return os.path.relpath(str(file_path), str(root_dir)).replace("\\", "/")
        except Exception:
            return file_path.name


def load_latest_hash_index(output_dir: Path) -> HashIndex:
    """Load the newest valid `momentsort_index_*.json` from `<output_dir>/.momentsort_logs`."""
    logs_dir = output_dir / ".momentsort_logs"
    idx = HashIndex()
    if not logs_dir.is_dir():
        return idx

    candidates = sorted(logs_dir.glob("momentsort_index_*.json"), reverse=True)
    for snap in candidates:
        try:
            raw = json.loads(snap.read_text(encoding="utf-8"))
            raw_roots = raw.get("roots", {})
            if not isinstance(raw_roots, dict):
                continue
            for root_k, entries in raw_roots.items():
                if not isinstance(entries, dict):
                    continue
                bucket: dict[str, HashEntry] = {}
                for rel_k, vals in entries.items():
                    if not isinstance(vals, dict):
                        continue
                    bucket[str(rel_k)] = HashEntry(
                        size=int(vals.get("size", -1)),
                        mtime_ns=int(vals.get("mtime_ns", -1)),
                        sha256=str(vals.get("sha256", "")),
                        edge_hex=str(vals.get("edge_hex", "")),
                    )
                idx.roots[str(root_k)] = bucket
            return idx
        except Exception:
            continue
    return idx


def lookup_cached_hashes(
    index: HashIndex,
    root_dir: Path,
    file_path: Path,
) -> tuple[Optional[bytes], Optional[str]]:
    """Return `(edge_bytes, sha256)` only if disk `size` and `mtime_ns` match the cached entry."""
    root_k = _norm_root(root_dir)
    bucket = index.roots.get(root_k)
    if not bucket:
        return None, None
    rel_k = _rel_key(root_dir, file_path)
    entry = bucket.get(rel_k)
    if entry is None:
        return None, None

    try:
        st = file_path.stat()
    except OSError:
        return None, None

    if st.st_size != entry.size or st.st_mtime_ns != entry.mtime_ns:
        return None, None

    edge_val = bytes.fromhex(entry.edge_hex) if entry.edge_hex else None
    sha_val = entry.sha256 or None
    return edge_val, sha_val


def update_hash_entry(
    index: HashIndex,
    root_dir: Path,
    file_path: Path,
    size: Optional[int] = None,
    mtime_ns: Optional[int] = None,
    edge_bytes: Optional[bytes] = None,
    sha256: Optional[str] = None,
) -> None:
    """Merge a newly computed or verified hash/edge entry into `index`."""
    if size is None or mtime_ns is None:
        try:
            st = file_path.stat()
            size = st.st_size
            mtime_ns = st.st_mtime_ns
        except OSError:
            return

    root_k = _norm_root(root_dir)
    rel_k = _rel_key(root_dir, file_path)
    bucket = index.roots.setdefault(root_k, {})
    existing = bucket.get(rel_k)
    edge_hex = edge_bytes.hex() if edge_bytes is not None else (
        existing.edge_hex if existing and existing.size == size and existing.mtime_ns == mtime_ns else ""
    )
    sha_str = sha256 if sha256 is not None else (
        existing.sha256 if existing and existing.size == size and existing.mtime_ns == mtime_ns else ""
    )

    new_entry = HashEntry(size=size, mtime_ns=mtime_ns, sha256=sha_str, edge_hex=edge_hex)
    if existing != new_entry:
        bucket[rel_k] = new_entry
        index.dirty = True


def save_timestamped_hash_index(
    output_dir: Path,
    index: HashIndex,
    keep_latest: int = 8,
) -> Optional[Path]:
    """Persist merged SHA-256 index under `<output_dir>/.momentsort_logs/` with timestamp."""
    if not index.dirty or not index.roots:
        return None

    logs_dir = output_dir / ".momentsort_logs"
    try:
        logs_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        target = logs_dir / f"momentsort_index_{stamp}.json"
        tmp = logs_dir / f".momentsort_index_{stamp}.tmp"
        payload = {
            "version": 1,
            "updated_at": datetime.now().isoformat(),
            "roots": {
                rk: {
                    rel: {
                        "size": ent.size,
                        "mtime_ns": ent.mtime_ns,
                        "sha256": ent.sha256,
                        **({"edge_hex": ent.edge_hex} if ent.edge_hex else {}),
                    }
                    for rel, ent in bucket.items()
                    if ent.sha256 or ent.edge_hex
                }
                for rk, bucket in index.roots.items()
            },
        }
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp, target)
        index.dirty = False

        # Prune older index snapshots so log folder stays compact
        snapshots = sorted(logs_dir.glob("momentsort_index_*.json"), reverse=True)
        for stale in snapshots[keep_latest:]:
            try:
                stale.unlink()
            except OSError:
                pass
        return target
    except OSError:
        return None
