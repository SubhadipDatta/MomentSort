"""Tests for adaptive >=70% multi-CPU scaling, parallel metadata scan, and SHA-256 planning."""

from datetime import datetime
from pathlib import Path

from PIL import Image

from momentsort.core.date_parser import FILENAME_TAG_KEY
from momentsort.core.executor import ExecutionController, apply_conflict_decisions, execute_sort_plan
from momentsort.core.models import (
    ConflictDecision,
    ConflictPolicy,
    ExactMatchPolicy,
    SortConfig,
)
from momentsort.core.planner import build_sort_plan
from momentsort.core.resource_manager import (
    AdaptiveResourceManager,
    HardwareProfile,
    PerformanceMode,
    StorageKind,
    classify_storage,
    compute_adaptive_workers,
    plan_transfer_strategy,
)
from momentsort.core.scanner import scan_input_folder


def test_adaptive_workers_guarantees_seventy_percent_when_idle():
    idle_20 = HardwareProfile(
        cpu_count=20,
        cpu_busy_pct=12.0,
        cpu_available_pct=88.0,
        ram_total_mb=32768,
        ram_avail_mb=16384,
        gpu_name="NVIDIA RTX A1000 Laptop GPU",
        gpu_vendor="NVIDIA",
        gpu_busy_pct=0.0,
        gpu_vram_total_mb=4096,
        gpu_vram_free_mb=3900,
        gpu_hw_decode_ready=True,
    )
    alloc = compute_adaptive_workers(idle_20, workload="exiftool", total_items=500, mode=PerformanceMode.AUTO_TURBO)
    assert alloc.workers >= 14  # >= 70% of 20 CPUs
    assert alloc.target_pct >= 70.0
    assert alloc.workers <= 19  # Leaves headroom for desktop UI

    # Verify 4-core & 8-core edge cases
    idle_8 = HardwareProfile(8, 10.0, 90.0, 16384, 8192)
    assert compute_adaptive_workers(idle_8, "exiftool", 200).workers >= 6
    idle_4 = HardwareProfile(4, 10.0, 90.0, 8192, 4096)
    assert compute_adaptive_workers(idle_4, "exiftool", 200).workers >= 3


def test_adaptive_workers_scales_down_under_cpu_gpu_and_ram_pressure():
    heavy_cpu = HardwareProfile(
        cpu_count=20,
        cpu_busy_pct=70.0,
        cpu_available_pct=30.0,
        ram_total_mb=32768,
        ram_avail_mb=12000,
        gpu_busy_pct=10.0,
    )
    idle_20 = HardwareProfile(
        cpu_count=20,
        cpu_busy_pct=10.0,
        cpu_available_pct=90.0,
        ram_total_mb=32768,
        ram_avail_mb=12000,
        gpu_busy_pct=10.0,
    )
    alloc_busy = compute_adaptive_workers(heavy_cpu, "exiftool", 500)
    alloc_idle = compute_adaptive_workers(idle_20, "exiftool", 500)
    assert 2 <= alloc_busy.workers < alloc_idle.workers

    # Heavy GPU thermal pressure also moderates worker burst
    heavy_gpu = HardwareProfile(
        cpu_count=20,
        cpu_busy_pct=20.0,
        cpu_available_pct=80.0,
        ram_total_mb=32768,
        ram_avail_mb=12000,
        gpu_busy_pct=92.0,
    )
    light_gpu = HardwareProfile(
        cpu_count=20,
        cpu_busy_pct=20.0,
        cpu_available_pct=80.0,
        ram_total_mb=32768,
        ram_avail_mb=12000,
        gpu_busy_pct=5.0,
    )
    assert compute_adaptive_workers(heavy_gpu, "exiftool", 500).workers <= compute_adaptive_workers(light_gpu, "exiftool", 500).workers

    # Tight free RAM protects ExifTool Perl processes against OOM
    low_ram = HardwareProfile(20, 10.0, 90.0, 4096, 700)
    assert compute_adaptive_workers(low_ram, "exiftool", 500).workers <= 3

    # Balanced and Full Boost respect configured modes
    assert (
        compute_adaptive_workers(idle_20, "exiftool", 500, PerformanceMode.BALANCED).workers
        < compute_adaptive_workers(idle_20, "exiftool", 500, PerformanceMode.FULL_BOOST).workers
    )


