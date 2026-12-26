<p align="center">
  <img src="assets/logo.png" alt="MomentSort Logo" width="112" />
</p>

<h1 align="center">MomentSort</h1>

<p align="center">
  <b>Cross-Platform Intelligent Photo &amp; Video Organizer</b><br>
  Multi-folder recursive scan • Camera metadata waterfall • Adaptive ≥70% Multi-CPU engine • Native kernel-speed Copy/Move • Calendar &amp; Timeline date range • Inline video playback • Cached SHA-256 deduplication
</p>

<p align="center">
  <a href="https://github.com/SubhadipDatta/MomentSort/releases/latest">
    <img src="https://img.shields.io/github/v/release/SubhadipDatta/MomentSort?include_prereleases&style=for-the-badge&color=1f7a5c&label=Latest%20Release" alt="Latest Release" />
  </a>
  <a href="https://github.com/SubhadipDatta/MomentSort/releases">
    <img src="https://img.shields.io/github/downloads/SubhadipDatta/MomentSort/total?style=for-the-badge&color=1f7a5c&label=Total%20Downloads" alt="Total Downloads" />
  </a>
  <a href="https://github.com/SubhadipDatta/MomentSort/actions/workflows/ci.yml">
    <img src="https://img.shields.io/github/actions/workflow/status/SubhadipDatta/MomentSort/ci.yml?branch=main&style=for-the-badge&label=CI%20Tests" alt="CI Status" />
  </a>
  <br />
  <img src="https://img.shields.io/badge/Platforms-Windows%20%7C%20macOS%20%7C%20Linux%20(x64%20%26%20ARM64)-145942?style=for-the-badge" alt="Supported Platforms" />
  <img src="https://img.shields.io/github/languages/top/SubhadipDatta/MomentSort?style=for-the-badge&color=2e8b6e" alt="Top Language %" />
  <img src="https://img.shields.io/github/languages/count/SubhadipDatta/MomentSort?style=for-the-badge&color=2e8b6e" alt="Languages Count" />
  <a href="LICENSE">
    <img src="https://img.shields.io/github/license/SubhadipDatta/MomentSort?style=for-the-badge&color=34a882" alt="License" />
  </a>
</p>

<p align="center">
  <a href="#intro-video"><b>Intro Video</b></a> •
  <a href="#direct-downloads"><b>Direct Downloads</b></a> •
  <a href="#quick-guide"><b>Quick Guide</b></a> •
  <a href="docs/MomentSort_User_Guide.pdf"><b>Full PDF Manual</b></a> •
  <a href="#key-features"><b>Features</b></a> •
  <a href="#build-from-source"><b>Build From Source</b></a>
</p>

---

## Intro Video

Watch how **MomentSort v0.5.4** turns messy camera cards, phone backups, and multiple input folders into clean `Year / Month` libraries:

<p align="center">
  <a href="https://github.com/SubhadipDatta/MomentSort/raw/main/docs/assets/MomentSort_Intro.mp4" title="Watch MomentSort Intro Video (1080p MP4 with Voiceover)">
    <img src="docs/assets/video_poster.png" alt="Watch MomentSort v0.5.4 Intro Video" width="88%" />
  </a>
  <br />
  <sub>Click the preview above or open <a href="docs/assets/MomentSort_Intro.mp4"><code>docs/assets/MomentSort_Intro.mp4</code></a> (Full HD Overview) or <a href="docs/assets/MomentSort_Reel.mp4"><code>docs/assets/MomentSort_Reel.mp4</code></a> (Under-1-Minute Vertical Reel).</sub>
</p>

---

## About MomentSort

**MomentSort** turns scattered camera dumps, SD cards, phone backups, and multiple nested folders into clean `Year / Month` media libraries (default: `2026/06-June`, `{YYYY}/{MM}-{MMMM}`) without losing a single byte of embedded camera metadata (`EXIF`, `XMP`, `IPTC`, `QuickTime`, `GPS`) or file timestamps.

It ships with its own isolated Python runtime and bundled **ExifTool**, requires zero terminal commands to use, and automatically scales folder scanning, metadata parsing, SHA-256 verification, and file transfers across your available CPU cores.

