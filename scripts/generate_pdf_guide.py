"""Generates the GitHub User Guide PDF (docs/MomentSort_User_Guide.pdf) using Qt PDF."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QMarginsF, QSizeF
from PySide6.QtGui import QPageLayout, QPageSize, QPdfWriter, QTextDocument
from PySide6.QtWidgets import QApplication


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
                Modern Photo &amp; Video Organizer • Version 0.3.0 • Subhadip Datta &amp; Antigravity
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

      <h3>1. Folders &amp; Output Layout</h3>
      <ul>
        <li><b>Input &amp; Output Folders:</b> Pick your source folder and destination archive. MomentSort safely checks existing files already in Output via fast edge-fingerprinting and SHA-256 verification.</li>
        <li><b>Copy vs. Move:</b> <i>Copy</i> copies full file bytes with original metadata intact. <i>Move</i> performs instant O(1) atomic moves on the same drive or verified multi-threaded transfers across drives.</li>
        <li><b>Test Mode (Dry Run):</b> Simulates the entire run without touching any file on disk.</li>
      </ul>

      <h3>Controlling Folder Names (Examples)</h3>
      <table>
        <tr><th>Pattern</th><th>Result Example</th><th>Notes</th></tr>
        <tr><td><code>{{YYYY}}/{{MMMM}}</code></td><td><code>2026/June</code></td><td><b>Default</b> — Clean full month name folder</td></tr>
        <tr><td><code>{{YYYY}}/{{MM}}</code></td><td><code>2026/06</code></td><td>Numeric 2-digit month folder</td></tr>
        <tr><td><code>{{YYYY}}/{{MMM}}</code></td><td><code>2026/Jun</code></td><td>3-letter abbreviated month name</td></tr>
        <tr><td><code>{{YYYY}}/{{MM}} - {{MMMM}}</code></td><td><code>2026/06 - June</code></td><td>Chronological number + month name</td></tr>
        <tr><td><code>{{YYYY}}/{{YYYY}}-{{MM}}</code></td><td><code>2026/2026-06</code></td><td>Self-contained year-month folder</td></tr>
        <tr><td><code>{{YYYY}}/{{MMMM}}/{{DD}}</code></td><td><code>2026/June/25</code></td><td>Adds day subfolders</td></tr>
      </table>

      <h3>2. Filter, Timeline &amp; Camera Date Breakdown</h3>
      <ul>
        <li><b>Capture Date Waterfall:</b> MomentSort prioritizes <b>Camera Date Taken</b> first (with GPS date verification). Only files lacking Camera Date Taken appear under fallback tiers (<i>Date Created</i>, <i>Filename Date</i>, or <i>File Modified Date</i>). Uncheck any fallback tier to exclude those files.</li>
        <li><b>Timeline Date Range Slider:</b> Drag the left and right handles across the histogram to extract memories from a specific date span.</li>
        <li><b>Dynamic Junk Detection:</b> Screenshots, mobile trash (<code>.trush</code>, <code>.trashed</code>), and system caches only appear when detected in your folder.</li>
      </ul>

      <h3>3. Preview Cards &amp; Inline Media Player</h3>
      <p>
        Filter by <b>All</b>, <b>Photos</b>, <b>Videos</b>, <b>Identical</b>, or <b>Conflicts</b>.
        Check or uncheck individual file cards, and click any card to preview photos or play videos inside the app.
      </p>

      <h3>4. Organize Rules &amp; Graphical Summary</h3>
      <div class="callout">
        Select stacked action cards for same-name conflicts (Compare Side-by-Side, Overwrite, Skip, Keep Both)
        and identical SHA-256 matches (Auto-Skip Identical, Send to Review, Overwrite).
        Review the interactive donut chart, date span, and breakdown bars before running.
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
