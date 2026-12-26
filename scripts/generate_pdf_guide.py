"""Generates the GitHub User Guide PDF (docs/MomentSort_User_Guide.pdf) using Qt PDF."""

from __future__ import annotations

from pathlib import Path
import sys

from PySide6.QtCore import QMarginsF, QSizeF
from PySide6.QtGui import QPageLayout, QPageSize, QPdfWriter, QTextDocument
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from momentsort import __version__  # noqa: E402


def generate_pdf_guide(repo_root: Path) -> Path:
    app = QApplication.instance() or QApplication([])
    _ = app

    docs_dir = repo_root / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    out_pdf = docs_dir / "MomentSort_User_Guide.pdf"
    logo_uri = (repo_root / "assets" / "logo.png").resolve().as_uri()

    html = f"""
    <html>
    <head>
      <style>
        body {{
          font-family: "Segoe UI", Arial, sans-serif;
          color: #141a17;
          font-size: 10.5pt;
          line-height: 1.5;
        }}
        .hero {{
          background-color: #eaf5f0;
          border: 1px solid #9bd3be;
          border-radius: 10px;
          padding: 16px;
          margin-bottom: 18px;
        }}
        h1 {{
          color: #141a17;
          font-size: 22pt;
          margin: 0 0 4px 0;
        }}
        h2 {{
          color: #1f7a5c;
          font-size: 14pt;
          border-bottom: 1px solid #cfd8d3;
          padding-bottom: 4px;
          margin-top: 18px;
        }}
        h3 {{
          color: #141a17;
          font-size: 11.5pt;
          margin-top: 12px;
        }}
        .callout {{
          background-color: #f8faf9;
          border-left: 4px solid #1f7a5c;
          padding: 10px 14px;
          margin: 10px 0;
        }}
        table {{
          width: 100%;
          border-collapse: collapse;
          margin: 10px 0;
          font-size: 9.8pt;
        }}
        th {{
          background-color: #eef2f0;
          color: #141a17;
          text-align: left;
          padding: 7px 10px;
          border-bottom: 2px solid #cfd8d3;
        }}
        td {{
          padding: 7px 10px;
          border-bottom: 1px solid #e2e7e4;
        }}
        code {{
          background-color: #eef2f0;
          color: #145942;
          padding: 2px 5px;
          font-family: Consolas, monospace;
        }}
      </style>
    </head>
    <body>
      <div class="hero">
        <table>
          <tr>
            <td style="border:none; width:72px; vertical-align:middle;">
              <img src="{logo_uri}" width="60" height="60" />
            </td>
            <td style="border:none; vertical-align:middle;">
              <h1>MomentSort — User Guide</h1>
              <div style="color:#54615b; font-size:10.5pt;">
                Modern Photo &amp; Video Organizer • Version {__version__} • Subhadip Datta &amp; Antigravity
              </div>
            </td>
          </tr>
        </table>
      </div>

      <h2>1. Overview &amp; Bundled Runtime</h2>
      <p>
        <b>MomentSort</b> organizes mixed folders of camera photos, RAW images, and videos into clean
        <b>Year / Month</b> folders while preserving 100% of original embedded metadata (EXIF, XMP, IPTC,
        QuickTime, and GPS tags). The Windows release includes a private Python runtime and bundled ExifTool,
        requiring zero external setup.
      </p>

      <h2>2. Step-by-Step Workflow</h2>

      <h3>1. Source Input Folders, Per-Folder Copy/Move &amp; Output Archive</h3>
      <ul>
        <li><b>Unified Multi-Folder Input (+ Add / Browse Folder):</b> Add one or multiple folders across different drives together. Each folder card displays its name, drive badge, clean breadcrumb path, and independent <b>Copy</b> (emerald) or <b>Move</b> (amber) toggle pills — plus bulk <b>Copy All (Safe)</b>, <b>Move All</b>, <b>Clear List</b>, and <b>Reset Defaults</b> controls.</li>
        <li><b>Separate Output Archive Folder:</b> Pick a dedicated destination folder that safely merges with existing Year/Month folders without overwriting identical media.</li>
        <li><b>Fast Edge + Compact Cached SHA-256 Check:</b> Existing files in Output and all active inputs are verified against compact history snapshots stored in <code>&lt;Output&gt;/.momentsort_logs/momentsort_index_*.json</code> using 64 KB edge digests before full SHA-256 checks, skipping unneeded hashes on distinct files cleanly.</li>
        <li><b>Copy vs. Move &amp; Test Mode:</b> <i>Copy</i> leaves originals untouched; <i>Move</i> transfers atomically (`O(1)`) on the same drive or via storage-tuned streams across drives. <b>Test Mode</b> simulates the whole workflow cleanly with zero disk writes.</li>
      </ul>

      <h3>Controlling Folder Names (Examples)</h3>
      <table>
        <tr><th>Pattern</th><th>Result Example</th><th>Notes</th></tr>
        <tr><td><code>{{YYYY}}/{{MM}}-{{MMMM}}</code></td><td><code>2026/06-June</code></td><td><b>Default</b> — Chronological month number + full name</td></tr>
        <tr><td><code>{{YYYY}}/{{MMMM}}</code></td><td><code>2026/June</code></td><td>Full month name folder</td></tr>
        <tr><td><code>{{YYYY}}/{{MM}}</code></td><td><code>2026/06</code></td><td>Numeric 2-digit month folder</td></tr>
        <tr><td><code>{{YYYY}}/{{MMM}}</code></td><td><code>2026/Jun</code></td><td>3-letter abbreviated month name</td></tr>
        <tr><td><code>{{YYYY}}/{{MM}} - {{MMMM}}</code></td><td><code>2026/06 - June</code></td><td>Chronological number + month name</td></tr>
        <tr><td><code>{{YYYY}}/{{YYYY}}-{{MM}}</code></td><td><code>2026/2026-06</code></td><td>Self-contained year-month folder</td></tr>
        <tr><td><code>{{YYYY}}/{{MMMM}}/{{DD}}</code></td><td><code>2026/June/25</code></td><td>Adds day subfolders</td></tr>
      </table>

      <h3>2. Filter, Hotel-Booking Calendar &amp; Camera Date Breakdown</h3>
      <ul>
        <li><b>Capture Date Waterfall:</b> MomentSort prioritizes <b>Camera Date Taken</b> first (with GPS date verification). Only files lacking Camera Date Taken appear under fallback tiers (<i>Date Created</i>, <i>Filename Date</i>, or <i>File Modified Date</i>). Uncheck any fallback tier to exclude those files.</li>
        <li><b>Hotel-Booking Calendar &amp; Timeline:</b> Drag timeline handles or click <b>Select Dates (Calendar)</b> to click Start &amp; End dates visually or type <code>YYYY-MM-DD</code> dates directly into the header inputs.</li>
        <li><b>Dynamic Junk Detection:</b> Screenshots, mobile trash (<code>.trush</code>, <code>.trashed</code>), and system caches only appear when detected in your folders.</li>
      </ul>

      <h3>3. Parallel Preview Cards &amp; Inline Media Player</h3>
      <p>
        Filter by <b>All</b>, <b>Photos</b>, <b>Videos</b>, <b>File Modified</b>, <b>Identical</b>, or <b>Conflicts</b>.
        Pause or cancel preview building anytime, inspect photos or play videos directly inside the app, and review exact duplicates or conflicts cleanly.
      </p>

      <h3>4. Organize Rules, Live Mode Switch, Exit Guard &amp; Graphical Summary</h3>
      <div class="callout">
        Need to flip a folder between <b>Copy</b> and <b>Move</b> right before starting? Use the <b>Per-Folder Transfer Mode</b> bar on Step 4 —
        pending transfers and duplicate rules update instantaneously in memory with zero re-scan or re-hashing.
        With <b>Match Folder Mode (Recommended)</b> selected under <b>When SHA-256 Matches 100% Identically</b>, Copy folders safely auto-skip
        existing copies while Move folders delete verified duplicates from input. Different-content conflicts open side-by-side with video playback,
        folders are created just-in-time (zero empty folders), and MomentSort launches in Graphite Sage Dark (switchable anytime to Warm Stone Off-White).
      </div>
    </body>
    </html>
    """

    doc = QTextDocument()
    doc.setHtml(html)

    writer = QPdfWriter(str(out_pdf))
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setResolution(150)
    page_layout = QPageLayout(
        QPageSize(QPageSize.PageSizeId.A4),
        QPageLayout.Orientation.Portrait,
        QMarginsF(14, 14, 14, 14),
        QPageLayout.Unit.Millimeter,
    )
    writer.setPageLayout(page_layout)
    paint_rect = page_layout.paintRectPixels(writer.resolution())
    doc.setPageSize(QSizeF(paint_rect.width(), paint_rect.height()))
    doc.print_(writer)

    print(f"Generated PDF User Guide at {out_pdf}")
    return out_pdf


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    generate_pdf_guide(root)