def test_parallel_nested_scan_and_parallel_plan(tmp_path: Path):
    in_dir = tmp_path / "in"
    out_dir = tmp_path / "out"
    (in_dir / "TripA").mkdir(parents=True)
    (in_dir / "TripB" / "Day2").mkdir(parents=True)
    (out_dir / "2025" / "07-July").mkdir(parents=True)

    sample = tmp_path / "_template.jpg"
    img = Image.new("RGB", (24, 24), (20, 110, 80))
    exif = img.getexif()
    exif[36867] = "2025:07:10 14:20:00"
    img.save(sample, exif=exif)
    raw = sample.read_bytes()

    # Create 60 nested JPEGs to trigger parallel scandir + multi-ExifTool pool
    for idx in range(60):
        parent = (in_dir / "TripA") if idx % 2 == 0 else (in_dir / "TripB" / "Day2")
        (parent / f"DSC_{idx:04d}.jpg").write_bytes(raw)

    # Pre-populate 1 identical and 1 modified collision in Output
    (out_dir / "2025" / "07-July" / "DSC_0000.jpg").write_bytes(raw)
    (out_dir / "2025" / "07-July" / "DSC_0001.jpg").write_bytes(b"different-existing-bytes")

    mgr = AdaptiveResourceManager(mode=PerformanceMode.AUTO_TURBO)
    res = scan_input_folder(in_dir, out_dir, resource_manager=mgr)

    assert len(res.files) == 60
    assert res.cpu_count >= 1
    if res.cpu_count >= 4 and res.exiftool_available:
        assert res.worker_peak >= 2
    assert all(f.best_date == datetime(2025, 7, 10, 14, 20, 0) for f in res.files)

    cfg = SortConfig(
        input_dir=in_dir,
        output_dir=out_dir,
        included_extensions=["jpg"],
        conflict_policy=ConflictPolicy.DECISION_QUEUE,
        exact_match_policy=ExactMatchPolicy.AUTO_SKIP,
    )
    plan = build_sort_plan(res.files, cfg, resource_manager=mgr)
    actions = {item.source_file.path.name: item for item in plan}
    assert len(plan) == 60
    assert actions["DSC_0000.jpg"].action == "skip_identical"
    assert actions["DSC_0001.jpg"].action == "conflict_pending"
    assert actions["DSC_0001.jpg"].conflict is not None
    actions["DSC_0001.jpg"].conflict.decision = ConflictDecision.KEEP_BOTH


