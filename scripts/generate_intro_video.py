"""Generate MomentSort v0.5.4 natural-voice motion-graphics intro video & poster thumbnail."""

from __future__ import annotations

import asyncio
import json
import math
import shutil
import struct
import subprocess
import sys
import wave
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

REPO_ROOT = Path(__file__).resolve().parents[1]
ASSETS_DIR = REPO_ROOT / "assets"
DOCS_ASSETS = REPO_ROOT / "docs" / "assets"
SCRATCH = Path(r"C:\Users\subha\.gemini\antigravity\brain\26b04153-010d-4927-9420-858b379544cd\scratch")
VID_ASSETS = SCRATCH / "vid_assets"
PYDEPS_DIR = SCRATCH / "pydeps"
if PYDEPS_DIR.is_dir() and str(PYDEPS_DIR) not in sys.path:
    sys.path.insert(0, str(PYDEPS_DIR))
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

VOICE = "en-US-AvaMultilingualNeural"
WIDTH = 1920
HEIGHT = 1080
FPS = 30

# Warm Graphite Sage Studio Palette
BG_TOP = QColor("#0d1311")
BG_BOT = QColor("#131b18")
CARD_BG = QColor("#19231f")
CARD_BORDER = QColor("#2c3c35")
EMERALD = QColor("#34a882")
MINT = QColor("#6ee7b7")
DEEP_GREEN = QColor("#1b5e46")
WARM_GOLD = QColor("#f59e0b")
SOFT_CORAL = QColor("#f87171")
SKY = QColor("#38bdf8")
INK = QColor("#f4f7f5")
MUTED = QColor("#9eb2a8")

CHAPTERS = [
    {
        "id": "ch1_story_problem",
        "narration": (
            "Imagine coming home with thousands of photos and videos spread across your phone, "
            "camera memory cards, and old backup folders. "
            "When you copy them normally, real dates get replaced, screenshots and hidden phone trash slip in, "
            "and duplicate files pile up fast. "
            "Meet MomentSort. It turns messy folders into clean, meaningful libraries like "
            "twenty twenty-six, zero-six dash June, automatically."
        ),
    },
    {
        "id": "ch2_multi_folder_brain",
        "narration": (
            "In version zero point five point four, you can add as many source folders as you want at once — "
            "choosing copy or move independently for each folder, with a dedicated output archive below. "
            "Instead of trusting when a file was transferred, MomentSort reads the true camera shutter moment inside your photos and videos, "
            "falling back cleanly only when needed."
        ),
    },
    {
        "id": "ch3_filter_calendar",
        "narration": (
            "Before touching any files, MomentSort gives you effortless visual control. "
            "Toggle photo or video formats with a click, clear away detected screenshots and trash clutter, "
            "and pick exact trip dates using a familiar hotel-style calendar — click your start and end days, or type them right in."
        ),
    },
    {
        "id": "ch4_preview_twins",
        "narration": (
            "Next, browse your memories as rich preview cards and play video clips right inside the app. "
            "MomentSort uses fast sixty-four kilobyte edge checks and a compact history cache to verify exact duplicates across every folder and output archive. "
            "With Match Folder Mode, Copy folders auto-skip safely while Move folders clean verified duplicates, and same-name conflicts open side-by-side."
        ),
    },
    {
        "id": "ch5_fast_summary",
        "narration": (
            "Before clicking Start, you can even flip any folder between Copy and Move right on the summary screen with zero re-scan. "
            "Speed adapts automatically to SSDs, hard drives, and memory cards, creating folders only as files arrive — "
            "so pausing or stopping mid-run never leaves empty directories behind, and a live graphical dashboard tracks every memory."
        ),
    },
    {
        "id": "ch6_global_creators",
        "narration": (
            "Best of all, everything is bundled cleanly inside one simple installer for Windows, Mac, and Linux, "
            "across both sixty-four-bit and ARM processors — with no extra setup needed. "
            "MomentSort is a free, open-source project built by Subhadip Datta and Antigravity. "
            "Download it on GitHub and keep every moment in its right place."
        ),
    },
]


