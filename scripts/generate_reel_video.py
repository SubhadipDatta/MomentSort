"""Generate MomentSort v0.5.4 vertical 9:16 1-minute max promo Reel video."""

from __future__ import annotations

import asyncio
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
WIDTH = 1080
HEIGHT = 1920
FPS = 30

# Graphite Sage Dark Reel Palette
BG_TOP = QColor("#0d1311")
BG_BOT = QColor("#131b18")
CARD_BG = QColor("#19231f")
CARD_BORDER = QColor("#2c3c35")
EMERALD = QColor("#34a882")
DEEP_GREEN = QColor("#1b5e46")
MINT = QColor("#6ee7b7")
WARM_GOLD = QColor("#fbbf24")
SOFT_CORAL = QColor("#f87171")
SKY = QColor("#38bdf8")
INK = QColor("#f3f7f4")
MUTED = QColor("#a1b0a8")

CHAPTERS = [
    {
        "id": "reel_1_hook",
        "narration": (
            "Photos and videos scattered across phones, SD cards, and old drives? "
            "Meet MomentSort — your fast, free organizer."
        ),
    },
    {
        "id": "reel_2_folders_dates",
        "narration": (
            "Drop in multiple folders at once, pick Copy or Move per folder, "
            "and sort by true camera shutter dates instead of copy timestamps."
        ),
    },
    {
        "id": "reel_3_calendar_dupes",
        "narration": (
            "Filter trips with a hotel-style calendar, play clips right inside the app, "
            "and catch hidden duplicates automatically."
        ),
    },
    {
        "id": "reel_4_speed_cta",
        "narration": (
            "Switch Copy or Move live without re-scanning, run at drive-aware speed, "
            "and download free for Windows, Mac, and Linux on GitHub."
        ),
    },
]


