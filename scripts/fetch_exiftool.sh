#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET_DIR="${1:-$REPO_ROOT/vendor/exiftool}"

echo "Fetching latest ExifTool version..."
VER="$(curl -fsSL https://exiftool.org/ver.txt | tr -d '[:space:]')"
URL="https://exiftool.org/Image-ExifTool-${VER}.tar.gz"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

echo "Downloading $URL ..."
if ! curl -fsSL -A "curl/8.5.0" "$URL" -o "$TMP_DIR/exiftool.tar.gz"; then
  URL_SF="https://sourceforge.net/projects/exiftool/files/Image-ExifTool-${VER}.tar.gz/download"
  echo "Primary download failed, trying SourceForge fallback: $URL_SF"
  curl -fsSL -L -A "curl/8.5.0" "$URL_SF" -o "$TMP_DIR/exiftool.tar.gz"
fi

tar -xzf "$TMP_DIR/exiftool.tar.gz" -C "$TMP_DIR"
SRC_DIR="$(find "$TMP_DIR" -maxdepth 1 -type d -name "Image-ExifTool-*" | head -n 1)"
if [[ -z "$SRC_DIR" ]]; then
  echo "Error: extracted Image-ExifTool directory not found." >&2
  exit 1
fi

rm -rf "$TARGET_DIR"
mkdir -p "$TARGET_DIR"
cp "$SRC_DIR/exiftool" "$TARGET_DIR/exiftool"
chmod +x "$TARGET_DIR/exiftool"
cp -R "$SRC_DIR/lib" "$TARGET_DIR/lib"

echo "Bundled ExifTool v$VER into $TARGET_DIR"
