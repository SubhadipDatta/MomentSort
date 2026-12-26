"""Graphical Timeline Histogram + Hotel-Booking Style Calendar Date Range Picker."""

from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
from typing import Optional

from PySide6.QtCore import QDate, QEvent, QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen, QTextCharFormat
from PySide6.QtWidgets import (
    QCalendarWidget,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


def _to_qdate(d: date) -> QDate:
    return QDate(d.year, d.month, d.day)


def _from_qdate(qd: QDate) -> date:
    return date(qd.year(), qd.month(), qd.day())


def _parse_typed_date(text: str) -> Optional[date]:
    s = text.strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%d-%m-%Y", "%d/%m/%Y", "%Y%m%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


class _RangeCalendarWidget(QCalendarWidget):
    """QCalendarWidget highlighting Start, End, and intermediate span like a hotel picker."""

    def __init__(self, is_dark: bool = False, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._start: Optional[date] = None
        self._end: Optional[date] = None
        self._is_dark = is_dark
        self.setGridVisible(False)
        self.setNavigationBarVisible(False)
        self.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)

        cell_bg = "#161c1a" if is_dark else "#ffffff"
        hdr_bg = "#1d2522" if is_dark else "#f2f5f3"
        bdr = "#2a3430" if is_dark else "#e0e6e2"
        self.setStyleSheet(
            f"QCalendarWidget {{ background-color: {cell_bg}; border: none; }}"
            f"QCalendarWidget QWidget {{ background-color: {cell_bg}; color: {'#eef2ef' if is_dark else '#141a17'}; }}"
            f"QCalendarWidget QTableView, QCalendarWidget QAbstractItemView {{ background-color: {cell_bg}; "
            f"alternate-background-color: {hdr_bg}; selection-background-color: transparent; "
            f"border: 1px solid {bdr}; border-radius: 8px; outline: none; }}"
        )
        hdr_fmt = QTextCharFormat()
        hdr_fmt.setForeground(QColor("#95a39c" if is_dark else "#4b5751"))
        hdr_fmt.setBackground(QColor(hdr_bg))
        self.setHeaderTextFormat(hdr_fmt)
        wk_fmt = QTextCharFormat()
        wk_fmt.setForeground(QColor("#a7e3ce" if is_dark else "#1f7a5c"))
        self.setWeekdayTextFormat(Qt.DayOfWeek.Saturday, wk_fmt)
        self.setWeekdayTextFormat(Qt.DayOfWeek.Sunday, wk_fmt)

    def set_range_highlight(self, start: Optional[date], end: Optional[date]) -> None:
        self._start = start
        self._end = end
        self.updateCells()

    def paintCell(self, painter: QPainter, rect: QRect, qdate: QDate) -> None:  # noqa: N802
        d = _from_qdate(qdate)
        in_month = qdate.month() == self.monthShown()
        enabled = self.minimumDate() <= qdate <= self.maximumDate()

        is_start = self._start is not None and d == self._start
        is_end = self._end is not None and d == self._end
        in_between = (
            self._start is not None
            and self._end is not None
            and self._start < d < self._end
        )

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        if self._is_dark:
            cell_bg = QColor("#161c1a")
            band_bg = QColor("#1b3b30")
            endpoint_bg = QColor("#34a882")
            endpoint_fg = QColor("#ffffff")
            text_fg = QColor("#eef2ef") if in_month else QColor("#526059")
            disabled_fg = QColor("#39443f")
        else:
            cell_bg = QColor("#ffffff")
            band_bg = QColor("#d7efe5")
            endpoint_bg = QColor("#1f7a5c")
            endpoint_fg = QColor("#ffffff")
            text_fg = QColor("#141a17") if in_month else QColor("#9aa8a1")
            disabled_fg = QColor("#c5ceca")

        painter.fillRect(rect, cell_bg)

        if in_between or is_start or is_end:
            band_rect = rect.adjusted(0, 4, 0, -4)
            if is_start and not is_end:
                band_rect.setLeft(rect.center().x())
            elif is_end and not is_start:
                band_rect.setRight(rect.center().x())
            if not (is_start and is_end):
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(band_bg)
                painter.drawRect(band_rect)

        if is_start or is_end:
            pill = rect.adjusted(4, 3, -4, -3)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(endpoint_bg)
            painter.drawRoundedRect(pill, 8, 8)
            painter.setPen(endpoint_fg)
        else:
            painter.setPen(text_fg if enabled else disabled_fg)

        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, str(qdate.day()))
        painter.restore()