def test_input_subfolder_duplicate_overwrite_chain_is_deterministic(tmp_path: Path):
    in_dir = tmp_path / "in"
    out_dir = tmp_path / "out"
    (in_dir / "SubA").mkdir(parents=True)
    (in_dir / "SubB").mkdir(parents=True)
    (in_dir / "SubC").mkdir(parents=True)
    out_dir.mkdir()

    # Two identical files + one modified file with the same name across input subfolders
    p_a = in_dir / "SubA" / "IMG_20250710_120000.jpg"
    p_b = in_dir / "SubB" / "IMG_20250710_120000.jpg"
    p_c = in_dir / "SubC" / "IMG_20250710_120000.jpg"
    p_a.write_bytes(b"version-a")
    p_b.write_bytes(b"version-a")  # identical to SubA -> auto_skip
    p_c.write_bytes(b"version-c-winner")  # different -> conflict_pending

    mgr = AdaptiveResourceManager(mode=PerformanceMode.AUTO_TURBO)
    res = scan_input_folder(in_dir, out_dir, resource_manager=mgr)
    cfg = SortConfig(
        input_dir=in_dir,
        output_dir=out_dir,
        included_extensions=["jpg"],
        conflict_policy=ConflictPolicy.DECISION_QUEUE,
        exact_match_policy=ExactMatchPolicy.AUTO_SKIP,
    )
    plan = build_sort_plan(res.files, cfg, resource_manager=mgr)
    actions = [it.action for it in plan]
    assert actions.count("copy") == 1
    assert actions.count("skip_identical") == 1
    assert actions.count("conflict_pending") == 1

    # Choose Overwrite for SubC; verify ordered execution guarantees SubC bytes win
    pending_item = next(it for it in plan if it.action == "conflict_pending")
    assert pending_item.conflict is not None
    pending_item.conflict.decision = ConflictDecision.KEEP_INCOMING
    apply_conflict_decisions(plan)

    summary = execute_sort_plan(plan, cfg, resource_manager=mgr)
    assert summary.copied == 1
    assert summary.overwritten == 1
    assert summary.skipped_identical == 1
    dest = out_dir / "2025" / "07-July" / "IMG_20250710_120000.jpg"
    assert dest.read_bytes() == b"version-c-winner"


def test_no_empty_folders_and_pause_stop_resume(tmp_path: Path):
    in_dir = tmp_path / "in"
    out_dir = tmp_path / "out"
    in_dir.mkdir()
    out_dir.mkdir()

    for idx, month_num in enumerate(("06", "07", "08"), start=1):
        (in_dir / f"IMG_2025{month_num}15_12000{idx}.jpg").write_bytes(f"data-{idx}".encode())

    mgr = AdaptiveResourceManager(mode=PerformanceMode.AUTO_TURBO)
    res = scan_input_folder(in_dir, out_dir, resource_manager=mgr)
    cfg = SortConfig(input_dir=in_dir, output_dir=out_dir, included_extensions=["jpg"])
    plan = build_sort_plan(res.files, cfg, resource_manager=mgr)

    # Stop immediately after the first item completes: remaining months must NOT leave empty folders!
    ctrl = ExecutionController()

    def _on_prog(done: int, _total: int, _msg: str) -> None:
        if done >= 1:
            ctrl.stop()

    summary = execute_sort_plan(
        plan, cfg, progress_cb=_on_prog, max_workers=1, controller=ctrl
    )
    assert summary.stopped is True
    assert 1 <= summary.copied <= 2
    assert summary.remaining == 3 - summary.copied

    empty_dirs = [p for p in out_dir.rglob("*") if p.is_dir() and not any(p.iterdir())]
    assert empty_dirs == []

    # Re-planning & running remaining files skips already-copied files and finishes cleanly
    plan2 = build_sort_plan(res.files, cfg, resource_manager=mgr)
    summary2 = execute_sort_plan(plan2, cfg, resource_manager=mgr)
    assert summary2.stopped is False
    assert summary2.skipped_identical == summary.copied
    assert summary2.copied == 3 - summary.copied

    # Test DELETE_SOURCE_DUPLICATE cleanup option removes identical Input file once verified at dst
    cfg_dedupe = SortConfig(
        input_dir=in_dir,
        output_dir=out_dir,
        included_extensions=["jpg"],
        exact_match_policy=ExactMatchPolicy.DELETE_SOURCE_DUPLICATE,
    )
    plan3 = build_sort_plan(res.files, cfg_dedupe, resource_manager=mgr)
    assert all(it.action == "delete_duplicate" for it in plan3)
    summary3 = execute_sort_plan(plan3, cfg_dedupe, resource_manager=mgr)
    assert summary3.deleted_duplicates == 3
    assert all(not f.path.exists() for f in res.files)
    assert len(list(out_dir.rglob("*.jpg"))) == 3


