#!/usr/bin/env bash
# Build "Multicast Upgrade Tool.app" and package it into a drag-to-install DMG.
#
# Usage:
#   ./scripts/build_dmg.sh [version] [--install]
#
# Environment overrides:
#   PYTHON=/path/to/python   interpreter used for PyInstaller (default: .venv)
#   ARCH=arm64|x86_64        artifact architecture label (default: uname -m)
#
# The app bundle is ad-hoc signed, not notarized. When installed locally by this
# script the quarantine attribute is removed so Gatekeeper does not block it.
set -euo pipefail

VERSION="0.3.0"
INSTALL=0
for arg in "$@"; do
  case "$arg" in
    --install) INSTALL=1 ;;
    -*) echo "Unknown option: $arg" >&2; exit 2 ;;
    *) VERSION="${arg#v}" ;;
  esac
done

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

PYTHON="${PYTHON:-$ROOT/.venv/bin/python}"
if [ ! -x "$PYTHON" ]; then
  echo "Python interpreter not found: $PYTHON" >&2
  exit 1
fi

ARCH="${ARCH:-$(uname -m)}"
APP_NAME="Multicast Upgrade Tool"
APP="$ROOT/dist/${APP_NAME}.app"
ICON="$ROOT/packaging/AppIcon.icns"
RELEASE_DIR="$ROOT/release"
DMG="$RELEASE_DIR/Multicast-Upgrade-Tool-${VERSION}-${ARCH}.dmg"

echo "==> Running tests"
"$PYTHON" -m pytest -q

if [ ! -f "$ICON" ]; then
  echo "==> Generating app icon"
  ICON_TMP="$(mktemp -d)"
  swift "$ROOT/packaging/make_icon.swift" "$ICON_TMP/icon_1024.png"
  mkdir -p "$ICON_TMP/AppIcon.iconset"
  for s in 16 32 128 256 512; do
    sips -z "$s" "$s" "$ICON_TMP/icon_1024.png" \
      --out "$ICON_TMP/AppIcon.iconset/icon_${s}x${s}.png" >/dev/null
    d=$((s * 2))
    sips -z "$d" "$d" "$ICON_TMP/icon_1024.png" \
      --out "$ICON_TMP/AppIcon.iconset/icon_${s}x${s}@2x.png" >/dev/null
  done
  iconutil -c icns "$ICON_TMP/AppIcon.iconset" -o "$ICON"
  rm -rf "$ICON_TMP"
fi

echo "==> Building ${APP_NAME}.app (${ARCH})"
"$PYTHON" -m PyInstaller \
  --noconfirm \
  --clean \
  --windowed \
  --onedir \
  --name "$APP_NAME" \
  --osx-bundle-identifier com.tsanys.multicast-upgrade \
  --icon "$ICON" \
  --paths src \
  --collect-all scapy \
  packaging/entrypoint.py

if [ ! -d "$APP" ]; then
  echo "App bundle was not created: $APP" >&2
  exit 1
fi

echo "==> Updating Info.plist"
PLIST="$APP/Contents/Info.plist"
/usr/libexec/PlistBuddy \
  -c "Set :CFBundleShortVersionString ${VERSION}" \
  -c "Delete :CFBundleVersion" \
  "$PLIST" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Add :CFBundleVersion string ${VERSION}" "$PLIST" 2>/dev/null \
  || /usr/libexec/PlistBuddy -c "Set :CFBundleVersion ${VERSION}" "$PLIST"
/usr/libexec/PlistBuddy -c "Delete :LSMinimumSystemVersion" "$PLIST" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Add :LSMinimumSystemVersion string 12.0" "$PLIST"
/usr/libexec/PlistBuddy -c "Delete :NSRequiresAquaSystemAppearance" "$PLIST" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Add :NSRequiresAquaSystemAppearance bool true" "$PLIST"

echo "==> Ad-hoc signing"
codesign --force --deep --sign - "$APP" >/dev/null 2>&1
codesign --verify --deep --strict "$APP"

echo "==> Creating DMG"
mkdir -p "$RELEASE_DIR"
rm -f "$DMG" "${DMG}.sha256"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
ditto "$APP" "$STAGE/${APP_NAME}.app"
ln -s /Applications "$STAGE/Applications"
hdiutil create \
  -volname "$APP_NAME" \
  -srcfolder "$STAGE" \
  -fs HFS+ \
  -format UDZO \
  -imagekey zlib-level=9 \
  -ov \
  "$DMG" >/dev/null
rm -rf "$STAGE"
(
  cd "$RELEASE_DIR"
  shasum -a 256 "$(basename "$DMG")" > "$(basename "$DMG").sha256"
  cat "$(basename "$DMG").sha256"
)
ls -lh "$DMG"

if [ "$INSTALL" -eq 1 ]; then
  INSTALL_DIR="${INSTALL_DIR:-/Applications}"
  echo "==> Installing to ${INSTALL_DIR}"
  rm -rf "${INSTALL_DIR}/${APP_NAME}.app"
  ditto "$APP" "${INSTALL_DIR}/${APP_NAME}.app"
  xattr -dr com.apple.quarantine "${INSTALL_DIR}/${APP_NAME}.app" 2>/dev/null || true
  codesign --verify --deep --strict "${INSTALL_DIR}/${APP_NAME}.app"
  echo "Installed: ${INSTALL_DIR}/${APP_NAME}.app"
fi
