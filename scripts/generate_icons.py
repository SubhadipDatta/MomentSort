"""Generate crisp PNG and multi-resolution Windows ICO assets directly from assets/logo.svg."""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication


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
    print(f"Generated {png_path} and {ico_path} directly from {svg_path}")


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    generate_icons(root / "assets")
