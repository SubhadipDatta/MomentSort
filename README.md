<p align="center">
  <img src="assets/logo.png" alt="MomentSort Logo" width="110" />
</p>

<h1 align="center">MomentSort</h1>

<p align="center">
  <b>Modern cross-platform photo &amp; video organizer powered by ExifTool and PySide6 (Qt 6)</b><br>
  Camera metadata waterfall • Interactive Timeline Slider • Dynamic junk filtering • Card preview &amp; inline video player • Animated walkthrough &amp; live UI tour
</p>

---

## Features

- **Smart Mutually-Exclusive Camera Date Waterfall**
  - Prioritizes **Camera Date Taken** (`EXIF:DateTimeOriginal`, `QuickTime:MediaCreateDate`, `QuickTime:CreationDate`, etc.) with GPS date cross-checking.
  - Only files missing Camera Date Taken roll into fallback tiers (*Date Created*, *Filename Date*, or *File Modified Date*), letting you include or exclude fallback tiers with one click.
- **High-Speed Metadata & File Transfer (100% Metadata Preserved)**
  - Fast `os.scandir` traversal + persistent `-stay_open` ExifTool JSON batching.
  - Instant O(1) same-drive moves, 4 MiB buffered multi-threaded transfers across drives, and fast size + 64 KB edge-fingerprinting before full SHA-256 verification.
  - Preserves 100% of embedded EXIF, XMP, IPTC, QuickTime, and GPS metadata plus file timestamps.
- **Modern Warm Stone Off-White & Graphite Sage Dark Themes**
  - Frameless custom title bar, compact vector icon rail (`Folders`, `Filter`, `Preview`, `Organize`), **Visual Animated Guide**, and an **Interactive Spotlight UI Tour**.
- **Dynamic Filters & Timeline Range Slider**
  - Clickable file format pills (covering standard, mobile `HEIC`, camera RAW `DNG/CR2/CR3/NEF/ARW/RAF`, and video `MP4/MOV/MKV/MTS/INSV`).
  - Dynamic junk pills that appear only when screenshots, mobile `.trush`/`.trashed` files, or OS caches are detected.
- **Card Preview, Inline Video Player & Graphical Organize Dashboard**
  - Virtualized media cards with per-file checkboxes, type filter pills (`All`, `Photos`, `Videos`, `Identical`, `Conflicts`), inline photo/video playback, tall stacked policy cards, and interactive donut + breakdown summary charts.
- **Documentation:** See the full PDF User Guide in [docs/MomentSort_User_Guide.pdf](docs/MomentSort_User_Guide.pdf).

---

## Quick Start From Source

```bash
git clone https://github.com/SubhadipDatta/MomentSort.git
cd MomentSort
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python -m momentsort
```

### Build Windows Standalone App & Installer

```powershell
pytest -v
powershell -ExecutionPolicy Bypass -File packaging\windows\build_windows.ps1 -FetchExifTool
powershell -ExecutionPolicy Bypass -File packaging\windows\install_windows.ps1
```

## Developers

- **Subhadip Datta** — [https://subhadipdatta.github.io/](https://subhadipdatta.github.io/)
- **Antigravity** — AI Architecture & Engineering Partner

## License

MIT — see [LICENSE](LICENSE).