def test_storage_aware_transfer_strategy_and_usb_mtp_throttling(tmp_path: Path):
    # Verify local path classification returns a valid profile
    prof = classify_storage(tmp_path)
    assert prof.ideal_workers >= 1

    # Verify USB->USB and Phone/MTP throttling decisions cleanly
    usb_a = tmp_path / "usb_a"
    usb_b = tmp_path / "usb_b"
    usb_a.mkdir()
    usb_b.mkdir()
    same_move = plan_transfer_strategy(usb_a, usb_b, is_move=True, cpu_workers=14)
    assert same_move.same_volume is True
    assert same_move.max_workers >= 4

    mtp_prof = classify_storage(Path("mtp://MyPhone/DCIM"))
    assert mtp_prof.kind == StorageKind.PHONE_OR_NETWORK
    assert mtp_prof.ideal_workers == 1
    assert mtp_prof.buffer_bytes == 512 * 1024


def test_persistent_hash_index_merge_invalidation_and_plan_cancel(tmp_path: Path):
    from momentsort.core.hash_index import load_latest_hash_index, lookup_cached_hashes

    in_dir = tmp_path / "in"
    out_dir = tmp_path / "out"
    (in_dir / "A").mkdir(parents=True)
    (in_dir / "B").mkdir(parents=True)
    (out_dir / "2025" / "July").mkdir(parents=True)

    f1 = in_dir / "A" / "IMG_20250715_120000.jpg"
    f2 = in_dir / "B" / "IMG_20250715_120000.jpg"
    f1.write_bytes(b"same-content-bytes-123")
    f2.write_bytes(b"same-content-bytes-123")

    mgr = AdaptiveResourceManager(mode=PerformanceMode.AUTO_TURBO)
    res1 = scan_input_folder(in_dir, out_dir, resource_manager=mgr)
    cfg = SortConfig(input_dir=in_dir, output_dir=out_dir, included_extensions=["jpg"])
    plan1 = build_sort_plan(res1.files, cfg, resource_manager=mgr)
    assert len(plan1) == 2

    # Persistent timestamped index should now exist under output/.momentsort_logs
    idx_files = list((out_dir / ".momentsort_logs").glob("momentsort_index_*.json"))
    assert len(idx_files) == 1

    loaded_idx = load_latest_hash_index(out_dir)
    _edge, cached_sha = lookup_cached_hashes(loaded_idx, in_dir, f1)
    assert cached_sha is not None and len(cached_sha) == 64

    # Rescanning attaches cached SHA-256 on f1 immediately
    res2 = scan_input_folder(in_dir, out_dir, resource_manager=mgr)
    f1_rescan = next(sf for sf in res2.files if sf.path == f1)
    assert f1_rescan.sha256 == cached_sha

    # Modify f2 outside the software -> stale cache MUST invalidate and recompute!
    f2.write_bytes(b"modified-external-bytes-99999")
    res3 = scan_input_folder(in_dir, out_dir, resource_manager=mgr)
    plan3 = build_sort_plan(res3.files, cfg, resource_manager=mgr)
    actions3 = {it.source_file.path: it.action for it in plan3}
    assert actions3[f2] == "conflict_pending"