def _find_tool(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    for c in (
        Path(rf"C:\Users\subha\miniconda3\envs\torch\Library\bin\{name}.exe"),
        Path(rf"C:\Users\subha\miniconda3\Library\bin\{name}.exe"),
    ):
        if c.exists():
            return str(c)
    raise FileNotFoundError(f"Could not find {name}")


def _ease_out(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return 1.0 - (1.0 - x) ** 3


def _ease_io(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3.0 - 2.0 * x)


async def _gen_voices(audio_dir: Path) -> None:
    import edge_tts

    for ch in CHAPTERS:
        out_mp3 = audio_dir / f"{ch['id']}.mp3"
        comm = edge_tts.Communicate(ch["narration"], VOICE, rate="+6%")
        await comm.save(str(out_mp3))


def _probe_dur(ffprobe: str, p: Path) -> float:
    out = subprocess.check_output(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(p),
        ],
        text=True,
    ).strip()
    return float(out)


def _synthesize_ambient_bed(out_wav: Path, total_sec: float) -> None:
    sr = 48000
    n_samples = int(sr * total_sec)
    freqs = (130.81, 196.00, 261.63, 329.63)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        chunk = 16000
        for start in range(0, n_samples, chunk):
            end = min(n_samples, start + chunk)
            frames = bytearray()
            for i in range(start, end):
                t = i / sr
                env = min(1.0, t / 1.0) * min(1.0, max(0.0, (total_sec - t) / 1.2))
                pad = sum(math.sin(2.0 * math.pi * f * t + k) * (0.24 / len(freqs)) for k, f in enumerate(freqs))
                mod = 0.72 + 0.28 * math.sin(2.0 * math.pi * 0.20 * t)
                val = int(max(-1.0, min(1.0, pad * mod * env * 0.042)) * 32767)
                frames.extend(struct.pack("<hh", val, val))
            wf.writeframes(frames)


class ReelAnimator:
    def __init__(self) -> None:
        self.svg = QSvgRenderer(str(ASSETS_DIR / "logo.svg"))
        self.ui_step1 = QPixmap(str(VID_ASSETS / "ui_v054_step1.png"))
        self.ui_step2 = QPixmap(str(VID_ASSETS / "ui_step2.png"))
        self.ui_step3 = QPixmap(str(VID_ASSETS / "ui_step3.png"))
        self.ui_step4 = QPixmap(str(VID_ASSETS / "ui_step4_dark.png"))
        self.cal_dark = QPixmap(str(VID_ASSETS / "v054_calendar_dark.png"))
        if self.ui_step1.isNull() or self.ui_step4.isNull():
            raise RuntimeError("Run scripts/generate_intro_video.py first to stage UI assets in VID_ASSETS.")

    def draw_canvas(self, p: QPainter, t_global: float) -> None:
        grad = QLinearGradient(0, 0, 0, HEIGHT)
        grad.setColorAt(0.0, BG_TOP)
        grad.setColorAt(1.0, BG_BOT)
        p.fillRect(0, 0, WIDTH, HEIGHT, grad)

        for i, (cx_b, cy_b, spd, rad_sz, col) in enumerate(
            [
                (0.28, 0.20, 0.25, 640, QColor(52, 168, 130, 48)),
                (0.76, 0.55, 0.19, 620, QColor(56, 189, 248, 26)),
                (0.46, 0.84, 0.15, 700, QColor(27, 94, 70, 40)),
            ]
        ):
            gx = WIDTH * (cx_b + 0.08 * math.sin(t_global * spd + i * 2.1))
            gy = HEIGHT * (cy_b + 0.06 * math.cos(t_global * spd * 1.2 + i))
            rg = QRadialGradient(gx, gy, rad_sz)
            rg.setColorAt(0.0, col)
            rg.setColorAt(1.0, QColor(13, 19, 17, 0))
            p.fillRect(0, 0, WIDTH, HEIGHT, rg)

    def draw_card(self, p: QPainter, rect: QRectF, border: QColor = CARD_BORDER, bg: QColor = CARD_BG, r: float = 24.0) -> None:
        p.setPen(QPen(border, 2.2))
        p.setBrush(bg)
        p.drawRoundedRect(rect, r, r)

    def draw_ui(self, p: QPainter, rect: QRectF, pix: QPixmap, float_y: float = 0.0) -> None:
        if pix.isNull():
            return
        r = rect.translated(0, float_y)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 120))
        p.drawRoundedRect(r.adjusted(8, 14, 16, 24), 24, 24)
        self.draw_card(p, r, border=QColor(52, 168, 130, 150), bg=QColor("#111815"), r=22)
        inner = r.adjusted(10, 10, -10, -10)
        scaled = pix.scaled(int(inner.width()), int(inner.height()), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        px = inner.center().x() - scaled.width() / 2
        py = inner.center().y() - scaled.height() / 2
        clip = QPainterPath()
        clip.addRoundedRect(inner, 14, 14)
        p.save()
        p.setClipPath(clip)
        p.drawPixmap(int(px), int(py), scaled)
        p.restore()

    def draw_header(self, p: QPainter, badge: str, title: str, sub: str) -> None:
        br = QRectF(WIDTH / 2 - 245, 72, 490, 46)
        p.setPen(QPen(EMERALD, 1.5))
        p.setBrush(QColor(27, 94, 70, 90))
        p.drawRoundedRect(br, 23, 23)
        p.setPen(MINT)
        p.setFont(QFont("Segoe UI", 17, QFont.Weight.Bold))
        p.drawText(br, Qt.AlignmentFlag.AlignCenter, badge)

        p.setPen(INK)
        p.setFont(QFont("Segoe UI", 42, QFont.Weight.Bold))
        p.drawText(QRectF(60, 128, WIDTH - 120, 168), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, title)

        p.setPen(MUTED)
        p.setFont(QFont("Segoe UI", 22))
        p.drawText(QRectF(80, 296, WIDTH - 160, 84), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, sub)

    def render_frame(self, p: QPainter, ch_idx: int, t: float, dur: float, t_global: float) -> None:
        self.draw_canvas(p, t_global)
        alpha = min(_ease_out(t / 0.45), _ease_out((dur - t) / 0.40))
        p.setOpacity(alpha)

        if ch_idx == 0:
            self._r1_hook(p, t, dur)
        elif ch_idx == 1:
            self._r2_folders(p, t, dur)
        elif ch_idx == 2:
            self._r3_calendar_dupes(p, t, dur)
        else:
            self._r4_speed_cta(p, t, dur)

        # Persistent sleek bottom brand bar
        p.setOpacity(0.92 * alpha)
        foot = QRectF(72, 1806, WIDTH - 144, 66)
        self.draw_card(p, foot, border=QColor(52, 168, 130, 100), bg=QColor(17, 25, 22, 210), r=33)
        self.svg.render(p, QRectF(foot.left() + 20, foot.center().y() - 18, 36, 36))
        p.setPen(INK)
        p.setFont(QFont("Segoe UI", 19, QFont.Weight.Bold))
        p.drawText(QRectF(foot.left() + 70, foot.top(), 420, foot.height()), Qt.AlignmentFlag.AlignVCenter, "MomentSort v0.5.4")
        p.setPen(MINT)
        p.setFont(QFont("Segoe UI", 17, QFont.Weight.DemiBold))
        p.drawText(QRectF(foot.left(), foot.top(), foot.width() - 26, foot.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, "Free • Open Source")
        p.setOpacity(1.0)

    def _r1_hook(self, p: QPainter, t: float, dur: float) -> None:
        morph = _ease_io((t - 4.2) / 2.2)

        if morph < 0.99:
            p.save()
            p.setOpacity((1.0 - morph) * p.opacity())
            self.draw_header(p, "MEMORIES EVERYWHERE?", "Photos & Videos\nScattered Across Drives?", "Mixed phones, SD cards & duplicate clutter")

            chaos = [
                (275, 580, -8, "IMG_4821.jpg", "Wrong Date", SOFT_CORAL),
                (790, 560, 7, "Screenshot_99.png", "Junk Screen", WARM_GOLD),
                (300, 910, 6, ".trashed-171.jpg", "Mobile Trash", SOFT_CORAL),
                (775, 900, -6, "VID_0094.mp4", "Lost Subfolder", WARM_GOLD),
                (540, 1230, 4, "IMG_copy (2).jpg", "Hidden Duplicate", SOFT_CORAL),
            ]
            for i, (cx, cy, ang, nm, tag, col) in enumerate(chaos):
                dx = cx + 18 * math.sin(t * 1.1 + i) + morph * (540 - cx) * 0.65
                dy = cy + 16 * math.cos(t * 1.3 + i) + morph * (960 - cy) * 0.65
                p.save()
                p.translate(dx, dy)
                p.rotate(ang * (1.0 - morph))
                cr = QRectF(-185, -102, 370, 204)
                self.draw_card(p, cr, border=col, r=20)
                p.setPen(INK)
                p.setFont(QFont("Segoe UI", 22, QFont.Weight.Bold))
                p.drawText(QRectF(-160, -64, 320, 52), Qt.AlignmentFlag.AlignCenter, nm)
                br = QRectF(-115, 6, 230, 46)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(col.red(), col.green(), col.blue(), 48))
                p.drawRoundedRect(br, 21, 21)
                p.setPen(col)
                p.setFont(QFont("Segoe UI", 17, QFont.Weight.Bold))
                p.drawText(br, Qt.AlignmentFlag.AlignCenter, tag)
                p.restore()
            p.restore()

        if morph > 0.01:
            p.save()
            p.setOpacity(morph * p.opacity())
            pop = _ease_out(morph)
            self.draw_header(p, "MEET MOMENTSORT", "Sorted By Real\nCamera Moments", "Clean Year / Month folders — zero guesswork")

            logo_sz = 220 * (0.85 + 0.15 * pop)
            self.svg.render(p, QRectF(540 - logo_sz / 2, 540 - logo_sz / 2, logo_sz, logo_sz))

            folders = [
                ("2026 / 06-June", "Summer Family Trip • 342 Photos & Videos", EMERALD),
                ("2026 / 08-August", "SD Card & CameraRoll • 189 Moments", MINT),
                ("2025 / 12-December", "Holiday Celebrations • 214 Clips", SKY),
            ]
            for i, (fn, fs, col) in enumerate(folders):
                fy = 780 + i * 215 + (1.0 - pop) * 70
                fc = QRectF(90, fy, WIDTH - 180, 172)
                self.draw_card(p, fc, border=col, r=24)
                tab = QRectF(fc.left() + 28, fc.top() + 52, 72, 62)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(col)
                p.drawRoundedRect(tab, 12, 12)
                p.setPen(INK)
                p.setFont(QFont("Segoe UI", 29, QFont.Weight.Bold))
                p.drawText(QRectF(fc.left() + 124, fc.top() + 26, 730, 64), Qt.AlignmentFlag.AlignVCenter, fn)
                p.setPen(MUTED)
                p.setFont(QFont("Segoe UI", 21))
                p.drawText(QRectF(fc.left() + 124, fc.top() + 92, 730, 52), Qt.AlignmentFlag.AlignVCenter, fs)
            p.restore()

    def _r2_folders(self, p: QPainter, t: float, dur: float) -> None:
        self.draw_header(p, "STEP 1 • MULTI-FOLDER", "Any Number of\nFolders at Once", "Set Copy or Move per folder — real EXIF dates first")
        self.draw_ui(p, QRectF(56, 408, WIDTH - 112, 660), self.ui_step1, float_y=5.0 * math.sin(t * 1.4))

        rows = [
            ("1. Multi-Drive Queue", "Combine phones, SD cards & backups together", EMERALD),
            ("2. Per-Folder Copy or Move", "Mix Copy (safe) & Move folders in one run", MINT),
            ("3. True Camera Shutter Time", "Reads real shot date first — clear fallback tags", WARM_GOLD),
        ]
        for i, (rt, rd, col) in enumerate(rows):
            r = QRectF(66, 1110 + i * 212, WIDTH - 132, 178)
            lit = int(t * 1.1) % 3 == i
            self.draw_card(p, r, border=col if lit else CARD_BORDER, r=22)
            p.setPen(col)
            p.setFont(QFont("Segoe UI", 26, QFont.Weight.Bold))
            p.drawText(QRectF(r.left() + 32, r.top() + 20, r.width() - 64, 58), Qt.AlignmentFlag.AlignVCenter, rt)
            p.setPen(INK)
            p.setFont(QFont("Segoe UI", 21))
            p.drawText(QRectF(r.left() + 32, r.top() + 82, r.width() - 64, 78), Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap, rd)

    def _r3_calendar_dupes(self, p: QPainter, t: float, dur: float) -> None:
        self.draw_header(p, "STEP 2 & 3 • SMART GUARD", "Trip Calendar &\nZero Duplicates", "Inline video player + fast SHA-256 verification")
        self.draw_ui(p, QRectF(56, 404, WIDTH - 112, 620), self.ui_step2, float_y=4.0 * math.sin(t * 1.3))

        # Bottom split: Zoomed Calendar Card + Match Folder Mode Card
        cal_card = QRectF(56, 1068, 464, 690)
        self.draw_ui(p, cal_card, self.cal_dark, float_y=4.0 * math.cos(t * 1.3))

        guard_card = QRectF(548, 1068, 476, 690)
        self.draw_card(p, guard_card, border=EMERALD, r=24)
        p.setPen(MINT)
        p.setFont(QFont("Segoe UI", 22, QFont.Weight.Bold))
        p.drawText(QRectF(guard_card.left() + 24, guard_card.top() + 20, guard_card.width() - 48, 98), Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap, "Match Folder Mode\nDuplicate Guard")

        pills = [
            ("Copy Folders", "Auto-skip 100% matching files safely", EMERALD),
            ("Move Folders", "Delete verified input duplicates cleanly", WARM_GOLD),
            ("Same Name Diff?", "Compare photos & videos side-by-side", SKY),
        ]
        for i, (pt, pd, col) in enumerate(pills):
            pr = QRectF(guard_card.left() + 24, guard_card.top() + 144 + i * 174, guard_card.width() - 48, 148)
            self.draw_card(p, pr, border=col, bg=QColor("#141e1a"), r=18)
            p.setPen(col)
            p.setFont(QFont("Segoe UI", 22, QFont.Weight.Bold))
            p.drawText(QRectF(pr.left() + 20, pr.top() + 14, pr.width() - 40, 48), Qt.AlignmentFlag.AlignVCenter, pt)
            p.setPen(MUTED)
            p.setFont(QFont("Segoe UI", 18))
            p.drawText(QRectF(pr.left() + 20, pr.top() + 62, pr.width() - 40, 80), Qt.TextFlag.TextWordWrap, pd)

    def _r4_speed_cta(self, p: QPainter, t: float, dur: float) -> None:
        self.draw_header(p, "FAST • FREE • CROSS-PLATFORM", "Ready on Windows,\nmacOS & Linux", "Adaptive multi-CPU speed — download free on GitHub")
        self.draw_ui(p, QRectF(56, 404, WIDTH - 112, 650), self.ui_step4, float_y=4.0 * math.sin(t * 1.2))

        plats = [
            ("Windows 10/11", "x64 & ARM64", EMERALD),
            ("macOS", "Silicon & Intel", MINT),
            ("Linux", "x64 & ARM64", SKY),
        ]
        pw = (WIDTH - 144) / 3
        for i, (pn, pa, col) in enumerate(plats):
            pr = QRectF(56 + i * (pw + 16), 1096, pw, 180)
            self.draw_card(p, pr, border=col, r=20)
            p.setPen(INK)
            p.setFont(QFont("Segoe UI", 23, QFont.Weight.Bold))
            p.drawText(QRectF(pr.left() + 10, pr.top() + 30, pr.width() - 20, 56), Qt.AlignmentFlag.AlignCenter, pn)
            p.setPen(col)
            p.setFont(QFont("Segoe UI", 18, QFont.Weight.DemiBold))
            p.drawText(QRectF(pr.left() + 10, pr.top() + 92, pr.width() - 20, 48), Qt.AlignmentFlag.AlignCenter, pa)

        cta = QRectF(56, 1312, WIDTH - 112, 446)
        self.draw_card(p, cta, border=EMERALD, bg=QColor("#14221c"), r=26)
        self.svg.render(p, QRectF(WIDTH / 2 - 64, cta.top() + 28, 128, 128))
        p.setPen(INK)
        p.setFont(QFont("Segoe UI", 28, QFont.Weight.Bold))
        p.drawText(QRectF(cta.left() + 30, cta.top() + 170, cta.width() - 60, 68), Qt.AlignmentFlag.AlignCenter, "github.com/SubhadipDatta/MomentSort")
        p.setPen(MINT)
        p.setFont(QFont("Segoe UI", 22, QFont.Weight.DemiBold))
        p.drawText(QRectF(cta.left() + 30, cta.top() + 240, cta.width() - 60, 58), Qt.AlignmentFlag.AlignCenter, "Subhadip Datta • Antigravity")
        p.setPen(MUTED)
        p.setFont(QFont("Segoe UI", 19))
        p.drawText(QRectF(cta.left() + 30, cta.top() + 304, cta.width() - 60, 112), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, "MIT Open Source • Own Python & ExifTool Bundled\nZero Setup Required")


def main() -> None:
    DOCS_ASSETS.mkdir(parents=True, exist_ok=True)
    audio_dir = SCRATCH / "reel_audio_v054"
    if audio_dir.exists():
        shutil.rmtree(audio_dir)
    audio_dir.mkdir(parents=True, exist_ok=True)

    ffmpeg = _find_tool("ffmpeg")
    ffprobe = _find_tool("ffprobe")

    _ = QApplication(sys.argv)

    print("Synthesizing 1-min Reel voiceover (AvaMultilingualNeural)...")
    asyncio.run(_gen_voices(audio_dir))

    frame_counts: list[int] = []
    durations: list[float] = []
    wavs: list[Path] = []
    for ch_i, ch in enumerate(CHAPTERS):
        mp3 = audio_dir / f"{ch['id']}.mp3"
        raw_d = _probe_dur(ffprobe, mp3)
        pad_sec = 1.00 if ch_i == len(CHAPTERS) - 1 else 0.45
        nf = max(1, int(round((raw_d + pad_sec) * FPS)))
        exact_dur = nf / FPS
        frame_counts.append(nf)
        durations.append(exact_dur)

        wav = audio_dir / f"{ch['id']}.wav"
        fade_out_st = max(0.0, raw_d - 0.06)
        af = f"afade=t=in:st=0:d=0.03,afade=t=out:st={fade_out_st:.3f}:d=0.06,apad,atrim=0:{exact_dur:.6f}"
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
    print(f"Total Reel duration: {total_dur:.2f}s ({total_frames} frames)")
    if total_dur >= 60.0:
        raise RuntimeError(f"Reel exceeded 60s cap: {total_dur:.2f}s")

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

    anim = ReelAnimator()
    out_mp4 = DOCS_ASSETS / "MomentSort_Reel.mp4"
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
        "medium",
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
        print(f"Rendering Reel Chapter {idx + 1}/4 ({nf} frames)...")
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
    print(f"1-min Reel saved cleanly: {out_mp4}")


if __name__ == "__main__":
    main()
