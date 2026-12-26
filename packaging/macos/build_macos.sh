#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$REPO_ROOT"

ARCH="${1:-$(uname -m)}"
if [[ "$ARCH" == "x86_64" ]]; then
  ARCH_LABEL="x64"
else
  ARCH_LABEL="$ARCH"
fi

PYTHON_BIN="${PYTHON_BIN:-python3}"
if [[ -x "$REPO_ROOT/.venv/bin/python" ]]; then
  PYTHON_BIN="$REPO_ROOT/.venv/bin/python"
fi

if [[ ! -f "$REPO_ROOT/vendor/exiftool/exiftool" ]]; then
  bash "$REPO_ROOT/scripts/fetch_exiftool.sh"
fi

if [[ "${SKIP_TESTS:-0}" != "1" ]]; then
  echo "Running pytest before macOS build..."
  QT_QPA_PLATFORM=offscreen "$PYTHON_BIN" -m pytest -v
fi

# Generate macOS .icns from assets/logo.png using native sips + iconutil
ICONSET_DIR="$(mktemp -d)/MomentSort.iconset"
ICNS_PATH="$REPO_ROOT/assets/momentsort.icns"
mkdir -p "$ICONSET_DIR"
for sz in 16 32 128 256 512; do
  sips -z "$sz" "$sz" "$REPO_ROOT/assets/logo.png" --out "$ICONSET_DIR/icon_${sz}x${sz}.png" >/dev/null
  double=$((sz * 2))
  if [[ "$double" -le 512 ]]; then
    sips -z "$double" "$double" "$REPO_ROOT/assets/logo.png" --out "$ICONSET_DIR/icon_${sz}x${sz}@2x.png" >/dev/null
  fi
done
iconutil -c icns "$ICONSET_DIR" -o "$ICNS_PATH" || true

ICON_ARGS=()
if [[ -f "$ICNS_PATH" ]]; then
  ICON_ARGS=(--icon "$ICNS_PATH")
fi

"$PYTHON_BIN" -m PyInstaller \
  --noconfirm \
  --clean \
  --windowed \
  --onedir \
  --name MomentSort \
  --osx-bundle-identifier "io.github.subhadipdatta.momentsort" \
  --paths src \
  --exclude-module PySide6.QtWebEngineCore \
  --exclude-module PySide6.QtWebEngineWidgets \
  --add-data "assets:assets" \
  --add-data "docs/MomentSort_User_Guide.pdf:docs" \
  --add-data "vendor/exiftool:vendor/exiftool" \
  "${ICON_ARGS[@]}" \
  src/momentsort/__main__.py

ZIP_OUT="$REPO_ROOT/dist/MomentSort-macos-${ARCH_LABEL}.zip"
rm -f "$ZIP_OUT"
(cd "$REPO_ROOT/dist" && ditto -c -k --sequesterRsrc --keepParent "MomentSort.app" "$ZIP_OUT")
echo "Created macOS ZIP: $ZIP_OUT"

DMG_OUT="$REPO_ROOT/dist/MomentSort-macos-${ARCH_LABEL}.dmg"
rm -f "$DMG_OUT"
DMG_STAGE="$(mktemp -d)"
cp -R "$REPO_ROOT/dist/MomentSort.app" "$DMG_STAGE/"
ln -s /Applications "$DMG_STAGE/Applications"
hdiutil create -volname "MomentSort" -srcfolder "$DMG_STAGE" -ov -format UDZO "$DMG_OUT"
rm -rf "$DMG_STAGE"
echo "Created macOS DMG: $DMG_OUT"