---

## Direct Downloads

Pre-built standalone binaries are built natively for **64-bit x64** and **ARM64** processors across Windows, macOS, and Linux via [GitHub Releases](https://github.com/SubhadipDatta/MomentSort/releases/latest):

| Operating System | Architecture | Package | Direct Download |
| :--- | :--- | :--- | :--- |
| **Windows 10 / 11** | `x64` (Intel / AMD) | Setup Installer (`.exe`) | [Download MomentSort-Setup-win64.exe](https://github.com/SubhadipDatta/MomentSort/releases/latest/download/MomentSort-Setup-win64.exe) |
| **Windows 10 / 11** | `x64` (Intel / AMD) | Portable Archive (`.zip`) | [Download MomentSort-windows-x64.zip](https://github.com/SubhadipDatta/MomentSort/releases/latest/download/MomentSort-windows-x64.zip) |
| **Windows 11 on ARM** | `ARM64` (Snapdragon X) | Native Portable Archive (`.zip`) | [Download MomentSort-windows-arm64.zip](https://github.com/SubhadipDatta/MomentSort/releases/latest/download/MomentSort-windows-arm64.zip) |
| **macOS** | `ARM64` (Apple Silicon M1–M4) | Disk Image (`.dmg`) | [Download MomentSort-macos-arm64.dmg](https://github.com/SubhadipDatta/MomentSort/releases/latest/download/MomentSort-macos-arm64.dmg) |
| **macOS** | `x64` (Intel Mac) | Disk Image (`.dmg`) | [Download MomentSort-macos-x64.dmg](https://github.com/SubhadipDatta/MomentSort/releases/latest/download/MomentSort-macos-x64.dmg) |
| **Linux** | `x64` (`x86_64`) | Bundle Archive (`.tar.gz`) | [Download MomentSort-linux-x64.tar.gz](https://github.com/SubhadipDatta/MomentSort/releases/latest/download/MomentSort-linux-x64.tar.gz) |
| **Linux** | `ARM64` (`aarch64` / Pi / Server) | Bundle Archive (`.tar.gz`) | [Download MomentSort-linux-arm64.tar.gz](https://github.com/SubhadipDatta/MomentSort/releases/latest/download/MomentSort-linux-arm64.tar.gz) |

> **macOS / Linux Quick Install Notes:**
> - **macOS:** Open the `.dmg` and drag `MomentSort.app` to Applications (if Gatekeeper prompts on an unsigned open-source build, right-click → **Open**).
> - **Linux:** Extract `MomentSort-linux-*.tar.gz` and run `./MomentSort` (or run `./install.sh` inside the extracted folder to register the desktop launcher).

---

## Quick Guide

Four guided steps — also accessible anytime inside the app via **Guide** (animated walkthrough) or **Interactive Tour**:

1. **Multi-Folder Inputs, Per-Folder Copy/Move & Output Archive** — Add one or multiple source folders across drives (scanned recursively with automatic overlapping-root deduplication), set **Copy (emerald)** or **Move (amber)** independently per folder or use **Copy All (Safe)** / **Move All**, pick your separate **Output Archive Folder**, and reset anytime via **Reset Defaults**. Existing Year/Month folders merge safely using compact `.momentsort_logs/` hash history (`{YYYY}/{MM}-{MMMM}` default).
2. **Filter & Calendar Date Range** — MomentSort scans folders and reads EXIF/QuickTime metadata in parallel (`>=70%` adaptive CPU usage) with live **Pause / Stop**. Toggle file formats (`JPG`, `HEIC`, `RAW`, `MP4`, `MOV`, etc.), uncheck any detected junk (`Screenshots`, `.trush`, `.trashed`, `Thumbs.db`), drag the **Timeline Slider** or open the **Hotel-Booking Calendar Picker** (click or type `YYYY-MM-DD` start/end dates), and choose capture-date tiers.
3. **Preview & Media Player** — Fast 64 KB edge-digest pre-filtering + storage-aware parallel SHA-256 checks spot identical copies quickly without thrashing HDDs. Filter cards by **All**, **Photos**, **Videos**, **File Modified**, **Identical**, or **Conflicts**, inspect photos or play videos inside the app, and toggle individual files.
4. **Organize & Summary** — Switch **Copy / Move** live per folder right on Step 4 without re-scanning. Pick stacked rules for different-content filename collisions (**Compare Side-by-Side**, **Overwrite**, **Skip**, or **Keep Both**) and 100% **SHA-256** duplicates (**Match Folder Mode (Recommended)** so Copy folders safely auto-skip while Move folders remove verified duplicates, plus **Auto-Skip**, **Skip & Delete Duplicate**, **Send to Review**, or **Overwrite**). Destinations appear just-in-time with zero empty folders, Pause/Stop works safely at every stage, and closing mid-run shows a confirmation guard.

For detailed explanations, custom templates, and troubleshooting, open the **[Full PDF User Guide](docs/MomentSort_User_Guide.pdf)**.

---

## Key Features

- **Adaptive Multi-CPU & Hardware-Aware Engine (`Auto >= 70%`)**
  - Parallel directory traversal (`os.scandir`), parallel persistent `-stay_open` ExifTool workers, parallel GIL-free `SHA-256` verification, and storage-aware transfer concurrency (SSD vs. spinning HDD detection).
  - Live CPU, RAM, and GPU telemetry modal (`Performance Engine`) dynamically scales worker threads to free system headroom.
- **Native OS Fast File Transfers + Zero Empty Folders**
  - Uses Win32 kernel `CopyFileW` (with extended `\\?\` long-path support) on Windows, APFS Copy-on-Write `clonefile` / `fcopyfile` on macOS, Linux `FICLONE` / `sendfile` zero-copy, and instant `O(1)` same-volume renames (`os.replace`) for moves.
  - Destination folders are created just-in-time only as real files are written — stopping early never leaves empty directories behind.
- **Pause, Resume & Stop Mid-Run**
  - Pause active transfers to inspect progress or click **Stop** cleanly after active writes complete to tweak filters and resume later (with automatic SHA-256 deduplication skipping already-copied files).
- **Safe Conflict & Duplicate Handling**
  - Fast 64 KB edge-fingerprinting before full SHA-256 comparison cleanly handles duplicate files across Input subfolders and existing Output archives.
  - Side-by-side image and video comparison dialog with keyboard shortcuts (`1`/`2`/`3`, arrow keys) and optional verified duplicate cleanup.
- **Warm Stone Off-White & Graphite Sage Dark Themes**
  - Custom frameless titlebar with native Windows Aero Snap / macOS / Linux window dragging, live theme switch, animated Guide dialog, and interactive spotlight UI Tour.

---

## Platform & Repository Stats

- **Languages:** Core application written in **Python 3** (PySide6/Qt 6 + Pillow + Win32/POSIX OS APIs), paired with PowerShell, Shell, SVG vector assets, and GitHub Actions YAML. Check the live language bar on the right sidebar of this GitHub repository for exact byte percentages.
- **Supported Architectures:** Windows `x64` & `ARM64`, macOS `ARM64` (Apple Silicon) & `x64` (Intel), Linux `x64` (`x86_64`) & `ARM64` (`aarch64`).
- **Live Metrics:** Download counts, release tags, top language %, and multi-OS CI test status update automatically in the badges at the top of this page.

---

## Build From Source

```bash
git clone https://github.com/SubhadipDatta/MomentSort.git
cd MomentSort
python -m venv .venv

# Windows:
.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -e ".[dev]"
python -m momentsort
```

### Package Standalone Bundles Locally

```powershell
# Windows (x64 or arm64)
powershell -ExecutionPolicy Bypass -File packaging\windows\build_windows.ps1 -FetchExifTool -PackageZip
```

```bash
# macOS (ARM64 / Intel)
bash packaging/macos/build_macos.sh

# Linux (x64 / ARM64)
bash packaging/linux/build_linux.sh
```

---

## Developers

- **Subhadip Datta** — Creator & Lead Developer • [https://subhadipdatta.github.io/](https://subhadipdatta.github.io/)
- **Antigravity** — AI Architecture & Engineering Partner

## License

MIT License — see [LICENSE](LICENSE).