class DateRangeCalendarDialog(QDialog):
    """Hotel-booking style Calendar Date-Range Picker with instant Year/Month jump & presets."""

    def __init__(
        self,
        min_date: date,
        max_date: date,
        cur_from: date,
        cur_to: date,
        all_dates: list[date],
        is_dark: Optional[bool] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Select Date Range")
        self.resize(520, 520)
        self.setModal(True)

        if is_dark is None:
            from PySide6.QtCore import QSettings

            is_dark = QSettings("MomentSort", "MomentSort").value("ui_theme_v2", "dark") == "dark"

        self._min_date = min_date
        self._max_date = max_date
        self._all_dates = all_dates
        self._sel_from: date = cur_from
        self._sel_to: date = cur_to
        self._is_dark = is_dark
        self._awaiting_end = False  # First click picks Start, second click picks End

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        hdr = QLabel("Pick Start and End Dates")
        hdr.setObjectName("pageTitle")
        sub = QLabel(
            "Type dates above (YYYY-MM-DD) or click Start and End dates on the calendar."
        )
        sub.setObjectName("subheading")
        sub.setWordWrap(True)
        root.addWidget(hdr)
        root.addWidget(sub)

        # Upper editable Start / End Date boxes + active step indicator
        step_row = QHBoxLayout()
        step_row.setSpacing(10)

        self._from_card, self._from_status, self._from_edit = self._build_date_input_card(
            "Start Date", False
        )
        self._to_card, self._to_status, self._to_edit = self._build_date_input_card(
            "End Date", True
        )

        step_row.addWidget(self._from_card, stretch=1)
        step_row.addWidget(self._to_card, stretch=1)
        root.addLayout(step_row)

        # Calendar Card
        cal_card = QFrame()
        cal_card.setObjectName("card")
        cl = QVBoxLayout(cal_card)
        cl.setContentsMargins(14, 12, 14, 12)
        cl.setSpacing(10)

        nav = QHBoxLayout()
        nav.setSpacing(6)
        self._prev_mo_btn = QPushButton("<")
        self._prev_mo_btn.setFixedWidth(36)
        self._prev_mo_btn.clicked.connect(lambda: self._shift_month(-1))

        self._month_combo = QComboBox()
        for m in range(1, 13):
            self._month_combo.addItem(calendar.month_name[m], m)
        self._month_combo.currentIndexChanged.connect(self._on_nav_combo_changed)

        self._year_combo = QComboBox()
        for y in range(min_date.year, max_date.year + 1):
            self._year_combo.addItem(str(y), y)
        self._year_combo.currentIndexChanged.connect(self._on_nav_combo_changed)

        self._next_mo_btn = QPushButton(">")
        self._next_mo_btn.setFixedWidth(36)
        self._next_mo_btn.clicked.connect(lambda: self._shift_month(1))

        nav.addWidget(self._prev_mo_btn)
        nav.addWidget(self._month_combo, stretch=2)
        nav.addWidget(self._year_combo, stretch=1)
        nav.addWidget(self._next_mo_btn)
        cl.addLayout(nav)

        self._cal = _RangeCalendarWidget(is_dark=is_dark)
        self._cal.setMinimumDate(_to_qdate(min_date))
        self._cal.setMaximumDate(_to_qdate(max_date))
        self._cal.clicked.connect(self._on_date_clicked)
        self._cal.currentPageChanged.connect(self._sync_nav_combos)
        cl.addWidget(self._cal)

        # Quick preset chips
        presets = QHBoxLayout()
        presets.setSpacing(6)
        for lbl, fn in (
            ("Full Span", self._preset_full),
            ("Last 30 Days", lambda: self._preset_days(30)),
            ("Last 6 Months", lambda: self._preset_days(183)),
            ("Latest Year", self._preset_latest_year),
        ):
            pb = QPushButton(lbl)
            pb.setStyleSheet("padding: 4px 10px; font-size: 11px;")
            pb.clicked.connect(fn)
            presets.addWidget(pb)
        presets.addStretch()
        cl.addLayout(presets)
        root.addWidget(cal_card, stretch=1)

        foot = QHBoxLayout()
        self._count_lbl = QLabel()
        self._count_lbl.setObjectName("badgeInfo")
        cancel_btn = QPushButton("Cancel")
        cancel_btn.setAutoDefault(False)
        cancel_btn.clicked.connect(self.reject)
        apply_btn = QPushButton("Apply Date Range")
        apply_btn.setObjectName("primary")
        apply_btn.setAutoDefault(False)
        apply_btn.clicked.connect(self.accept)
        foot.addWidget(self._count_lbl)
        foot.addStretch()
        foot.addWidget(cancel_btn)
        foot.addWidget(apply_btn)
        root.addLayout(foot)

        self._cal.setSelectedDate(_to_qdate(self._sel_from))
        self._cal.setCurrentPage(self._sel_from.year, self._sel_from.month)
        self._sync_nav_combos(self._sel_from.year, self._sel_from.month)
        self._refresh_ui()

    def _build_date_input_card(
        self, title_text: str, is_end: bool
    ) -> tuple[QFrame, QLabel, QLineEdit]:
        card = QFrame()
        card.setCursor(Qt.CursorShape.PointingHandCursor)
        card.setProperty("is_end_card", is_end)
        card.installEventFilter(self)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 9, 12, 9)
        lay.setSpacing(5)

        top = QHBoxLayout()
        top.setSpacing(6)
        title_lbl = QLabel(title_text)
        title_lbl.setStyleSheet("font-weight: 700; font-size: 12px; background: transparent; border: none;")
        status_lbl = QLabel()
        status_lbl.setStyleSheet("font-size: 11px; background: transparent; border: none;")
        top.addWidget(title_lbl)
        top.addStretch()
        top.addWidget(status_lbl)
        lay.addLayout(top)

        edit = QLineEdit()
        edit.setPlaceholderText("YYYY-MM-DD")
        edit.setProperty("is_end_edit", is_end)
        edit.installEventFilter(self)
        edit.textEdited.connect(lambda txt, e=is_end: self._on_date_text_edited(txt, e))
        edit.editingFinished.connect(lambda e=is_end: self._on_date_editing_finished(e))
        edit.returnPressed.connect(lambda e=is_end: self._on_date_editing_finished(e))
        lay.addWidget(edit)
        return card, status_lbl, edit

    def eventFilter(self, obj: object, event: QEvent) -> bool:  # noqa: N802
        if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.FocusIn):
            if obj in (self._from_card, self._from_edit) and self._awaiting_end:
                self._focus_pick_step(False, jump_calendar=False)
            elif obj in (self._to_card, self._to_edit) and not self._awaiting_end:
                self._focus_pick_step(True, jump_calendar=False)
        return super().eventFilter(obj, event)

    def _on_date_text_edited(self, text: str, is_end: bool) -> None:
        s = text.strip()
        if len(s) < 8:
            return
        parsed = _parse_typed_date(s)
        if parsed is None:
            return
        clamped = max(self._min_date, min(self._max_date, parsed))
        if not is_end:
            self._sel_from = clamped
            if self._sel_to < self._sel_from:
                self._sel_to = clamped
        else:
            self._sel_to = clamped
            if self._sel_from > self._sel_to:
                self._sel_from = clamped
        self._cal.setCurrentPage(clamped.year, clamped.month)
        self._refresh_ui(preserve_focus_text=True)

    def _on_date_editing_finished(self, is_end: bool) -> None:
        edit = self._to_edit if is_end else self._from_edit
        parsed = _parse_typed_date(edit.text())
        if parsed is not None:
            clamped = max(self._min_date, min(self._max_date, parsed))
            if not is_end:
                self._sel_from = clamped
                if self._sel_to < self._sel_from:
                    self._sel_to = clamped
            else:
                self._sel_to = clamped
                if self._sel_from > self._sel_to:
                    self._sel_from = clamped
            self._cal.setCurrentPage(clamped.year, clamped.month)
        self._refresh_ui(preserve_focus_text=False)

    def selected_dates(self) -> tuple[date, date]:
        return (min(self._sel_from, self._sel_to), max(self._sel_from, self._sel_to))

    def _focus_pick_step(self, pick_end: bool, jump_calendar: bool = True) -> None:
        self._awaiting_end = pick_end
        if jump_calendar:
            target = self._sel_to if pick_end else self._sel_from
            self._cal.setCurrentPage(target.year, target.month)
        self._refresh_ui(preserve_focus_text=not jump_calendar)

    def _on_date_clicked(self, qd: QDate) -> None:
        picked = _from_qdate(qd)
        if not self._awaiting_end:
            self._sel_from = picked
            if self._sel_to < self._sel_from:
                self._sel_to = picked
            self._awaiting_end = True
        else:
            if picked < self._sel_from:
                self._sel_to = self._sel_from
                self._sel_from = picked
            else:
                self._sel_to = picked
            self._awaiting_end = False
        self._refresh_ui()

    def _preset_full(self) -> None:
        self._sel_from = self._min_date
        self._sel_to = self._max_date
        self._awaiting_end = False
        self._refresh_ui()

    def _preset_days(self, days: int) -> None:
        self._sel_to = self._max_date
        self._sel_from = max(self._min_date, self._max_date - timedelta(days=days))
        self._awaiting_end = False
        self._cal.setCurrentPage(self._sel_to.year, self._sel_to.month)
        self._refresh_ui()

    def _preset_latest_year(self) -> None:
        self._sel_to = self._max_date
        self._sel_from = max(self._min_date, date(self._max_date.year, 1, 1))
        self._awaiting_end = False
        self._cal.setCurrentPage(self._sel_to.year, self._sel_to.month)
        self._refresh_ui()

    def _shift_month(self, delta: int) -> None:
        yr = self._cal.yearShown()
        mo = self._cal.monthShown() + delta
        if mo < 1:
            yr -= 1
            mo = 12
        elif mo > 12:
            yr += 1
            mo = 1
        clamped_y = min(self._max_date.year, max(self._min_date.year, yr))
        self._cal.setCurrentPage(clamped_y, mo)

    def _on_nav_combo_changed(self) -> None:
        y = self._year_combo.currentData()
        m = self._month_combo.currentData()
        if y and m:
            self._cal.setCurrentPage(int(y), int(m))

    def _sync_nav_combos(self, year: int, month: int) -> None:
        self._year_combo.blockSignals(True)
        self._month_combo.blockSignals(True)
        yi = self._year_combo.findData(year)
        if yi >= 0:
            self._year_combo.setCurrentIndex(yi)
        mi = self._month_combo.findData(month)
        if mi >= 0:
            self._month_combo.setCurrentIndex(mi)
        self._year_combo.blockSignals(False)
        self._month_combo.blockSignals(False)

    def _apply_step_card_style(self, card: QFrame, status_lbl: QLabel, active: bool) -> None:
        if self._is_dark:
            bg = "#1b332b" if active else "#161c1a"
            bdr = "#34a882" if active else "#2a3430"
            st_col = "#73d6b4" if active else "#8a9891"
        else:
            bg = "#e8f5ef" if active else "#ffffff"
            bdr = "#1f7a5c" if active else "#d4ddd8"
            st_col = "#1f7a5c" if active else "#5f6e66"
        card.setStyleSheet(
            f"QFrame {{ background-color: {bg}; border: 2px solid {bdr}; border-radius: 10px; }}"
        )
        status_lbl.setText("Active (Click / Type)" if active else "Click to pick")
        status_lbl.setStyleSheet(
            f"color: {st_col}; font-size: 11px; font-weight: 600; background: transparent; border: none;"
        )

    def _refresh_ui(self, preserve_focus_text: bool = False) -> None:
        d_from, d_to = self.selected_dates()
        self._cal.set_range_highlight(d_from, d_to)
        self._apply_step_card_style(self._from_card, self._from_status, not self._awaiting_end)
        self._apply_step_card_style(self._to_card, self._to_status, self._awaiting_end)

        if not (preserve_focus_text and self._from_edit.hasFocus()):
            self._from_edit.blockSignals(True)
            self._from_edit.setText(d_from.isoformat())
            self._from_edit.blockSignals(False)
        if not (preserve_focus_text and self._to_edit.hasFocus()):
            self._to_edit.blockSignals(True)
            self._to_edit.setText(d_to.isoformat())
            self._to_edit.blockSignals(False)

        cnt = sum(1 for d in self._all_dates if d_from <= d <= d_to)
        self._count_lbl.setText(f"{cnt:,} files in range")