def test_multi_input_directories_dedupe_and_cached_output_check(tmp_path: Path):
    in1 = tmp_path / "phone_dcim"
    in2 = tmp_path / "camera_card"
    nested = in1 / "trip_day1"
    out_dir = tmp_path / "sorted_archive"
    nested.mkdir(parents=True)
    (in2 / "raw").mkdir(parents=True)
    out_dir.mkdir()

    # Shared identical bytes between in1 (A.jpg), in2 (Copy_Of_A.jpg under different name!), and Output
    shared_bytes = b"UNIQUE-CAMERA-PAYLOAD-001" * 20
    a1 = nested / "IMG_20240610_101500.jpg"
    a1.write_bytes(shared_bytes)

    a2_diff_name = in2 / "raw" / "BACKUP_20240610_101500.jpg"
    a2_diff_name.write_bytes(shared_bytes)

    # Same filename across in1 & in2 with DIFFERENT content -> conflict!
    c1 = in1 / "IMG_20240612_090000.jpg"
    c2 = in2 / "IMG_20240612_090000.jpg"
    c1.write_bytes(b"FIRST-SHOOT-BYTES-AAA")
    c2.write_bytes(b"SECOND-SHOOT-BYTES-BBBB")

    mgr = AdaptiveResourceManager(mode=PerformanceMode.AUTO_TURBO)
    # Include overlapping nested dir inside input list — scanner should deduplicate cleanly
    scan = scan_input_folder([in1, nested, in2], output_dir=out_dir, recursive=True, resource_manager=mgr)
    assert len(scan.input_dirs) == 2
    assert len(scan.files) == 4

    cfg = SortConfig(
        input_dir=in1,
        input_dirs=[in1, in2],
        output_dir=out_dir,
        included_extensions=["jpg"],
    )
    plan1 = build_sort_plan(scan.files, cfg, resource_manager=mgr)
    by_src = {it.source_file.path: it for it in plan1}
    assert by_src[a1].action == "copy"
    # Even under a different filename in a 2nd input folder, identical SHA-256 auto-skips!
    assert by_src[a2_diff_name].action == "skip_identical"
    assert by_src[c1].action == "copy"
    assert by_src[c2].action == "conflict_pending"

    # Execute first batch (skips c2 conflict), persisting Output SHA-256 cache metadata
    by_src[c2].included = False
    summary = execute_sort_plan(plan1, cfg, resource_manager=mgr)
    assert summary.copied == 2
    assert summary.skipped_identical == 1

    # Re-run with cached previous metadata in Output/.momentsort_logs -> a1 now matches Output cache too!
    scan2 = scan_input_folder([in1, in2], output_dir=out_dir, recursive=True, resource_manager=mgr)
    plan2 = build_sort_plan(scan2.files, cfg, resource_manager=mgr)
    by_src2 = {it.source_file.path: it for it in plan2}
    assert by_src2[a1].action == "skip_identical"
    assert by_src2[a2_diff_name].action == "skip_identical"
    assert by_src2[c1].action == "skip_identical"
    assert by_src2[c2].action == "conflict_pending"

    # Cancellation via ExecutionController during Preview Build returns cleanly
    ctrl = ExecutionController()
    ctrl.stop()
    cancelled_plan = build_sort_plan(scan2.files, cfg, resource_manager=mgr, controller=ctrl)
    assert cancelled_plan == []

    # Mixed Copy (in1) + Move (in2) per folder AND Scan Stop controller
    ctrl_scan = ExecutionController()
    ctrl_scan.stop()
    stopped_scan = scan_input_folder([in1, in2], output_dir=out_dir, controller=ctrl_scan, resource_manager=mgr)
    assert stopped_scan.stopped is True

    in_keep = tmp_path / "src_copy"
    in_move = tmp_path / "src_move"
    out_mixed = tmp_path / "out_mixed"
    in_keep.mkdir()
    in_move.mkdir()
    out_mixed.mkdir()
    keep_file = in_keep / "IMG_20250801_100000.jpg"
    move_file = in_move / "IMG_20250802_110000.jpg"
    keep_file.write_bytes(b"KEEP-SOURCE-BYTES")
    move_file.write_bytes(b"MOVE-SOURCE-BYTES")

    import os

    from momentsort.core.models import OperationMode

    scan_mix = scan_input_folder([in_keep, in_move], output_dir=out_mixed, resource_manager=mgr)
    cfg_mix = SortConfig(
        input_dir=in_keep,
        input_dirs=[in_keep, in_move],
        input_modes={
            os.path.normcase(os.path.abspath(str(in_keep))): OperationMode.COPY,
            os.path.normcase(os.path.abspath(str(in_move))): OperationMode.MOVE,
        },
        output_dir=out_mixed,
        included_extensions=["jpg"],
    )
    plan_mix = build_sort_plan(scan_mix.files, cfg_mix, resource_manager=mgr)
    act_mix = {it.source_file.path: it.action for it in plan_mix}
    assert act_mix[keep_file] == "copy"
    assert act_mix[move_file] == "move"

    sum_mix = execute_sort_plan(plan_mix, cfg_mix, resource_manager=mgr)
    assert sum_mix.copied == 1
    assert sum_mix.moved == 1
    assert keep_file.exists() is True
    assert move_file.exists() is False


