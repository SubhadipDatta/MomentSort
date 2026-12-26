"""Generate crisp PNG, multi-resolution ICO, and branded Inno Setup BMP assets from logo.svg."""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication


def _generate_installer_bitmaps(assets_dir: Path, logo_png: Path) -> None:
    """Create 24-bit Sage-Emerald & Graphite BMPs matching MomentSort's UI for Inno Setup."""
    # Large sidebar banner: 164 x 314
    w, h = 164, 314
    banner = Image.new("RGB", (w, h), (18, 22, 21))
    draw = ImageDraw.Draw(banner)
    for y in range(h):
        t = y / max(1, h - 1)
        r = int(18 + (27 - 18) * t)
        g = int(22 + (51 - 22) * t)
        b = int(21 + (43 - 21) * t)
        draw.line([(0, y), (w, y)], fill=(r, g, b))
    draw.rectangle([w - 3, 0, w - 1, h - 1], fill=(52, 168, 130))

    logo_large = Image.open(logo_png).convert("RGBA").resize((84, 84), Image.Resampling.LANCZOS)
    banner.paste(logo_large, ((w - 84) // 2, 76), logo_large)
    banner.convert("RGB").save(assets_dir / "installer_wizard.bmp", format="BMP")

    # Small header badge: 55 x 58
    sw, sh = 55, 58
    small = Image.new("RGB", (sw, sh), (244, 246, 244))
    logo_small = Image.open(logo_png).convert("RGBA").resize((42, 42), Image.Resampling.LANCZOS)
    small.paste(logo_small, ((sw - 42) // 2, (sh - 42) // 2), logo_small)
    small.convert("RGB").save(assets_dir / "installer_small.bmp", format="BMP")


def generate_icons(assets_dir: Path) -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    _ = app

    svg_path = assets_dir / "logo.svg"
    png_path = assets_dir / "logo.png"
    ico_path = assets_dir / "momentsort.ico"

    renderer = QSvgRenderer(str(svg_path))
    if not renderer.isValid():
        raise RuntimeError(f"Invalid SVG logo at {svg_path}")

    size = 512
    qimg = QImage(size, size, QImage.Format.Format_RGBA8888)
    qimg.fill(Qt.GlobalColor.transparent)
    painter = QPainter(qimg)
    renderer.render(painter)
    painter.end()
    qimg.save(str(png_path), "PNG")

    pil_img = Image.open(png_path).convert("RGBA")
    pil_img.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    _generate_installer_bitmaps(assets_dir, png_path)
    print(f"Generated {png_path}, {ico_path}, and installer BMP assets from {svg_path}")


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    generate_icons(root / "assets")
