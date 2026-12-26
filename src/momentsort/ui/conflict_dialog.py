"""Interactive side-by-side Conflict Decision Queue dialog with video playback."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from momentsort.core.models import ConflictDecision, ConflictItem
from momentsort.ui.media_preview import MediaPreviewWidget


def _human_size(num_bytes: int) -> str:
    if num_bytes < 0:
        return "Unknown"
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{num_bytes} B"


class ConflictReviewDialog(QDialog):
    """Side-by-side image and video comparison dialog for resolving file conflicts."""

    def __init__(self, conflicts: list[ConflictItem], parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.conflicts = conflicts
        self.index = 0

        self.setWindowTitle("MomentSort — Conflict Comparison")
        self.resize(1080, 700)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setSpacing(12)

        # Header row
        header = QHBoxLayout()
        self._counter_label = QLabel()
        self._counter_label.setObjectName("heading")
        self._hash_badge = QLabel()
        self._decision_badge = QLabel()

        header.addWidget(self._counter_label)
        header.addStretch()
        header.addWidget(self._hash_badge)
        header.addWidget(self._decision_badge)
        root.addLayout(header)

        # Side-by-side comparison cards
        compare_row = QHBoxLayout()
        compare_row.setSpacing(12)

        # Left card: Incoming
        self._left_card = QFrame()
        self._left_card.setObjectName("card")
        left_layout = QVBoxLayout(self._left_card)
        left_title = QLabel("INCOMING FILE (Source)")
        left_title.setStyleSheet("color: #34a882; font-weight: 700;")
        self._src_preview = MediaPreviewWidget()
        self._src_info = QLabel()
        self._src_info.setWordWrap(True)
        self._src_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        left_layout.addWidget(left_title)
        left_layout.addWidget(self._src_preview, stretch=1)
        left_layout.addWidget(self._src_info)

        # Right card: Existing or earlier queued file
        self._right_card = QFrame()
        self._right_card.setObjectName("card")
        right_layout = QVBoxLayout(self._right_card)
        right_title = QLabel("EXISTING / EARLIER FILE (Destination or Subfolder)")
        right_title.setStyleSheet("color: #fbbf24; font-weight: 700;")
        self._dst_preview = MediaPreviewWidget()
        self._dst_info = QLabel()
        self._dst_info.setWordWrap(True)
        self._dst_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        right_layout.addWidget(right_title)
        right_layout.addWidget(self._dst_preview, stretch=1)
        right_layout.addWidget(self._dst_info)

        compare_row.addWidget(self._left_card, stretch=1)
        compare_row.addWidget(self._right_card, stretch=1)
        root.addLayout(compare_row, stretch=1)

        # Decision actions row
        actions_card = QFrame()
        actions_card.setObjectName("card")
        actions_layout = QVBoxLayout(actions_card)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self._btn_overwrite = QPushButton("1. Keep Incoming (Overwrite)")
        self._btn_overwrite.setAutoDefault(False)
        self._btn_overwrite.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_overwrite.clicked.connect(lambda: self._decide(ConflictDecision.KEEP_INCOMING))

        self._btn_skip = QPushButton("2. Keep Existing (Skip)")
        self._btn_skip.setAutoDefault(False)
        self._btn_skip.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_skip.clicked.connect(lambda: self._decide(ConflictDecision.KEEP_EXISTING))

        self._btn_rename = QPushButton("3. Keep Both (Rename Incoming)")
        self._btn_rename.setAutoDefault(False)
        self._btn_rename.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_rename.clicked.connect(lambda: self._decide(ConflictDecision.KEEP_BOTH))

        btn_row.addWidget(self._btn_overwrite)
        btn_row.addWidget(self._btn_skip)
        btn_row.addWidget(self._btn_rename)
        actions_layout.addLayout(btn_row)

        nav_row = QHBoxLayout()
        self._apply_all_chk = QCheckBox("Apply next choice to all remaining undecided conflicts")
        self._prev_btn = QPushButton("< Previous")
        self._prev_btn.setAutoDefault(False)
        self._prev_btn.clicked.connect(self._go_prev)
        self._next_btn = QPushButton("Next >")
        self._next_btn.setAutoDefault(False)
        self._next_btn.clicked.connect(self._go_next)
        self._finish_btn = QPushButton("Finish and Apply Decisions")
        self._finish_btn.setObjectName("success")
        self._finish_btn.setAutoDefault(False)
        self._finish_btn.clicked.connect(self._finish)
        self._cancel_btn = QPushButton("Cancel Run")
        self._cancel_btn.setAutoDefault(False)
        self._cancel_btn.clicked.connect(self.reject)

        nav_row.addWidget(self._apply_all_chk)
        nav_row.addStretch()
        nav_row.addWidget(self._prev_btn)
        nav_row.addWidget(self._next_btn)
        nav_row.addWidget(self._cancel_btn)
        nav_row.addWidget(self._finish_btn)
        actions_layout.addLayout(nav_row)

        root.addWidget(actions_card)

        # Keyboard shortcuts for fast triage
        QShortcut(QKeySequence("1"), self).activated.connect(
            lambda: self._decide(ConflictDecision.KEEP_INCOMING)
        )
        QShortcut(QKeySequence("2"), self).activated.connect(
            lambda: self._decide(ConflictDecision.KEEP_EXISTING)
        )
        QShortcut(QKeySequence("3"), self).activated.connect(
            lambda: self._decide(ConflictDecision.KEEP_BOTH)
        )
        QShortcut(QKeySequence(Qt.Key.Key_Left), self).activated.connect(self._go_prev)
        QShortcut(QKeySequence(Qt.Key.Key_Right), self).activated.connect(self._go_next)

        self._render_current()

    def _render_current(self, reload_media: bool = True) -> None:
        item = self.conflicts[self.index]
        resolved_count = sum(1 for c in self.conflicts if c.decision is not None)
        self._counter_label.setText(
            f"Conflict {self.index + 1} of {len(self.conflicts)}  "
            f"({resolved_count}/{len(self.conflicts)} decided)"
        )

        if item.same_sha256:
            self._hash_badge.setObjectName("badgeOk")
            self._hash_badge.setText("SHA-256: 100% Identical")
        else:
            self._hash_badge.setObjectName("badgeWarn")
            self._hash_badge.setText("SHA-256: Different Files")
        self._hash_badge.style().unpolish(self._hash_badge)
        self._hash_badge.style().polish(self._hash_badge)

        if item.decision is None:
            self._decision_badge.setObjectName("badgeInfo")
            self._decision_badge.setText("Decision: Pending")
        else:
            labels = {
                ConflictDecision.KEEP_INCOMING: "Decision: Overwrite",
                ConflictDecision.KEEP_EXISTING: "Decision: Skip",
                ConflictDecision.KEEP_BOTH: "Decision: Keep Both",
            }
            self._decision_badge.setObjectName("badgeOk")
            self._decision_badge.setText(labels[item.decision])
        self._decision_badge.style().unpolish(self._decision_badge)
        self._decision_badge.style().polish(self._decision_badge)

        self._update_choice_visuals(item.decision)

        if reload_media:
            src = item.source_file
            date_str = item.resolved_date.strftime("%Y-%m-%d %H:%M:%S") if item.resolved_date else "Unknown"
            src_sha_disp = (
                f"{item.source_sha256[:16]}..."
                if len(item.source_sha256) >= 32 and " " not in item.source_sha256
                else (item.source_sha256 or "Size differs (hash skipped)")
            )
            dst_sha_disp = (
                f"{item.dest_sha256[:16]}..."
                if len(item.dest_sha256) >= 32 and " " not in item.dest_sha256
                else (item.dest_sha256 or "Size differs (hash skipped)")
            )
            self._src_info.setText(
                f"<b>Name:</b> {src.path.name}<br>"
                f"<b>Path:</b> {src.path}<br>"
                f"<b>Size:</b> {_human_size(item.source_size)} | "
                f"<b>Modified:</b> {item.source_mtime:%Y-%m-%d %H:%M:%S}<br>"
                f"<b>Sorted Date:</b> {date_str} ({item.date_source})<br>"
                f"<b>SHA-256:</b> <code>{src_sha_disp}</code>"
            )

            self._dst_info.setText(
                f"<b>Name:</b> {item.dest_path.name}<br>"
                f"<b>Path:</b> {item.dest_path}<br>"
                f"<b>Size:</b> {_human_size(item.dest_size)} | "
                f"<b>Modified:</b> {item.dest_mtime:%Y-%m-%d %H:%M:%S}<br>"
                f"<b>SHA-256:</b> <code>{dst_sha_disp}</code>"
            )

            self._src_preview.load_file(src.path)
            self._dst_preview.load_file(item.dest_path)

        self._prev_btn.setEnabled(self.index > 0)
        self._next_btn.setEnabled(self.index < len(self.conflicts) - 1)

    def _update_choice_visuals(self, decision: Optional[ConflictDecision]) -> None:
        """Highlight only the active choice button and matching preview panel."""
        unselected_qss = (
            "padding: 10px 14px; font-weight: 600; border-radius: 9px;"
        )
        selected_styles = {
            ConflictDecision.KEEP_INCOMING: (
                "background-color: #c94a4a; color: #ffffff; border: 2px solid #f87171; "
                "padding: 10px 14px; font-weight: 700; border-radius: 9px;"
            ),
            ConflictDecision.KEEP_EXISTING: (
                "background-color: #1f7a5c; color: #ffffff; border: 2px solid #34a882; "
                "padding: 10px 14px; font-weight: 700; border-radius: 9px;"
            ),
            ConflictDecision.KEEP_BOTH: (
                "background-color: #19685a; color: #ffffff; border: 2px solid #4fd1a5; "
                "padding: 10px 14px; font-weight: 700; border-radius: 9px;"
            ),
        }

        mapping = (
            (self._btn_overwrite, ConflictDecision.KEEP_INCOMING, "1. Keep Incoming (Overwrite)"),
            (self._btn_skip, ConflictDecision.KEEP_EXISTING, "2. Keep Existing (Skip)"),
            (self._btn_rename, ConflictDecision.KEEP_BOTH, "3. Keep Both (Rename Incoming)"),
        )
        for btn, key, label in mapping:
            if decision == key:
                btn.setText(f"✓  {label}")
                btn.setStyleSheet(selected_styles[key])
            else:
                btn.setText(label)
                btn.setStyleSheet(unselected_qss)

        # Highlight the chosen side card border cleanly
        if decision == ConflictDecision.KEEP_INCOMING:
            self._left_card.setStyleSheet("QFrame#card { border: 2px solid #ef4444; }")
            self._right_card.setStyleSheet("")
        elif decision == ConflictDecision.KEEP_EXISTING:
            self._left_card.setStyleSheet("")
            self._right_card.setStyleSheet("QFrame#card { border: 2px solid #34a882; }")
        elif decision == ConflictDecision.KEEP_BOTH:
            self._left_card.setStyleSheet("QFrame#card { border: 2px solid #34a882; }")
            self._right_card.setStyleSheet("QFrame#card { border: 2px solid #34a882; }")
        else:
            self._left_card.setStyleSheet("")
            self._right_card.setStyleSheet("")

    def _decide(self, decision: ConflictDecision) -> None:
        if self._apply_all_chk.isChecked():
            for c in self.conflicts[self.index :]:
                if c.decision is None:
                    c.decision = decision
            self._apply_all_chk.setChecked(False)
            self._render_current(reload_media=False)
            return

        self.conflicts[self.index].decision = decision
        # Keep the current conflict on screen so user clearly sees the highlighted decision;
        # advance only when clicking Next > or pressing Right arrow.
        self._render_current(reload_media=False)

    def _go_prev(self) -> None:
        if self.index > 0:
            self.index -= 1
            self._render_current()

    def _go_next(self) -> None:
        if self.index < len(self.conflicts) - 1:
            self.index += 1
            self._render_current()

    def _finish(self) -> None:
        # Default any undecided items to Keep Existing (Skip) safely
        for c in self.conflicts:
            if c.decision is None:
                c.decision = ConflictDecision.KEEP_EXISTING
        self._cleanup_media()
        self.accept()

    def reject(self) -> None:
        self._cleanup_media()
        super().reject()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._cleanup_media()
        super().closeEvent(event)

    def _cleanup_media(self) -> None:
        self._src_preview.release_media()
        self._dst_preview.release_media()
