"""Canonical camera/mobile photo & video extensions and cross-OS ignore presets."""

from __future__ import annotations

COMMON_PHOTO_EXTENSIONS: set[str] = {
    # Standard & web
    "jpg", "jpeg", "jpe", "jfif", "png", "webp", "avif", "gif", "bmp", "tif", "tiff", "jxl",
    # Apple / Android / Samsung / HEIF
    "heic", "heif", "hif",
    # Camera RAW formats (Adobe, Canon, Nikon, Sony, Fuji, Olympus, Panasonic, Pentax, GoPro, Leica, Hasselblad)
    "dng", "cr2", "cr3", "crw", "nef", "nrw", "arw", "srf", "sr2", "raf", "orf",
    "rw2", "raw", "pef", "srw", "x3f", "3fr", "fff", "iiq", "gpr", "rwl", "mrw",
}

COMMON_VIDEO_EXTENSIONS: set[str] = {
    # Mobile, DSLR & Action Cams
    "mp4", "mov", "m4v", "3gp", "3g2", "mkv", "avi", "webm",
    "mts", "m2ts", "ts", "mpg", "mpeg", "mpe", "vob",
    "wmv", "asf", "flv", "f4v", "ogv", "divx", "dv",
    # Action/360 camera video & low-res proxies
    "insv", "lrv", "mod", "tod",
}

COMMON_MEDIA_EXTENSIONS: set[str] = COMMON_PHOTO_EXTENSIONS | COMMON_VIDEO_EXTENSIONS

# Cross-device ignore patterns grouped for clickable UI pills (label, pattern, default_on)
IGNORE_PRESET_ITEMS: list[tuple[str, str, bool]] = [
    # Screenshots across Android, iOS, Windows, macOS
    ("Screenshots (screenshot)", "screenshot", True),
    ("macOS Screen Shots (screen shot)", "screen shot", True),
    ("Screen Recordings (screenrecord)", "screenrecord", True),
    ("Screen Capture (screencap)", "screencap", True),
    ("Windows Snipping (snip)", "snip_", False),
    # Trash & Recycle Bins across Android, Windows, macOS, NAS
    ("Android Trash (.trush)", ".trush", True),
    ("Android MediaStore (.trashed)", ".trashed", True),
    ("Android Trashed Prefix (trashed-)", "trashed-", True),
    ("macOS / Linux Trash (.trash)", ".trash", True),
    ("Windows Recycle Bin ($recycle.bin)", "$recycle.bin", True),
    ("NAS Recycle (@recycle / #recycle)", "@recycle", True),
    ("Synology Recycle (#recycle)", "#recycle", True),
    # OS Metadata, Resource Forks & Thumbnails
    ("AppleDouble Forks (._*)", "._*", True),
    ("macOS Finder (.ds_store)", ".ds_store", True),
    ("Windows Thumbs (thumbs.db)", "thumbs.db", True),
    ("Windows Desktop Config (desktop.ini)", "desktop.ini", True),
    ("Synology Cache (@eadir)", "@eadir", True),
    ("Android Thumbnails (.thumbnails)", ".thumbnails", True),
    ("Android Thumbdata (.thumbdata)", ".thumbdata", True),
    ("Android NoMedia (.nomedia)", ".nomedia", True),
    ("Picasa Metadata (picasa.ini)", "picasa.ini", True),
]

DEFAULT_IGNORE_PATTERNS: list[str] = [
    pattern for _label, pattern, default_on in IGNORE_PRESET_ITEMS if default_on
]
