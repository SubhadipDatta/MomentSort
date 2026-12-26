"""Persistent compact SHA-256 & edge-digest index stored under `<output>/.momentsort_logs/`."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

_COMPACT_HEX_LEN = 64  # SHA-256 hex digest length (never serialize raw 128KB edge blobs)
_MAX_JSON_LOAD_BYTES = 20 * 1024 * 1024  # 20 MB safety guard for legacy bloated snapshots

_RE_ROOT = re.compile(r'^    "(.+)": \{$')
_RE_REL = re.compile(r'^      "(.+)": \{$')
_RE_SIZE = re.compile(r'^        "size": (-?\d+),?$')
_RE_MTIME = re.compile(r'^        "mtime_ns": (-?\d+),?$')
_RE_SHA = re.compile(r'^        "sha256": "([0-9a-fA-F]{64})",?$')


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


def cache_dir_for_output(output_dir: Path) -> Path:
    """Return the persistent cache/log folder inside the Output archive directory."""
    return output_dir / ".momentsort_logs"


def _norm_root(root_dir: Path) -> str:
    return os.path.normcase(os.path.abspath(str(root_dir)))


def _rel_key(root_dir: Path, file_path: Path) -> str:
    try:
        return os.path.relpath(os.path.abspath(str(file_path)), os.path.abspath(str(root_dir))).replace("\\", "/")
    except Exception:
        return file_path.name


def _valid_digest_hex(val: str) -> str:
    s = str(val or "").strip()
    return s if len(s) == _COMPACT_HEX_LEN else ""


def _stream_rescue_legacy_json(snap: Path) -> HashIndex:
    """Stream-parse an oversized legacy index file without loading bloated edge_hex blobs into RAM."""
    idx = HashIndex()
    cur_root = ""
    cur_rel = ""
    sz = -1
    mt = -1
    sha = ""
    in_entry = False

    def _flush_entry() -> None:
        nonlocal cur_rel, sz, mt, sha, in_entry
        if cur_root and cur_rel and sha and sz >= 0 and mt >= 0:
            idx.roots.setdefault(cur_root, {})[cur_rel] = HashEntry(
                size=sz, mtime_ns=mt, sha256=sha, edge_hex=""
            )
        cur_rel = ""
        sz = -1
        mt = -1
        sha = ""
        in_entry = False

    try:
        with snap.open("r", encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                s = line.rstrip("\r\n")
                if in_entry:
                    if s.startswith("        \"edge_hex\""):
                        continue
                    m_sz = _RE_SIZE.match(s)
                    if m_sz:
                        sz = int(m_sz.group(1))
                        continue
                    m_mt = _RE_MTIME.match(s)
                    if m_mt:
                        mt = int(m_mt.group(1))
                        continue
                    m_sh = _RE_SHA.match(s)
                    if m_sh:
                        sha = m_sh.group(1).lower()
                        continue
                    if s.startswith("      }"):
                        _flush_entry()
                        continue
                else:
                    m_rel = _RE_REL.match(s)
                    if m_rel:
                        try:
                            cur_rel = json.loads(f'"{m_rel.group(1)}"')
                        except Exception:
                            cur_rel = m_rel.group(1)
                        in_entry = True
                        sz = -1
                        mt = -1
                        sha = ""
                        continue
                    m_rt = _RE_ROOT.match(s)
                    if m_rt:
                        try:
                            cur_root = json.loads(f'"{m_rt.group(1)}"')
                        except Exception:
                            cur_root = m_rt.group(1)
                        continue
                    if s.startswith("    }"):
                        cur_root = ""
    except OSError:
        return HashIndex()

    idx.dirty = bool(idx.roots)
    return idx


def load_latest_hash_index(output_dir: Path) -> HashIndex:
    """Load the newest valid `momentsort_index_*.json` from `<output_dir>/.momentsort_logs`."""
    logs_dir = cache_dir_for_output(output_dir)
    idx = HashIndex()
    if not logs_dir.is_dir():
        return idx

    # Clean up stale interrupted temp files from prior runs
    for tmp_stale in logs_dir.glob(".momentsort_index_*.tmp"):
        try:
            tmp_stale.unlink()
        except OSError:
            pass

    candidates = sorted(logs_dir.glob("momentsort_index_*.json"), reverse=True)
    for snap in candidates:
        try:
            snap_size = snap.stat().st_size
            if snap_size > _MAX_JSON_LOAD_BYTES:
                rescued = _stream_rescue_legacy_json(snap)
                # Compact immediately and replace bloated legacy snapshot(s) to prevent OOM
                if rescued.roots:
                    save_timestamped_hash_index(output_dir, rescued, keep_latest=4)
                try:
                    snap.unlink()
                except OSError:
                    pass
                return rescued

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
                    sha_clean = _valid_digest_hex(vals.get("sha256", ""))
                    edge_clean = _valid_digest_hex(vals.get("edge_hex", ""))
                    if not sha_clean and not edge_clean:
                        continue
                    bucket[str(rel_k)] = HashEntry(
                        size=int(vals.get("size", -1)),
                        mtime_ns=int(vals.get("mtime_ns", -1)),
                        sha256=sha_clean,
                        edge_hex=edge_clean,
                    )
                if bucket:
                    idx.roots[str(root_k)] = bucket
            return idx
        except Exception:
            continue
    return idx


def lookup_cached_hashes(
    index: HashIndex,
    root_dir: Path,
    file_path: Path,
    stat_info: Optional[tuple[int, int]] = None,
) -> tuple[Optional[bytes], Optional[str]]:
    """Return `(edge_digest_bytes, sha256)` only if disk `size` and `mtime_ns` match the cached entry."""
    root_k = _norm_root(root_dir)
    bucket = index.roots.get(root_k)
    if not bucket:
        return None, None
    rel_k = _rel_key(root_dir, file_path)
    entry = bucket.get(rel_k)
    if entry is None:
        return None, None

    if stat_info is not None:
        sz, mt_ns = stat_info
    else:
        try:
            st = file_path.stat()
            sz, mt_ns = st.st_size, st.st_mtime_ns
        except OSError:
            return None, None

    if sz != entry.size or mt_ns != entry.mtime_ns:
        return None, None

    edge_val = bytes.fromhex(entry.edge_hex) if len(entry.edge_hex) == _COMPACT_HEX_LEN else None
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
    """Merge a newly computed or verified compact hash/edge digest into `index`."""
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
    if edge_bytes is not None:
        edge_hex = _valid_digest_hex(edge_bytes.hex())
    else:
        edge_hex = (
            _valid_digest_hex(existing.edge_hex)
            if existing and existing.size == size and existing.mtime_ns == mtime_ns
            else ""
        )
    sha_str = _valid_digest_hex(sha256) if sha256 is not None else (
        _valid_digest_hex(existing.sha256)
        if existing and existing.size == size and existing.mtime_ns == mtime_ns
        else ""
    )

    if not sha_str and not edge_hex:
        return
    new_entry = HashEntry(size=size, mtime_ns=mtime_ns, sha256=sha_str, edge_hex=edge_hex)
    if existing != new_entry:
        bucket[rel_k] = new_entry
        index.dirty = True


def save_timestamped_hash_index(
    output_dir: Path,
    index: HashIndex,
    keep_latest: int = 4,
) -> Optional[Path]:
    """Persist compact SHA-256 index under `<output_dir>/.momentsort_logs/` with timestamp."""
    if not index.dirty or not index.roots:
        return None

    logs_dir = cache_dir_for_output(output_dir)
    try:
        logs_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        target = logs_dir / f"momentsort_index_{stamp}.json"
        tmp = logs_dir / f".momentsort_index_{stamp}.tmp"
        payload = {
            "version": 2,
            "updated_at": datetime.now().isoformat(),
            "roots": {
                rk: {
                    rel: {
                        "size": ent.size,
                        "mtime_ns": ent.mtime_ns,
                        **({"sha256": ent.sha256} if ent.sha256 else {}),
                        **({"edge_hex": ent.edge_hex} if len(ent.edge_hex) == _COMPACT_HEX_LEN else {}),
                    }
                    for rel, ent in bucket.items()
                    if ent.sha256 or len(ent.edge_hex) == _COMPACT_HEX_LEN
                }
                for rk, bucket in index.roots.items()
                if bucket
            },
        }
        tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, target)
        index.dirty = False

        snapshots = sorted(logs_dir.glob("momentsort_index_*.json"), reverse=True)
        for stale in snapshots[keep_latest:]:
            try:
                stale.unlink()
            except OSError:
                pass
        return target
    except OSError:
        return None
