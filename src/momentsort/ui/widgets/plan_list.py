"""Modern rounded card-list QListView + QStyledItemDelegate with Sage-Slate themes."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QAbstractListModel, QModelIndex, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QListView, QStyle, QStyledItemDelegate, QWidget

from momentsort.core.exiftool_client import friendly_tag_name
from momentsort.core.media_types import COMMON_PHOTO_EXTENSIONS, COMMON_VIDEO_EXTENSIONS
from momentsort.core.models import DateTier, SortPlanItem


def _human_size(num_bytes: int) -> str:
    val = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024 or unit == "GB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{num_bytes} B"


class PlanListModel(QAbstractListModel):
    """Virtual model backing the interactive Preview card list."""

    selectionToggled = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._items: list[SortPlanItem] = []

    def set_items(self, items: list[SortPlanItem]) -> None:
        self.beginResetModel()
        self._items = items
        self.endResetModel()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        if parent.isValid():
            return 0
        return len(self._items)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None
        if role == Qt.ItemDataRole.UserRole:
            return self._items[index.row()]
        return None

    def item_at(self, row: int) -> Optional[SortPlanItem]:
        if 0 <= row < len(self._items):
            return self._items[row]
        return None

    def toggle_row(self, row: int) -> None:
        item = self.item_at(row)
        if item is None:
            return
        item.included = not item.included
        idx = self.index(row, 0)
        self.dataChanged.emit(idx, idx, [Qt.ItemDataRole.UserRole])
        self.selectionToggled.emit()


class PlanCardDelegate(QStyledItemDelegate):
    """Paints sleek horizontal cards with Sage-Emerald accents and clear selected states."""

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._is_dark = False

    def set_dark_mode(self, is_dark: bool) -> None:
        self._is_dark = is_dark

    @staticmethod
    def checkbox_rect(card_rect: QRect) -> QRect:
        return QRect(card_rect.left() + 14, card_rect.center().y() - 10, 20, 20)

    def sizeHint(self, _option, _index: QModelIndex) -> QSize:  # noqa: N802
        return QSize(320, 72)

    def paint(self, painter: QPainter, option, index: QModelIndex) -> None:  # noqa: N802
        item: Optional[SortPlanItem] = index.data(Qt.ItemDataRole.UserRole)
        if item is None:
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        card = option.rect.adjusted(4, 3, -4, -3)
        is_sel = bool(option.state & QStyle.StateFlag.State_Selected)
        is_hov = bool(option.state & QStyle.StateFlag.State_MouseOver)

        if self._is_dark:
            bg = QColor("#1f332c") if is_sel else (QColor("#1e2623") if is_hov else QColor("#171d1b"))
            border = QColor("#34a882") if is_sel else QColor("#2a3430")
            fg_main = QColor("#f2f5f3") if item.included else QColor("#5d6a64")
            fg_sub = QColor("#95a39c") if item.included else QColor("#444f4a")
        else:
            bg = QColor("#eaf5f0") if is_sel else (QColor("#f5f8f6") if is_hov else QColor("#ffffff"))
            border = QColor("#1f7a5c") if is_sel else QColor("#dde4e0")
            fg_main = QColor("#141a17") if item.included else QColor("#98a59f")
            fg_sub = QColor("#5e6b65") if item.included else QColor("#bfc8c3")

        path = QPainterPath()
        path.addRoundedRect(QRectF(card), 10, 10)
        painter.setPen(QPen(border, 1.8 if is_sel else 1.0))
        painter.setBrush(bg)
        painter.drawPath(path)

        # Active left indicator bar when selected for unmistakable focus visibility
        if is_sel:
            bar = QRectF(card.left() + 2, card.top() + 10, 4, card.height() - 20)
            bp = QPainterPath()
            bp.addRoundedRect(bar, 2, 2)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#34a882" if self._is_dark else "#1f7a5c"))
            painter.drawPath(bp)

        # Checkbox on left
        chk = self.checkbox_rect(card)
        chk_path = QPainterPath()
        chk_path.addRoundedRect(QRectF(chk), 5, 5)
        if item.included:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#2e8b6e" if self._is_dark else "#1f7a5c"))
            painter.drawPath(chk_path)
            painter.setPen(QPen(QColor("#ffffff"), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(chk.left() + 5, chk.center().y() + 1, chk.left() + 8, chk.bottom() - 5)
            painter.drawLine(chk.left() + 8, chk.bottom() - 5, chk.right() - 4, chk.top() + 5)
        else:
            painter.setPen(QPen(QColor("#6c7a74"), 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(chk_path)

        # Media kind badge (PHOTO / VIDEO / FILE)
        ext = item.source_file.extension.lower()
        if ext in COMMON_VIDEO_EXTENSIONS:
            kind_lbl, kind_bg, kind_fg = "VIDEO", "#f3ece4", "#9a5b13"
            if self._is_dark:
                kind_bg, kind_fg = "#352a1b", "#f1c789"
        elif ext in COMMON_PHOTO_EXTENSIONS:
            kind_lbl, kind_bg, kind_fg = "PHOTO", "#e6f4ee", "#145942"
            if self._is_dark:
                kind_bg, kind_fg = "#19332a", "#9ce0c5"
        else:
            kind_lbl, kind_bg, kind_fg = ext.upper()[:5] or "FILE", "#eef1ef", "#4e5b55"
            if self._is_dark:
                kind_bg, kind_fg = "#252e2a", "#b8c4be"

        kind_rect = QRectF(chk.right() + 12, card.center().y() - 12, 54, 24)
        kp = QPainterPath()
        kp.addRoundedRect(kind_rect, 6, 6)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(kind_bg))
        painter.drawPath(kp)
        painter.setPen(QColor(kind_fg))
        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        painter.drawText(kind_rect, Qt.AlignmentFlag.AlignCenter, kind_lbl)

        # Action badge on right
        action_key = "excluded" if not item.included else item.action
        action_styles = {
            "copy": ("COPY", "#e6f4ee", "#145942", "#18382c", "#a7e3ce"),
            "move": ("MOVE", "#e6f1ee", "#0f5b52", "#163532", "#9ce0d7"),
            "overwrite": ("OVERWRITE", "#fdeaea", "#b03a3a", "#3c1f20", "#f5b0b0"),
            "rename": ("KEEP BOTH", "#e6f4ee", "#116244", "#18382c", "#9de4c6"),
            "skip_identical": ("IDENTICAL", "#eef2f0", "#55635d", "#242d29", "#b7c3bd"),
            "delete_duplicate": ("DEL DUPE", "#fef3dc", "#9a5b13", "#382a15", "#f3cf8a"),
            "skip_conflict": ("SKIP", "#eef2f0", "#55635d", "#242d29", "#b7c3bd"),
            "conflict_pending": ("CONFLICT", "#fef3dc", "#9a5b13", "#382a15", "#f3cf8a"),
            "excluded": ("OFF", "#eef2f0", "#95a39c", "#1a201e", "#5d6a64"),
        }
        albl, lbg, lfg, dbg, dfg = action_styles.get(
            action_key, (action_key.upper(), "#eef2f0", "#55635d", "#242d29", "#b7c3bd")
        )
        act_rect = QRectF(card.right() - 92, card.center().y() - 12, 80, 24)
        ap = QPainterPath()
        ap.addRoundedRect(act_rect, 12, 12)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(dbg if self._is_dark else lbg))
        painter.drawPath(ap)
        painter.setPen(QColor(dfg if self._is_dark else lfg))
        painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        painter.drawText(act_rect, Qt.AlignmentFlag.AlignCenter, albl)

        size_rect = QRect(int(act_rect.left() - 68), card.top(), 60, card.height())
        painter.setPen(fg_sub)
        painter.setFont(QFont("Segoe UI", 9))
        painter.drawText(
            size_rect,
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            _human_size(item.source_file.size_bytes),
        )

        text_left = int(kind_rect.right() + 12)
        text_right = int(size_rect.left() - 8)
        text_w = max(80, text_right - text_left)

        title_rect = QRect(text_left, card.top() + 10, text_w, 22)
        painter.setPen(fg_main)
        painter.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        metrics_t = painter.fontMetrics()
        painter.drawText(
            title_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            metrics_t.elidedText(item.source_file.path.name, Qt.TextElideMode.ElideMiddle, text_w),
        )

        rel_target = item.dest_path.parent.name
        parent_year = item.dest_path.parent.parent.name if item.dest_path.parent.parent else ""
        dest_short = f"{parent_year}/{rel_target}" if parent_year else rel_target
        dt_str = item.resolved_date.strftime("%Y-%m-%d") if item.resolved_date else "No Date"
        src_label = friendly_tag_name(item.date_source) if ":" in item.date_source else item.date_source
        src_low = src_label.lower()
        is_fallback = (
            item.source_file.best_tier in (DateTier.FILE_MODIFIED, DateTier.NO_DATE)
            or "modify" in src_low
            or "modified" in src_low
            or "file system" in src_low
        )
        subtitle = f"{dt_str}  •  {src_label}  →  {dest_short}"

        sub_rect = QRect(text_left, card.top() + 35, text_w, 20)
        if item.included and is_fallback:
            painter.setPen(QColor("#fbbf24" if self._is_dark else "#b45309"))
        else:
            painter.setPen(fg_sub)
        painter.setFont(QFont("Segoe UI", 8))
        metrics_s = painter.fontMetrics()
        painter.drawText(
            sub_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            metrics_s.elidedText(subtitle, Qt.TextElideMode.ElideRight, text_w),
        )

        painter.restore()


class PlanCardListView(QListView):
    """QListView configured for smooth card rendering and direct checkbox toggling."""

    def __init__(self, model: PlanListModel, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._plan_model = model
        self._delegate = PlanCardDelegate(self)
        self.setModel(model)
        self.setItemDelegate(self._delegate)
        self.setMouseTracking(True)
        self.setUniformItemSizes(True)
        self.setSpacing(2)
        self.setFrameShape(QListView.Shape.NoFrame)
        self.setStyleSheet("QListView { background: transparent; border: none; outline: none; }")

    def set_dark_mode(self, is_dark: bool) -> None:
        self._delegate.set_dark_mode(is_dark)
        self.viewport().update()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            idx = self.indexAt(event.position().toPoint())
            if idx.isValid():
                card_rect = self.visualRect(idx).adjusted(4, 3, -4, -3)
                chk_rect = PlanCardDelegate.checkbox_rect(card_rect).adjusted(-6, -6, 6, 6)
                if chk_rect.contains(event.position().toPoint()):
                    self._plan_model.toggle_row(idx.row())
                    return
        super().mousePressEvent(event)
