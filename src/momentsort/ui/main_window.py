"""Modern frameless 4-step sidebar UI for MomentSort."""

from __future__ import annotations

import ctypes
import json
import os
import threading
import time
from datetime import date
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QEvent, QSettings, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QActionGroup, QCursor, QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizeGrip,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from momentsort import __app_name__, __version__
from momentsort.core.app_logger import configure_logging, get_log_file_path
from momentsort.core.date_parser import FOLDER_PRESETS, validate_folder_template
from momentsort.core.executor import ExecutionController, apply_conflict_decisions, execute_sort_plan
from momentsort.core.media_types import (
    COMMON_MEDIA_EXTENSIONS,
    COMMON_PHOTO_EXTENSIONS,
    COMMON_VIDEO_EXTENSIONS,
    DEFAULT_IGNORE_PATTERNS,
    IGNORE_PRESET_ITEMS,
)
from momentsort.core.models import (
    ConflictPolicy,
    DateTier,
    ExactMatchPolicy,
    ExecutionSummary,
    OperationMode,
    ScanResult,
    SortConfig,
    SortPlanItem,
)
from momentsort.core.planner import build_sort_plan
from momentsort.core.resource_manager import AdaptiveResourceManager, PerformanceMode
from momentsort.core.scanner import (
    compute_tier_summaries,
    matches_ignore_pattern,
    scan_input_folder,
)
from momentsort.ui.about_dialog import AboutDialog
from momentsort.ui.completion_dialog import CompletionDialog
from momentsort.ui.conflict_dialog import ConflictReviewDialog
from momentsort.ui.guide_dialog import GuideDialog
from momentsort.ui.media_preview import MediaPreviewWidget
from momentsort.ui.performance_dialog import PerformanceDialog
from momentsort.ui.theme import (
    build_stylesheet,
    get_app_icon,
)
from momentsort.ui.widgets.alert_dialog import ask_confirm, show_error, show_info, show_warning
from momentsort.ui.widgets.icons import svg_icon
from momentsort.ui.widgets.media_chart import MediaChartCard
from momentsort.ui.widgets.pill_flow import ChipGroupWidget, FlowLayout
from momentsort.ui.widgets.plan_list import PlanCardListView, PlanListModel
from momentsort.ui.widgets.summary_chart import OrganizeSummaryDashboard
from momentsort.ui.widgets.timeline_bar import TimelineRangeWidget
from momentsort.ui.widgets.titlebar import ModernTitleBar
from momentsort.ui.widgets.tour_overlay import TourOverlay, TourStep


def _format_duration(seconds: float) -> str:
    secs = max(0, int(round(seconds)))
    mins, rem_s = divmod(secs, 60)
    hrs, rem_m = divmod(mins, 60)
    if hrs > 0:
        return f"{hrs}:{rem_m:02d}:{rem_s:02d}"
    return f"{rem_m:02d}:{rem_s:02d}"


class _ScanWorker(QThread):
    progress = Signal(str, int, int)
    finished_scan = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        input_dirs: list[Path],
        output_dir: Optional[Path],
        recursive: bool,
        exiftool_path: Optional[str],
        resource_manager: AdaptiveResourceManager,
        controller: Optional[ExecutionController] = None,
    ):
        super().__init__()
        self.input_dirs = input_dirs
        self.output_dir = output_dir
        self.recursive = recursive
        self.exiftool_path = exiftool_path
        self.resource_manager = resource_manager
        self.controller = controller

    def run(self) -> None:
        try:
            result = scan_input_folder(
                input_dir=self.input_dirs,
                output_dir=self.output_dir,
                recursive=self.recursive,
                ignore_patterns=[],
                exiftool_path=self.exiftool_path,
                progress_cb=lambda msg, d, t: self.progress.emit(msg, d, t),
                resource_manager=self.resource_manager,
                controller=self.controller,
            )
            self.finished_scan.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))


class _PlanWorker(QThread):
    progress = Signal(int, int, str)
    finished_plan = Signal(list, bool)
    failed = Signal(str)

    def __init__(
        self,
        files,
        config: SortConfig,
        resource_manager: AdaptiveResourceManager,
        controller: ExecutionController,
    ):
        super().__init__()
        self.files = files
        self.config = config
        self.resource_manager = resource_manager
        self.controller = controller

    def run(self) -> None:
        try:
            plan = build_sort_plan(
                self.files,
                self.config,
                status_cb=lambda d, t, msg: self.progress.emit(d, t, msg),
                resource_manager=self.resource_manager,
                controller=self.controller,
            )
            self.finished_plan.emit(plan, self.controller.is_stopped)
        except Exception as exc:
            self.failed.emit(str(exc))


class _ExecuteWorker(QThread):
    progress = Signal(int, int, str)
    finished_exec = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        plan: list[SortPlanItem],
        config: SortConfig,
        resource_manager: AdaptiveResourceManager,
        controller: ExecutionController,
    ):
        super().__init__()
        self.plan = plan
        self.config = config
        self.resource_manager = resource_manager
        self.controller = controller

    def run(self) -> None:
        try:
            summary = execute_sort_plan(
                self.plan,
                self.config,
                progress_cb=lambda d, t, msg: self.progress.emit(d, t, msg),
                resource_manager=self.resource_manager,
                controller=self.controller,
            )
            self.finished_exec.emit(summary)
        except Exception as exc:
            self.failed.emit(str(exc))