def _find_tool(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    for cand in (
        Path(rf"C:\Users\subha\miniconda3\envs\torch\Library\bin\{name}.exe"),
        Path(rf"C:\ffmpeg\bin\{name}.exe"),
    ):
        if cand.is_file():
            return str(cand)
    raise FileNotFoundError(f"{name} not found")


def _ease_out(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return 1.0 - (1.0 - x) ** 3


def _ease_io(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3.0 - 2.0 * x)


async def _generate_voice_tracks(out_dir: Path) -> None:
    import edge_tts

    for ch in CHAPTERS:
        mp3 = out_dir / f"{ch['id']}.mp3"
        comm = edge_tts.Communicate(ch["narration"], VOICE, rate="+0%")
        await comm.save(str(mp3))


def _probe_dur(ffprobe: str, path: Path) -> float:
    out = subprocess.check_output(
        [ffprobe, "-v", "quiet", "-print_format", "json", "-show_format", str(path)],
        text=True,
    )
    return float(json.loads(out)["format"]["duration"])


def _synthesize_ambient_bed(wav_path: Path, duration_sec: float, sr: int = 48000) -> None:
    """Synthesize a soft warm harmonic synth pad (Cadd9 -> Am7 -> Fmaj7 -> G6) gently in stereo."""
    chords = [
        (130.81, 196.00, 246.94, 293.66),  # Cmaj9 low
        (110.00, 164.81, 220.00, 261.63),  # Am7
        (87.31, 130.81, 174.61, 220.00),   # Fmaj7
        (98.00, 146.83, 196.00, 246.94),   # G6
    ]
    n_samples = int(duration_sec * sr)
    chord_len = 8.0  # smooth 8-second harmonic drift per chord

    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)

        chunk_frames = 4800
        for start in range(0, n_samples, chunk_frames):
            end = min(n_samples, start + chunk_frames)
            buf = bytearray()
            for idx in range(start, end):
                t = idx / sr
                c_pos = (t / chord_len) % len(chords)
                c0 = chords[int(c_pos)]
                c1 = chords[(int(c_pos) + 1) % len(chords)]
                frac = c_pos - int(c_pos)
                blend = _ease_io(max(0.0, (frac - 0.72) / 0.28))

                # Envelope fade in/out over the whole film
                env = 1.0
                if t < 1.8:
                    env = t / 1.8
                elif t > duration_sec - 2.5:
                    env = max(0.0, (duration_sec - t) / 2.5)
                shimmer = 0.85 + 0.15 * math.sin(2 * math.pi * 0.18 * t)

                val_l = 0.0
                val_r = 0.0
                for h_i, (f0, f1) in enumerate(zip(c0, c1)):
                    w = (1.0 - blend) * math.sin(2 * math.pi * f0 * t + h_i * 0.4) + blend * math.sin(
                        2 * math.pi * f1 * t + h_i * 0.4
                    )
                    amp = 0.18 / (1.0 + 0.35 * h_i)
                    pan_l = 0.65 if h_i % 2 == 0 else 0.40
                    pan_r = 0.40 if h_i % 2 == 0 else 0.65
                    val_l += w * amp * pan_l
                    val_r += w * amp * pan_r

                gain = 0.065 * env * shimmer  # ~ -24 dB unobtrusive warm bed
                s_l = max(-32767, min(32767, int(val_l * gain * 32767)))
                s_r = max(-32767, min(32767, int(val_r * gain * 32767)))
                buf.extend(struct.pack("<hh", s_l, s_r))
            wf.writeframes(bytes(buf))


def _capture_latest_ui_assets(app: QApplication) -> None:
    """Capture fresh high-resolution UI frames directly from live v0.5.4 widgets."""
    from datetime import date, datetime, timedelta
    from PIL import Image, ImageDraw
    from momentsort.core.models import (
        DateTier,
        OperationMode,
        ScanResult,
        ScannedFile,
        SortConfig,
    )
    from momentsort.core.planner import build_sort_plan
    from momentsort.core.scanner import compute_tier_summaries
    from momentsort.ui.main_window import MainWindow
    from momentsort.ui.widgets.timeline_bar import DateRangeCalendarDialog

    VID_ASSETS.mkdir(parents=True, exist_ok=True)
    sample_dir = SCRATCH / "_vid_sample_media"
    sample_dir.mkdir(parents=True, exist_ok=True)
    out_sample = sample_dir / "ArchiveOut"
    out_sample.mkdir(parents=True, exist_ok=True)

    # Create 28 crisp unique sample photos for realistic preview cards
    pal = [(31, 122, 92), (180, 83, 9), (45, 95, 138), (94, 125, 108)]
    sfs: list[ScannedFile] = []
    base_dt = datetime(2024, 3, 15, 10, 30, 0)
    for idx in range(28):
        p = sample_dir / f"IMG_2025_{idx + 1:03d}.jpg"
        im = Image.new("RGB", (640, 420), pal[idx % len(pal)])
        dr = ImageDraw.Draw(im)
        cx, cy = 140 + (idx * 13) % 240, 60 + (idx * 9) % 120
        dr.ellipse([cx, cy, cx + 220, cy + 200], fill=(235, 245, 240))
        dr.rectangle([40, 340, 120 + idx * 14, 380], fill=(255, 210, 140))
        im.save(p)
        dt = base_dt + timedelta(days=idx * 24)
        sfs.append(
            ScannedFile(
                path=p,
                relative_path=Path(p.name),
                extension="jpg",
                size_bytes=p.stat().st_size,
                mtime=dt,
                metadata_dates={"ExifIFD:DateTimeOriginal": dt},
                filename_date=dt,
                best_tier=DateTier.CAMERA_TAKEN,
                best_date=dt,
                best_source="Date Taken (Camera EXIF)",
            )
        )

    win = MainWindow()
    win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    win.resize(1380, 900)
    win.clear_input_dirs()
    f1 = Path(r"D:\Photos\FamilyTrip_2026")
    f2 = Path(r"E:\SD_Card\DCIM")
    f3 = Path(r"C:\Photos\CameraRoll")
    f4 = Path(r"F:\Archives\Travel_Clips")
    for f in (f1, f2, f3, f4):
        win.add_input_dir(f)
    win.set_folder_mode(f1, OperationMode.COPY)
    win.set_folder_mode(f2, OperationMode.MOVE)
    win.set_folder_mode(f3, OperationMode.COPY)
    win.set_folder_mode(f4, OperationMode.MOVE)
    win._output_edit.setText(r"E:\PhotoLibrary")
    win._apply_theme("dark")
    win.show()
    app.processEvents()
    app.processEvents()
    win.grab().save(str(VID_ASSETS / "ui_v054_step1.png"))

    sr = ScanResult(
        input_dir=sample_dir,
        total_files_seen=len(sfs),
        ignored_files=[],
        extension_counts={"jpg": len(sfs)},
        discovered_tags=[],
        tier_summaries=compute_tier_summaries(sfs),
        files=sfs,
        exiftool_available=True,
        exiftool_version="13.71",
    )
    win.clear_input_dirs()
    win.add_input_dir(sample_dir)
    win._output_edit.setText(str(out_sample))
    win._on_scan_finished(sr)
    win._apply_theme("dark")
    app.processEvents()
    app.processEvents()
    win.grab().save(str(VID_ASSETS / "ui_step2.png"))

    # Capture dark Hotel Calendar popup
    cal = DateRangeCalendarDialog(
        min_date=date(2024, 3, 15),
        max_date=date(2025, 12, 31),
        cur_from=date(2024, 6, 1),
        cur_to=date(2025, 9, 15),
        all_dates=[sf.best_date.date() for sf in sfs if sf.best_date],
        is_dark=True,
        parent=win,
    )
    cal.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    cal.show()
    app.processEvents()
    app.processEvents()
    cal.grab().save(str(VID_ASSETS / "v054_calendar_dark.png"))
    cal.close()

    # Step 3 Preview (dark) & Step 4 Graphical Summary + Live Sync Bar (dark)
    plan = build_sort_plan(sfs, SortConfig(input_dir=sample_dir, output_dir=out_sample, included_extensions=["jpg"]))
    win._on_plan_finished(plan)
    win._apply_theme("dark")
    win._go_to_step(2)
    app.processEvents()
    app.processEvents()
    win.grab().save(str(VID_ASSETS / "ui_step3.png"))

    win.clear_input_dirs()
    for f in (f1, f2, f3, f4):
        win.add_input_dir(f)
    win.set_folder_mode(f1, OperationMode.COPY)
    win.set_folder_mode(f2, OperationMode.MOVE)
    win.set_folder_mode(f3, OperationMode.COPY)
    win.set_folder_mode(f4, OperationMode.MOVE)
    win._go_to_step(3)
    app.processEvents()
    app.processEvents()
    win.grab().save(str(VID_ASSETS / "ui_step4_dark.png"))
    win.hide()
    app.processEvents()


class Animator:
    def __init__(self) -> None:
        self.svg = QSvgRenderer(str(ASSETS_DIR / "logo.svg"))
        self.ui_step1 = QPixmap(str(VID_ASSETS / "ui_v054_step1.png"))
        self.ui_step2 = QPixmap(str(VID_ASSETS / "ui_step2.png"))
        self.ui_step3 = QPixmap(str(VID_ASSETS / "ui_step3.png"))
        self.ui_step4 = QPixmap(str(VID_ASSETS / "ui_step4_dark.png"))
        self.cal_dark = QPixmap(str(VID_ASSETS / "v054_calendar_dark.png"))

    def draw_canvas(self, p: QPainter, t_global: float) -> None:
        grad = QLinearGradient(0, 0, 0, HEIGHT)
        grad.setColorAt(0.0, BG_TOP)
        grad.setColorAt(1.0, BG_BOT)
        p.fillRect(0, 0, WIDTH, HEIGHT, grad)

        # Gentle drifting emerald nebula lights (organic, no PPT static grid)
        for i, (cx_b, cy_b, spd, rad_sz, col) in enumerate([
            (0.22, 0.25, 0.22, 760, QColor(52, 168, 130, 42)),
            (0.78, 0.72, 0.17, 680, QColor(56, 189, 248, 22)),
            (0.50, 0.50, 0.12, 820, QColor(27, 94, 70, 34)),
        ]):
            gx = WIDTH * (cx_b + 0.08 * math.sin(t_global * spd + i * 2.1))
            gy = HEIGHT * (cy_b + 0.06 * math.cos(t_global * spd * 1.3 + i))
            rg = QRadialGradient(gx, gy, rad_sz)
            rg.setColorAt(0.0, col)
            rg.setColorAt(1.0, QColor(13, 19, 17, 0))
            p.fillRect(0, 0, WIDTH, HEIGHT, rg)

    def draw_rounded_card(self, p: QPainter, rect: QRectF, border: QColor = CARD_BORDER, bg: QColor = CARD_BG, r: float = 20.0) -> None:
        p.setPen(QPen(border, 1.8))
        p.setBrush(bg)
        p.drawRoundedRect(rect, r, r)

    def draw_ui_showcase(self, p: QPainter, rect: QRectF, pix: QPixmap, scale_zoom: float = 1.0, float_y: float = 0.0) -> None:
        if pix.isNull():
            return
        r = rect.translated(0, float_y)
        # Soft drop shadow
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 110))
        p.drawRoundedRect(r.adjusted(8, 14, 16, 22), 22, 22)

        self.draw_rounded_card(p, r, border=QColor(52, 168, 130, 130), bg=QColor("#111815"), r=20)
        inner = r.adjusted(10, 10, -10, -10)
        scaled = pix.scaled(int(inner.width() * scale_zoom), int(inner.height() * scale_zoom), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        px = inner.center().x() - scaled.width() / 2
        py = inner.center().y() - scaled.height() / 2
        clip = QPainterPath()
        clip.addRoundedRect(inner, 14, 14)
        p.save()
        p.setClipPath(clip)
        p.drawPixmap(int(px), int(py), scaled)
        p.restore()

    def draw_floating_caption(self, p: QPainter, text: str, sub: str = "", y: float = 64.0) -> None:
        p.setPen(INK)
        p.setFont(QFont("Segoe UI", 34, QFont.Weight.Bold))
        p.drawText(QRectF(100, y - 10, WIDTH - 200, 74), Qt.AlignmentFlag.AlignCenter, text)
        if sub:
            p.setPen(MUTED)
            p.setFont(QFont("Segoe UI", 19))
            p.drawText(QRectF(180, y + 60, WIDTH - 360, 48), Qt.AlignmentFlag.AlignCenter, sub)

    def draw_cursor(self, p: QPainter, pos: QPointF, clicking: bool = False) -> None:
        if clicking:
            p.setPen(QPen(MINT, 2.5))
            p.setBrush(QColor(110, 231, 183, 60))
            p.drawEllipse(pos, 22, 22)
        arrow = QPainterPath()
        arrow.moveTo(pos)
        arrow.lineTo(pos + QPointF(0, 30))
        arrow.lineTo(pos + QPointF(8, 23))
        arrow.lineTo(pos + QPointF(16, 36))
        arrow.lineTo(pos + QPointF(21, 33))
        arrow.lineTo(pos + QPointF(13, 20))
        arrow.lineTo(pos + QPointF(23, 20))
        arrow.closeSubpath()
        p.setPen(QPen(QColor("#0d1311"), 2.0))
        p.setBrush(QColor("#ffffff"))
        p.drawPath(arrow)

    def render_frame(self, p: QPainter, ch_idx: int, t: float, dur: float, t_global: float) -> None:
        self.draw_canvas(p, t_global)
        alpha = min(_ease_out(t / 0.65), _ease_out((dur - t) / 0.55))
        p.setOpacity(alpha)

        if ch_idx == 0:
            self._ch1_story(p, t, dur)
        elif ch_idx == 1:
            self._ch2_multi_folder(p, t, dur)
        elif ch_idx == 2:
            self._ch3_filters_calendar(p, t, dur)
        elif ch_idx == 3:
            self._ch4_preview_twins(p, t, dur)
        elif ch_idx == 4:
            self._ch5_fast_summary(p, t, dur)
        else:
            self._ch6_global_credits(p, t, dur)

        p.setOpacity(1.0)

    def _ch1_story(self, p: QPainter, t: float, dur: float) -> None:
        # Phase A (0..13s): Scattered chaotic photos -> Phase B (13s+): Flowing smoothly into gleaming MomentSort Year/Month folders
        morph = _ease_io((t - 11.5) / 3.5)

        if morph < 0.99:
            p.save()
            p.setOpacity((1.0 - morph) * p.opacity())
            self.draw_floating_caption(p, "Memories Scattered Everywhere?", "Photos & videos split across phones, memory cards, and old folders", 56)

            # Scattered drifting photo/video cards wobbling gently with red warning badges
            cards = [
                (260, 290, -7, "IMG_4821.jpg", "Wrong Date Today", SOFT_CORAL),
                (760, 250, 5, "Screenshot_99.png", "Unwanted Screen", WARM_GOLD),
                (1280, 310, -4, ".trashed-171.jpg", "Hidden Phone Trash", SOFT_CORAL),
                (440, 620, 6, "VID_0094.mp4", "Lost In Subfolder", WARM_GOLD),
                (1080, 610, -6, "DSC_copy (2).jpg", "Hidden Duplicate", SOFT_CORAL),
            ]
            for i, (cx, cy, ang, nm, tag, col) in enumerate(cards):
                drift_x = cx + 16 * math.sin(t * 0.9 + i) + morph * (960 - cx) * 0.55
                drift_y = cy + 14 * math.cos(t * 1.1 + i * 1.3) + morph * (540 - cy) * 0.55
                p.save()
                p.translate(drift_x, drift_y)
                p.rotate(ang * (1.0 - morph))
                cr = QRectF(-165, -95, 330, 190)
                self.draw_rounded_card(p, cr, border=col, r=18)
                # Mini landscape thumbnail graphic inside card
                thumb = QRectF(-145, -75, 290, 96)
                tg = QLinearGradient(thumb.topLeft(), thumb.bottomRight())
                tg.setColorAt(0, QColor("#243831"))
                tg.setColorAt(1, QColor("#16231e"))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(tg)
                p.drawRoundedRect(thumb, 10, 10)
                p.setPen(INK)
                p.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
                p.drawText(QRectF(-145, 24, 290, 36), Qt.AlignmentFlag.AlignLeft, nm)
                # Badge
                br = QRectF(-145, 62, 210, 28)
                p.setBrush(QColor(col.red(), col.green(), col.blue(), 45))
                p.drawRoundedRect(br, 14, 14)
                p.setPen(col)
                p.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
                p.drawText(br, Qt.AlignmentFlag.AlignCenter, tag)
                p.restore()
            p.restore()

        if morph > 0.01:
            p.save()
            p.setOpacity(morph * p.opacity())
            pop = _ease_out(morph)
            self.draw_floating_caption(p, "Meet MomentSort", "Every genuine photo & video organized into clean Year and Month moments", 64)

            # Center MomentSort Emblem + Clean Output Tree
            logo_sz = 180 * (0.85 + 0.15 * pop)
            self.svg.render(p, QRectF(420 - logo_sz / 2, 460 - logo_sz / 2, logo_sz, logo_sz))
            p.setPen(INK)
            p.setFont(QFont("Segoe UI", 44, QFont.Weight.Bold))
            p.drawText(QRectF(170, 565, 500, 92), Qt.AlignmentFlag.AlignCenter, "MomentSort")
            p.setPen(MINT)
            p.setFont(QFont("Segoe UI", 22, QFont.Weight.DemiBold))
            p.drawText(QRectF(170, 660, 500, 50), Qt.AlignmentFlag.AlignCenter, "Version 0.5.4")

            # Animated Curved Glow Arcs -> Clean Folder Cards
            folders = [
                ("2026 / 06-June", "Summer Vacation • 342 Photos & Videos", EMERALD),
                ("2026 / 08-August", "Family Trip • 189 Memories", MINT),
                ("2025 / 12-December", "Holiday Celebrations • 214 Clips", SKY),
            ]
            for idx, (f_name, f_sub, col) in enumerate(folders):
                fx = 920 + (1.0 - pop) * 80
                fy = 278 + idx * 188
                # Glowing bezier ribbon
                path = QPainterPath(QPointF(540, 460))
                path.cubicTo(QPointF(720, 460), QPointF(740, fy + 74), QPointF(fx, fy + 74))
                p.setPen(QPen(QColor(col.red(), col.green(), col.blue(), 140), 3.5))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(path)

                fcard = QRectF(fx, fy, 790, 154)
                self.draw_rounded_card(p, fcard, border=col, r=20)
                # Folder icon tab
                tab = QRectF(fx + 28, fy + 44, 64, 52)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(col)
                p.drawRoundedRect(tab, 10, 10)
                p.setPen(INK)
                p.setFont(QFont("Segoe UI", 25, QFont.Weight.Bold))
                p.drawText(QRectF(fx + 116, fy + 22, 620, 56), Qt.AlignmentFlag.AlignVCenter, f_name)
                p.setPen(MUTED)
                p.setFont(QFont("Segoe UI", 17))
                p.drawText(QRectF(fx + 116, fy + 80, 620, 42), Qt.AlignmentFlag.AlignVCenter, f_sub)
            p.restore()

    def _ch2_multi_folder(self, p: QPainter, t: float, dur: float) -> None:
        self.draw_floating_caption(p, "One Place for Every Folder", "Combine multiple drives, phones & folders — guided by true camera dates", 50)

        # Top-Left: Real Step 1 Multi-Folder UI gently floating
        float_y = 6.0 * math.sin(t * 1.4)
        self.draw_ui_showcase(p, QRectF(80, 178, 950, 620), self.ui_step1, float_y=float_y)

        # Right side: Visual Multi-Source Funnel + True Time Finder
        fx_card = QRectF(1080, 178, 760, 820)
        self.draw_rounded_card(p, fx_card, border=CARD_BORDER, r=24)

        p.setPen(MINT)
        p.setFont(QFont("Segoe UI", 22, QFont.Weight.Bold))
        p.drawText(QRectF(1120, 206, 680, 50), Qt.AlignmentFlag.AlignLeft, "Add Multiple Folders at Once")

        sources = ["Phone Camera (DCIM)", "DSLR Memory Card", "Old Family Backup"]
        for i, s_lbl in enumerate(sources):
            sr = QRectF(1120, 276 + i * 74, 340, 54)
            self.draw_rounded_card(p, sr, border=EMERALD, bg=QColor("#152c24"), r=14)
            p.setPen(INK)
            p.setFont(QFont("Segoe UI", 16, QFont.Weight.DemiBold))
            p.drawText(sr, Qt.AlignmentFlag.AlignCenter, s_lbl)
            # Animated dot stream into funnel
            path = QPainterPath(QPointF(sr.right(), sr.center().y()))
            path.cubicTo(QPointF(1530, sr.center().y()), QPointF(1540, 380), QPointF(1610, 380))
            p.setPen(QPen(EMERALD, 2.5))
            p.drawPath(path)
            pt = path.pointAtPercent((t * 0.7 + i * 0.3) % 1.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(MINT)
            p.drawEllipse(pt, 6, 6)

        hub = QRectF(1610, 316, 184, 128)
        self.draw_rounded_card(p, hub, border=MINT, bg=DEEP_GREEN, r=20)
        p.setPen(INK)
        p.setFont(QFont("Segoe UI", 18, QFont.Weight.Bold))
        p.drawText(hub, Qt.AlignmentFlag.AlignCenter, "Smart Scan\n& Merge")

        # Bottom right: True Date Memory Ladder (non-technical!)
        p.setPen(MINT)
        p.setFont(QFont("Segoe UI", 22, QFont.Weight.Bold))
        p.drawText(QRectF(1120, 540, 680, 50), Qt.AlignmentFlag.AlignLeft, "Reads the Real Shutter Moment First")
        steps = [
            ("1. Camera Shutter Time", "Trusted first whenever available inside photos & videos", EMERALD),
            ("2. Smart Filename Date", "Reads dates like 20260614 cleanly if camera info is missing", SKY),
            ("3. Clear Fallback Label", "Flags file dates transparently so nothing surprises you", WARM_GOLD),
        ]
        for idx, (st_t, st_d, col) in enumerate(steps):
            sr = QRectF(1120, 606 + idx * 116, 680, 96)
            lit = int(t * 0.8) % 3 == idx
            self.draw_rounded_card(p, sr, border=col if lit else CARD_BORDER, r=16)
            p.setPen(col)
            p.setFont(QFont("Segoe UI", 18, QFont.Weight.Bold))
            p.drawText(QRectF(sr.left() + 24, sr.top() + 10, 620, 42), Qt.AlignmentFlag.AlignVCenter, st_t)
            p.setPen(MUTED)
            p.setFont(QFont("Segoe UI", 14))
            p.drawText(QRectF(sr.left() + 24, sr.top() + 52, 620, 34), Qt.AlignmentFlag.AlignVCenter, st_d)

        # Speed caption below Step 1 UI
        p.setPen(MINT)
        p.setFont(QFont("Segoe UI", 20, QFont.Weight.DemiBold))
        p.drawText(QRectF(80, 822, 950, 140), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                   "Overlapping nested folders are cleaned automatically — and multi-core speed adapts to your computer.")

    def _ch3_filters_calendar(self, p: QPainter, t: float, dur: float) -> None:
        self.draw_floating_caption(p, "Keep Only What Matters", "Smart clutter filters paired with an intuitive Trip Calendar", 50)

        # Center-left Step 2 UI + Right Floating Zoomed Hotel Calendar Card
        fy1 = 5.0 * math.sin(t * 1.2)
        fy2 = 5.0 * math.cos(t * 1.2)
        self.draw_ui_showcase(p, QRectF(74, 188, 1080, 740), self.ui_step2, float_y=fy1)
        self.draw_ui_showcase(p, QRectF(1200, 188, 646, 740), self.cal_dark, float_y=fy2)

        # Animated cursor gliding from Timeline button onto Start Date & End Date!
        u = (t % 7.0) / 7.0
        if u < 0.35:
            f = _ease_io(u / 0.35)
            pos = QPointF(540 + f * (1380 - 540), 580 + f * (370 - 580))
            clk = 0.31 < u < 0.35
        elif u < 0.68:
            f = _ease_io((u - 0.35) / 0.33)
            pos = QPointF(1380 + f * (1300 - 1380), 370 + f * (615 - 370))
            clk = 0.63 < u < 0.68
        else:
            f = _ease_io((u - 0.68) / 0.32)
            pos = QPointF(1300 + f * (1665 - 1300), 615 + f * (678 - 615))
            clk = u > 0.92
        self.draw_cursor(p, pos, clk)

    def _ch4_preview_twins(self, p: QPainter, t: float, dur: float) -> None:
        self.draw_floating_caption(p, "Preview Videos & Catch Duplicates Early", "Watch clips before sorting — and never lose or double-store identical files", 50)

        # Left: Rich Step 3 Video/Photo Preview UI
        self.draw_ui_showcase(p, QRectF(74, 184, 1050, 750), self.ui_step3, float_y=5.0 * math.sin(t * 1.1))

        # Right top: Twin Match Merge Animation (Identical files across folders -> 1 Safe Copy)
        mcard = QRectF(1168, 184, 678, 354)
        self.draw_rounded_card(p, mcard, border=EMERALD, r=22)
        p.setPen(MINT)
        p.setFont(QFont("Segoe UI", 21, QFont.Weight.Bold))
        p.drawText(QRectF(1204, 208, 600, 48), Qt.AlignmentFlag.AlignLeft, "Identical Copy Guard (All Inputs & Output)")

        cyc = (t % 6.0) / 6.0
        glide = _ease_io(min(1.0, cyc / 0.55))
        t1 = QRectF(1210 + glide * 110, 290, 175, 130)
        t2 = QRectF(1630 - glide * 110, 290, 175, 130)
        self.draw_rounded_card(p, t1, border=SKY, bg=QColor("#162830"), r=16)
        self.draw_rounded_card(p, t2, border=SKY, bg=QColor("#162830"), r=16)
        p.setPen(INK)
        p.setFont(QFont("Segoe UI", 14, QFont.Weight.Bold))
        p.drawText(t1, Qt.AlignmentFlag.AlignCenter, "Folder A\nPhoto.jpg")
        p.drawText(t2, Qt.AlignmentFlag.AlignCenter, "Folder B\nBackup.jpg")

        if cyc > 0.52:
            badge = QRectF(1345, 446, 326, 46)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(DEEP_GREEN)
            p.drawRoundedRect(badge, 23, 23)
            p.setPen(MINT)
            p.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
            p.drawText(badge, Qt.AlignmentFlag.AlignCenter, "100% Match — Auto Skipped")

        # Right bottom: Different Photos, Same Name -> Side-by-Side Choice
        ccard = QRectF(1168, 566, 678, 368)
        self.draw_rounded_card(p, ccard, border=WARM_GOLD, r=22)
        p.setPen(WARM_GOLD)
        p.setFont(QFont("Segoe UI", 21, QFont.Weight.Bold))
        p.drawText(QRectF(1204, 590, 600, 48), Qt.AlignmentFlag.AlignLeft, "Different Shots, Same Filename?")

        left_p = QRectF(1210, 660, 265, 175)
        right_p = QRectF(1538, 660, 265, 175)
        self.draw_rounded_card(p, left_p, border=EMERALD, bg=QColor("#163126"), r=16)
        self.draw_rounded_card(p, right_p, border=WARM_GOLD, bg=QColor("#2c2314"), r=16)
        p.setPen(INK)
        p.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        p.drawText(left_p, Qt.AlignmentFlag.AlignCenter, "Incoming Shot\n(Preview / Play)")
        p.drawText(right_p, Qt.AlignmentFlag.AlignCenter, "Existing Shot\n(Preview / Play)")
        p.setPen(MUTED)
        p.setFont(QFont("Segoe UI", 15))
        p.drawText(QRectF(1190, 856, 636, 54), Qt.AlignmentFlag.AlignCenter, "You choose side-by-side: Keep New, Keep Existing, or Keep Both.")

    def _ch5_fast_summary(self, p: QPainter, t: float, dur: float) -> None:
        self.draw_floating_caption(p, "Safe Speed That Respects Your Drives", "Smart speed pacing, clean Pause & Stop, and clear visual totals", 50)

        # Left: Step 4 Graphical Summary Dark UI
        self.draw_ui_showcase(p, QRectF(74, 184, 1140, 750), self.ui_step4, float_y=5.0 * math.sin(t * 1.1))

        # Right: Speed & Safety Highlights + Live Progress Ring
        sc = QRectF(1254, 184, 592, 750)
        self.draw_rounded_card(p, sc, border=CARD_BORDER, r=22)

        # Animated donut ring showing clean safe completion
        ring_r = QRectF(sc.center().x() - 108, 232, 216, 216)
        p.setPen(QPen(QColor("#26352e"), 18, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(ring_r, 0, 360 * 16)
        prog = _ease_io(min(1.0, (t % 9.0) / 7.0))
        p.setPen(QPen(EMERALD, 18, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(ring_r, 90 * 16, int(-360 * prog * 16))
        p.setPen(INK)
        p.setFont(QFont("Segoe UI", 36, QFont.Weight.Bold))
        p.drawText(ring_r, Qt.AlignmentFlag.AlignCenter, f"{int(prog * 100)}%")

        points = [
            ("Matches Drive Speed", "Fast streams on SSDs, gentle pacing on SD cards & phones", EMERALD),
            ("Zero Empty Folders", "Destinations appear only as photos arrive cleanly", SKY),
            ("Pause or Stop Anytime", "Tweak filters & resume safely without starting over", WARM_GOLD),
        ]
        for i, (pt, pd, col) in enumerate(points):
            pr = QRectF(sc.left() + 30, 492 + i * 138, sc.width() - 60, 118)
            self.draw_rounded_card(p, pr, border=col, r=16)
            p.setPen(col)
            p.setFont(QFont("Segoe UI", 18, QFont.Weight.Bold))
            p.drawText(QRectF(pr.left() + 20, pr.top() + 12, pr.width() - 40, 42), Qt.AlignmentFlag.AlignLeft, pt)
            p.setPen(MUTED)
            p.setFont(QFont("Segoe UI", 14))
            p.drawText(QRectF(pr.left() + 20, pr.top() + 54, pr.width() - 40, 56), Qt.TextFlag.TextWordWrap, pd)

    def _ch6_global_credits(self, p: QPainter, t: float, dur: float) -> None:
        self.draw_floating_caption(p, "Ready Everywhere. Free & Open Source.", "One installer — nothing extra to download or configure", 54)

        platforms = [
            ("Windows", "x64 Setup & ARM64", EMERALD),
            ("macOS", "Apple Silicon & Intel", SKY),
            ("Linux", "x64 & ARM64 Bundles", WARM_GOLD),
        ]
        for i, (os_name, arch, col) in enumerate(platforms):
            appear = _ease_out((t - i * 0.3) / 0.7)
            card = QRectF(140 + i * 560, 214 + (1.0 - appear) * 30, 520, 180)
            self.draw_rounded_card(p, card, border=col, r=22)
            p.setPen(INK)
            p.setFont(QFont("Segoe UI", 32, QFont.Weight.Bold))
            p.drawText(QRectF(card.left() + 30, card.top() + 26, 460, 66), Qt.AlignmentFlag.AlignCenter, os_name)
            p.setPen(col)
            p.setFont(QFont("Segoe UI", 18, QFont.Weight.DemiBold))
            p.drawText(QRectF(card.left() + 30, card.top() + 98, 460, 48), Qt.AlignmentFlag.AlignCenter, arch)

        # Hero Credits Lockup — generous box heights so no descenders/ascenders ever clip
        hero = QRectF(140, 434, WIDTH - 280, 526)
        self.draw_rounded_card(p, hero, border=EMERALD, bg=QColor("#141e1a"), r=26)

        self.svg.render(p, QRectF(hero.left() + 80, hero.center().y() - 90, 180, 180))

        p.setPen(MINT)
        p.setFont(QFont("Segoe UI", 18, QFont.Weight.Bold))
        p.drawText(QRectF(hero.left() + 320, hero.top() + 36, 1200, 46), Qt.AlignmentFlag.AlignLeft, "MIT OPEN SOURCE • VERSION 0.5.4")

        p.setPen(INK)
        p.setFont(QFont("Segoe UI", 36, QFont.Weight.Bold))
        p.drawText(QRectF(hero.left() + 320, hero.top() + 90, 1240, 82), Qt.AlignmentFlag.AlignLeft, "Subhadip Datta — Creator & Lead Developer")

        p.setPen(MINT)
        p.setFont(QFont("Consolas", 23, QFont.Weight.Bold))
        p.drawText(QRectF(hero.left() + 320, hero.top() + 180, 1200, 54), Qt.AlignmentFlag.AlignLeft, "https://subhadipdatta.github.io/")

        p.setPen(INK)
        p.setFont(QFont("Segoe UI", 28, QFont.Weight.Bold))
        p.drawText(QRectF(hero.left() + 320, hero.top() + 244, 1240, 66), Qt.AlignmentFlag.AlignLeft, "Antigravity — AI Architecture & Engineering Partner")

        p.setPen(MUTED)
        p.setFont(QFont("Segoe UI", 19))
        p.drawText(QRectF(hero.left() + 320, hero.top() + 326, 1240, 108), Qt.AlignmentFlag.AlignLeft,
                   "Download for Windows, macOS & Linux:\ngithub.com/SubhadipDatta/MomentSort")


def _generate_poster(anim: Animator, out_poster: Path) -> None:
    """Create a rich clickable README video poster card with centered Play emblem."""
    img = QImage(WIDTH, HEIGHT, QImage.Format.Format_RGB888)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    anim.draw_canvas(p, 2.0)

    # Backdrop UI collage cards
    anim.draw_ui_showcase(p, QRectF(72, 230, 890, 620), anim.ui_step1, float_y=0)
    anim.draw_ui_showcase(p, QRectF(1010, 230, 838, 620), anim.ui_step3, float_y=0)

    # Dark cinematic scrim
    p.fillRect(0, 0, WIDTH, HEIGHT, QColor(10, 15, 13, 145))

    # Top badge + title
    anim.svg.render(p, QRectF(WIDTH / 2 - 220, 72, 72, 72))
    p.setPen(INK)
    p.setFont(QFont("Segoe UI", 40, QFont.Weight.Bold))
    p.drawText(QRectF(WIDTH / 2 - 130, 66, 560, 86), Qt.AlignmentFlag.AlignVCenter, "MomentSort v0.5.4")

    p.setPen(MINT)
    p.setFont(QFont("Segoe UI", 22, QFont.Weight.DemiBold))
    p.drawText(QRectF(200, 158, WIDTH - 400, 52), Qt.AlignmentFlag.AlignCenter, "Watch Official Animated Product Overview (HD • With Voiceover)")

    # Centered glowing Play Button
    cx, cy = WIDTH / 2, HEIGHT / 2 + 40
    p.setPen(QPen(MINT, 4))
    p.setBrush(QColor(27, 94, 70, 235))
    p.drawEllipse(QPointF(cx, cy), 84, 84)
    tri = QPainterPath()
    tri.moveTo(cx - 24, cy - 36)
    tri.lineTo(cx + 42, cy)
    tri.lineTo(cx - 24, cy + 36)
    tri.closeSubpath()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#ffffff"))
    p.drawPath(tri)

    p.setPen(MUTED)
    p.setFont(QFont("Segoe UI", 18, QFont.Weight.DemiBold))
    p.drawText(QRectF(160, HEIGHT - 114, WIDTH - 320, 50), Qt.AlignmentFlag.AlignCenter,
               "Multi-Folder Input  •  True Camera Dates  •  Hotel Calendar  •  Media Player  •  Windows, macOS & Linux")
    p.end()
    img.save(str(out_poster), "PNG")


def main() -> None:
    ffmpeg = _find_tool("ffmpeg")
    ffprobe = _find_tool("ffprobe")

    app = QApplication.instance() or QApplication(sys.argv)
    _capture_latest_ui_assets(app)

    DOCS_ASSETS.mkdir(parents=True, exist_ok=True)
    audio_dir = SCRATCH / "vid_audio_v054_clean"
    audio_dir.mkdir(parents=True, exist_ok=True)

    print("Synthesizing natural AvaMultilingualNeural narration...")
    asyncio.run(_generate_voice_tracks(audio_dir))

    frame_counts: list[int] = []
    durations: list[float] = []
    wavs: list[Path] = []
    for ch_i, ch in enumerate(CHAPTERS):
        mp3 = audio_dir / f"{ch['id']}.mp3"
        raw_d = _probe_dur(ffprobe, mp3)
        pad_sec = 1.40 if ch_i == len(CHAPTERS) - 1 else 0.55
        # Lock each chapter to an exact integer frame count @ FPS so audio & video never drift!
        nf = max(1, int(round((raw_d + pad_sec) * FPS)))
        exact_dur = nf / FPS
        frame_counts.append(nf)
        durations.append(exact_dur)

        wav = audio_dir / f"{ch['id']}.wav"
        fade_out_st = max(0.0, raw_d - 0.08)
        af = (
            f"afade=t=in:st=0:d=0.03,"
            f"afade=t=out:st={fade_out_st:.3f}:d=0.08,"
            f"apad,atrim=0:{exact_dur:.6f}"
        )
        subprocess.run(
            [ffmpeg, "-y", "-i", str(mp3), "-af", af, "-ar", "48000", "-ac", "2", str(wav)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        wavs.append(wav)
        print(f"  {ch['id']}: {exact_dur:.3f}s ({nf} frames, voice {raw_d:.2f}s)")

    total_frames = sum(frame_counts)
    total_dur = total_frames / FPS
    print(f"Total frame-locked duration: {total_dur:.3f}s ({total_frames} frames, {total_dur / 60:.2f} min)")

    concat_txt = audio_dir / "concat.txt"
    concat_txt.write_text("\n".join(f"file '{w.as_posix()}'" for w in wavs), encoding="utf-8")
    voice_wav = audio_dir / "voice_master.wav"
    subprocess.run(
        [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(voice_wav)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    music_wav = audio_dir / "ambient_pad.wav"
    _synthesize_ambient_bed(music_wav, total_dur + 0.5)

    # Clean broadcast voice EQ + loudnorm resampled strictly to 48kHz stereo (zero clicks or clipping!)
    mixed_wav = audio_dir / "final_mix.wav"
    subprocess.run(
        [
            ffmpeg,
            "-y",
            "-i",
            str(voice_wav),
            "-i",
            str(music_wav),
            "-filter_complex",
            (
                "[0:a]highpass=f=75,lowpass=f=13000,loudnorm=I=-16:TP=-2.0:LRA=8,aresample=48000[v];"
                "[v][1:a]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,"
                "alimiter=limit=0.95,apad,atrim=0:" + f"{total_dur:.6f}[out]"
            ),
            "-map",
            "[out]",
            "-ar",
            "48000",
            "-ac",
            "2",
            str(mixed_wav),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    anim = Animator()

    poster_path = DOCS_ASSETS / "video_poster.png"
    _generate_poster(anim, poster_path)
    print(f"Saved README video poster: {poster_path}")

    out_mp4 = DOCS_ASSETS / "MomentSort_Intro.mp4"
    cmd = [
        ffmpeg,
        "-y",
        "-f",
        "rawvideo",
        "-vcodec",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{WIDTH}x{HEIGHT}",
        "-r",
        str(FPS),
        "-i",
        "-",
        "-i",
        str(mixed_wav),
        "-c:v",
        "libx264",
        "-preset",
        "slow",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        "48000",
        "-ac",
        "2",
        "-movflags",
        "+faststart",
        str(out_mp4),
    ]

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    assert proc.stdin is not None
    img = QImage(WIDTH, HEIGHT, QImage.Format.Format_RGB888)

    t0 = 0.0
    for idx, (dur, nf) in enumerate(zip(durations, frame_counts)):
        print(f"Rendering Chapter {idx + 1}/6 ({nf} frames)...")
        for f in range(nf):
            t_local = f / FPS
            t_global = t0 + t_local
            p = QPainter(img)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            anim.render_frame(p, idx, t_local, dur, t_global)
            p.end()
            raw = bytes(img.constBits())
            if img.bytesPerLine() == WIDTH * 3:
                proc.stdin.write(raw[: HEIGHT * WIDTH * 3])
            else:
                bpl = img.bytesPerLine()
                for r in range(HEIGHT):
                    proc.stdin.write(raw[r * bpl : r * bpl + WIDTH * 3])
        t0 += dur

    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("ffmpeg encode failed")
    print(f"Intro video saved cleanly: {out_mp4}")


if __name__ == "__main__":
    main()
