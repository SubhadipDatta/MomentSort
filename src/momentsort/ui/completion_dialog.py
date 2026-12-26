"""Themed modern Completion Summary modal matching Off-White & Graphite Sage UI."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from momentsort.core.models import ExecutionSummary
from momentsort.ui.widgets.icons import svg_icon


class CompletionDialog(QDialog):
    """Themed completion summary replacing the default OS QMessageBox."""

    def __init__(
        self,
        summary: ExecutionSummary,
        elapsed_text: str,
        output_dir: Optional[Path] = None,
        dry_run: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(
            "MomentSort Stopped" if summary.stopped else "MomentSort Complete"
        )
        self.resize(560, 440)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(14)

        # Header Card
        hero = QFrame()
        hero.setObjectName("card")
        hl = QHBoxLayout(hero)
        hl.setContentsMargins(16, 14, 16, 14)
        hl.setSpacing(12)

        icon_lbl = QLabel()
        icon_name = "info" if summary.stopped or summary.errors else "run"
        icon_color = "#f59e0b" if (summary.stopped or summary.errors) else "#34a882"
        icon_lbl.setPixmap(svg_icon(icon_name, icon_color, 34).pixmap(34, 34))
        icon_lbl.setFixedSize(40, 40)
        icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        title_col = QVBoxLayout()
        title_col.setSpacing(3)
        if summary.stopped:
            h_txt = f"Stopped Early  ({summary.remaining:,} Remaining)"
        elif dry_run:
            h_txt = "Test Mode Simulation Complete"
        else:
            h_txt = "Organization Complete"
        title_lbl = QLabel(h_txt)
        title_lbl.setObjectName("pageTitle")

        if dry_run:
            sub_txt = "Simulation only — zero files or folders were changed on disk."
        elif summary.stopped:
            sub_txt = (
                "Files already processed are safely organized (zero empty folders left behind). "
                "Adjust filters or resume anytime."
            )
        else:
            sub_txt = "All selected photos & videos have been processed with metadata preserved."
        sub_lbl = QLabel(sub_txt)
        sub_lbl.setWordWrap(True)
        sub_lbl.setObjectName("subheading")

        title_col.addWidget(title_lbl)
        title_col.addWidget(sub_lbl)

        time_badge = QLabel(f"Total Time: {elapsed_text}")
        time_badge.setObjectName("badgeInfo")

        hl.addWidget(icon_lbl)
        hl.addLayout(title_col, stretch=1)
        hl.addWidget(time_badge, alignment=Qt.AlignmentFlag.AlignTop)
        root.addWidget(hero)

        # Stats Grid Card
        stats_card = QFrame()
        stats_card.setObjectName("card")
        grid = QGridLayout(stats_card)
        grid.setContentsMargins(14, 14, 14, 14)
        grid.setSpacing(10)

        tiles = [
            ("Copied", f"{summary.copied:,}", "badgeOk" if summary.copied else "subheading"),
            ("Moved", f"{summary.moved:,}", "badgeOk" if summary.moved else "subheading"),
            (
                "Overwritten / Renamed",
                f"{summary.overwritten + summary.renamed:,}",
                "badgeInfo" if (summary.overwritten + summary.renamed) else "subheading",
            ),
            (
                "Identical Skipped (SHA-256)",
                f"{summary.skipped_identical:,}",
                "badgeInfo" if summary.skipped_identical else "subheading",
            ),
            (
                "Deleted Input Duplicates",
                f"{summary.deleted_duplicates:,}",
                "badgeWarn" if summary.deleted_duplicates else "subheading",
            ),
            (
                "Skipped / Errors",
                f"{summary.skipped_conflict:,} / {len(summary.errors):,}",
                "badgeWarn" if summary.errors else "subheading",
            ),
        ]

        for idx, (label_txt, val_txt, obj_name) in enumerate(tiles):
            tile = QFrame()
            tile.setObjectName("statTile")
            tile.setStyleSheet(
                "QFrame#statTile { border: 1px solid rgba(128,140,134,0.22); border-radius: 9px; padding: 6px 10px; }"
            )
            tl = QVBoxLayout(tile)
            tl.setContentsMargins(8, 6, 8, 6)
            tl.setSpacing(4)
            lbl = QLabel(label_txt)
            lbl.setObjectName("subheading")
            val = QLabel(val_txt)
            val.setObjectName(obj_name)
            val.setStyleSheet("font-size: 16px; font-weight: 700; padding: 2px 8px;")
            tl.addWidget(lbl)
            tl.addWidget(val)
            grid.addWidget(tile, idx // 3, idx % 3)

        root.addWidget(stats_card)

        if summary.manifest_path:
            log_lbl = QLabel(f"<b>Audit Log:</b> {summary.manifest_path}")
            log_lbl.setWordWrap(True)
            log_lbl.setObjectName("subheading")
            root.addWidget(log_lbl)

        if summary.errors:
            err_lbl = QLabel("<b>First Errors:</b><br>" + "<br>".join(summary.errors[:4]))
            err_lbl.setWordWrap(True)
            err_lbl.setObjectName("badgeWarn")
            root.addWidget(err_lbl)

        btn_row = QHBoxLayout()
        if output_dir and output_dir.exists() and not dry_run:
            open_btn = QPushButton("Open Output Folder")
            open_btn.clicked.connect(
                lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(output_dir.resolve())))
            )
            btn_row.addWidget(open_btn)
        if summary.manifest_path and summary.manifest_path.exists():
            log_btn = QPushButton("View Audit Log")
            log_btn.clicked.connect(
                lambda: QDesktopServices.openUrl(
                    QUrl.fromLocalFile(str(summary.manifest_path.resolve()))
                )
            )
            btn_row.addWidget(log_btn)

        btn_row.addStretch()
        done_btn = QPushButton("Done")
        done_btn.setObjectName("primary")
        done_btn.setMinimumWidth(110)
        done_btn.clicked.connect(self.accept)
        btn_row.addWidget(done_btn)
        root.addLayout(btn_row)
