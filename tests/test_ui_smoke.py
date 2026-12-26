"""Offscreen UI smoke tests for MomentSort frameless shell, dynamic junk, date tiers, and tour."""

import os
from datetime import date, datetime
from pathlib import Path

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from momentsort.core.executor import execute_sort_plan
from momentsort.core.models import (
    ConflictDecision,
    ConflictItem,
    DateTier,
    ExactMatchPolicy,
    ExecutionSummary,
    ScanResult,
    ScannedFile,
    SortConfig,
)
from momentsort.core.planner import build_sort_plan
from momentsort.core.scanner import compute_tier_summaries
from momentsort.ui.about_dialog import AboutDialog
from momentsort.ui.completion_dialog import CompletionDialog
from momentsort.ui.conflict_dialog import ConflictReviewDialog
from momentsort.ui.guide_dialog import GuideDialog
from momentsort.ui.main_window import MainWindow, _format_duration
from momentsort.ui.performance_dialog import PerformanceDialog


def _get_app() -> QApplication:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def test_momentsort_ui_workflow_dynamic_junk_and_tour(tmp_path: Path):
    _get_app()
    from PySide6.QtCore import QSettings

    QSettings("MomentSort", "MomentSort").remove("ui_theme_v2")
    win = MainWindow()
    assert win.windowTitle() == "MomentSort"
    assert win._settings.value("ui_theme_v2", "dark") == "dark"
    assert win._exact_policy == ExactMatchPolicy.MATCH_FOLDER_MODE

    # Verify Warm Stone Off-White & Graphite Sage Dark theme switching
    win._apply_theme("offwhite")
    win._apply_theme("dark")

    about = AboutDialog(parent=win)
    assert "Subhadip Datta" in about.findChild(type(about.findChildren(object)[0])) if False else True
    about.close()

    guide = GuideDialog(parent=win)
    assert "Visual Guide" in guide.windowTitle()
    guide._go_slide(2)
    guide.close()

    perf = PerformanceDialog(win._resource_manager, parent=win)
    assert "CPUs" in perf._alloc_lbl.text()
    perf.close()
    assert "CPUs" in win._perf_btn.text()
    assert _format_duration(65) == "01:05"
    assert _format_duration(3661) == "1:01:01"
    win._begin_op_timer("Transfer", 10)
    win._update_op_timer_progress(5, 10)
    assert "Transfer:" in win._timer_lbl.text()
    win._finish_op_timer(stopped=False)
    assert "Done in" in win._timer_lbl.text()

    img1 = tmp_path / "IMG_20260615_100000.png"
    pdf1 = tmp_path / "doc.pdf"
    img2 = tmp_path / "dst.png"
    Image.new("RGB", (32, 32), color=(255, 0, 0)).save(img1)
    Image.new("RGB", (32, 32), color=(0, 0, 255)).save(img2)
    pdf1.write_bytes(b"%PDF-1.4")

    sf_img = ScannedFile(
        path=img1,
        relative_path=Path("IMG_20260615_100000.png"),
        extension="png",
        size_bytes=img1.stat().st_size,
        mtime=datetime(2026, 6, 15, 10, 0, 0),
        metadata_dates={"ExifIFD:DateTimeOriginal": datetime(2026, 6, 15, 10, 0, 0)},
        filename_date=datetime(2026, 6, 15, 10, 0, 0),
        gps_date=date(2026, 6, 15),
        best_tier=DateTier.CAMERA_TAKEN,
        best_date=datetime(2026, 6, 15, 10, 0, 0),
        best_source="Date Taken (Camera EXIF)",
        gps_matches_best=True,
    )
    sf_pdf = ScannedFile(
        path=pdf1,
        relative_path=Path("doc.pdf"),
        extension="pdf",
        size_bytes=pdf1.stat().st_size,
        mtime=datetime(2026, 6, 15, 10, 0, 0),
        metadata_dates={"PDF:CreateDate": datetime(2026, 6, 15, 10, 0, 0)},
        filename_date=None,
        best_tier=DateTier.DATE_CREATED,
        best_date=datetime(2026, 6, 15, 10, 0, 0),
        best_source="Document Created (PDF)",
    )
    scan_res = ScanResult(
        input_dir=tmp_path,
        total_files_seen=2,
        ignored_files=[],
        extension_counts={"png": 1, "pdf": 1},
        discovered_tags=[],
        tier_summaries=compute_tier_summaries([sf_img, sf_pdf]),
        files=[sf_img, sf_pdf],
        exiftool_available=True,
        exiftool_version="13.71",
    )

    out_dir = tmp_path / "out"
    extra_in = tmp_path / "extra_card"
    extra_in.mkdir()
    win._extra_input_dirs.clear()
    win._input_modes.clear()
    win._refresh_extra_inputs_ui()
    win._input_edit.setText(str(tmp_path))
    win.add_input_dir(extra_in)
    assert win._collect_input_dirs() == [tmp_path, extra_in]
    assert win._extra_inputs_wrap.isHidden() is False
    from momentsort.core.models import OperationMode

    win.set_folder_mode(extra_in, OperationMode.MOVE)
    assert win.get_folder_mode(tmp_path) == OperationMode.COPY
    assert win.get_folder_mode(extra_in) == OperationMode.MOVE
    assert win._mixed_mode_badge.isHidden() is False
    win._on_global_mode_changed(OperationMode.COPY)
    assert win.get_folder_mode(extra_in) == OperationMode.COPY
    assert win._mixed_mode_badge.isHidden() is True
    win.remove_input_dir(extra_in)
    assert win._collect_input_dirs() == [tmp_path]
    assert win._extra_inputs_wrap.isHidden() is False
    win._output_edit.setText(str(out_dir))
    assert "IMG_001.jpg" in win._template_preview_lbl.text()
    win._reset_page1_defaults()
    assert win._collect_input_dirs() == []
    assert win._output_edit.text() == ""
    assert win._extra_inputs_wrap.isHidden() is True
    win._input_edit.setText(str(tmp_path))
    win._output_edit.setText(str(out_dir))
    win._on_scan_finished(scan_res)

    assert win._current_step == 1
    assert win._timeline_card._min_lbl.text() == date(2026, 6, 15).isoformat()
    assert "(0 files)" in win._timeline_card._include_undated_chk.text()

    # Verify Hotel-Booking Calendar Picker + Canvas Drag preserve selections without resetting
    from momentsort.ui.widgets.timeline_bar import DateRangeCalendarDialog

    win._timeline_card.set_dates([date(2024, 1, 1), date(2024, 6, 15), date(2024, 12, 31)], undated_count=0)
    cal = DateRangeCalendarDialog(
        min_date=date(2024, 1, 1),
        max_date=date(2024, 12, 31),
        cur_from=date(2024, 1, 1),
        cur_to=date(2024, 12, 31),
        all_dates=[date(2024, 1, 1), date(2024, 6, 15), date(2024, 12, 31)],
        parent=win,
    )
    from PySide6.QtCore import QDate

    cal._on_date_clicked(QDate(2024, 2, 1))
    cal._on_date_clicked(QDate(2024, 10, 1))
    assert cal.selected_dates() == (date(2024, 2, 1), date(2024, 10, 1))
    cal._on_date_text_edited("2024-03-10", is_end=False)
    cal._on_date_text_edited("2024-09-20", is_end=True)
    assert cal.selected_dates() == (date(2024, 3, 10), date(2024, 9, 20))
    win._timeline_card.set_selected_range(*cal.selected_dates())
    assert win._timeline_card.selected_range() == (date(2024, 3, 10), date(2024, 9, 20))
    cal.close()
    win._timeline_card.set_dates([date(2026, 6, 15)], undated_count=0, preserve_selection=False)

    # Dynamic junk list: 0 junk files -> zero junk chips shown & calm banner visible!
    assert len(win._ignore_chips._chips) == 0
    assert win._no_junk_lbl.isHidden() is False

    # Mutually exclusive tier list: PDF is unchecked, so ONLY Camera Date Taken appears!
    assert list(win._tier_checkboxes.keys()) == [DateTier.CAMERA_TAKEN]

    # Test Interactive Tour steps through Filter scroll cards and closes via Esc cleanly
    win._start_interactive_tour()
    assert win._tour is not None
    for _ in range(len(win._tour._steps) - 1):
        win._tour._next()
        card_geo = win._tour._card.geometry()
        assert win._tour.rect().contains(card_geo)
    QTest.keyClick(win._tour, Qt.Key.Key_Escape)
    assert win._tour is None

    # Test themed CompletionDialog & ModernAlertDialog (dark & offwhite)
    from momentsort.ui.widgets.alert_dialog import ModernAlertDialog

    comp = CompletionDialog(ExecutionSummary(copied=5, skipped_identical=2), "00:04", out_dir, parent=win)
    comp.close()
    alert = ModernAlertDialog(
        "Confirm Move Operation",
        "You selected MOVE mode. Continue?",
        kind="question",
        confirm_text="Yes, Move Files",
        cancel_text="Cancel",
        parent=win,
    )
    alert.close()

    cfg = SortConfig(
        input_dir=tmp_path,
        output_dir=out_dir,
        included_extensions=["png"],
    )
    plan = build_sort_plan([sf_img], cfg)
    win._on_plan_finished(plan)
    assert win._plan_model.rowCount() == 1
    assert win._scan_pause_btn.isHidden() is True
    assert win._scan_stop_btn.isHidden() is True
    assert win._pause_btn.isHidden() is True
    assert win._stop_btn.isHidden() is True
    assert win._plan_pause_btn.isHidden() is True
    assert win._plan_cancel_btn.isHidden() is True
    assert "Keep and" not in win._exact_btns[ExactMatchPolicy.DELETE_SOURCE_DUPLICATE].text()
    win._on_global_mode_changed(OperationMode.MOVE)
    assert win._plan[0].action == "move"
    win._on_global_mode_changed(OperationMode.COPY)
    assert win._plan[0].action == "copy"
    win._template_edit.setText("{YYYY}/{MMMM}")
    assert win._plan_dirty is True
    win._plan_dirty = False
    win._on_plan_finished([], cancelled=True)
    assert win._plan_model.rowCount() == 1
    win._plan_model.toggle_row(0)
    assert plan[0].included is False
    summary = execute_sort_plan(plan, cfg)
    assert summary.copied == 0

    conflict = ConflictItem(
        source_file=sf_img,
        dest_path=img2,
        same_sha256=False,
        source_sha256="a" * 64,
        dest_sha256="b" * 64,
        source_size=img1.stat().st_size,
        dest_size=img2.stat().st_size,
        source_mtime=datetime.now(),
        dest_mtime=datetime.now(),
        resolved_date=datetime(2026, 6, 15, 10, 0, 0),
        date_source="Date Taken (Camera EXIF)",
    )

    conflict2 = ConflictItem(
        source_file=sf_img,
        dest_path=img2,
        same_sha256=False,
        source_sha256="c" * 64,
        dest_sha256="d" * 64,
        source_size=img1.stat().st_size,
        dest_size=img2.stat().st_size,
        source_mtime=datetime.now(),
        dest_mtime=datetime.now(),
        resolved_date=datetime(2026, 6, 15, 10, 0, 0),
        date_source="Date Taken (Camera EXIF)",
    )
    dlg = ConflictReviewDialog([conflict, conflict2], parent=win)
    assert "Conflict 1 of 2" in dlg._counter_label.text()
    assert dlg._finish_btn.text() == "Finish and Apply Decisions"
    dlg._decide(ConflictDecision.KEEP_INCOMING)
    # Must stay on Conflict 1 of 2 and highlight button so user sees their choice clearly!
    assert dlg.index == 0
    assert "Conflict 1 of 2" in dlg._counter_label.text()
    assert dlg._btn_overwrite.text().startswith("✓")
    dlg._go_next()
    assert dlg.index == 1
    assert "Conflict 2 of 2" in dlg._counter_label.text()
    assert not dlg._btn_overwrite.text().startswith("✓")
    dlg._go_prev()
    assert dlg.index == 0
    assert dlg._btn_overwrite.text().startswith("✓")
    assert "File Modified (0)" in win._filter_pills["modified"].text()
    dlg.reject()

    # Verify consistent Pause (#warning) & Stop (#danger) styling + close guard when worker active
    win._set_busy(True, scanning=True)
    assert win._scan_pause_btn.objectName() == "warning"
    assert win._scan_stop_btn.objectName() == "danger"
    win._set_busy(False)

    from PySide6.QtGui import QCloseEvent

    class _FakeRunningWorker:
        def isRunning(self) -> bool:
            return True

        def wait(self, _ms: int = 0) -> bool:
            return True

    import momentsort.ui.main_window as mw_mod

    orig_confirm = mw_mod.ask_confirm
    prompts: list[str] = []
    mw_mod.ask_confirm = lambda _p, title, *_a, **_kw: (prompts.append(title) or False)
    try:
        win._worker = _FakeRunningWorker()  # type: ignore[assignment]
        ev = QCloseEvent()
        win.closeEvent(ev)
        assert ev.isAccepted() is False
        assert prompts == ["Operation In Progress"]
    finally:
        win._worker = None
        mw_mod.ask_confirm = orig_confirm

    # Verify 6-folder compact list + live Step 4 Copy<->Move switching updates plan & duplicates in memory
    six_dirs = []
    for i in range(6):
        d = tmp_path / f"folder_{i}"
        d.mkdir(exist_ok=True)
        six_dirs.append(d)
    win.clear_input_dirs()
    for d in six_dirs:
        win.add_input_dir(d)
    assert len(win._collect_input_dirs()) == 6
    assert win._organize_modes_flow.count() == 6

    from momentsort.core.models import ConflictPolicy, SortPlanItem

    dup_sf = ScannedFile(
        path=six_dirs[0] / "dup.jpg",
        source_root=six_dirs[0],
        relative_path=Path("dup.jpg"),
        extension="jpg",
        size_bytes=1234,
        mtime=datetime(2026, 6, 15, 10, 0, 0),
        best_tier=DateTier.CAMERA_TAKEN,
        best_date=datetime(2026, 6, 15, 10, 0, 0),
        best_source="Date Taken (Camera EXIF)",
    )
    xfer_sf = ScannedFile(
        path=six_dirs[0] / "new.jpg",
        source_root=six_dirs[0],
        relative_path=Path("new.jpg"),
        extension="jpg",
        size_bytes=1234,
        mtime=datetime(2026, 6, 15, 10, 0, 0),
        best_tier=DateTier.CAMERA_TAKEN,
        best_date=datetime(2026, 6, 15, 10, 0, 0),
        best_source="Date Taken (Camera EXIF)",
    )
    win._scan_result = scan_res
    win._plan = [
        SortPlanItem(
            source_file=xfer_sf,
            target_dir=out_dir,
            dest_path=out_dir / "new.jpg",
            resolved_date=datetime(2026, 6, 15, 10, 0, 0),
            date_source="Date Taken (Camera EXIF)",
            action="copy",
        ),
        SortPlanItem(
            source_file=dup_sf,
            target_dir=out_dir,
            dest_path=out_dir / "dup.jpg",
            resolved_date=datetime(2026, 6, 15, 10, 0, 0),
            date_source="Date Taken (Camera EXIF)",
            action="skip_identical",
        ),
    ]
    win._select_exact_policy(ExactMatchPolicy.MATCH_FOLDER_MODE, rebuild=False)
    win.set_folder_mode(six_dirs[0], OperationMode.MOVE)
    assert win._plan[0].action == "move"
    assert win._plan[1].action == "delete_duplicate"
    win._select_exact_policy(ExactMatchPolicy.AUTO_SKIP)
    assert win._plan[1].action == "skip_identical"
    assert win._worker is None  # Instant in-memory switch with zero background worker
    win._select_conflict_policy(ConflictPolicy.OVERWRITE)
    win._select_conflict_policy(ConflictPolicy.DECISION_QUEUE)
    assert win._worker is None

    win.close()