def test_compact_edge_digest_and_legacy_oversized_index_rescue(tmp_path: Path, monkeypatch):
    import os

    from momentsort.core import planner
    from momentsort.core.hash_index import _stream_rescue_legacy_json, load_latest_hash_index, lookup_cached_hashes

    in_dir = tmp_path / "in"
    out_dir = tmp_path / "out"
    logs_dir = out_dir / ".momentsort_logs"
    in_dir.mkdir()
    logs_dir.mkdir(parents=True)

    # Create two large-enough same-size files with DIFFERENT head bytes under default DECISION_QUEUE
    a = in_dir / "IMG_20250901_100000.jpg"
    b = in_dir / "IMG_20250901_100001.jpg"
    a.write_bytes(b"A" * 200000)
    b.write_bytes(b"B" * 200000)
    assert len(planner.quick_edge_fingerprint(a)) == 32

    sha_calls = 0
    orig_sha = planner.compute_sha256

    def _counting_sha(p: Path, chunk_size: int = 8 * 1024 * 1024) -> str:
        nonlocal sha_calls
        sha_calls += 1
        return orig_sha(p, chunk_size=chunk_size)

    monkeypatch.setattr(planner, "compute_sha256", _counting_sha)
    mgr = AdaptiveResourceManager(mode=PerformanceMode.AUTO_TURBO)
    res = scan_input_folder(in_dir, out_dir, resource_manager=mgr)
    cfg = SortConfig(input_dir=in_dir, output_dir=out_dir, included_extensions=["jpg"])
    plan = planner.build_sort_plan(res.files, cfg, resource_manager=mgr)
    assert len(plan) == 2
    assert sha_calls == 0  # Distinct edge digests skipped full SHA-256 cleanly!

    idx_files = list(logs_dir.glob("momentsort_index_*.json"))
    assert len(idx_files) == 1
    assert idx_files[0].stat().st_size < 4096

    # Verify legacy indented index streaming rescues sha256 while dropping bloated edge_hex blobs
    idx_files[0].unlink()
    legacy = logs_dir / "momentsort_index_20261226_175045.json"
    st_a = a.stat()
    fake_sha = "f" * 64
    norm_in = os.path.normcase(os.path.abspath(str(in_dir))).replace("\\", "\\\\")
    legacy.write_text(
        '{\n'
        '  "version": 1,\n'
        '  "roots": {\n'
        f'    "{norm_in}": {{\n'
        f'      "{a.name}": {{\n'
        f'        "size": {st_a.st_size},\n'
        f'        "mtime_ns": {st_a.st_mtime_ns},\n'
        f'        "sha256": "{fake_sha}",\n'
        f'        "edge_hex": "{"ab" * 131072}"\n'
        '      }\n'
        '    }\n'
        '  }\n'
        '}\n',
        encoding="utf-8",
    )
    rescued = _stream_rescue_legacy_json(legacy)
    _edge, got_sha = lookup_cached_hashes(rescued, in_dir, a)
    assert got_sha == fake_sha
    assert _edge is None
    # Also verify load_latest_hash_index rejects >64-char legacy edge_hex blobs cleanly
    loaded = load_latest_hash_index(out_dir)
    e2, s2 = lookup_cached_hashes(loaded, in_dir, a)
    assert e2 is None and s2 == fake_sha

    # Verify rescued output sha256 (with edge_hex="") still detects matching incoming copy
    out_existing = out_dir / "2025" / "September" / "existing_copy.jpg"
    out_existing.parent.mkdir(parents=True, exist_ok=True)
    payload_dup = b"DUP-PAYLOAD-" + b"Z" * 180000
    out_existing.write_bytes(payload_dup)
    in_dup = in_dir / "brand_new_name.jpg"
    in_dup.write_bytes(payload_dup)

    import hashlib

    real_out_sha = hashlib.sha256(payload_dup).hexdigest()
    from momentsort.core.hash_index import save_timestamped_hash_index, update_hash_entry

    idx_only_sha = load_latest_hash_index(out_dir)
    idx_only_sha.roots.clear()
    update_hash_entry(idx_only_sha, out_dir, out_existing, sha256=real_out_sha, edge_bytes=None)
    save_timestamped_hash_index(out_dir, idx_only_sha)
    res_dup = scan_input_folder([in_dir], output_dir=out_dir, resource_manager=mgr)
    plan_dup = planner.build_sort_plan(
        [sf for sf in res_dup.files if sf.path == in_dup], cfg, resource_manager=mgr
    )
    assert len(plan_dup) == 1
    assert plan_dup[0].action == "skip_identical"