class _TimelineCanvas(QWidget):
    """Paints a date-bucketed density histogram synced with range selection & drag scrub."""

    rangeChanged = Signal(object, object)  # (date_from, date_to) or (None, None)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setFixedHeight(64)
        self.setMouseTracking(True)

        self._min_date: Optional[date] = None
        self._max_date: Optional[date] = None
        self._sel_from: Optional[date] = None
        self._sel_to: Optional[date] = None
        self._buckets: list[int] = []
        self._dragging: Optional[str] = None
        self._is_dark = False

    def set_dark_mode(self, is_dark: bool) -> None:
        self._is_dark = is_dark
        self.update()

    def set_dates(self, dates: list[date], preserve_selection: bool = False) -> None:
        if not dates:
            self._min_date = None
            self._max_date = None
            self._sel_from = None
            self._sel_to = None
            self._buckets = []
            self.update()
            return

        new_min = min(dates)
        new_max = max(dates)
        prev_from = self._sel_from
        prev_to = self._sel_to
        self._min_date = new_min
        self._max_date = new_max

        if preserve_selection and prev_from is not None and prev_to is not None:
            self._sel_from = max(new_min, min(prev_from, new_max))
            self._sel_to = min(new_max, max(prev_to, self._sel_from))
        else:
            self._sel_from = new_min
            self._sel_to = new_max

        num_buckets = 48
        span = max(1, (self._max_date - self._min_date).days)
        counts = [0] * num_buckets
        for d in dates:
            idx = min(num_buckets - 1, int(((d - self._min_date).days / span) * (num_buckets - 1)))
            counts[idx] += 1
        self._buckets = counts
        self.update()

    def set_range(self, d_from: Optional[date], d_to: Optional[date]) -> None:
        if not self._min_date or not self._max_date:
            return
        if d_from is None or d_to is None:
            self._sel_from = self._min_date
            self._sel_to = self._max_date
            self.update()
            self.rangeChanged.emit(None, None)
            return

        clamped_from = max(self._min_date, min(d_from, self._max_date))
        clamped_to = min(self._max_date, max(d_to, clamped_from))
        self._sel_from = clamped_from
        self._sel_to = clamped_to
        self.update()
        if clamped_from == self._min_date and clamped_to == self._max_date:
            self.rangeChanged.emit(None, None)
        else:
            self.rangeChanged.emit(clamped_from, clamped_to)

    def reset_range(self) -> None:
        self.set_range(None, None)

    def selected_range(self) -> tuple[Optional[date], Optional[date]]:
        if not self._min_date or not self._max_date:
            return None, None
        if self._sel_from == self._min_date and self._sel_to == self._max_date:
            return None, None
        return self._sel_from, self._sel_to

    def bounds(self) -> tuple[Optional[date], Optional[date]]:
        return self._min_date, self._max_date

    def _track_rect(self) -> QRect:
        return QRect(16, 8, max(20, self.width() - 32), max(20, self.height() - 30))

    def _date_to_x(self, d: date) -> int:
        tr = self._track_rect()
        if not self._min_date or not self._max_date or self._min_date == self._max_date:
            return tr.left()
        ratio = (d - self._min_date).days / max(1, (self._max_date - self._min_date).days)
        return int(tr.left() + ratio * tr.width())

    def _x_to_date(self, x: int) -> date:
        assert self._min_date is not None and self._max_date is not None
        tr = self._track_rect()
        ratio = min(1.0, max(0.0, (x - tr.left()) / max(1, tr.width())))
        days = round(ratio * (self._max_date - self._min_date).days)
        return self._min_date + timedelta(days=days)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        tr = self._track_rect()
        track_y = tr.bottom() + 10

        if not self._min_date or not self._max_date or not self._buckets:
            painter.setPen(QColor("#94a3b8"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Scan files to view date timeline")
            return

        assert self._sel_from is not None and self._sel_to is not None
        x_left = self._date_to_x(self._sel_from)
        x_right = self._date_to_x(self._sel_to)
        if self._min_date == self._max_date:
            x_left = tr.left()
            x_right = tr.right()

        active_bar = QColor("#34a882") if self._is_dark else QColor("#1f7a5c")
        muted_bar = QColor("#2b3631") if self._is_dark else QColor("#d1dad5")

        max_cnt = max(self._buckets) or 1
        bar_w = max(2.0, tr.width() / len(self._buckets))
        for i, cnt in enumerate(self._buckets):
            bx = tr.left() + i * bar_w
            bh = 4.0 if cnt == 0 else max(6.0, (cnt / max_cnt) * (tr.height() - 4))
            by = tr.bottom() - bh
            in_range = (bx + bar_w * 0.5) >= x_left and (bx + bar_w * 0.5) <= x_right
            color = active_bar if (cnt > 0 and in_range) else muted_bar
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(int(bx + 1), int(by), max(2, int(bar_w - 2)), int(bh), 2, 2)

        track_col = QColor("#2b3631") if self._is_dark else QColor("#d1dad5")
        painter.setPen(QPen(track_col, 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(tr.left(), track_y, tr.right(), track_y)
        painter.setPen(QPen(active_bar, 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(x_left, track_y, x_right, track_y)

        for hx in (x_left, x_right):
            painter.setPen(QPen(active_bar, 2.5))
            painter.setBrush(QColor("#ffffff"))
            painter.drawEllipse(QPoint(hx, track_y), 7, 7)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if not self._min_date or not self._max_date or self._min_date == self._max_date:
            return
        assert self._sel_from is not None and self._sel_to is not None
        x = int(event.position().x())
        x_left = self._date_to_x(self._sel_from)
        x_right = self._date_to_x(self._sel_to)
        self._dragging = "left" if abs(x - x_left) <= abs(x - x_right) else "right"
        self._update_drag(x)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._dragging:
            self._update_drag(int(event.position().x()))

    def mouseReleaseEvent(self, _event: QMouseEvent) -> None:  # noqa: N802
        self._dragging = None

    def _update_drag(self, x: int) -> None:
        if not self._min_date or not self._max_date:
            return
        assert self._sel_from is not None and self._sel_to is not None
        picked = self._x_to_date(x)
        if self._dragging == "left":
            self._sel_from = min(picked, self._sel_to)
        elif self._dragging == "right":
            self._sel_to = max(picked, self._sel_from)
        self.update()
        f, t = self.selected_range()
        self.rangeChanged.emit(f, t)


class TimelineRangeWidget(QFrame):
    """Timeline histogram paired with a hotel-booking style Calendar Date-Range Selector."""

    rangeChanged = Signal()

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("card")
        from PySide6.QtWidgets import QSizePolicy

        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self._all_dates: list[date] = []
        self._is_dark = False

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 10)
        root.setSpacing(6)

        hdr = QHBoxLayout()
        title = QLabel("Date Range Filter")
        title.setObjectName("sectionTitle")
        self._range_lbl = QLabel("All dates included")
        self._range_lbl.setObjectName("badgeInfo")
        self._reset_btn = QPushButton("Reset Range")
        self._reset_btn.setStyleSheet("padding: 4px 10px; font-size: 11px;")
        self._reset_btn.clicked.connect(self._on_reset)
        hdr.addWidget(title)
        hdr.addStretch()
        hdr.addWidget(self._range_lbl)
        hdr.addWidget(self._reset_btn)
        root.addLayout(hdr)

        self._canvas = _TimelineCanvas()
        self._canvas.rangeChanged.connect(self._on_canvas_changed)
        root.addWidget(self._canvas)

        # Hotel-booking date range bar + undated count
        picker_row = QHBoxLayout()
        picker_row.setSpacing(8)

        self._min_lbl = QLabel("—")
        self._min_lbl.setObjectName("subheading")

        self._from_btn = QPushButton("From: —")
        self._from_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._from_btn.setStyleSheet("padding: 6px 12px; font-weight: 600;")
        self._from_btn.clicked.connect(lambda: self._open_calendar_picker(pick_end=False))

        arrow_lbl = QLabel("→")
        arrow_lbl.setObjectName("subheading")

        self._to_btn = QPushButton("To: —")
        self._to_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._to_btn.setStyleSheet("padding: 6px 12px; font-weight: 600;")
        self._to_btn.clicked.connect(lambda: self._open_calendar_picker(pick_end=True))

        self._cal_btn = QPushButton("Select Dates (Calendar)")
        self._cal_btn.setObjectName("primary")
        self._cal_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cal_btn.setStyleSheet("padding: 6px 14px; font-size: 12px;")
        self._cal_btn.clicked.connect(lambda: self._open_calendar_picker(pick_end=False))

        self._max_lbl = QLabel("—")
        self._max_lbl.setObjectName("subheading")

        self._include_undated_chk = QCheckBox("Keep files with no detected date (0 files)")
        self._include_undated_chk.setChecked(True)
        self._include_undated_chk.toggled.connect(lambda _v: self.rangeChanged.emit())

        picker_row.addWidget(self._from_btn)
        picker_row.addWidget(arrow_lbl)
        picker_row.addWidget(self._to_btn)
        picker_row.addWidget(self._cal_btn)
        picker_row.addStretch()
        picker_row.addWidget(self._include_undated_chk)
        root.addLayout(picker_row)
        self._min_lbl.setVisible(False)
        self._max_lbl.setVisible(False)

    def set_dark_mode(self, is_dark: bool) -> None:
        self._is_dark = is_dark
        self._canvas.set_dark_mode(is_dark)

    def set_dates(
        self,
        dates: list[date],
        undated_count: int = 0,
        preserve_selection: bool = False,
    ) -> None:
        self._all_dates = dates
        self._canvas.set_dates(dates, preserve_selection=preserve_selection)
        noun = "file" if undated_count == 1 else "files"
        self._include_undated_chk.setText(f"Keep files with no detected date ({undated_count:,} {noun})")
        has_dates = bool(dates)
        self._from_btn.setEnabled(has_dates)
        self._to_btn.setEnabled(has_dates)
        self._cal_btn.setEnabled(has_dates)
        if dates:
            lo, hi = min(dates), max(dates)
            self._min_lbl.setText(lo.isoformat())
            self._max_lbl.setText(hi.isoformat())
            self._sync_picker_labels()
        else:
            self._min_lbl.setText("—")
            self._max_lbl.setText("—")
            self._from_btn.setText("From: —")
            self._to_btn.setText("To: —")
            self._range_lbl.setText("No dated files")

    def set_selected_range(self, d_from: Optional[date], d_to: Optional[date]) -> None:
        self._canvas.set_range(d_from, d_to)

    def selected_range(self) -> tuple[Optional[date], Optional[date]]:
        return self._canvas.selected_range()

    def include_undated(self) -> bool:
        return self._include_undated_chk.isChecked()

    def _on_reset(self) -> None:
        self._canvas.reset_range()

    def _open_calendar_picker(self, pick_end: bool = False) -> None:
        lo, hi = self._canvas.bounds()
        if not lo or not hi:
            return
        cur_f, cur_t = self._canvas.selected_range()
        dlg = DateRangeCalendarDialog(
            min_date=lo,
            max_date=hi,
            cur_from=cur_f or lo,
            cur_to=cur_t or hi,
            all_dates=self._all_dates,
            is_dark=self._is_dark,
            parent=self,
        )
        dlg._focus_pick_step(pick_end)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            d_from, d_to = dlg.selected_dates()
            self._canvas.set_range(d_from, d_to)

    def _sync_picker_labels(self) -> None:
        lo, hi = self._canvas.bounds()
        if not lo or not hi:
            return
        cur_f, cur_t = self._canvas.selected_range()
        show_f = cur_f or lo
        show_t = cur_t or hi
        self._from_btn.setText(f"From: {show_f.isoformat()}")
        self._to_btn.setText(f"To: {show_t.isoformat()}")
        if cur_f is None or cur_t is None:
            self._range_lbl.setText(f"All Dates ({len(self._all_dates):,} dated files)")
        else:
            count = sum(1 for d in self._all_dates if cur_f <= d <= cur_t)
            self._range_lbl.setText(f"{cur_f.isoformat()} → {cur_t.isoformat()} ({count:,} files)")

    def _on_canvas_changed(self, _d_from: Optional[date], _d_to: Optional[date]) -> None:
        self._sync_picker_labels()
        self.rangeChanged.emit()
