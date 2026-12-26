"""Hardware telemetry & adaptive multi-CPU / GPU resource settings dialog."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from momentsort.core.resource_manager import AdaptiveResourceManager, PerformanceMode


class PerformanceDialog(QDialog):
    """Live CPU/RAM/GPU telemetry viewer and concurrency policy switcher."""

    modeChanged = Signal(str)

    def __init__(
        self,
        resource_manager: AdaptiveResourceManager,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Adaptive Multi-CPU & Hardware Engine")
        self.resize(560, 490)
        self.setModal(True)
        self._mgr = resource_manager

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(14)

        hdr = QLabel("Adaptive Parallel Engine")
        hdr.setObjectName("pageTitle")
        sub = QLabel(
            "Automatically scales multi-CPU ExifTool metadata search, folder walking, SHA-256 checks, "
            "and file transfers based on live CPU, RAM, and GPU headroom."
        )
        sub.setWordWrap(True)
        sub.setObjectName("subheading")
        root.addWidget(hdr)
        root.addWidget(sub)

        # Hardware Telemetry Card
        hw_card = QFrame()
        hw_card.setObjectName("card")
        hl = QVBoxLayout(hw_card)
        hl.setContentsMargins(16, 14, 16, 14)
        hl.setSpacing(8)

        hw_title = QLabel("Live Hardware & Resource Headroom")
        hw_title.setObjectName("sectionTitle")
        hl.addWidget(hw_title)

        self._cpu_lbl = QLabel()
        self._ram_lbl = QLabel()
        self._gpu_lbl = QLabel()
        self._alloc_lbl = QLabel()
        self._alloc_lbl.setObjectName("badgeInfo")

        for lbl in (self._cpu_lbl, self._ram_lbl, self._gpu_lbl):
            lbl.setWordWrap(True)
            hl.addWidget(lbl)
        hl.addWidget(self._alloc_lbl)

        note_lbl = QLabel(
            "Metadata parsing and hashing execute across parallel CPU worker processes/threads; "
            "your GPU handles hardware video playback and coordinates thermal load scaling."
        )
        note_lbl.setWordWrap(True)
        note_lbl.setObjectName("subheading")
        hl.addWidget(note_lbl)
        root.addWidget(hw_card)

        # Performance Mode Card
        mode_card = QFrame()
        mode_card.setObjectName("card")
        ml = QVBoxLayout(mode_card)
        ml.setContentsMargins(16, 14, 16, 14)
        ml.setSpacing(8)

        mt = QLabel("Concurrency Policy")
        mt.setObjectName("sectionTitle")
        ml.addWidget(mt)

        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        self._mode_btns: dict[PerformanceMode, QPushButton] = {}

        options = (
            (
                PerformanceMode.AUTO_TURBO,
                "Auto Turbo (≥70% Available — Recommended)",
                "Targets at least 70% of free CPU capacity and dynamically adjusts mid-scan",
            ),
            (
                PerformanceMode.FULL_BOOST,
                "Maximum Boost (Up to 90%)",
                "Pushes maximum parallel ExifTool workers when running standalone",
            ),
            (
                PerformanceMode.BALANCED,
                "Balanced (50% Cap)",
                "Reserves half of system capacity for heavy background multitasking",
            ),
        )
        for mode, title, desc in options:
            btn = QPushButton(f"{title}\n{desc}")
            btn.setObjectName("optionCard")
            btn.setCheckable(True)
            btn.setChecked(self._mgr.mode == mode)
            btn.clicked.connect(lambda _c=False, m=mode: self._select_mode(m))
            self._mode_group.addButton(btn)
            self._mode_btns[mode] = btn
            ml.addWidget(btn)

        root.addWidget(mode_card)

        btn_row = QHBoxLayout()
        refresh_btn = QPushButton("Refresh Telemetry")
        refresh_btn.clicked.connect(self._refresh_telemetry)
        done_btn = QPushButton("Done")
        done_btn.setObjectName("primary")
        done_btn.clicked.connect(self.accept)
        btn_row.addWidget(refresh_btn)
        btn_row.addStretch()
        btn_row.addWidget(done_btn)
        root.addLayout(btn_row)

        self._refresh_telemetry()

    def _select_mode(self, mode: PerformanceMode) -> None:
        self._mgr.mode = mode
        for m, b in self._mode_btns.items():
            b.setChecked(m == mode)
        self._refresh_telemetry()
        self.modeChanged.emit(mode.value)

    def _refresh_telemetry(self) -> None:
        snap = self._mgr.snapshot(refresh_gpu=True)
        alloc = self._mgr.plan_allocation("exiftool", 1000, refresh_gpu=False)

        self._cpu_lbl.setText(
            f"<b>CPU:</b> {snap.cpu_count} Logical Cores &nbsp;•&nbsp; "
            f"Busy: {snap.cpu_busy_pct:.0f}% &nbsp;•&nbsp; Free Headroom: {snap.cpu_available_pct:.0f}%"
        )
        self._ram_lbl.setText(
            f"<b>Memory:</b> {snap.ram_avail_mb:,} MB Free / {snap.ram_total_mb:,} MB Total"
        )
        if snap.gpu_name:
            parts = [snap.gpu_name]
            if snap.gpu_busy_pct is not None:
                parts.append(f"Util: {snap.gpu_busy_pct:.0f}%")
            if snap.gpu_vram_total_mb:
                parts.append(f"{snap.gpu_vram_total_mb:,} MB VRAM")
            gpu_txt = " • ".join(parts) + " (HW video decode ready)"
        else:
            gpu_txt = "No dedicated GPU telemetry reported (software compositing)"
        self._gpu_lbl.setText(f"<b>GPU:</b> {gpu_txt}")
        self._alloc_lbl.setText(f"Active Target (Metadata Search):  {alloc.reason}")