def test_match_folder_mode_mixed_copy_move_duplicates(tmp_path: Path):
    import os

    from momentsort.core.models import OperationMode

    copy_dir = tmp_path / "copy_src"
    move_dir = tmp_path / "move_src"
    out_dir = tmp_path / "out"
    copy_dir.mkdir()
    move_dir.mkdir()
    existing = out_dir / "2026" / "06-June" / "existing.jpg"
    existing.parent.mkdir(parents=True, exist_ok=True)

    payload = b"MIXED-DUP-BYTES-" + b"X" * 90000
    existing.write_bytes(payload)

    copy_dup = copy_dir / "IMG_20260615_100001.jpg"
    move_dup = move_dir / "IMG_20260615_100002.jpg"
    copy_unique = copy_dir / "IMG_20260615_100003.jpg"
    move_unique = move_dir / "IMG_20260615_100004.jpg"
    copy_dup.write_bytes(payload)
    move_dup.write_bytes(payload)
    copy_unique.write_bytes(b"COPY-UNIQUE-" + b"1" * 1024)
    move_unique.write_bytes(b"MOVE-UNIQUE-" + b"2" * 1024)

    mgr = AdaptiveResourceManager(mode=PerformanceMode.AUTO_TURBO)
    res = scan_input_folder([copy_dir, move_dir], output_dir=out_dir, resource_manager=mgr)
    cfg = SortConfig(
        input_dir=copy_dir,
        input_dirs=[copy_dir, move_dir],
        input_modes={
            os.path.normcase(os.path.abspath(str(copy_dir))): OperationMode.COPY,
            os.path.normcase(os.path.abspath(str(move_dir))): OperationMode.MOVE,
        },
        output_dir=out_dir,
        included_extensions=["jpg"],
        exact_match_policy=ExactMatchPolicy.MATCH_FOLDER_MODE,
    )
    plan = build_sort_plan(res.files, cfg, resource_manager=mgr)
    by_path = {it.source_file.path: it for it in plan}

    assert by_path[copy_dup].action == "skip_identical"
    assert by_path[move_dup].action == "delete_duplicate"
    assert by_path[copy_unique].action == "copy"
    assert by_path[move_unique].action == "move"

    summary = execute_sort_plan(plan, cfg)
    assert summary.skipped_identical == 1
    assert summary.deleted_duplicates == 1
    assert summary.copied == 1
    assert summary.moved == 1
    assert copy_dup.exists()  # Copy folder keeps its original untouched!
    assert not move_dup.exists()  # Move folder cleans verified duplicate from input!
    assert copy_unique.exists()
    assert not move_unique.exists()
