#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$REPO_ROOT"

ARCH="${1:-$(uname -m)}"
if [[ "$ARCH" == "x86_64" ]]; then
  ARCH_LABEL="x64"
elif [[ "$ARCH" == "aarch64" ]]; then
  ARCH_LABEL="arm64"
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
  echo "Running pytest before Linux build..."
  QT_QPA_PLATFORM=offscreen "$PYTHON_BIN" -m pytest -v
fi

"$PYTHON_BIN" -m PyInstaller \
  --noconfirm \
  --clean \
  --windowed \
  --onedir \
  --name MomentSort \
  --paths src \
  --exclude-module PySide6.QtWebEngineCore \
  --exclude-module PySide6.QtWebEngineWidgets \
  --add-data "assets:assets" \
  --add-data "docs/MomentSort_User_Guide.pdf:docs" \
  --add-data "vendor/exiftool:vendor/exiftool" \
  src/momentsort/__main__.py

BUNDLE_DIR="$REPO_ROOT/dist/MomentSort"
cp "$REPO_ROOT/assets/logo.png" "$BUNDLE_DIR/momentsort.png"

cat > "$BUNDLE_DIR/install.sh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALL_ROOT="${HOME}/.local/share/MomentSort"
DESKTOP_DIR="${HOME}/.local/share/applications"
mkdir -p "$INSTALL_ROOT" "$DESKTOP_DIR"
rm -rf "$INSTALL_ROOT"
cp -a "$APP_DIR" "$INSTALL_ROOT"
chmod +x "$INSTALL_ROOT/MomentSort"
cat > "$DESKTOP_DIR/momentsort.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=MomentSort
Comment=Modern Photo & Video Organizer
Exec=${INSTALL_ROOT}/MomentSort
Icon=${INSTALL_ROOT}/momentsort.png
Categories=Graphics;Photography;Utility;
Terminal=false
DESK
echo "Installed MomentSort to $INSTALL_ROOT"
EOF
chmod +x "$BUNDLE_DIR/install.sh"

TAR_OUT="$REPO_ROOT/dist/MomentSort-linux-${ARCH_LABEL}.tar.gz"
rm -f "$TAR_OUT"
tar -C "$REPO_ROOT/dist" -czf "$TAR_OUT" MomentSort
echo "Created Linux archive: $TAR_OUT"
