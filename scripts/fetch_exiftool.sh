#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET_DIR="${1:-$REPO_ROOT/vendor/exiftool}"

echo "Fetching latest ExifTool version..."
VER="$(curl -fsSL --connect-timeout 15 --max-time 45 --retry 3 --retry-delay 2 https://exiftool.org/ver.txt | tr -d '[:space:]' || true)"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

DOWNLOADED=0
if [[ -n "$VER" ]]; then
  for URL in \
    "https://exiftool.org/Image-ExifTool-${VER}.tar.gz" \
    "https://sourceforge.net/projects/exiftool/files/Image-ExifTool-${VER}.tar.gz/download"; do
    echo "Downloading $URL ..."
    if curl -fsSL -L --connect-timeout 15 --max-time 60 --retry 2 -A "curl/8.5.0" "$URL" -o "$TMP_DIR/exiftool.tar.gz"; then
      DOWNLOADED=1
      break
    fi
  done
fi

if [[ "$DOWNLOADED" == "1" ]]; then
  tar -xzf "$TMP_DIR/exiftool.tar.gz" -C "$TMP_DIR"
  SRC_DIR="$(find "$TMP_DIR" -maxdepth 1 -type d -name "Image-ExifTool-*" | head -n 1)"
  if [[ -n "$SRC_DIR" ]]; then
    rm -rf "$TARGET_DIR"
    mkdir -p "$TARGET_DIR"
    cp "$SRC_DIR/exiftool" "$TARGET_DIR/exiftool"
    chmod +x "$TARGET_DIR/exiftool"
    cp -R "$SRC_DIR/lib" "$TARGET_DIR/lib"
    echo "Bundled ExifTool v$VER into $TARGET_DIR"
    exit 0
  fi
fi

# Fallback: install or copy system exiftool + Perl modules if exiftool.org was unreachable
if ! command -v exiftool >/dev/null 2>&1 && [[ "$(uname -s)" == "Darwin" ]] && command -v brew >/dev/null 2>&1; then
  HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_INSTALL_CLEANUP=1 brew install exiftool || true
fi
if command -v exiftool >/dev/null 2>&1; then
  SYS_ET="$(command -v exiftool)"
  rm -rf "$TARGET_DIR"
  mkdir -p "$TARGET_DIR"
  cp "$SYS_ET" "$TARGET_DIR/exiftool"
  chmod +x "$TARGET_DIR/exiftool"
  for LIB_CAND in /usr/share/perl5 /opt/homebrew/Cellar/exiftool/*/libexec/lib /usr/local/Cellar/exiftool/*/libexec/lib; do
    if [[ -d "$LIB_CAND/Image" ]]; then
      mkdir -p "$TARGET_DIR/lib"
      cp -R "$LIB_CAND/Image" "$TARGET_DIR/lib/"
      if [[ -d "$LIB_CAND/File" ]]; then
        cp -R "$LIB_CAND/File" "$TARGET_DIR/lib/"
      fi
      break
    fi
  done
  echo "Bundled system ExifTool fallback into $TARGET_DIR"
  exit 0
fi

echo "Error: Could not download or locate ExifTool." >&2
exit 1