class MainWindow(QMainWindow):
    """Frameless modern desktop shell with icon rail, waterfall dates, card list, and tour."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle(__app_name__)
        self.setWindowIcon(get_app_icon())
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(1240, 820)

        self._settings = QSettings("MomentSort", "MomentSort")
        saved_perf = str(self._settings.value("performance_mode", PerformanceMode.AUTO_TURBO.value))
        try:
            perf_mode = PerformanceMode(saved_perf)
        except ValueError:
            perf_mode = PerformanceMode.AUTO_TURBO
        self._resource_manager = AdaptiveResourceManager(mode=perf_mode)
        self._exiftool_custom_path: Optional[str] = self._settings.value("exiftool_path", None)
        self._exiftool_version: Optional[str] = None
        self._scan_result: Optional[ScanResult] = None
        self._plan: list[SortPlanItem] = []
        self._worker: Optional[QThread] = None
        self._current_step = 0
        self._preview_filter_mode = "all"
        self._tier_checkboxes: dict[DateTier, QCheckBox] = {}
        self._custom_ignore_keys: set[str] = set()
        self._conflict_policy = ConflictPolicy.DECISION_QUEUE
        self._exact_policy = ExactMatchPolicy.MATCH_FOLDER_MODE
        self._last_summary: Optional[ExecutionSummary] = None
        self._exec_controller: Optional[ExecutionController] = None
        self._plan_controller: Optional[ExecutionController] = None
        self._scan_controller: Optional[ExecutionController] = None
        self._extra_input_dirs: list[Path] = []
        self._input_modes: dict[str, OperationMode] = {}
        self._plan_dirty = False
        self._scan_dirty = False
        self._advance_target_step: Optional[int] = None
        self._pending_exec_after_plan = False
        self._tour: Optional[TourOverlay] = None
        self._win32_snap_applied = False

        self._op_start_ts: Optional[float] = None
        self._op_paused_total: float = 0.0
        self._op_pause_start: Optional[float] = None
        self._op_done: int = 0
        self._op_total: int = 0
        self._op_label: str = ""
        self._op_timer = QTimer(self)
        self._op_timer.setInterval(1000)
        self._op_timer.timeout.connect(self._refresh_op_timer_label)

        self._popover_menu = self._build_popover_menu()
        self._build_ui()
        self._load_settings()
        self._update_template_preview()
        self._update_perf_badge(refresh_gpu=False)
        self._apply_theme(str(self._settings.value("ui_theme_v2", "dark")))
        self._go_to_step(0)
        QTimer.singleShot(200, self._warm_hardware_telemetry)

    # ------------------------------------------------------------------ Popover Menu
    def _build_popover_menu(self) -> QMenu:
        menu = QMenu(self)

        act_in = QAction("Select Input Folder...", self)
        act_in.triggered.connect(self._browse_input)
        act_out = QAction("Select Output Folder...", self)
        act_out.triggered.connect(self._browse_output)
        act_save = QAction("Save Profile (.json)...", self)
        act_save.triggered.connect(self._save_profile_json)
        act_load = QAction("Load Profile (.json)...", self)
        act_load.triggered.connect(self._load_profile_json)
        act_logs = QAction("Open Output Logs Folder", self)
        act_logs.triggered.connect(self._open_logs_folder)

        act_locate = QAction("Locate Custom ExifTool...", self)
        act_locate.triggered.connect(self._browse_exiftool)
        act_perf = QAction("Adaptive Performance Engine...", self)
        act_perf.triggered.connect(self._open_performance_dialog)
        act_reset = QAction("Reset Settings to Defaults", self)
        act_reset.triggered.connect(self._reset_settings)

        theme_menu = menu.addMenu("Theme")
        theme_group = QActionGroup(self)
        theme_group.setExclusive(True)
        cur_theme = self._settings.value("ui_theme_v2", "dark")
        self._act_light = QAction("Warm Stone Off-White", self, checkable=True)
        self._act_light.setChecked(cur_theme != "dark")
        self._act_light.triggered.connect(lambda: self._apply_theme("offwhite"))
        self._act_dark = QAction("Graphite Sage Dark", self, checkable=True)
        self._act_dark.setChecked(cur_theme == "dark")
        self._act_dark.triggered.connect(lambda: self._apply_theme("dark"))
        theme_group.addAction(self._act_light)
        theme_group.addAction(self._act_dark)
        theme_menu.addAction(self._act_light)
        theme_menu.addAction(self._act_dark)

        act_guide = QAction("Visual Guide", self)
        act_guide.triggered.connect(self._open_visual_guide)
        act_tour = QAction("Interactive App Tour", self)
        act_tour.triggered.connect(self._start_interactive_tour)
        act_diag = QAction("Open Diagnostic Log", self)
        act_diag.triggered.connect(self._open_diagnostic_log)
        act_about = QAction(f"About {__app_name__}", self)
        act_about.triggered.connect(self._open_about_dialog)

        menu.addSeparator()
        menu.addAction(act_in)
        menu.addAction(act_out)
        menu.addSeparator()
        menu.addAction(act_save)
        menu.addAction(act_load)
        menu.addAction(act_logs)
        menu.addSeparator()
        menu.addAction(act_locate)
        menu.addAction(act_perf)
        menu.addAction(act_reset)
        menu.addSeparator()
        menu.addAction(act_guide)
        menu.addAction(act_tour)
        menu.addAction(act_diag)
        menu.addAction(act_about)
        return menu

    # ------------------------------------------------------------------ Shell Layout
    def _build_ui(self) -> None:
        shell = QWidget()
        shell.setObjectName("windowShell")
        self.setCentralWidget(shell)

        shell_lay = QVBoxLayout(shell)
        shell_lay.setContentsMargins(0, 0, 0, 0)
        shell_lay.setSpacing(0)

        self._titlebar = ModernTitleBar(self, self._popover_menu)
        self._titlebar.themeToggleRequested.connect(self._toggle_theme)
        self._titlebar.tourRequested.connect(self._start_interactive_tour)
        shell_lay.addWidget(self._titlebar)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self._build_icon_rail())

        right_col = QWidget()
        right_lay = QVBoxLayout(right_col)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(0)

        self._pages = QStackedWidget()
        self._pages.addWidget(self._build_page1_folders())
        self._pages.addWidget(self._build_page2_filters())
        self._pages.addWidget(self._build_page3_preview())
        self._pages.addWidget(self._build_page4_execute())
        right_lay.addWidget(self._pages, stretch=1)
        right_lay.addWidget(self._build_footer())

        body.addWidget(right_col, stretch=1)
        shell_lay.addLayout(body, stretch=1)

    def _build_icon_rail(self) -> QFrame:
        rail = QFrame()
        rail.setObjectName("sidebar")
        rail.setFixedWidth(90)
        lay = QVBoxLayout(rail)
        lay.setContentsMargins(7, 16, 7, 12)
        lay.setSpacing(8)

        self._rail_meta = [
            ("folders", "Folders"),
            ("filter", "Filter"),
            ("preview", "Preview"),
            ("run", "Organize"),
        ]
        self._nav_buttons: list[QToolButton] = []
        for idx, (_icon_name, label) in enumerate(self._rail_meta):
            btn = QToolButton()
            btn.setObjectName("navRailBtn")
            btn.setText(label)
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            btn.setIconSize(QSize(22, 22))
            btn.setFixedSize(76, 62)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, s=idx: self._go_to_step(s))
            if idx > 0:
                btn.setEnabled(False)
            self._nav_buttons.append(btn)
            lay.addWidget(btn, alignment=Qt.AlignmentFlag.AlignHCenter)

        lay.addStretch()

        self._guide_rail_btn = QToolButton()
        self._guide_rail_btn.setObjectName("navRailBtn")
        self._guide_rail_btn.setText("Guide")
        self._guide_rail_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self._guide_rail_btn.setIconSize(QSize(19, 19))
        self._guide_rail_btn.setFixedSize(76, 52)
        self._guide_rail_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._guide_rail_btn.setToolTip("Open Visual Walkthrough Guide")
        self._guide_rail_btn.clicked.connect(self._open_visual_guide)
        lay.addWidget(self._guide_rail_btn, alignment=Qt.AlignmentFlag.AlignHCenter)

        self._about_rail_btn = QToolButton()
        self._about_rail_btn.setObjectName("navRailBtn")
        self._about_rail_btn.setText("About")
        self._about_rail_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self._about_rail_btn.setIconSize(QSize(19, 19))
        self._about_rail_btn.setFixedSize(76, 52)
        self._about_rail_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._about_rail_btn.clicked.connect(self._open_about_dialog)
        lay.addWidget(self._about_rail_btn, alignment=Qt.AlignmentFlag.AlignHCenter)

        return rail

    def _build_footer(self) -> QFrame:
        foot = QFrame()
        foot.setObjectName("footerbar")
        lay = QHBoxLayout(foot)
        lay.setContentsMargins(18, 8, 6, 8)
        lay.setSpacing(10)
        self._status_lbl = QLabel("Select Input and Output folders to begin.")
        self._status_lbl.setObjectName("subheading")
        self._timer_lbl = QLabel("")
        self._timer_lbl.setObjectName("badgeInfo")
        self._timer_lbl.setVisible(False)
        self._perf_btn = QPushButton("Engine: Auto ≥70%")
        self._perf_btn.setObjectName("perfPill")
        self._perf_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._perf_btn.clicked.connect(self._open_performance_dialog)
        self._progress_bar = QProgressBar()
        self._progress_bar.setFixedWidth(210)
        self._progress_bar.setValue(0)
        grip = QSizeGrip(self)
        grip.setFixedSize(16, 16)
        lay.addWidget(self._status_lbl, stretch=1)
        lay.addWidget(self._timer_lbl)
        lay.addWidget(self._perf_btn)
        lay.addWidget(self._progress_bar)
        lay.addWidget(grip, alignment=Qt.AlignmentFlag.AlignBottom)
        return foot

    # ------------------------------------------------------------------ Page 1: Folders
    def _build_page1_folders(self) -> QWidget:
        wrapper = QWidget()
        outer = QVBoxLayout(wrapper)
        outer.setContentsMargins(24, 18, 24, 16)
        outer.setSpacing(12)

        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)
        page = QWidget()
        page.setAutoFillBackground(False)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 10, 0)
        lay.setSpacing(14)

        hdr = QLabel("Folders and Output Layout")
        hdr.setObjectName("pageTitle")
        sub = QLabel(
            "Add one or multiple unsorted folders, set Copy or Move per folder (or Copy All / Move All), and choose your Output layout."
        )
        sub.setObjectName("subheading")
        sub.setWordWrap(True)
        lay.addWidget(hdr)
        lay.addWidget(sub)

        self._folder_card = QFrame()
        self._folder_card.setObjectName("card")
        fc = QVBoxLayout(self._folder_card)
        fc.setContentsMargins(20, 14, 20, 14)
        fc.setSpacing(10)

        in_hdr = QHBoxLayout()
        in_hdr.setSpacing(8)
        t1 = QLabel("Source Input Folders")
        t1.setObjectName("sectionTitle")
        self._mixed_mode_badge = QLabel("Custom Mix active")
        self._mixed_mode_badge.setObjectName("badgeWarn")
        self._mixed_mode_badge.setVisible(False)

        self._copy_radio = QPushButton("Copy All (Safe)")
        self._copy_radio.setFixedHeight(28)
        self._copy_radio.setCheckable(True)
        self._copy_radio.setChecked(True)
        self._copy_radio.setCursor(Qt.CursorShape.PointingHandCursor)
        self._copy_radio.setToolTip("Set every input folder to Copy mode (keeps all originals untouched)")

        self._move_radio = QPushButton("Move All")
        self._move_radio.setFixedHeight(28)
        self._move_radio.setCheckable(True)
        self._move_radio.setCursor(Qt.CursorShape.PointingHandCursor)
        self._move_radio.setToolTip("Set every input folder to Move mode (removes originals after transfer)")

        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(False)
        self._mode_group.addButton(self._copy_radio)
        self._mode_group.addButton(self._move_radio)
        self._copy_radio.clicked.connect(lambda: self._on_global_mode_changed(OperationMode.COPY))
        self._move_radio.clicked.connect(lambda: self._on_global_mode_changed(OperationMode.MOVE))

        in_hdr.addWidget(t1)
        in_hdr.addStretch()
        in_hdr.addWidget(self._mixed_mode_badge)
        in_hdr.addWidget(self._copy_radio)
        in_hdr.addWidget(self._move_radio)
        fc.addLayout(in_hdr)

        in_row = QHBoxLayout()
        in_row.setSpacing(8)
        self._input_edit = QLineEdit()
        self._input_edit.setPlaceholderText("Paste a folder path and press Enter, or click Browse Folder...")
        self._input_edit.textChanged.connect(self._on_inputs_edited)
        self._input_edit.returnPressed.connect(self._add_typed_input_folder)
        in_btn = QPushButton("Browse Folder...")
        in_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        in_btn.setToolTip("Browse for an unsorted photo/video folder and add it to the list")
        in_btn.clicked.connect(self._browse_input)
        self._add_input_btn = QPushButton("+ Add")
        self._add_input_btn.setObjectName("primary")
        self._add_input_btn.setToolTip("Add the pasted path (or choose another folder) to the list")
        self._add_input_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add_input_btn.clicked.connect(self._add_input_folder)
        in_row.addWidget(self._input_edit, stretch=1)
        in_row.addWidget(in_btn)
        in_row.addWidget(self._add_input_btn)
        fc.addLayout(in_row)

        # Unified Selected Folders card stack (shows ALL active folders equally with clean breadcrumbs + Copy | Move pills)
        self._extra_inputs_wrap = QFrame()
        self._extra_inputs_wrap.setObjectName("extraInputsBox")
        self._extra_inputs_layout = QVBoxLayout(self._extra_inputs_wrap)
        self._extra_inputs_layout.setContentsMargins(12, 10, 12, 10)
        self._extra_inputs_layout.setSpacing(6)
        self._extra_inputs_wrap.setVisible(False)
        fc.addWidget(self._extra_inputs_wrap)

        self._recursive_chk = QCheckBox("Scan subfolders inside every selected Input Folder")
        self._recursive_chk.setChecked(True)
        self._recursive_chk.toggled.connect(lambda _v: self._on_inputs_edited())
        fc.addWidget(self._recursive_chk)

        lay.addWidget(self._folder_card)

        # Separate visually distinct card for Output Archive Folder
        self._output_card = QFrame()
        self._output_card.setObjectName("card")
        oc = QVBoxLayout(self._output_card)
        oc.setContentsMargins(20, 14, 20, 14)
        oc.setSpacing(10)

        out_hdr = QHBoxLayout()
        t_out = QLabel("Output Archive Folder")
        t_out.setObjectName("sectionTitle")
        out_hint = QLabel("Destination where sorted Year / Month folders will be safely merged")
        out_hint.setObjectName("subheading")
        out_hdr.addWidget(t_out)
        out_hdr.addStretch()
        out_hdr.addWidget(out_hint)
        oc.addLayout(out_hdr)

        out_row = QHBoxLayout()
        out_row.setSpacing(8)
        out_badge = QLabel("OUT")
        out_badge.setObjectName("badgeOk")
        out_badge.setFixedHeight(30)
        out_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._output_edit = QLineEdit()
        self._output_edit.setPlaceholderText("Select destination archive folder...")
        self._output_edit.textChanged.connect(
            lambda _t: (self._mark_plan_dirty(), self._update_template_preview())
        )
        out_btn = QPushButton("Browse Folder...")
        out_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        out_btn.clicked.connect(self._browse_output)
        out_clear_btn = QPushButton("Clear")
        out_clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        out_clear_btn.setToolTip("Clear selected Output folder")
        out_clear_btn.clicked.connect(lambda: self._output_edit.setText(""))
        out_row.addWidget(out_badge)
        out_row.addWidget(self._output_edit, stretch=1)
        out_row.addWidget(out_btn)
        out_row.addWidget(out_clear_btn)
        oc.addLayout(out_row)

        lay.addWidget(self._output_card)

        self._layout_card = QFrame()
        self._layout_card.setObjectName("card")
        lc = QVBoxLayout(self._layout_card)
        lc.setContentsMargins(20, 14, 20, 14)
        lc.setSpacing(10)

        act_hdr = QHBoxLayout()
        t2 = QLabel("Folder Layout & Test Mode")
        t2.setObjectName("sectionTitle")
        self._dry_run_chk = QCheckBox("Test Mode (simulate without copying or moving files)")
        act_hdr.addWidget(t2)
        act_hdr.addStretch()
        act_hdr.addWidget(self._dry_run_chk)
        lc.addLayout(act_hdr)

        fmt_row = QHBoxLayout()
        fmt_row.setSpacing(12)
        left_fmt = QVBoxLayout()
        left_fmt.addWidget(QLabel("Folder Format Preset"))
        self._preset_combo = QComboBox()
        for label, val in FOLDER_PRESETS.items():
            self._preset_combo.addItem(label, val)
        self._preset_combo.addItem("Custom Pattern...", "__CUSTOM__")
        self._preset_combo.currentIndexChanged.connect(self._on_preset_changed)
        left_fmt.addWidget(self._preset_combo)

        mid_fmt = QVBoxLayout()
        mid_fmt.addWidget(QLabel("Custom Pattern ({YYYY}, {MMMM}, {MM}, {DD})"))
        self._template_edit = QLineEdit("{YYYY}/{MM}-{MMMM}")
        self._template_edit.textChanged.connect(self._update_template_preview)
        self._template_edit.textChanged.connect(lambda _t: self._mark_plan_dirty())
        mid_fmt.addWidget(self._template_edit)

        right_fmt = QVBoxLayout()
        right_fmt.addWidget(QLabel("No-Date Folder"))
        self._unknown_edit = QLineEdit("Unknown_Date")
        self._unknown_edit.setFixedWidth(140)
        self._unknown_edit.textChanged.connect(lambda _t: self._mark_plan_dirty())
        right_fmt.addWidget(self._unknown_edit)

        fmt_row.addLayout(left_fmt, stretch=3)
        fmt_row.addLayout(mid_fmt, stretch=3)
        fmt_row.addLayout(right_fmt, stretch=1)
        lc.addLayout(fmt_row)

        self._template_preview_lbl = QLabel()
        self._template_preview_lbl.setObjectName("badgeInfo")
        self._template_preview_lbl.setWordWrap(True)
        lc.addWidget(self._template_preview_lbl)
        lay.addWidget(self._layout_card)
        lay.addStretch()

        scroll.setWidget(page)
        outer.addWidget(scroll, stretch=1)

        cta_row = QHBoxLayout()
        cta_row.setSpacing(10)
        self._reset_page1_btn = QPushButton("Reset Defaults")
        self._reset_page1_btn.setMinimumHeight(40)
        self._reset_page1_btn.setMinimumWidth(140)
        self._reset_page1_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._reset_page1_btn.setToolTip("Clear selected folders, output path, and restore default layout settings")
        self._reset_page1_btn.clicked.connect(self._reset_page1_defaults)
        cta_row.addWidget(self._reset_page1_btn)
        cta_row.addStretch()
        self._scan_pause_btn = QPushButton("Pause")
        self._scan_pause_btn.setObjectName("warning")
        self._scan_pause_btn.setMinimumHeight(40)
        self._scan_pause_btn.setMinimumWidth(130)
        self._scan_pause_btn.setVisible(False)
        self._scan_pause_btn.clicked.connect(self._toggle_pause_scan)

        self._scan_stop_btn = QPushButton("Stop Scan")
        self._scan_stop_btn.setObjectName("danger")
        self._scan_stop_btn.setMinimumHeight(40)
        self._scan_stop_btn.setMinimumWidth(120)
        self._scan_stop_btn.setVisible(False)
        self._scan_stop_btn.clicked.connect(self._cancel_scan)

        self._scan_btn = QPushButton("Scan Input Folders  →")
        self._scan_btn.setObjectName("primary")
        self._scan_btn.setMinimumHeight(40)
        self._scan_btn.setMinimumWidth(220)
        self._scan_btn.clicked.connect(self._start_scan)
        cta_row.addWidget(self._scan_pause_btn)
        cta_row.addWidget(self._scan_stop_btn)
        cta_row.addWidget(self._scan_btn)
        outer.addLayout(cta_row)
        return wrapper

    # ------------------------------------------------------------------ Page 2: Filter & Timeline
    def _build_page2_filters(self) -> QWidget:
        wrapper = QWidget()
        outer = QVBoxLayout(wrapper)
        outer.setContentsMargins(20, 14, 20, 14)
        outer.setSpacing(10)

        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)
        self._page2_scroll = scroll
        content = QWidget()
        content.setAutoFillBackground(False)
        self._page2_content = content
        lay = QVBoxLayout(content)
        lay.setContentsMargins(0, 0, 8, 0)
        lay.setSpacing(8)

        self._chart_card = MediaChartCard()
        lay.addWidget(self._chart_card)

        self._timeline_card = TimelineRangeWidget()
        self._timeline_card.rangeChanged.connect(
            lambda: (self._update_live_filter_stats(), self._mark_plan_dirty())
        )
        lay.addWidget(self._timeline_card)

        # File formats card
        self._ext_card = QFrame()
        self._ext_card.setObjectName("card")
        self._ext_card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        ec = QVBoxLayout(self._ext_card)
        ec.setContentsMargins(14, 9, 14, 9)
        ec.setSpacing(5)
        ext_hdr = QHBoxLayout()
        ext_title = QLabel("File Formats (Click to Toggle)")
        ext_title.setObjectName("sectionTitle")
        btn_pv = QPushButton("Photos + Videos")
        btn_pv.setStyleSheet("padding: 4px 10px; font-size: 11px;")
        btn_pv.clicked.connect(self._select_media_extensions_only)
        self._ext_toggle_btn = QPushButton("Deselect All")
        self._ext_toggle_btn.setStyleSheet("padding: 4px 10px; font-size: 11px;")
        self._ext_toggle_btn.clicked.connect(self._toggle_all_extensions)
        ext_hdr.addWidget(ext_title)
        ext_hdr.addStretch()
        ext_hdr.addWidget(btn_pv)
        ext_hdr.addWidget(self._ext_toggle_btn)
        ec.addLayout(ext_hdr)

        self._ext_chips = ChipGroupWidget(
            chip_object_name="chip",
            add_placeholder="Add extension (e.g. dng; cr3)...",
            normalize_strip_dot=True,
        )
        self._ext_chips.selectionChanged.connect(self._on_filter_criteria_changed)
        ec.addWidget(self._ext_chips)
        lay.addWidget(self._ext_card)

        # Dynamic Junk / Ignore card (ONLY shows detected junk + custom additions)
        self._ign_card = QFrame()
        self._ign_card.setObjectName("card")
        self._ign_card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        ic = QVBoxLayout(self._ign_card)
        ic.setContentsMargins(14, 9, 14, 9)
        ic.setSpacing(5)
        ign_hdr = QHBoxLayout()
        ign_title = QLabel("Detected Junk and Screenshots (Red = Excluded)")
        ign_title.setObjectName("sectionTitle")
        self._ignore_toggle_btn = QPushButton("Disable All")
        self._ignore_toggle_btn.setStyleSheet("padding: 4px 10px; font-size: 11px;")
        self._ignore_toggle_btn.clicked.connect(self._toggle_all_ignores)
        ign_hdr.addWidget(ign_title)
        ign_hdr.addStretch()
        ign_hdr.addWidget(self._ignore_toggle_btn)
        ic.addLayout(ign_hdr)

        self._no_junk_lbl = QLabel("No screenshots, trash, or system junk files detected in this folder.")
        self._no_junk_lbl.setObjectName("badgeOk")
        ic.addWidget(self._no_junk_lbl)

        self._ignore_chips = ChipGroupWidget(
            chip_object_name="chipIgnore",
            add_placeholder="Optionally exclude any filename word (e.g. draft; burst)...",
            normalize_strip_dot=False,
        )
        self._ignore_chips.selectionChanged.connect(self._on_filter_criteria_changed)
        ic.addWidget(self._ignore_chips)
        lay.addWidget(self._ign_card)

        # Waterfall Date Sources card (shows ONLY non-zero mutually exclusive date tiers!)
        self._tier_card = QFrame()
        self._tier_card.setObjectName("card")
        self._tier_card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        tc = QVBoxLayout(self._tier_card)
        tc.setContentsMargins(14, 9, 14, 9)
        tc.setSpacing(5)
        tier_hdr = QHBoxLayout()
        tier_title = QLabel("Capture Date Breakdown (Uncheck a fallback tier to exclude those files)")
        tier_title.setObjectName("sectionTitle")
        tier_hdr.addWidget(tier_title)
        tier_hdr.addStretch()
        tc.addLayout(tier_hdr)

        self._tier_rows_layout = QVBoxLayout()
        self._tier_rows_layout.setSpacing(5)
        tc.addLayout(self._tier_rows_layout)
        lay.addWidget(self._tier_card)
        lay.addStretch()

        scroll.setWidget(content)
        outer.addWidget(scroll, stretch=1)

        nav = QHBoxLayout()
        self._back_to_folders_btn = QPushButton("←  Back to Folders")
        self._back_to_folders_btn.clicked.connect(lambda: self._go_to_step(0))

        self._plan_pause_btn = QPushButton("Pause")
        self._plan_pause_btn.setObjectName("warning")
        self._plan_pause_btn.setMinimumHeight(40)
        self._plan_pause_btn.setMinimumWidth(120)
        self._plan_pause_btn.setVisible(False)
        self._plan_pause_btn.clicked.connect(self._toggle_pause_plan)

        self._plan_cancel_btn = QPushButton("Cancel")
        self._plan_cancel_btn.setObjectName("danger")
        self._plan_cancel_btn.setMinimumHeight(40)
        self._plan_cancel_btn.setMinimumWidth(110)
        self._plan_cancel_btn.setVisible(False)
        self._plan_cancel_btn.clicked.connect(self._cancel_plan)

        self._to_preview_btn = QPushButton("Build Preview and Open Media Player  →")
        self._to_preview_btn.setObjectName("primary")
        self._to_preview_btn.setMinimumHeight(40)
        self._to_preview_btn.clicked.connect(self._start_plan_and_advance)
        nav.addWidget(self._back_to_folders_btn)
        nav.addStretch()
        nav.addWidget(self._plan_pause_btn)
        nav.addWidget(self._plan_cancel_btn)
        nav.addWidget(self._to_preview_btn)
        outer.addLayout(nav)
        return wrapper

    # ------------------------------------------------------------------ Page 3: Preview & Player
    def _build_page3_preview(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(20, 16, 20, 14)
        lay.setSpacing(10)

        filter_bar = QHBoxLayout()
        filter_bar.setSpacing(6)

        self._filter_pills: dict[str, QPushButton] = {}
        for key, lbl in (
            ("all", "All"),
            ("photos", "Photos"),
            ("videos", "Videos"),
            ("modified", "File Modified"),
            ("identical", "Identical"),
            ("conflicts", "Conflicts"),
        ):
            pill = QPushButton(lbl)
            pill.setObjectName("chip")
            pill.setCheckable(True)
            pill.setChecked(key == "all")
            pill.setCursor(Qt.CursorShape.PointingHandCursor)
            pill.clicked.connect(lambda _c=False, k=key: self._set_preview_filter(k))
            self._filter_pills[key] = pill
            filter_bar.addWidget(pill)

        filter_bar.addSpacing(8)
        self._preview_select_all_btn = QPushButton("Deselect All")
        self._preview_select_all_btn.setStyleSheet("padding: 5px 12px; font-size: 12px;")
        self._preview_select_all_btn.clicked.connect(self._toggle_all_preview_items)
        filter_bar.addWidget(self._preview_select_all_btn)

        filter_bar.addStretch()

        self._preview_badges_lbl = QLabel("0 selected")
        self._preview_badges_lbl.setObjectName("badgeInfo")
        filter_bar.addWidget(self._preview_badges_lbl)

        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("Search filename...")
        self._search_edit.setFixedWidth(200)
        self._search_edit.textChanged.connect(self._populate_plan_cards)
        filter_bar.addWidget(self._search_edit)
        lay.addLayout(filter_bar)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self._preview_list_card = QFrame()
        self._preview_list_card.setObjectName("card")
        lc = QVBoxLayout(self._preview_list_card)
        lc.setContentsMargins(8, 8, 8, 8)
        self._plan_model = PlanListModel(self)
        self._plan_model.selectionToggled.connect(self._on_plan_item_checked)
        self._plan_list_view = PlanCardListView(self._plan_model, self)
        self._plan_list_view.selectionModel().currentChanged.connect(self._on_preview_row_selected)
        lc.addWidget(self._plan_list_view)

        self._preview_player_card = QFrame()
        self._preview_player_card.setObjectName("card")
        pc = QVBoxLayout(self._preview_player_card)
        pc.setContentsMargins(14, 14, 14, 14)
        pc.setSpacing(8)
        pt = QLabel("Media Inspector and Video Player")
        pt.setObjectName("sectionTitle")
        pc.addWidget(pt)
        self._inline_preview = MediaPreviewWidget()
        pc.addWidget(self._inline_preview, stretch=1)
        self._inline_meta_lbl = QLabel("Click any photo or video card on the left to view or play it here.")
        self._inline_meta_lbl.setWordWrap(True)
        self._inline_meta_lbl.setObjectName("subheading")
        pc.addWidget(self._inline_meta_lbl)

        splitter.addWidget(self._preview_list_card)
        splitter.addWidget(self._preview_player_card)
        splitter.setSizes([720, 420])
        lay.addWidget(splitter, stretch=1)

        nav = QHBoxLayout()
        back_btn = QPushButton("←  Back to Filters")
        back_btn.clicked.connect(lambda: self._go_to_step(1))
        self._review_conflicts_btn = QPushButton("Compare Conflicts Side-by-Side (0)")
        self._review_conflicts_btn.setEnabled(False)
        self._review_conflicts_btn.clicked.connect(self._open_conflict_review)
        next_btn = QPushButton("Continue to Organize  →")
        next_btn.setObjectName("primary")
        next_btn.setMinimumHeight(40)
        next_btn.clicked.connect(lambda: self._go_to_step(3))

        nav.addWidget(back_btn)
        nav.addStretch()
        nav.addWidget(self._review_conflicts_btn)
        nav.addWidget(next_btn)
        lay.addLayout(nav)
        return page

    # ------------------------------------------------------------------ Page 4: Organize & Graphical Summary
    def _build_page4_execute(self) -> QWidget:
        wrapper = QWidget()
        outer = QVBoxLayout(wrapper)
        outer.setContentsMargins(18, 10, 18, 10)
        outer.setSpacing(8)

        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)
        self._page4_scroll = scroll
        content = QWidget()
        content.setAutoFillBackground(False)
        self._page4_content = content
        lay = QVBoxLayout(content)
        lay.setContentsMargins(0, 0, 8, 0)
        lay.setSpacing(8)

        # Graphical Summary Dashboard
        self._summary_dashboard = OrganizeSummaryDashboard()
        lay.addWidget(self._summary_dashboard)

        # Live Per-Folder Copy/Move Sync Bar (switches Copy <-> Move in memory without re-scanning)
        self._organize_modes_card = QFrame()
        self._organize_modes_card.setObjectName("card")
        self._organize_modes_card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        omc = QVBoxLayout(self._organize_modes_card)
        omc.setContentsMargins(12, 8, 12, 8)
        omc.setSpacing(5)
        om_hdr = QHBoxLayout()
        om_hdr.setSpacing(8)
        om_title = QLabel("Per-Folder Transfer Mode (Live Sync — Instant Switch)")
        om_title.setObjectName("sectionTitle")
        self._org_copy_all_btn = QPushButton("Copy All (Safe)")
        self._org_copy_all_btn.setFixedHeight(25)
        self._org_copy_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._org_copy_all_btn.clicked.connect(lambda: self._on_global_mode_changed(OperationMode.COPY))
        self._org_move_all_btn = QPushButton("Move All")
        self._org_move_all_btn.setFixedHeight(25)
        self._org_move_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._org_move_all_btn.clicked.connect(lambda: self._on_global_mode_changed(OperationMode.MOVE))
        om_hdr.addWidget(om_title)
        om_hdr.addStretch()
        om_hdr.addWidget(self._org_copy_all_btn)
        om_hdr.addWidget(self._org_move_all_btn)
        omc.addLayout(om_hdr)

        self._organize_modes_holder = QWidget()
        self._organize_modes_holder.setAutoFillBackground(False)
        self._organize_modes_flow = FlowLayout(self._organize_modes_holder, spacing=6)
        omc.addWidget(self._organize_modes_holder)
        self._organize_modes_card.setVisible(False)
        lay.addWidget(self._organize_modes_card)

        # Two tall Option Button Stacks (NO dropdowns!)
        stacks_row = QHBoxLayout()
        stacks_row.setSpacing(10)

        # Left Stack: Same-Name Different-File Policy
        conflict_card = QFrame()
        conflict_card.setObjectName("card")
        cc = QVBoxLayout(conflict_card)
        cc.setContentsMargins(12, 9, 12, 9)
        cc.setSpacing(5)
        ct = QLabel("When Same Filename Exists (Different Content)")
        ct.setObjectName("sectionTitle")
        cc.addWidget(ct)

        self._conflict_stack_group = QButtonGroup(self)
        self._conflict_stack_group.setExclusive(True)
        self._conflict_btns: dict[ConflictPolicy, QPushButton] = {}
        for pol, title, desc in (
            (
                ConflictPolicy.DECISION_QUEUE,
                "Compare Side-by-Side",
                "Compare photos and videos side-by-side",
            ),
            (ConflictPolicy.OVERWRITE, "Overwrite Existing", "Replace destination file with incoming file"),
            (ConflictPolicy.SKIP, "Skip Incoming", "Keep existing destination file untouched"),
            (ConflictPolicy.RENAME, "Keep Both (_1, _2)", "Auto-rename incoming file so both stay"),
        ):
            btn = QPushButton(f"{title}\n{desc}")
            btn.setObjectName("optionCard")
            btn.setCheckable(True)
            btn.setChecked(pol == self._conflict_policy)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, p=pol: self._select_conflict_policy(p))
            self._conflict_stack_group.addButton(btn)
            self._conflict_btns[pol] = btn
            cc.addWidget(btn)
        cc.addStretch()
        stacks_row.addWidget(conflict_card, stretch=1)

        # Right Stack: 100% Identical SHA-256 Policy
        exact_card = QFrame()
        exact_card.setObjectName("card")
        ec = QVBoxLayout(exact_card)
        ec.setContentsMargins(12, 9, 12, 9)
        ec.setSpacing(5)
        et = QLabel("When SHA-256 Matches 100% Identically")
        et.setObjectName("sectionTitle")
        ec.addWidget(et)

        self._exact_stack_group = QButtonGroup(self)
        self._exact_stack_group.setExclusive(True)
        self._exact_btns: dict[ExactMatchPolicy, QPushButton] = {}
        for pol, title, desc in (
            (
                ExactMatchPolicy.MATCH_FOLDER_MODE,
                "Match Folder Mode (Recommended)",
                "Copy auto-skips • Move removes verified dupes",
            ),
            (ExactMatchPolicy.AUTO_SKIP, "Auto-Skip Identical (Safe)", "Skip byte-identical files across all folders"),
            (
                ExactMatchPolicy.DELETE_SOURCE_DUPLICATE,
                "Skip and Delete Duplicate from Input",
                "Removes verified dupe, keeps Output copy",
            ),
            (ExactMatchPolicy.FOLLOW_CONFLICT_POLICY, "Send to Next Stage / Review", "Let me review or apply rule on left"),
            (ExactMatchPolicy.OVERWRITE, "Overwrite Even If Identical", "Replace destination file anyway"),
        ):
            btn = QPushButton(f"{title}\n{desc}")
            btn.setObjectName("optionCard")
            btn.setCheckable(True)
            btn.setChecked(pol == self._exact_policy)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, p=pol: self._select_exact_policy(p))
            self._exact_stack_group.addButton(btn)
            self._exact_btns[pol] = btn
            ec.addWidget(btn)
        ec.addStretch()
        stacks_row.addWidget(exact_card, stretch=1)

        self._organize_stacks_row_widget = QWidget()
        self._organize_stacks_row_widget.setLayout(stacks_row)
        lay.addWidget(self._organize_stacks_row_widget)

        # Bottom compact row: Timestamp preservation + Collapsible raw activity log drawer
        log_hdr = QHBoxLayout()
        self._preserve_ts_chk = QCheckBox("Preserve original file creation/modified timestamps")
        self._preserve_ts_chk.setChecked(True)
        log_hdr.addWidget(self._preserve_ts_chk)
        self._toggle_log_btn = QPushButton("Show Detailed Log")
        self._toggle_log_btn.setStyleSheet("padding: 5px 12px; font-size: 12px;")
        self._toggle_log_btn.clicked.connect(self._toggle_log_drawer)
        log_hdr.addStretch()
        log_hdr.addWidget(self._toggle_log_btn)
        lay.addLayout(log_hdr)

        self._log_edit = QPlainTextEdit()
        self._log_edit.setReadOnly(True)
        self._log_edit.setMinimumHeight(140)
        self._log_edit.setVisible(False)
        lay.addWidget(self._log_edit)
        lay.addStretch()

        scroll.setWidget(content)
        outer.addWidget(scroll, stretch=1)

        nav = QHBoxLayout()
        self._back_to_preview_btn = QPushButton("←  Back to Preview")
        self._back_to_preview_btn.clicked.connect(lambda: self._go_to_step(2))
        self._open_out_btn = QPushButton("Open Output Folder")
        self._open_out_btn.clicked.connect(self._open_output_folder)

        self._pause_btn = QPushButton("Pause")
        self._pause_btn.setObjectName("warning")
        self._pause_btn.setMinimumHeight(40)
        self._pause_btn.setMinimumWidth(140)
        self._pause_btn.setVisible(False)
        self._pause_btn.clicked.connect(self._toggle_pause_execute)

        self._stop_btn = QPushButton("Stop")
        self._stop_btn.setObjectName("danger")
        self._stop_btn.setMinimumHeight(42)
        self._stop_btn.setMinimumWidth(120)
        self._stop_btn.setVisible(False)
        self._stop_btn.clicked.connect(self._stop_execute)

        self._execute_btn = QPushButton("Start Sorting Now")
        self._execute_btn.setObjectName("success")
        self._execute_btn.setMinimumHeight(42)
        self._execute_btn.setMinimumWidth(220)
        self._execute_btn.setEnabled(False)
        self._execute_btn.clicked.connect(self._start_execute)

        nav.addWidget(self._back_to_preview_btn)
        nav.addStretch()
        nav.addWidget(self._open_out_btn)
        nav.addWidget(self._pause_btn)
        nav.addWidget(self._stop_btn)
        nav.addWidget(self._execute_btn)
        outer.addLayout(nav)
        return wrapper

    # ------------------------------------------------------------------ Step Navigation & Themes
    def _go_to_step(self, step: int) -> None:
        # Auto-rebuild Preview plan seamlessly if layout/filters/modes changed after Scan!
        if step in (2, 3) and self._plan_dirty and self._scan_result is not None and self._worker is None:
            self._start_plan(advance_to_step=step)
            return

        if step != 2:
            self._inline_preview.release_media()

        self._current_step = step
        self._pages.setCurrentIndex(step)
        if step == 1:
            for w in (self._ext_chips, self._ignore_chips):
                if hasattr(w, "_flow"):
                    w._flow.invalidate()
            if hasattr(self, "_page2_content"):
                self._page2_content.updateGeometry()
                self._page2_content.adjustSize()
        elif step == 3:
            self._refresh_organize_folder_modes()

        hints = [
            "Folders & Layout",
            "Filter & Timeline",
            "Preview & Media Player",
            "Organize & Summary",
        ]
        self._titlebar.set_step_hint(hints[step])

        for idx, btn in enumerate(self._nav_buttons):
            btn.setProperty("active", "true" if idx == step else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._sync_rail_icons()

    def _toggle_theme(self) -> None:
        cur = self._settings.value("ui_theme_v2", "dark")
        nxt = "dark" if cur != "dark" else "offwhite"
        self._apply_theme(nxt)
        self._act_dark.setChecked(nxt == "dark")
        self._act_light.setChecked(nxt != "dark")

    def _apply_theme(self, theme_name: str) -> None:
        self._settings.setValue("ui_theme_v2", theme_name)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_stylesheet(theme_name))
        self._sync_theme_visuals()

    def _sync_theme_visuals(self) -> None:
        is_dark = self._settings.value("ui_theme_v2", "dark") == "dark"
        self._titlebar.update_theme_icons(is_dark)
        self._plan_list_view.set_dark_mode(is_dark)
        self._timeline_card.set_dark_mode(is_dark)
        self._chart_card.set_dark_mode(is_dark)
        self._summary_dashboard.set_dark_mode(is_dark)
        self._sync_global_action_cards()
        self._refresh_extra_inputs_ui()
        self._refresh_organize_folder_modes()
        self._sync_rail_icons()

    def _sync_rail_icons(self) -> None:
        is_dark = self._settings.value("ui_theme_v2", "dark") == "dark"
        muted = "#92a099" if is_dark else "#626e68"
        active = "#a7e3ce" if is_dark else "#145942"
        for idx, btn in enumerate(self._nav_buttons):
            icon_name = self._rail_meta[idx][0]
            color = active if idx == self._current_step else muted
            btn.setIcon(svg_icon(icon_name, color, 22))
        self._guide_rail_btn.setIcon(svg_icon("book", muted, 19))
        self._about_rail_btn.setIcon(svg_icon("info", muted, 19))

    # ------------------------------------------------------------------ Guide, Tour & Dialogs
    def _open_visual_guide(self) -> None:
        dlg = GuideDialog(parent=self)
        dlg.startInteractiveTour.connect(self._start_interactive_tour)
        dlg.exec()

    def _start_interactive_tour(self) -> None:
        if self._tour is not None:
            self._tour.finish()
            self._tour = None

        steps: list[TourStep] = [
            TourStep(
                "Add Multiple Input Folders & Pick Copy / Move",
                "Add one or multiple unsorted folders, then set green Copy or amber Move per folder (or Copy All / Move All in the header).",
                lambda: self._folder_card,
                lambda: self._go_to_step(0),
            ),
            TourStep(
                "Choose Separate Output Archive Folder",
                "Pick your destination archive here — existing Year/Month folders merge safely using compact cached SHA-256 history.",
                lambda: self._output_card,
                lambda: self._go_to_step(0),
            ),
            TourStep(
                "Folder Format, Test Mode & Reset",
                "Preview clean chronological paths like 2026/06-June, simulate safely with Test Mode, or reset Step 1 anytime.",
                lambda: self._layout_card,
                lambda: self._go_to_step(0),
            ),
            TourStep(
                "Scan Folders (With Pause & Safe Exit)",
                "MomentSort scans folders and camera metadata in parallel with built-in ExifTool, letting you Pause, Stop, or safely confirm exit.",
                lambda: self._scan_btn,
                lambda: self._go_to_step(0),
            ),
        ]

        if self._nav_buttons[1].isEnabled():
            steps.extend(
                [
                    TourStep(
                        "Calendar Picker & Timeline Range",
                        "Drag timeline handles or open 'Select Dates (Calendar)' to click or type exact Start & End dates.",
                        lambda: self._timeline_card,
                        lambda: self._go_to_step(1),
                    ),
                    TourStep(
                        "File Format & Dynamic Junk Pills",
                        "Click pills to toggle file formats. Junk categories only appear if screenshots, .trush, or system files are found.",
                        lambda: self._ext_card,
                        lambda: self._go_to_step(1),
                    ),
                    TourStep(
                        "Capture Date Breakdown",
                        "Shows how many files use Camera Date Taken versus fallback tiers. Uncheck a fallback tier if you only want camera-dated photos.",
                        lambda: self._tier_card,
                        lambda: self._go_to_step(1),
                    ),
                ]
            )

        if self._nav_buttons[2].isEnabled():
            steps.extend(
                [
                    TourStep(
                        "Interactive Preview Cards",
                        "Filter by Photos, Videos, Identical, or Conflicts, and check or uncheck any card to include or exclude it.",
                        lambda: self._preview_list_card,
                        lambda: self._go_to_step(2),
                    ),
                    TourStep(
                        "Built-in Image & Video Player",
                        "Click any card on the left to inspect photos or play videos directly inside MomentSort before organizing.",
                        lambda: self._preview_player_card,
                        lambda: self._go_to_step(2),
                    ),
                    TourStep(
                        "Graphical Summary, Modes & Rules",
                        "Review input, excluded, copy/move, and identical charts, tweak Copy/Move per folder right here without re-scanning, pick stacked rules, and run!",
                        lambda: self._summary_dashboard,
                        lambda: self._go_to_step(3),
                    ),
                ]
            )

        self._tour = TourOverlay(self.centralWidget(), steps)
        self._tour.closed.connect(lambda: setattr(self, "_tour", None))
        self._tour.show()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if os.name == "nt" and not self._win32_snap_applied:
            self._win32_snap_applied = True
            try:
                hwnd = int(self.winId())
                gwl_style = -16
                ws_thickframe = 0x00040000
                ws_maximizebox = 0x00010000
                ws_minimizebox = 0x00020000
                ws_caption = 0x00C00000
                cur = ctypes.windll.user32.GetWindowLongW(hwnd, gwl_style)
                ctypes.windll.user32.SetWindowLongW(
                    hwnd,
                    gwl_style,
                    cur | ws_thickframe | ws_maximizebox | ws_minimizebox | ws_caption,
                )
                ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0027)
            except Exception:
                pass

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "_titlebar"):
            self._titlebar.sync_maximize_icon()

    def nativeEvent(self, eventType, message):  # noqa: N802
        if os.name == "nt" and eventType == b"windows_generic_MSG":
            try:
                import ctypes.wintypes as wt

                msg = wt.MSG.from_address(int(message))
                if msg.message == 0x0083:  # WM_NCCALCSIZE: remove native title frame
                    return True, 0
                if msg.message == 0x0084 and not self.isMaximized():  # WM_NCHITTEST
                    pos = self.mapFromGlobal(QCursor.pos())
                    rect = self.rect()
                    margin = 6
                    on_left = pos.x() <= rect.left() + margin
                    on_right = pos.x() >= rect.right() - margin
                    on_top = pos.y() <= rect.top() + margin
                    on_bottom = pos.y() >= rect.bottom() - margin
                    if on_top and on_left:
                        return True, 13
                    if on_top and on_right:
                        return True, 14
                    if on_bottom and on_left:
                        return True, 16
                    if on_bottom and on_right:
                        return True, 17
                    if on_left:
                        return True, 10
                    if on_right:
                        return True, 11
                    if on_top:
                        return True, 12
                    if on_bottom:
                        return True, 15
            except Exception:
                pass
        return super().nativeEvent(eventType, message)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self._tour is not None and self._tour.isVisible():
            self._tour.setGeometry(self.centralWidget().rect())

    def _open_about_dialog(self) -> None:
        AboutDialog(
            exiftool_custom_path=self._exiftool_custom_path,
            exiftool_version=self._exiftool_version,
            parent=self,
        ).exec()

    def _warm_hardware_telemetry(self) -> None:
        def _probe() -> None:
            self._resource_manager.snapshot(refresh_gpu=True)

        threading.Thread(target=_probe, daemon=True).start()
        QTimer.singleShot(1600, lambda: self._update_perf_badge(refresh_gpu=False))

    def _update_perf_badge(self, refresh_gpu: bool = False) -> None:
        snap = self._resource_manager.snapshot(refresh_gpu=refresh_gpu)
        alloc = self._resource_manager.plan_allocation("exiftool", 500, refresh_gpu=False)
        mode_lbl = {
            PerformanceMode.AUTO_TURBO: "Auto ≥70%",
            PerformanceMode.FULL_BOOST: "Max 90%",
            PerformanceMode.BALANCED: "Balanced 50%",
        }[self._resource_manager.mode]
        gpu_short = f" • {snap.gpu_vendor}" if snap.gpu_vendor else ""
        self._perf_btn.setText(f"{alloc.workers}/{alloc.cpu_count} CPUs ({mode_lbl}){gpu_short}")
        gpu_tip = snap.gpu_name or "Standard display adapter"
        self._perf_btn.setToolTip(
            f"Adaptive Multi-CPU Pool: {alloc.reason}\n"
            f"Memory: {snap.ram_avail_mb:,} MB free / {snap.ram_total_mb:,} MB total\n"
            f"GPU: {gpu_tip}\nClick to configure concurrency policy."
        )

    def _active_op_elapsed(self) -> float:
        if self._op_start_ts is None:
            return 0.0
        now = time.monotonic()
        paused_cur = (now - self._op_pause_start) if self._op_pause_start is not None else 0.0
        return max(0.0, now - self._op_start_ts - self._op_paused_total - paused_cur)

    def _begin_op_timer(self, label: str, total: int = 0) -> None:
        self._op_label = label
        self._op_start_ts = time.monotonic()
        self._op_paused_total = 0.0
        self._op_pause_start = None
        self._op_done = 0
        self._op_total = max(0, total)
        self._timer_lbl.setVisible(True)
        self._refresh_op_timer_label()
        self._op_timer.start()

    def _update_op_timer_progress(self, done: int, total: int) -> None:
        self._op_done = max(0, done)
        if total > 0:
            self._op_total = total
        self._refresh_op_timer_label()

    def _pause_op_timer(self) -> None:
        if self._op_pause_start is None:
            self._op_pause_start = time.monotonic()
            self._refresh_op_timer_label()

    def _resume_op_timer(self) -> None:
        if self._op_pause_start is not None:
            self._op_paused_total += max(0.0, time.monotonic() - self._op_pause_start)
            self._op_pause_start = None
            self._refresh_op_timer_label()

    def _finish_op_timer(self, stopped: bool = False) -> str:
        elapsed = self._active_op_elapsed()
        self._op_timer.stop()
        self._op_start_ts = None
        self._op_pause_start = None
        txt = _format_duration(elapsed)
        if self._op_label:
            verb = "Stopped" if stopped else "Done"
            self._timer_lbl.setText(f"{self._op_label}: {verb} in {txt}")
            self._timer_lbl.setVisible(True)
        return txt

    def _refresh_op_timer_label(self) -> None:
        if self._op_start_ts is None:
            return
        elapsed = self._active_op_elapsed()
        el_str = _format_duration(elapsed)
        if self._op_pause_start is not None:
            self._timer_lbl.setText(f"Paused • Elapsed {el_str}")
            return
        eta_txt = ""
        if self._op_total > 0 and self._op_done >= 3 and self._op_done < self._op_total and elapsed >= 1.0:
            rem_sec = elapsed * (self._op_total - self._op_done) / self._op_done
            eta_txt = f"  •  ETA ~{_format_duration(rem_sec)}"
        elif self._op_total > 0:
            eta_txt = "  •  ETA estimating..."
        self._timer_lbl.setText(f"{self._op_label}: {el_str}{eta_txt}")

    def _open_performance_dialog(self) -> None:
        dlg = PerformanceDialog(self._resource_manager, parent=self)
        dlg.modeChanged.connect(lambda val: self._settings.setValue("performance_mode", val))
        dlg.exec()
        self._settings.setValue("performance_mode", self._resource_manager.mode.value)
        self._update_perf_badge()

    def _open_diagnostic_log(self) -> None:
        log_path = get_log_file_path()
        if not log_path.exists():
            configure_logging().info("Diagnostic log initialized.")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(log_path.resolve())))

    def _open_logs_folder(self) -> None:
        out_text = self._output_edit.text().strip()
        if not out_text:
            show_info(self, "Logs Folder", "Select an Output Folder first.")
            return
        logs_dir = Path(out_text) / ".momentsort_logs"
        target = logs_dir if logs_dir.is_dir() else Path(out_text)
        if not target.exists():
            show_info(self, "Logs Folder", f"Folder does not exist yet:\n{target}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target.resolve())))

    def _open_output_folder(self) -> None:
        out_text = self._output_edit.text().strip()
        if out_text and Path(out_text).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(out_text).resolve())))

    def _toggle_log_drawer(self) -> None:
        vis = not self._log_edit.isVisible()
        self._log_edit.setVisible(vis)
        self._toggle_log_btn.setText("Hide Detailed Log" if vis else "Show Detailed Log")

    # ------------------------------------------------------------------ Profiles & Settings
    def _save_profile_json(self) -> None:
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Save MomentSort Profile", "momentsort-profile.json", "JSON Files (*.json)"
        )
        if not chosen:
            return
        data = {
            "input_dir": self._input_edit.text().strip(),
            "input_dirs": [str(p) for p in self._collect_input_dirs()],
            "input_modes": {k: m.value for k, m in self._input_modes.items()},
            "output_dir": self._output_edit.text().strip(),
            "recursive": self._recursive_chk.isChecked(),
            "operation_mode": "move" if self._move_radio.isChecked() else "copy",
            "dry_run": self._dry_run_chk.isChecked(),
            "folder_template": self._template_edit.text().strip(),
            "unknown_folder": self._unknown_edit.text().strip(),
            "ignore_patterns": self._ignore_chips.selected_keys(),
            "included_extensions": self._ext_chips.selected_keys(),
            "conflict_policy": self._conflict_policy.value,
            "exact_match_policy": self._exact_policy.value,
            "preserve_timestamps": self._preserve_ts_chk.isChecked(),
        }
        Path(chosen).write_text(json.dumps(data, indent=2), encoding="utf-8")
        self._log(f"Saved profile to {chosen}")

    def _load_profile_json(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self, "Load MomentSort Profile", "", "JSON Files (*.json)"
        )
        if not chosen:
            return
        try:
            data = json.loads(Path(chosen).read_text(encoding="utf-8"))
        except Exception as exc:
            show_error(self, "Load Profile Failed", str(exc))
            return

        saved_extras = data.get("input_dirs")
        if isinstance(saved_extras, list) and saved_extras:
            self._input_edit.setText(str(saved_extras[0]))
            self._extra_input_dirs = [Path(p) for p in saved_extras[1:] if str(p).strip()]
        else:
            self._input_edit.setText(data.get("input_dir", ""))
            self._extra_input_dirs = []
        self._input_modes.clear()
        raw_modes = data.get("input_modes")
        if isinstance(raw_modes, dict):
            for k, v in raw_modes.items():
                try:
                    self._input_modes[str(k)] = OperationMode(str(v))
                except ValueError:
                    pass
        self._refresh_extra_inputs_ui()
        self._output_edit.setText(data.get("output_dir", ""))
        self._recursive_chk.setChecked(bool(data.get("recursive", True)))
        if data.get("operation_mode") == "move":
            self._move_radio.setChecked(True)
        else:
            self._copy_radio.setChecked(True)
        self._dry_run_chk.setChecked(bool(data.get("dry_run", False)))
        self._set_template_value(data.get("folder_template", "{YYYY}/{MM}-{MMMM}"))
        self._unknown_edit.setText(data.get("unknown_folder", "Unknown_Date"))
        if isinstance(data.get("ignore_patterns"), list):
            self._ignore_chips.set_selected_keys(set(data["ignore_patterns"]))
        if isinstance(data.get("included_extensions"), list):
            self._ext_chips.set_selected_keys(set(data["included_extensions"]))
        self._preserve_ts_chk.setChecked(bool(data.get("preserve_timestamps", True)))
        self._log(f"Loaded profile from {chosen}")

    def _reset_settings(self) -> None:
        self._settings.clear()
        self._set_template_value("{YYYY}/{MM}-{MMMM}")
        self._unknown_edit.setText("Unknown_Date")
        self._copy_radio.setChecked(True)
        self._dry_run_chk.setChecked(False)
        self._preserve_ts_chk.setChecked(True)
        self._select_conflict_policy(ConflictPolicy.DECISION_QUEUE, rebuild=False)
        self._select_exact_policy(ExactMatchPolicy.MATCH_FOLDER_MODE, rebuild=False)
        self._apply_theme("dark")
        self._act_dark.setChecked(True)
        self._log("Settings reset to defaults.")

    def _set_template_value(self, tpl: str) -> None:
        self._template_edit.setText(tpl)
        idx = self._preset_combo.findData(tpl)
        if idx >= 0:
            self._preset_combo.setCurrentIndex(idx)
        else:
            self._preset_combo.setCurrentIndex(self._preset_combo.count() - 1)

    def _load_settings(self) -> None:
        raw_extras = self._settings.value("extra_input_dirs_json", "[]")
        try:
            self._extra_input_dirs = [Path(p) for p in json.loads(str(raw_extras)) if str(p).strip()]
        except Exception:
            self._extra_input_dirs = []
        legacy_in = str(self._settings.value("input_dir", "")).strip()
        if legacy_in and all(self._norm_dir_key(p) != self._norm_dir_key(Path(legacy_in)) for p in self._extra_input_dirs):
            self._extra_input_dirs.insert(0, Path(legacy_in))
        self._input_edit.blockSignals(True)
        self._input_edit.setText("")
        self._input_edit.blockSignals(False)
        raw_modes = self._settings.value("input_modes_json", "{}")
        try:
            loaded_m = json.loads(str(raw_modes))
            self._input_modes = {
                str(k): OperationMode(str(v)) for k, v in loaded_m.items() if str(v) in ("copy", "move")
            }
        except Exception:
            self._input_modes = {}
        self._refresh_extra_inputs_ui()
        self._sync_global_action_cards()
        self._output_edit.setText(self._settings.value("output_dir", ""))
        saved_tpl = self._settings.value("folder_template", "{YYYY}/{MM}-{MMMM}")
        self._set_template_value(saved_tpl)
        self._unknown_edit.setText(self._settings.value("unknown_folder", "Unknown_Date"))

    def _save_settings(self) -> None:
        all_dirs = self._collect_input_dirs()
        self._settings.setValue("input_dir", "")
        self._settings.setValue(
            "extra_input_dirs_json",
            json.dumps([str(p) for p in all_dirs]),
        )
        self._settings.setValue(
            "input_modes_json",
            json.dumps({k: m.value for k, m in self._input_modes.items()}),
        )
        self._settings.setValue("output_dir", self._output_edit.text().strip())
        self._settings.setValue("folder_template", self._template_edit.text().strip())
        self._settings.setValue("unknown_folder", self._unknown_edit.text().strip())
        if self._exiftool_custom_path:
            self._settings.setValue("exiftool_path", self._exiftool_custom_path)

    def _log(self, text: str) -> None:
        self._log_edit.appendPlainText(text)
        configure_logging().info(text)

    def _set_busy(
        self,
        busy: bool,
        executing: bool = False,
        planning: bool = False,
        scanning: bool = False,
    ) -> None:
        self._scan_btn.setVisible(not scanning)
        self._scan_btn.setEnabled(not busy)
        if hasattr(self, "_scan_pause_btn"):
            self._scan_pause_btn.setVisible(scanning)
            self._scan_pause_btn.setEnabled(scanning)
            self._scan_pause_btn.setText("Pause Scan")
            self._scan_pause_btn.setObjectName("warning")
            self._scan_pause_btn.style().unpolish(self._scan_pause_btn)
            self._scan_pause_btn.style().polish(self._scan_pause_btn)
        if hasattr(self, "_scan_stop_btn"):
            self._scan_stop_btn.setVisible(scanning)
            self._scan_stop_btn.setEnabled(scanning)
            self._scan_stop_btn.setText("Stop Scan")
        if hasattr(self, "_back_to_folders_btn"):
            self._back_to_folders_btn.setEnabled(not busy)
        self._to_preview_btn.setVisible(not planning)
        self._to_preview_btn.setEnabled((not busy) and (self._scan_result is not None))
        if hasattr(self, "_plan_pause_btn"):
            self._plan_pause_btn.setVisible(planning)
            self._plan_pause_btn.setEnabled(planning)
            self._plan_pause_btn.setText("Pause")
            self._plan_pause_btn.setObjectName("warning")
            self._plan_pause_btn.style().unpolish(self._plan_pause_btn)
            self._plan_pause_btn.style().polish(self._plan_pause_btn)
        if hasattr(self, "_plan_cancel_btn"):
            self._plan_cancel_btn.setVisible(planning)
            self._plan_cancel_btn.setEnabled(planning)
            self._plan_cancel_btn.setText("Cancel")
        if hasattr(self, "_back_to_preview_btn"):
            self._back_to_preview_btn.setEnabled(not busy)
        for idx, btn in enumerate(self._nav_buttons):
            if busy:
                btn.setEnabled(idx == self._current_step)
            else:
                if idx == 0:
                    btn.setEnabled(True)
                elif idx == 1:
                    btn.setEnabled((self._scan_result is not None) and (not self._scan_dirty))
                else:
                    btn.setEnabled(bool(self._plan) and (not self._scan_dirty))
        self._execute_btn.setVisible(not executing)
        self._execute_btn.setEnabled((not busy) and bool(self._plan))
        if hasattr(self, "_pause_btn"):
            self._pause_btn.setVisible(executing)
            self._pause_btn.setEnabled(executing)
            self._pause_btn.setText("Pause")
            self._pause_btn.setObjectName("warning")
            self._pause_btn.style().unpolish(self._pause_btn)
            self._pause_btn.style().polish(self._pause_btn)
        if hasattr(self, "_stop_btn"):
            self._stop_btn.setVisible(executing)
            self._stop_btn.setEnabled(executing)
            self._stop_btn.setText("Stop")

    # ------------------------------------------------------------------ Helpers & Dynamic Filtering
    def _browse_input(self) -> None:
        dirs = self._collect_input_dirs()
        start_dir = str(dirs[-1]) if dirs else ""
        chosen = QFileDialog.getExistingDirectory(self, "Select Input Folder", start_dir)
        if chosen:
            self.add_input_dir(Path(chosen))

    def _add_typed_input_folder(self) -> None:
        txt = self._input_edit.text().strip()
        if txt:
            self._input_edit.blockSignals(True)
            self._input_edit.setText("")
            self._input_edit.blockSignals(False)
            self.add_input_dir(Path(txt))

    def _add_input_folder(self) -> None:
        txt = self._input_edit.text().strip()
        if txt:
            self._add_typed_input_folder()
            return
        dirs = self._collect_input_dirs()
        start_dir = str(dirs[-1]) if dirs else ""
        chosen = QFileDialog.getExistingDirectory(self, "Add Input Folder", start_dir)
        if not chosen:
            return
        self.add_input_dir(Path(chosen))

    def clear_input_dirs(self) -> None:
        """Clear all selected input folders and per-folder mode overrides."""
        self._input_edit.blockSignals(True)
        self._input_edit.setText("")
        self._input_edit.blockSignals(False)
        self._extra_input_dirs.clear()
        self._input_modes.clear()
        self._on_inputs_edited()

    def _reset_page1_defaults(self) -> None:
        """Reset Step 1 folders, action mode, and destination layout presets cleanly."""
        self._input_edit.blockSignals(True)
        self._input_edit.setText("")
        self._input_edit.blockSignals(False)
        self._extra_input_dirs.clear()
        self._input_modes.clear()
        self._output_edit.setText("")
        self._recursive_chk.setChecked(True)
        self._dry_run_chk.setChecked(False)
        self._on_global_mode_changed(OperationMode.COPY)
        self._set_template_value("{YYYY}/{MM}-{MMMM}")
        self._unknown_edit.setText("Unknown_Date")
        self._scan_result = None
        self._plan = []
        self._scan_dirty = False
        self._plan_dirty = False
        for idx in (1, 2, 3):
            self._nav_buttons[idx].setEnabled(False)
        self._update_template_preview()
        self._refresh_extra_inputs_ui()
        self._status_lbl.setText("Step 1 reset to defaults — select Input and Output folders to begin.")
        self._log("Reset Step 1 folders and layout to defaults.")

    @staticmethod
    def _norm_dir_key(folder: Path) -> str:
        return os.path.normcase(os.path.abspath(str(folder)))

    def _default_op_mode(self) -> OperationMode:
        return OperationMode.MOVE if self._move_radio.isChecked() else OperationMode.COPY

    def get_folder_mode(self, folder: Path) -> OperationMode:
        key = self._norm_dir_key(folder)
        return self._input_modes.get(key, self._default_op_mode())

    def set_folder_mode(self, folder: Path, mode: OperationMode) -> None:
        key = self._norm_dir_key(folder)
        self._input_modes[key] = mode
        self._sync_global_action_cards()
        self._refresh_extra_inputs_ui()
        self._refresh_organize_folder_modes()
        self._sync_existing_plan_modes()

    def _sync_global_action_cards(self) -> None:
        """Keep Copy All / Move All header pills & mixed-mode banner aligned with per-folder modes."""
        dirs = self._collect_input_dirs()
        is_dark = self._settings.value("ui_theme_v2", "dark") == "dark"
        inactive_pill = (
            f"QPushButton {{ background: transparent; color: {'#a3b2ab' if is_dark else '#516059'}; "
            f"border: 1px solid {'#36463f' if is_dark else '#c9d4ce'}; border-radius: 7px; "
            f"padding: 3px 12px; font-size: 11px; font-weight: 600; }}"
            f"QPushButton:hover {{ border-color: #34a882; color: {'#ffffff' if is_dark else '#141a17'}; }}"
        )
        copy_active_pill = (
            "QPushButton { background-color: #1f7a5c; color: #ffffff; border: 1px solid #34a882; "
            "border-radius: 7px; padding: 3px 14px; font-size: 11px; font-weight: 700; }"
        )
        move_active_pill = (
            "QPushButton { background-color: #b45309; color: #ffffff; border: 1px solid #f59e0b; "
            "border-radius: 7px; padding: 3px 14px; font-size: 11px; font-weight: 700; }"
        )

        if dirs:
            modes = [self.get_folder_mode(d) for d in dirs]
            unique = set(modes)
            self._copy_radio.blockSignals(True)
            self._move_radio.blockSignals(True)
            if len(unique) > 1:
                self._copy_radio.setChecked(False)
                self._move_radio.setChecked(False)
                if hasattr(self, "_mixed_mode_badge"):
                    c_cnt = sum(1 for m in modes if m == OperationMode.COPY)
                    m_cnt = sum(1 for m in modes if m == OperationMode.MOVE)
                    self._mixed_mode_badge.setText(f"Custom Mix: {c_cnt} Copy • {m_cnt} Move")
                    self._mixed_mode_badge.setVisible(True)
            else:
                only = next(iter(unique))
                self._copy_radio.setChecked(only == OperationMode.COPY)
                self._move_radio.setChecked(only == OperationMode.MOVE)
                if hasattr(self, "_mixed_mode_badge"):
                    self._mixed_mode_badge.setVisible(False)
            self._copy_radio.blockSignals(False)
            self._move_radio.blockSignals(False)
        else:
            if hasattr(self, "_mixed_mode_badge"):
                self._mixed_mode_badge.setVisible(False)

        self._copy_radio.setStyleSheet(copy_active_pill if self._copy_radio.isChecked() else inactive_pill)
        self._move_radio.setStyleSheet(move_active_pill if self._move_radio.isChecked() else inactive_pill)
        if hasattr(self, "_org_copy_all_btn") and hasattr(self, "_org_move_all_btn"):
            self._org_copy_all_btn.setStyleSheet(copy_active_pill if self._copy_radio.isChecked() else inactive_pill)
            self._org_move_all_btn.setStyleSheet(move_active_pill if self._move_radio.isChecked() else inactive_pill)

    def _on_global_mode_changed(self, mode: OperationMode) -> None:
        # Apply Copy All / Move All cleanly to every selected folder & live preview items
        self._copy_radio.blockSignals(True)
        self._move_radio.blockSignals(True)
        self._copy_radio.setChecked(mode == OperationMode.COPY)
        self._move_radio.setChecked(mode == OperationMode.MOVE)
        self._copy_radio.blockSignals(False)
        self._move_radio.blockSignals(False)
        for d in self._collect_input_dirs():
            self._input_modes[self._norm_dir_key(d)] = mode
        self._sync_global_action_cards()
        self._refresh_extra_inputs_ui()
        self._refresh_organize_folder_modes()
        self._sync_existing_plan_modes()

    def _sync_existing_plan_modes(self) -> None:
        """Immediately reflect per-folder Copy vs Move edits inside Preview cards & Organize Summary."""
        if not self._plan:
            return
        default_mode = self._default_op_mode()
        for item in self._plan:
            root = item.source_file.source_root or (
                self._collect_input_dirs()[0] if self._collect_input_dirs() else item.source_file.path.parent
            )
            m = self._input_modes.get(self._norm_dir_key(root), default_mode)
            if item.action in ("copy", "move"):
                item.action = "move" if m == OperationMode.MOVE else "copy"
            elif (
                self._exact_policy == ExactMatchPolicy.MATCH_FOLDER_MODE
                and item.action in ("skip_identical", "delete_duplicate")
            ):
                if m == OperationMode.MOVE:
                    item.action = "delete_duplicate"
                    item.reason = "Move mode: duplicate already exists in output — removing from input"
                else:
                    item.action = "skip_identical"
                    item.reason = "Copy mode: identical copy already exists (safe auto-skip)"
        self._refresh_plan_summary_and_cards()

    def _on_inputs_edited(self) -> None:
        self._sync_global_action_cards()
        self._refresh_extra_inputs_ui()
        if self._scan_result is not None:
            self._scan_dirty = True
            self._plan = []
            self._plan_dirty = False
            self._nav_buttons[1].setEnabled(False)
            self._nav_buttons[2].setEnabled(False)
            self._nav_buttons[3].setEnabled(False)
            self._status_lbl.setText("Input folder options changed — click 'Scan Input Folders' to refresh.")

    def _mark_plan_dirty(self) -> None:
        if self._plan:
            self._plan_dirty = True
            self._status_lbl.setText("Options updated — Preview will auto-refresh when opened.")

    def add_input_dir(self, folder: Path) -> None:
        """Append an input folder cleanly into the unified list without duplicates."""
        primary = self._input_edit.text().strip()
        if primary:
            # Promote any manually typed path into _extra_input_dirs so the picker box stays clean
            p_path = Path(primary)
            p_key = self._norm_dir_key(p_path)
            if all(self._norm_dir_key(e) != p_key for e in self._extra_input_dirs):
                self._extra_input_dirs.insert(0, p_path)
                self._input_modes.setdefault(p_key, self._default_op_mode())
            self._input_edit.blockSignals(True)
            self._input_edit.setText("")
            self._input_edit.blockSignals(False)

        norm_new = self._norm_dir_key(folder)
        if any(self._norm_dir_key(p) == norm_new for p in self._extra_input_dirs):
            return
        self._extra_input_dirs.append(folder)
        self._input_modes.setdefault(norm_new, self._default_op_mode())
        self._on_inputs_edited()

    def remove_input_dir(self, folder: Path) -> None:
        norm_rm = self._norm_dir_key(folder)
        self._input_modes.pop(norm_rm, None)
        primary = self._input_edit.text().strip()
        if primary and self._norm_dir_key(Path(primary)) == norm_rm:
            if self._extra_input_dirs:
                nxt = self._extra_input_dirs.pop(0)
                self._input_edit.blockSignals(True)
                self._input_edit.setText(str(nxt))
                self._input_edit.blockSignals(False)
            else:
                self._input_edit.blockSignals(True)
                self._input_edit.setText("")
                self._input_edit.blockSignals(False)
        else:
            self._extra_input_dirs = [p for p in self._extra_input_dirs if self._norm_dir_key(p) != norm_rm]
        self._on_inputs_edited()

    def _collect_input_dirs(self) -> list[Path]:
        dirs: list[Path] = []
        seen: set[str] = set()
        candidates: list[str] = []
        primary = self._input_edit.text().strip()
        if primary:
            candidates.append(primary)
        candidates.extend(str(p) for p in self._extra_input_dirs)
        for raw in candidates:
            if not raw.strip():
                continue
            key = self._norm_dir_key(Path(raw))
            if key not in seen:
                seen.add(key)
                dirs.append(Path(raw))
        return dirs

    @staticmethod
    def _format_folder_parts(folder: Path) -> tuple[str, str, str]:
        """Return (display_name, location_badge, clean_breadcrumb_parent) cross-platform."""
        name = folder.name or str(folder)
        drive = folder.drive
        if drive:
            if drive.startswith("\\\\"):
                badge = "Network"
            else:
                badge = f"{drive.rstrip('\\/')} Drive"
        elif str(folder).startswith("/Volumes/"):
            vols = [pt for pt in folder.parts if pt not in ("/", "Volumes")]
            badge = vols[0] if vols else "Volume"
        else:
            badge = "Local"

        parent = folder.parent
        if parent == folder:
            breadcrumb = "Drive Root"
        else:
            segs: list[str] = []
            for pt in parent.parts:
                cleaned = pt.rstrip("\\/")
                if not cleaned:
                    cleaned = "/"
                segs.append(cleaned)
            breadcrumb = "  ›  ".join(segs) if segs else str(parent)
        return name, badge, breadcrumb

    @classmethod
    def _format_breadcrumb_inline(cls, path_str: str) -> str:
        """Render a full path cleanly with chevron separators for preview banners."""
        clean = path_str.strip()
        if not clean:
            return "<Output>"
        p = Path(clean)
        segs: list[str] = []
        for pt in p.parts:
            part = pt.rstrip("\\/")
            segs.append(part if part else "/")
        return "  ›  ".join(segs) if segs else clean

    def _refresh_extra_inputs_ui(self) -> None:
        while self._extra_inputs_layout.count():
            child = self._extra_inputs_layout.takeAt(0)
            w = child.widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        dirs = self._collect_input_dirs()
        if not dirs:
            self._extra_inputs_wrap.setVisible(False)
            self._extra_inputs_wrap.updateGeometry()
            return

        is_dark = self._settings.value("ui_theme_v2", "dark") == "dark"
        box_bg = "#141a18" if is_dark else "#f8faf9"
        box_bdr = "#2b3732" if is_dark else "#d6dfd9"
        row_bg = "#1b2421" if is_dark else "#ffffff"
        row_bdr = "#2d3b35" if is_dark else "#dce4df"
        num_bg = "#1b332b" if is_dark else "#e6f4ee"
        num_fg = "#9ce0c5" if is_dark else "#145942"
        badge_bg = "#232e2a" if is_dark else "#eef3f0"
        badge_fg = "#b4c3bc" if is_dark else "#45544d"
        badge_bdr = "#35453e" if is_dark else "#d3ddd7"
        txt_fg = "#edf2ef" if is_dark else "#141a17"
        sub_fg = "#8f9e97" if is_dark else "#63726b"
        inactive_pill = (
            f"QPushButton {{ background: transparent; color: {'#a3b2ab' if is_dark else '#516059'}; "
            f"border: 1px solid {'#36463f' if is_dark else '#c9d4ce'}; border-radius: 7px; "
            f"padding: 3px 12px; font-size: 11px; font-weight: 600; }}"
            f"QPushButton:hover {{ border-color: #34a882; color: {'#ffffff' if is_dark else '#141a17'}; }}"
        )
        clear_pill = (
            f"QPushButton {{ background: transparent; color: {'#e59898' if is_dark else '#9f2d2d'}; "
            f"border: 1px solid {'#523535' if is_dark else '#e7c6c6'}; border-radius: 7px; "
            f"padding: 3px 12px; font-size: 11px; font-weight: 600; }}"
            f"QPushButton:hover {{ background: {'#3a2222' if is_dark else '#fdf2f2'}; border-color: #c94a4a; }}"
        )
        rm_pill = (
            f"QPushButton {{ background: transparent; color: {'#a3b2ab' if is_dark else '#63726b'}; "
            f"border: 1px solid {'#36463f' if is_dark else '#cfd9d4'}; border-radius: 7px; "
            f"padding: 0px; font-size: 13px; font-weight: 700; }}"
            f"QPushButton:hover {{ background: {'#3a2222' if is_dark else '#fdf2f2'}; "
            f"border-color: #c94a4a; color: {'#fda4a4' if is_dark else '#b91c1c'}; }}"
        )
        copy_active_pill = (
            "QPushButton { background-color: #1f7a5c; color: #ffffff; border: 1px solid #34a882; "
            "border-radius: 7px; padding: 3px 14px; font-size: 11px; font-weight: 700; }"
        )
        move_active_pill = (
            "QPushButton { background-color: #b45309; color: #ffffff; border: 1px solid #f59e0b; "
            "border-radius: 7px; padding: 3px 14px; font-size: 11px; font-weight: 700; }"
        )

        self._extra_inputs_wrap.setStyleSheet(
            f"QFrame#extraInputsBox {{ background-color: {box_bg}; border: 1px solid {box_bdr}; border-radius: 10px; }}"
        )

        # Toolbar row with folder count + Clear List button (Copy All / Move All live in Source Input header)
        top_bar = QWidget()
        top_bar.setMinimumHeight(32)
        tb_lay = QHBoxLayout(top_bar)
        tb_lay.setContentsMargins(2, 0, 2, 4)
        tb_lay.setSpacing(8)
        noun = "folder" if len(dirs) == 1 else "folders"
        hdr = QLabel(f"Selected Input Folders ({len(dirs)} {noun} — pick Copy or Move per folder)")
        hdr.setStyleSheet(f"font-size: 12px; font-weight: 700; color: {txt_fg}; border: none; background: transparent;")
        tb_lay.addWidget(hdr)
        tb_lay.addStretch()

        clear_all_btn = QPushButton("Clear List")
        clear_all_btn.setFixedHeight(26)
        clear_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_all_btn.setToolTip("Remove all selected input folders")
        clear_all_btn.setStyleSheet(clear_pill)
        clear_all_btn.clicked.connect(self.clear_input_dirs)

        tb_lay.addWidget(clear_all_btn)
        self._extra_inputs_layout.addWidget(top_bar)

        rows_scroll = QScrollArea()
        rows_scroll.setFrameShape(QFrame.Shape.NoFrame)
        rows_scroll.setWidgetResizable(True)
        rows_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        rows_scroll.viewport().setAutoFillBackground(False)
        rows_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        rows_holder = QWidget()
        rows_holder.setAutoFillBackground(False)
        rows_lay = QVBoxLayout(rows_holder)
        rows_lay.setContentsMargins(0, 0, 4 if len(dirs) > 4 else 0, 0)
        rows_lay.setSpacing(5)

        for idx, p in enumerate(dirs, start=1):
            row_card = QFrame()
            row_card.setMinimumHeight(44)
            row_card.setStyleSheet(
                f"QFrame {{ background-color: {row_bg}; border: 1px solid {row_bdr}; border-radius: 9px; }}"
            )
            rl = QHBoxLayout(row_card)
            rl.setContentsMargins(10, 5, 8, 5)
            rl.setSpacing(10)

            idx_badge = QLabel(f"{idx:02d}")
            idx_badge.setFixedSize(26, 26)
            idx_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            idx_badge.setStyleSheet(
                f"background-color: {num_bg}; color: {num_fg}; border: none; "
                "border-radius: 8px; font-size: 11px; font-weight: 700;"
            )

            folder_name, drive_badge, crumb_parent = self._format_folder_parts(p)
            info_col = QVBoxLayout()
            info_col.setContentsMargins(0, 0, 0, 0)
            info_col.setSpacing(2)

            title_line = QHBoxLayout()
            title_line.setContentsMargins(0, 0, 0, 0)
            title_line.setSpacing(6)
            name_lbl = QLabel(folder_name)
            name_lbl.setToolTip(str(p))
            name_lbl.setStyleSheet(
                f"color: {txt_fg}; border: none; background: transparent; font-size: 13px; font-weight: 700;"
            )
            drv_lbl = QLabel(drive_badge)
            drv_lbl.setStyleSheet(
                f"background-color: {badge_bg}; color: {badge_fg}; border: 1px solid {badge_bdr}; "
                "border-radius: 5px; padding: 1px 6px; font-size: 10px; font-weight: 600;"
            )
            title_line.addWidget(name_lbl)
            title_line.addWidget(drv_lbl)
            title_line.addStretch()

            crumb_lbl = QLabel(crumb_parent)
            crumb_lbl.setToolTip(str(p))
            crumb_lbl.setStyleSheet(
                f"color: {sub_fg}; border: none; background: transparent; font-size: 11px; font-weight: 500;"
            )
            info_col.addLayout(title_line)
            info_col.addWidget(crumb_lbl)

            cur_m = self.get_folder_mode(p)
            copy_pill = QPushButton("Copy")
            copy_pill.setFixedHeight(26)
            copy_pill.setCursor(Qt.CursorShape.PointingHandCursor)
            copy_pill.setToolTip("Keep originals safe inside this folder")
            copy_pill.setStyleSheet(copy_active_pill if cur_m == OperationMode.COPY else inactive_pill)
            copy_pill.clicked.connect(lambda _c=False, target=p: self.set_folder_mode(target, OperationMode.COPY))

            move_pill = QPushButton("Move")
            move_pill.setFixedHeight(26)
            move_pill.setCursor(Qt.CursorShape.PointingHandCursor)
            move_pill.setToolTip("Move originals out of this folder into Output")
            move_pill.setStyleSheet(move_active_pill if cur_m == OperationMode.MOVE else inactive_pill)
            move_pill.clicked.connect(lambda _c=False, target=p: self.set_folder_mode(target, OperationMode.MOVE))

            rm_btn = QPushButton("✕")
            rm_btn.setFixedSize(26, 26)
            rm_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            rm_btn.setToolTip("Remove this folder from list")
            rm_btn.setStyleSheet(rm_pill)
            rm_btn.clicked.connect(lambda _chk=False, target=p: self.remove_input_dir(target))

            rl.addWidget(idx_badge)
            rl.addLayout(info_col, stretch=1)
            rl.addWidget(copy_pill)
            rl.addWidget(move_pill)
            rl.addWidget(rm_btn)
            rows_lay.addWidget(row_card)

        rows_scroll.setWidget(rows_holder)
        rows_scroll.setFixedHeight(min(168, len(dirs) * 50))
        self._extra_inputs_layout.addWidget(rows_scroll)

        self._extra_inputs_wrap.setVisible(True)
        self._extra_inputs_layout.activate()
        self._extra_inputs_wrap.updateGeometry()
        self._refresh_organize_folder_modes()

    def _refresh_organize_folder_modes(self) -> None:
        """Render compact live per-folder Copy/Move switcher chips on Step 4 Organize."""
        if not hasattr(self, "_organize_modes_flow"):
            return
        while self._organize_modes_flow.count():
            child = self._organize_modes_flow.takeAt(0)
            w = child.widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        dirs = self._collect_input_dirs()
        if not dirs:
            self._organize_modes_card.setVisible(False)
            return

        is_dark = self._settings.value("ui_theme_v2", "dark") == "dark"
        chip_bg = "#1b2421" if is_dark else "#f8faf9"
        chip_bdr = "#2d3b35" if is_dark else "#d6dfd9"
        txt_fg = "#edf2ef" if is_dark else "#141a17"
        inactive_pill = (
            f"QPushButton {{ background: transparent; color: {'#a3b2ab' if is_dark else '#516059'}; "
            f"border: 1px solid {'#36463f' if is_dark else '#c9d4ce'}; border-radius: 6px; "
            f"padding: 2px 9px; font-size: 10px; font-weight: 600; }}"
            f"QPushButton:hover {{ border-color: #34a882; color: {'#ffffff' if is_dark else '#141a17'}; }}"
        )
        copy_active_pill = (
            "QPushButton { background-color: #1f7a5c; color: #ffffff; border: 1px solid #34a882; "
            "border-radius: 6px; padding: 2px 9px; font-size: 10px; font-weight: 700; }"
        )
        move_active_pill = (
            "QPushButton { background-color: #b45309; color: #ffffff; border: 1px solid #f59e0b; "
            "border-radius: 6px; padding: 2px 9px; font-size: 10px; font-weight: 700; }"
        )

        self._sync_global_action_cards()
        for idx, p in enumerate(dirs, start=1):
            pill_box = QFrame()
            pill_box.setStyleSheet(
                f"QFrame {{ background-color: {chip_bg}; border: 1px solid {chip_bdr}; border-radius: 8px; }}"
            )
            pl = QHBoxLayout(pill_box)
            pl.setContentsMargins(8, 4, 6, 4)
            pl.setSpacing(6)

            folder_name, drive_badge, _ = self._format_folder_parts(p)
            lbl = QLabel(f"{idx:02d}  {folder_name} ({drive_badge})")
            lbl.setToolTip(str(p))
            lbl.setStyleSheet(
                f"color: {txt_fg}; border: none; background: transparent; font-size: 11px; font-weight: 700;"
            )

            cur_m = self.get_folder_mode(p)
            cp = QPushButton("Copy")
            cp.setFixedHeight(22)
            cp.setCursor(Qt.CursorShape.PointingHandCursor)
            cp.setStyleSheet(copy_active_pill if cur_m == OperationMode.COPY else inactive_pill)
            cp.clicked.connect(lambda _c=False, target=p: self.set_folder_mode(target, OperationMode.COPY))

            mv = QPushButton("Move")
            mv.setFixedHeight(22)
            mv.setCursor(Qt.CursorShape.PointingHandCursor)
            mv.setStyleSheet(move_active_pill if cur_m == OperationMode.MOVE else inactive_pill)
            mv.clicked.connect(lambda _c=False, target=p: self.set_folder_mode(target, OperationMode.MOVE))

            pl.addWidget(lbl)
            pl.addWidget(cp)
            pl.addWidget(mv)
            self._organize_modes_flow.addWidget(pill_box)

        self._organize_modes_card.setVisible(True)
        self._organize_modes_flow.invalidate()
        self._organize_modes_holder.updateGeometry()
        self._organize_modes_card.updateGeometry()

    def _browse_output(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Select Output Folder", self._output_edit.text())
        if chosen:
            self._output_edit.setText(chosen)

    def _browse_exiftool(self) -> None:
        file_filter = (
            "ExifTool (exiftool.exe);;All Files (*)"
            if os.name == "nt"
            else "ExifTool (exiftool*);;All Files (*)"
        )
        chosen, _ = QFileDialog.getOpenFileName(
            self, "Locate ExifTool Executable", "", file_filter
        )
        if chosen:
            self._exiftool_custom_path = chosen
            self._settings.setValue("exiftool_path", chosen)

    def _on_preset_changed(self) -> None:
        data = self._preset_combo.currentData()
        if data and data != "__CUSTOM__":
            self._template_edit.setText(data)

    def _update_template_preview(self) -> None:
        ok, preview = validate_folder_template(self._template_edit.text())
        out_root = self._format_breadcrumb_inline(self._output_edit.text())
        preview_crumbs = "  ›  ".join(part for part in preview.replace("\\", "/").split("/") if part)
        if ok:
            self._template_preview_lbl.setObjectName("badgeInfo")
            self._template_preview_lbl.setText(
                f"Destination Preview:   {out_root}  ›  {preview_crumbs}  ›  IMG_001.jpg"
            )
        else:
            self._template_preview_lbl.setObjectName("badgeWarn")
            self._template_preview_lbl.setText(f"Invalid template: {preview}")
        self._template_preview_lbl.style().unpolish(self._template_preview_lbl)
        self._template_preview_lbl.style().polish(self._template_preview_lbl)

    def _select_media_extensions_only(self) -> None:
        if not self._scan_result:
            return
        media = {ext for ext in self._scan_result.extension_counts if ext in COMMON_MEDIA_EXTENSIONS}
        self._ext_chips.set_selected_keys(media)

    def _toggle_all_extensions(self) -> None:
        self._ext_chips.select_all(not self._ext_chips.has_any_selected())

    def _toggle_all_ignores(self) -> None:
        self._ignore_chips.select_all(not self._ignore_chips.has_any_selected())

    def _sync_chip_toggle_labels(self) -> None:
        self._ext_toggle_btn.setText("Deselect All" if self._ext_chips.has_any_selected() else "Select All")
        has_ign_chips = bool(self._ignore_chips._chips)
        self._ignore_toggle_btn.setVisible(has_ign_chips)
        if has_ign_chips:
            self._ignore_toggle_btn.setText(
                "Disable All" if self._ignore_chips.has_any_selected() else "Enable All"
            )

    def _get_active_filtered_files(self) -> list:
        """Return files matching current extension and ignore chip selections."""
        if not self._scan_result:
            return []
        allowed = set(self._ext_chips.selected_keys())
        ign = self._ignore_chips.selected_keys()
        if not allowed:
            return []
        return [
            f
            for f in self._scan_result.files
            if f.extension.lower() in allowed and not (ign and matches_ignore_pattern(f.relative_path, ign))
        ]

    def _enabled_tiers_set(self) -> set[DateTier]:
        if not self._tier_checkboxes:
            return set(DateTier)
        return {tier for tier, chk in self._tier_checkboxes.items() if chk.isChecked()}

    def _rebuild_tier_cards(self) -> None:
        """Show mutually exclusive non-zero capture date tiers with clear checkboxes."""
        if not self._scan_result:
            return
        prev_checked = {tier: chk.isChecked() for tier, chk in self._tier_checkboxes.items()}

        while self._tier_rows_layout.count():
            child = self._tier_rows_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()
        self._tier_checkboxes.clear()

        active_files = self._get_active_filtered_files()
        summaries = compute_tier_summaries(active_files)
        if not summaries:
            empty = QLabel("No files match the active format and ignore filters.")
            empty.setObjectName("subheading")
            self._tier_rows_layout.addWidget(empty)
            return

        total = len(active_files)
        for s in summaries:
            row = QFrame()
            row.setObjectName("tierRow")
            row.setStyleSheet(
                "QFrame#tierRow { border: 1px solid rgba(128,140,134,0.22); border-radius: 8px; padding: 4px 8px; }"
            )
            rl = QHBoxLayout(row)
            rl.setContentsMargins(6, 4, 6, 4)

            chk = QCheckBox(f"{s.display_name}")
            chk.setChecked(prev_checked.get(s.tier, True))
            chk.setStyleSheet("font-weight: 600;")
            chk.toggled.connect(lambda _v: self._refresh_timeline_dates())

            desc = QLabel(s.description)
            desc.setObjectName("subheading")

            cnt_txt = f"{s.file_count}/{total} files"
            if s.gps_matched_count > 0:
                cnt_txt += f"  •  {s.gps_matched_count} GPS verified"
            cnt_lbl = QLabel(cnt_txt)
            cnt_lbl.setObjectName("badgeInfo")

            rl.addWidget(chk)
            rl.addSpacing(8)
            rl.addWidget(desc, stretch=1)
            rl.addWidget(cnt_lbl)
            self._tier_rows_layout.addWidget(row)
            self._tier_checkboxes[s.tier] = chk

    def _on_filter_criteria_changed(self) -> None:
        known = {pat for _lbl, pat, _d in IGNORE_PRESET_ITEMS}
        self._custom_ignore_keys |= set(self._ignore_chips._chips.keys()) - known
        self._sync_chip_toggle_labels()
        self._rebuild_tier_cards()
        self._refresh_timeline_dates()
        self._mark_plan_dirty()

    def _select_conflict_policy(self, pol: ConflictPolicy, rebuild: bool = True) -> None:
        self._conflict_policy = pol
        for k, btn in self._conflict_btns.items():
            btn.setChecked(k == pol)
        if not (rebuild and self._scan_result and self._plan):
            return
        # Update conflict actions instantaneously in memory unless auto-rename paths (_1, _2) change
        has_renamed = any(it.action == "rename" for it in self._plan)
        if pol == ConflictPolicy.RENAME or has_renamed:
            self._start_plan(advance_to_preview=False)
            return
        updated = False
        for it in self._plan:
            if it.conflict is not None or it.action in ("conflict_pending", "overwrite", "skip_conflict"):
                if it.conflict is not None and it.conflict.same_sha256 and self._exact_policy != ExactMatchPolicy.FOLLOW_CONFLICT_POLICY:
                    continue
                if pol == ConflictPolicy.DECISION_QUEUE:
                    it.action = "conflict_pending"
                    it.reason = "Same filename exists with different content"
                elif pol == ConflictPolicy.OVERWRITE:
                    it.action = "overwrite"
                    it.reason = "Conflict policy: Overwrite existing file"
                elif pol == ConflictPolicy.SKIP:
                    it.action = "skip_conflict"
                    it.reason = "Conflict policy: Skip incoming file"
                updated = True
        if updated:
            self._refresh_plan_summary_and_cards()

    def _select_exact_policy(self, pol: ExactMatchPolicy, rebuild: bool = True) -> None:
        self._exact_policy = pol
        for k, btn in self._exact_btns.items():
            btn.setChecked(k == pol)
        if not (rebuild and self._scan_result and self._plan):
            return
        if pol in (
            ExactMatchPolicy.MATCH_FOLDER_MODE,
            ExactMatchPolicy.AUTO_SKIP,
            ExactMatchPolicy.DELETE_SOURCE_DUPLICATE,
        ):
            default_mode = self._default_op_mode()
            can_sync_live = not any(
                it.conflict is not None and it.conflict.same_sha256 and it.action not in ("skip_identical", "delete_duplicate")
                for it in self._plan
            )
            if can_sync_live:
                for it in self._plan:
                    if it.action in ("skip_identical", "delete_duplicate"):
                        if pol == ExactMatchPolicy.AUTO_SKIP:
                            it.action = "skip_identical"
                            it.reason = "Auto-skip 100% identical file"
                        elif pol == ExactMatchPolicy.DELETE_SOURCE_DUPLICATE:
                            it.action = "delete_duplicate"
                            it.reason = "Exact duplicate in output — deleting duplicate from Input"
                        else:
                            root = it.source_file.source_root or (
                                self._collect_input_dirs()[0] if self._collect_input_dirs() else it.source_file.path.parent
                            )
                            m = self._input_modes.get(self._norm_dir_key(root), default_mode)
                            if m == OperationMode.MOVE:
                                it.action = "delete_duplicate"
                                it.reason = "Move mode: duplicate already exists in output — removing from input"
                            else:
                                it.action = "skip_identical"
                                it.reason = "Copy mode: identical copy already exists (safe auto-skip)"
                self._refresh_plan_summary_and_cards()
                return
        self._start_plan(advance_to_preview=False)

    def _build_config(self) -> Optional[SortConfig]:
        in_dirs = self._collect_input_dirs()
        out_dir = Path(self._output_edit.text().strip())
        if not in_dirs or not all(d.is_dir() for d in in_dirs):
            show_warning(self, "Invalid Input", "Please select valid Input Folder(s).")
            return None
        if not str(out_dir):
            show_warning(self, "Invalid Output", "Please select an Output Folder.")
            return None

        ok, msg = validate_folder_template(self._template_edit.text())
        if not ok:
            show_warning(self, "Invalid Folder Template", msg)
            return None

        d_from, d_to = self._timeline_card.selected_range()
        mode = self._default_op_mode()
        modes_map = {
            self._norm_dir_key(d): self.get_folder_mode(d)
            for d in in_dirs
        }
        return SortConfig(
            input_dir=in_dirs[0],
            input_dirs=in_dirs,
            input_modes=modes_map,
            output_dir=out_dir,
            recursive=self._recursive_chk.isChecked(),
            operation_mode=mode,
            folder_template=self._template_edit.text().strip(),
            unknown_folder=self._unknown_edit.text().strip() or "Unknown_Date",
            included_extensions=self._ext_chips.selected_keys(),
            ignore_patterns=self._ignore_chips.selected_keys(),
            enabled_tiers=self._enabled_tiers_set(),
            tag_priority=[],
            conflict_policy=self._conflict_policy,
            exact_match_policy=self._exact_policy,
            date_from=d_from,
            date_to=d_to,
            include_undated=self._timeline_card.include_undated(),
            dry_run=self._dry_run_chk.isChecked(),
            preserve_timestamps=self._preserve_ts_chk.isChecked(),
        )

    # ------------------------------------------------------------------ Scan -> Step 2
    def _start_scan(self) -> None:
        in_dirs = self._collect_input_dirs()
        if not in_dirs:
            show_warning(self, "Invalid Input", "Please select a valid Input Folder first.")
            return
        missing = [str(d) for d in in_dirs if not d.is_dir()]
        if missing:
            show_warning(
                self,
                "Invalid Input Folder",
                "These input folders do not exist:\n" + "\n".join(missing),
            )
            return
        if not self._output_edit.text().strip():
            show_warning(self, "Invalid Output", "Please select an Output Folder first.")
            return

        self._save_settings()
        out_dir = Path(self._output_edit.text().strip())
        self._plan = []
        self._plan_dirty = False
        self._scan_dirty = False
        self._last_summary = None
        self._scan_controller = ExecutionController()
        self._set_busy(True, scanning=True)
        self._progress_bar.setRange(0, 0)
        self._begin_op_timer("Scan", 0)
        self._status_lbl.setText(
            f"Scanning {len(in_dirs)} input folder(s) and reading camera metadata..."
        )
        self._log("Scanning: " + "; ".join(str(d) for d in in_dirs))

        worker = _ScanWorker(
            input_dirs=in_dirs,
            output_dir=out_dir,
            recursive=self._recursive_chk.isChecked(),
            exiftool_path=self._exiftool_custom_path,
            resource_manager=self._resource_manager,
            controller=self._scan_controller,
        )
        worker.progress.connect(self._on_scan_progress)
        worker.finished_scan.connect(self._on_scan_finished)
        worker.failed.connect(self._on_worker_error)
        self._worker = worker
        worker.start()

    def _toggle_pause_scan(self) -> None:
        if not self._scan_controller:
            return
        if self._scan_controller.is_paused:
            self._scan_controller.resume()
            self._resume_op_timer()
            self._scan_pause_btn.setText("Pause Scan")
            self._scan_pause_btn.setObjectName("warning")
            self._status_lbl.setText("Resumed scanning folders and metadata...")
        else:
            self._scan_controller.pause()
            self._pause_op_timer()
            self._scan_pause_btn.setText("Resume Scan")
            self._scan_pause_btn.setObjectName("primary")
            self._status_lbl.setText("Scan paused — click Resume Scan or Stop Scan.")
        self._scan_pause_btn.style().unpolish(self._scan_pause_btn)
        self._scan_pause_btn.style().polish(self._scan_pause_btn)

    def _cancel_scan(self) -> None:
        if not self._scan_controller:
            return
        self._scan_stop_btn.setEnabled(False)
        self._scan_stop_btn.setText("Stopping...")
        self._scan_pause_btn.setEnabled(False)
        self._scan_controller.stop()
        self._status_lbl.setText("Stopping scan cleanly...")

    def _on_scan_progress(self, msg: str, done: int, total: int) -> None:
        if self._scan_controller and self._scan_controller.is_paused:
            return
        self._status_lbl.setText(msg)
        self._update_op_timer_progress(done, total)
        if total > 0:
            self._progress_bar.setRange(0, total)
            self._progress_bar.setValue(done)

    def _on_scan_finished(self, result: ScanResult) -> None:
        self._scan_controller = None
        self._worker = None
        if getattr(result, "stopped", False):
            elapsed_txt = self._finish_op_timer(stopped=True)
            self._set_busy(False, scanning=False)
            self._progress_bar.setRange(0, 100)
            self._progress_bar.setValue(0)
            self._status_lbl.setText(
                f"Scan stopped after {elapsed_txt} — adjust folders or click Scan Input Folder."
            )
            self._log(f"Folder scan stopped by user after {elapsed_txt}.")
            return

        self._scan_result = result
        self._scan_dirty = False
        self._exiftool_version = result.exiftool_version
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(100)
        self._finish_op_timer(stopped=False)

        ext_items: list[tuple[str, str, bool]] = [
            (ext, f"{ext.upper()} ({count})", ext in COMMON_MEDIA_EXTENSIONS)
            for ext, count in result.extension_counts.items()
        ]
        self._ext_chips.blockSignals(True)
        self._ext_chips.set_items(ext_items)
        self._ext_chips.blockSignals(False)

        # Dynamic junk list: ONLY show junk patterns that actually matched files in this folder!
        prev_selected = set(self._ignore_chips.selected_keys())
        ign_items: list[tuple[str, str, bool]] = []
        for label, pat, default_on in IGNORE_PRESET_ITEMS:
            hits = sum(1 for f in result.files if matches_ignore_pattern(f.relative_path, [pat]))
            if hits > 0:
                short_lbl = label.split(" (")[0]
                checked = (pat in prev_selected) if prev_selected else default_on
                ign_items.append((pat, f"{short_lbl} ({hits})", checked))
        known = {pat for _lbl, pat, _d in IGNORE_PRESET_ITEMS}
        for custom in sorted((prev_selected - known) | self._custom_ignore_keys):
            hits = sum(1 for f in result.files if matches_ignore_pattern(f.relative_path, [custom]))
            ign_items.append((custom, f"{custom} ({hits})" if hits else custom, True))

        self._ignore_chips.blockSignals(True)
        self._ignore_chips.set_items(ign_items)
        self._ignore_chips.blockSignals(False)
        self._no_junk_lbl.setVisible(len(ign_items) == 0)

        self._tier_checkboxes.clear()
        self._timeline_card.set_dates([], preserve_selection=False)
        self._on_filter_criteria_changed()

        self._nav_buttons[1].setEnabled(True)
        self._set_busy(False)
        self._update_perf_badge()
        speed_note = ""
        if result.scan_duration_sec > 0 and result.files:
            fps = len(result.files) / max(0.05, result.scan_duration_sec)
            speed_note = (
                f" in {result.scan_duration_sec:.2f}s ({fps:.0f} files/s, "
                f"{result.worker_peak}/{result.cpu_count} CPU workers)"
            )
        self._status_lbl.setText(
            f"Scanned {len(result.files)} files{speed_note}. Adjust filters or timeline, then build preview."
        )
        self._log(
            f"Scanned {len(result.files)} files across {len(result.extension_counts)} extensions"
            f"{speed_note}."
        )
        self._go_to_step(1)

    def _refresh_timeline_dates(self) -> None:
        if not self._scan_result:
            return
        active_files = self._get_active_filtered_files()
        enabled_tiers = self._enabled_tiers_set()
        dates: list[date] = []
        undated_cnt = 0
        for f in active_files:
            if f.best_tier not in enabled_tiers:
                continue
            if f.best_date is not None:
                dates.append(f.best_date.date())
            else:
                undated_cnt += 1
        self._timeline_card.set_dates(dates, undated_count=undated_cnt, preserve_selection=True)
        self._update_live_filter_stats()

    def _update_live_filter_stats(self) -> None:
        if not self._scan_result:
            return
        allowed = set(self._ext_chips.selected_keys())
        ign = self._ignore_chips.selected_keys()
        enabled_tiers = self._enabled_tiers_set()
        d_from, d_to = self._timeline_card.selected_range()
        keep_undated = self._timeline_card.include_undated()

        total = len(self._scan_result.files)
        photos = videos = other = selected = ignored_cnt = 0

        for f in self._scan_result.files:
            ext = f.extension.lower()
            if ext in COMMON_PHOTO_EXTENSIONS:
                photos += 1
            elif ext in COMMON_VIDEO_EXTENSIONS:
                videos += 1
            else:
                other += 1

            if (not allowed or ext not in allowed) or (ign and matches_ignore_pattern(f.relative_path, ign)):
                ignored_cnt += 1
                continue

            if f.best_tier not in enabled_tiers:
                ignored_cnt += 1
                continue

            if d_from is not None or d_to is not None or not keep_undated:
                if f.best_date is None:
                    if not keep_undated:
                        ignored_cnt += 1
                        continue
                elif d_from is not None and d_to is not None:
                    d_only = f.best_date.date()
                    if d_only < d_from or d_only > d_to:
                        ignored_cnt += 1
                        continue
            selected += 1

        self._chart_card.update_counts(
            total=total,
            photos=photos,
            videos=videos,
            other=other,
            selected=selected,
            ignored=ignored_cnt,
        )

    # ------------------------------------------------------------------ Plan -> Step 3
    def _start_plan_and_advance(self) -> None:
        if not self._ext_chips.selected_keys():
            show_info(
                self,
                "No File Formats Selected",
                "Select at least one file format pill (such as JPG or MP4) before building the preview.",
            )
            return
        self._start_plan(advance_to_preview=True)

    def _start_plan(
        self,
        advance_to_preview: bool = False,
        advance_to_step: Optional[int] = None,
        execute_after: bool = False,
    ) -> None:
        if not self._scan_result:
            return
        config = self._build_config()
        if not config:
            return
        self._save_settings()
        self._advance_after_plan = advance_to_preview
        self._advance_target_step = advance_to_step if advance_to_step is not None else (2 if advance_to_preview else None)
        self._pending_exec_after_plan = execute_after

        self._plan_controller = ExecutionController()
        self._set_busy(True, planning=True)
        self._progress_bar.setRange(0, max(1, len(self._scan_result.files)))
        self._progress_bar.setValue(0)
        self._begin_op_timer("Preview", len(self._scan_result.files))
        self._status_lbl.setText("Checking existing files via SHA-256 history + parallel hashing...")

        worker = _PlanWorker(
            self._scan_result.files, config, self._resource_manager, self._plan_controller
        )
        worker.progress.connect(self._on_plan_progress)
        worker.finished_plan.connect(self._on_plan_finished)
        worker.failed.connect(self._on_worker_error)
        self._worker = worker
        worker.start()

    def _toggle_pause_plan(self) -> None:
        if not self._plan_controller:
            return
        if self._plan_controller.is_paused:
            self._plan_controller.resume()
            self._resume_op_timer()
            self._plan_pause_btn.setText("Pause")
            self._plan_pause_btn.setObjectName("warning")
            self._status_lbl.setText("Resumed preview SHA-256 checks...")
        else:
            self._plan_controller.pause()
            self._pause_op_timer()
            self._plan_pause_btn.setText("Resume Preview")
            self._plan_pause_btn.setObjectName("primary")
            self._status_lbl.setText("Preview paused — click Resume Preview or Cancel.")
        self._plan_pause_btn.style().unpolish(self._plan_pause_btn)
        self._plan_pause_btn.style().polish(self._plan_pause_btn)

    def _cancel_plan(self) -> None:
        if not self._plan_controller:
            return
        self._plan_cancel_btn.setEnabled(False)
        self._plan_cancel_btn.setText("Cancelling...")
        self._plan_pause_btn.setEnabled(False)
        self._plan_controller.stop()
        self._status_lbl.setText("Saving completed SHA-256 index progress and cancelling preview...")

    def _on_plan_progress(self, done: int, total: int, msg: str = "") -> None:
        self._update_op_timer_progress(done, total)
        self._progress_bar.setRange(0, max(1, total))
        self._progress_bar.setValue(done)
        if msg and not (self._plan_controller and self._plan_controller.is_paused):
            self._status_lbl.setText(msg)

    def _on_plan_finished(self, plan: list[SortPlanItem], cancelled: bool = False) -> None:
        elapsed_txt = self._finish_op_timer(stopped=cancelled)
        self._plan_controller = None
        self._worker = None
        self._set_busy(False, planning=False)
        if cancelled:
            self._advance_target_step = None
            self._pending_exec_after_plan = False
            self._progress_bar.setRange(0, 100)
            self._progress_bar.setValue(0)
            self._status_lbl.setText(
                f"Preview cancelled after {elapsed_txt} (completed SHA-256 progress saved)."
            )
            self._log(f"Preview build cancelled after {elapsed_txt}; partial SHA index saved.")
            return

        prev_included = {it.source_file.path: it.included for it in self._plan}
        for it in plan:
            if it.source_file.path in prev_included:
                it.included = prev_included[it.source_file.path]
        self._plan = plan
        self._plan_dirty = False
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(100)
        self._refresh_plan_summary_and_cards()
        self._nav_buttons[2].setEnabled(True)
        self._nav_buttons[3].setEnabled(True)

        pending = sum(1 for p in plan if p.action == "conflict_pending")
        self._status_lbl.setText(f"Preview ready in {elapsed_txt}: {len(plan)} items ({pending} conflicts).")
        self._log(f"Built plan for {len(plan)} files in {elapsed_txt} ({pending} pending conflicts).")

        if self._pending_exec_after_plan:
            self._pending_exec_after_plan = False
            self._advance_target_step = None
            self._go_to_step(3)
            self._start_execute()
            return

        target_step = self._advance_target_step
        self._advance_target_step = None
        if target_step is not None:
            self._go_to_step(target_step)
        elif getattr(self, "_advance_after_plan", False):
            self._go_to_step(2)

    def _set_preview_filter(self, mode_key: str) -> None:
        self._preview_filter_mode = mode_key
        for k, pill in self._filter_pills.items():
            pill.blockSignals(True)
            pill.setChecked(k == mode_key)
            pill.blockSignals(False)
        self._populate_plan_cards()

    def _toggle_all_preview_items(self) -> None:
        visible = self._plan_model._items
        if not visible:
            return
        target_state = not any(it.included for it in visible)
        for it in visible:
            it.included = target_state
        self._plan_model.set_items(visible)
        self._on_plan_item_checked()

    def _on_plan_item_checked(self) -> None:
        self._refresh_plan_counts_only()

    @staticmethod
    def _is_modified_fallback(item: SortPlanItem) -> bool:
        if item.source_file.best_tier in (DateTier.FILE_MODIFIED, DateTier.NO_DATE):
            return True
        src_low = item.date_source.lower()
        return "modify" in src_low or "modified" in src_low or "file system" in src_low

    def _refresh_plan_counts_only(self) -> None:
        counts = {
            "included": 0,
            "copy_move": 0,
            "overwrite": 0,
            "rename": 0,
            "delete_duplicate": 0,
            "skip_identical": 0,
            "skip_conflict": 0,
            "conflict_pending": 0,
            "photos": 0,
            "videos": 0,
            "modified": 0,
        }
        dated_list: list[date] = []
        for item in self._plan:
            ext = item.source_file.extension.lower()
            if ext in COMMON_PHOTO_EXTENSIONS:
                counts["photos"] += 1
            elif ext in COMMON_VIDEO_EXTENSIONS:
                counts["videos"] += 1
            if self._is_modified_fallback(item):
                counts["modified"] += 1
            if item.resolved_date is not None:
                dated_list.append(item.resolved_date.date())
            if not item.included:
                continue
            counts["included"] += 1
            if item.action in ("copy", "move"):
                counts["copy_move"] += 1
            elif item.action in counts:
                counts[item.action] += 1

        self._filter_pills["all"].setText(f"All ({len(self._plan)})")
        self._filter_pills["photos"].setText(f"Photos ({counts['photos']})")
        self._filter_pills["videos"].setText(f"Videos ({counts['videos']})")
        self._filter_pills["modified"].setText(f"File Modified ({counts['modified']})")
        self._filter_pills["identical"].setText(
            f"Identical ({counts['skip_identical'] + counts['delete_duplicate']})"
        )
        self._filter_pills["conflicts"].setText(f"Conflicts ({counts['conflict_pending']})")

        self._preview_badges_lbl.setText(f"{counts['included']} of {len(self._plan)} selected")
        any_vis_checked = any(it.included for it in self._plan_model._items)
        self._preview_select_all_btn.setText("Deselect All" if any_vis_checked else "Select All")

        total_input = len(self._scan_result.files) if self._scan_result else len(self._plan)
        transfer_cnt = counts["copy_move"] + counts["overwrite"] + counts["rename"]
        excluded_cnt = max(0, total_input - counts["included"]) + counts["skip_conflict"]
        copy_cnt = sum(
            1
            for it in self._plan
            if it.included
            and it.action in ("copy", "overwrite", "rename")
            and self.get_folder_mode(it.source_file.source_root or it.source_file.path.parent)
            == OperationMode.COPY
        )
        move_cnt = sum(
            1
            for it in self._plan
            if it.included
            and it.action in ("move", "overwrite", "rename")
            and self.get_folder_mode(it.source_file.source_root or it.source_file.path.parent)
            == OperationMode.MOVE
        )
        if copy_cnt > 0 and move_cnt > 0:
            action_lbl = f"Copy ({copy_cnt}) + Move ({move_cnt})"
        elif move_cnt > 0 or self._move_radio.isChecked():
            action_lbl = "Move"
        else:
            action_lbl = "Copy"
        if dated_list:
            span_txt = f"{min(dated_list).isoformat()}  →  {max(dated_list).isoformat()}"
        else:
            span_txt = "No dated files"

        self._summary_dashboard.update_summary(
            total_input=total_input,
            excluded=excluded_cnt,
            copied_or_moved=transfer_cnt,
            identical=counts["skip_identical"] + counts["delete_duplicate"],
            conflicts=counts["conflict_pending"],
            action_label=action_lbl,
            date_span_text=span_txt,
        )

        self._review_conflicts_btn.setText(f"Compare Conflicts Side-by-Side ({counts['conflict_pending']})")
        self._review_conflicts_btn.setEnabled(counts["conflict_pending"] > 0)
        self._execute_btn.setEnabled(counts["included"] > 0)

    def _refresh_plan_summary_and_cards(self) -> None:
        self._populate_plan_cards()
        self._refresh_plan_counts_only()

    def _populate_plan_cards(self) -> None:
        mode = self._preview_filter_mode
        q = self._search_edit.text().strip().lower()
        rows: list[SortPlanItem] = []
        for item in self._plan:
            ext = item.source_file.extension.lower()
            if mode == "photos" and ext not in COMMON_PHOTO_EXTENSIONS:
                continue
            if mode == "videos" and ext not in COMMON_VIDEO_EXTENSIONS:
                continue
            if mode == "modified" and not self._is_modified_fallback(item):
                continue
            if mode == "identical" and item.action not in ("skip_identical", "delete_duplicate"):
                continue
            if mode == "conflicts" and item.action != "conflict_pending":
                continue
            if q and q not in item.source_file.path.name.lower():
                continue
            rows.append(item)

        self._plan_model.set_items(rows)
        any_vis_checked = any(it.included for it in rows)
        self._preview_select_all_btn.setText("Deselect All" if any_vis_checked else "Select All")

    def _on_preview_row_selected(self, current, _previous) -> None:
        if not current.isValid():
            return
        item = self._plan_model.item_at(current.row())
        if item is None:
            return
        self._inline_preview.load_file(item.source_file.path)
        size_kb = item.source_file.size_bytes / 1024.0
        size_txt = f"{size_kb / 1024.0:.2f} MB" if size_kb >= 1024 else f"{size_kb:.1f} KB"
        dt_txt = item.resolved_date.strftime("%Y-%m-%d %H:%M:%S") if item.resolved_date else "Unknown"
        self._inline_meta_lbl.setText(
            f"<b>{item.source_file.path.name}</b> ({size_txt})<br>"
            f"<b>Date:</b> {dt_txt} ({item.date_source})<br>"
            f"<b>Target:</b> {item.dest_path}"
        )

    # ------------------------------------------------------------------ Conflict Review & Execute
    def _open_conflict_review(self) -> bool:
        self._inline_preview.release_media()
        conflicts = [
            item.conflict
            for item in self._plan
            if item.included and item.action == "conflict_pending" and item.conflict is not None
        ]
        if not conflicts:
            return True

        dlg = ConflictReviewDialog(conflicts, parent=self)
        if dlg.exec() == ConflictReviewDialog.DialogCode.Accepted:
            apply_conflict_decisions(self._plan)
            self._refresh_plan_summary_and_cards()
            self._log(f"Resolved {len(conflicts)} conflicts via Side-by-Side Comparison.")
            return True
        return False

    def _start_execute(self) -> None:
        if self._plan_dirty and self._scan_result is not None and self._worker is None:
            self._start_plan(advance_to_step=3, execute_after=True)
            return
        if not self._plan:
            return
        config = self._build_config()
        if not config:
            return

        self._inline_preview.release_media()
        if any(item.included and item.action == "conflict_pending" for item in self._plan):
            if not self._open_conflict_review():
                self._log("Execution cancelled during conflict review.")
                return

        move_items = [
            it
            for it in self._plan
            if it.included
            and it.action in ("move", "overwrite", "rename")
            and config.mode_for_root(it.source_file.source_root or config.input_dir)
            == OperationMode.MOVE
        ]
        copy_items = [
            it
            for it in self._plan
            if it.included
            and it.action in ("copy", "overwrite", "rename")
            and config.mode_for_root(it.source_file.source_root or config.input_dir)
            == OperationMode.COPY
        ]
        if move_items and not config.dry_run:
            move_msg = (
                f"{len(move_items):,} file(s) will be MOVED out of their source folder(s)"
                + (
                    f" and {len(copy_items):,} file(s) will be COPIED safely.\n\nContinue?"
                    if copy_items
                    else ".\n\nContinue?"
                )
            )
            if not ask_confirm(
                self,
                "Confirm Move Operation",
                move_msg,
                confirm_text="Yes, Move Files",
                cancel_text="Cancel",
            ):
                return

        if not config.dry_run:
            dup_cnt = sum(1 for it in self._plan if it.included and it.action == "delete_duplicate")
            if dup_cnt > 0:
                if not ask_confirm(
                    self,
                    "Confirm Duplicate Cleanup",
                    f"{dup_cnt:,} verified 100% identical duplicate file(s) in Input will be permanently "
                    "removed because matching copies already exist in Output.\n\nContinue?",
                    confirm_text="Delete Duplicates",
                    cancel_text="Cancel",
                    destructive=True,
                ):
                    return

        from momentsort.core.resource_manager import plan_transfer_strategy

        self._exec_controller = ExecutionController()
        self._set_busy(True, executing=True)
        self._progress_bar.setRange(0, max(1, len(self._plan)))
        self._progress_bar.setValue(0)
        self._begin_op_timer("Transfer", len(self._plan))
        strat = plan_transfer_strategy(
            config.input_dir,
            config.output_dir,
            config.operation_mode == OperationMode.MOVE,
            self._resource_manager.plan_allocation("transfer", len(self._plan)).workers,
        )
        self._status_lbl.setText(f"{strat.summary_label} — Starting...")
        self._log(f"Storage strategy: {strat.summary_label} ({strat.initial_workers}-{strat.max_workers} streams)")

        worker = _ExecuteWorker(self._plan, config, self._resource_manager, self._exec_controller)
        worker.progress.connect(self._on_exec_progress)
        worker.finished_exec.connect(self._on_exec_finished)
        worker.failed.connect(self._on_worker_error)
        self._worker = worker
        worker.start()

    def _toggle_pause_execute(self) -> None:
        if not self._exec_controller:
            return
        if self._exec_controller.is_paused:
            self._exec_controller.resume()
            self._resume_op_timer()
            self._pause_btn.setText("Pause")
            self._pause_btn.setObjectName("warning")
            self._status_lbl.setText("Resumed file organization...")
            self._log("Resumed execution.")
        else:
            self._exec_controller.pause()
            self._pause_op_timer()
            self._pause_btn.setText("Resume Sorting")
            self._pause_btn.setObjectName("primary")
            self._status_lbl.setText(
                "Paused — click Resume Sorting to continue, or Stop to change filters."
            )
            self._log("Paused execution at user request.")
        self._pause_btn.style().unpolish(self._pause_btn)
        self._pause_btn.style().polish(self._pause_btn)

    def _stop_execute(self) -> None:
        if not self._exec_controller:
            return
        self._stop_btn.setEnabled(False)
        self._stop_btn.setText("Stopping...")
        self._pause_btn.setEnabled(False)
        self._status_lbl.setText("Stopping safely after active file transfers finish...")
        self._exec_controller.stop()
        self._log("Stop requested — finishing active transfers safely...")

    def _on_exec_progress(self, done: int, total: int, msg: str) -> None:
        self._update_op_timer_progress(done, total)
        self._progress_bar.setRange(0, max(1, total))
        self._progress_bar.setValue(done)
        if self._exec_controller and self._exec_controller.is_paused:
            self._status_lbl.setText(
                f"Paused at [{done}/{total}] — Resume or Stop to adjust filters."
            )
        else:
            self._status_lbl.setText(f"[{done}/{total}] {msg}")

    def _on_exec_finished(self, summary: ExecutionSummary) -> None:
        total_elapsed = self._finish_op_timer(stopped=summary.stopped)
        self._last_summary = summary
        self._exec_controller = None
        self._set_busy(False, executing=False)
        if not summary.stopped:
            self._progress_bar.setValue(self._progress_bar.maximum())

        # Remove any moved source files that no longer exist on disk so a resume/filter adjustment stays safe
        if self._move_radio.isChecked() and self._scan_result is not None:
            self._scan_result.files = [f for f in self._scan_result.files if f.path.exists()]
            self._plan = [it for it in self._plan if it.source_file.path.exists()]
            self._refresh_plan_summary_and_cards()

        total_input = len(self._scan_result.files) if self._scan_result else len(self._plan)
        transferred = summary.copied + summary.moved + summary.overwritten + summary.renamed
        excluded = max(0, total_input - transferred - summary.skipped_identical)
        dated_list = [
            it.resolved_date.date() for it in self._plan if it.resolved_date is not None
        ]
        span_txt = (
            f"{min(dated_list).isoformat()}  →  {max(dated_list).isoformat()}"
            if dated_list
            else "No dated files"
        )
        action_lbl = "Moved" if self._move_radio.isChecked() else "Copied"
        self._summary_dashboard.update_summary(
            total_input=total_input,
            excluded=excluded,
            copied_or_moved=transferred,
            identical=summary.skipped_identical,
            conflicts=len(summary.errors),
            action_label=action_lbl,
            date_span_text=span_txt,
        )

        dry_note = " (TEST MODE — no files changed)" if self._dry_run_chk.isChecked() else ""
        header_lbl = (
            f"Stopped early ({summary.remaining:,} remaining){dry_note}:"
            if summary.stopped
            else f"Completed{dry_note}:"
        )
        msg = (
            f"{header_lbl}\n"
            f"• Copied: {summary.copied}\n"
            f"• Moved: {summary.moved}\n"
            f"• Overwritten: {summary.overwritten}\n"
            f"• Renamed: {summary.renamed}\n"
            f"• Skipped (Identical SHA-256): {summary.skipped_identical}\n"
            f"• Deleted Input Duplicates (SHA-256): {summary.deleted_duplicates}\n"
            f"• Skipped / Deselected: {summary.skipped_conflict}\n"
            f"• Errors: {len(summary.errors)}\n"
            f"• Total Time: {total_elapsed}"
        )
        if summary.stopped:
            msg += (
                "\n\nFiles already transferred are safely in Output (zero empty folders created). "
                "You can adjust filters or resume anytime — identical files skip automatically via SHA-256."
            )
        if summary.manifest_path:
            msg += f"\n\nAudit log saved to:\n{summary.manifest_path}"
        if summary.errors:
            msg += "\n\nFirst errors:\n" + "\n".join(summary.errors[:5])

        done_status = f"Stopped ({summary.remaining:,} left)." if summary.stopped else f"Done{dry_note}."
        self._status_lbl.setText(f"{done_status} Errors: {len(summary.errors)}")
        self._log(msg)
        out_path = Path(self._output_edit.text().strip()) if self._output_edit.text().strip() else None
        CompletionDialog(
            summary=summary,
            elapsed_text=total_elapsed,
            output_dir=out_path,
            dry_run=self._dry_run_chk.isChecked(),
            parent=self,
        ).exec()

    def closeEvent(self, event) -> None:  # noqa: N802
        running = self._worker is not None and self._worker.isRunning()
        if running:
            if self._scan_controller is not None:
                task_name = "folder and metadata scan"
            elif self._plan_controller is not None:
                task_name = "preview build and SHA-256 check"
            elif self._exec_controller is not None:
                task_name = "file copy / move transfer"
            else:
                task_name = "background task"

            proceed = ask_confirm(
                self,
                "Operation In Progress",
                f"MomentSort is currently running a {task_name}.\n\n"
                "Any completed hashes or transferred files remain safe on disk.\n"
                "Stop the active task and exit MomentSort?",
                confirm_text="Yes, Stop and Exit",
                cancel_text="No, Keep Running",
                destructive=True,
            )
            if not proceed:
                event.ignore()
                return

        if hasattr(self, "_inline_preview"):
            self._inline_preview.release_media()
        if self._scan_controller is not None:
            self._scan_controller.stop()
        if self._exec_controller is not None:
            self._exec_controller.stop()
        if self._plan_controller is not None:
            self._plan_controller.stop()
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(10000)
        super().closeEvent(event)

    def _on_worker_error(self, err: str) -> None:
        self._finish_op_timer(stopped=True)
        self._scan_controller = None
        self._exec_controller = None
        self._plan_controller = None
        self._worker = None
        self._set_busy(False, executing=False, planning=False, scanning=False)
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._status_lbl.setText("Error occurred.")
        self._log(f"ERROR: {err}")
        show_error(self, "MomentSort Error", err)
