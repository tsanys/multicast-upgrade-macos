#!/usr/bin/env bash
# Build "Multicast Upgrade Tool.app" (native SwiftUI front-end + Python backend)
# and package it into a drag-to-install DMG.
#
# Usage:
#   ./scripts/build_dmg.sh [version] [--install]
#
# Environment overrides:
#   PYTHON=/path/to/python   interpreter used for PyInstaller (default: .venv)
#   SWIFTC=/path/to/swiftc   Swift compiler (default: from active Xcode)
#   ARCH=arm64|x86_64        artifact architecture label (default: uname -m)
#   MIN_MACOS=26.0           minimum macOS version for the SwiftUI binary
#
# The app bundle is ad-hoc signed, not notarized. When installed locally by this
# script the quarantine attribute is removed so Gatekeeper does not block it.
set -euo pipefail

VERSION="0.4.1"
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
MIN_MACOS="${MIN_MACOS:-26.0}"
APP_NAME="Multicast Upgrade Tool"
APP="$ROOT/dist/${APP_NAME}.app"
ICON="$ROOT/packaging/AppIcon.icns"
RELEASE_DIR="$ROOT/release"
DMG="$RELEASE_DIR/Multicast-Upgrade-Tool-${VERSION}-${ARCH}.dmg"
BACKEND_NAME="multicast-upgrade-backend"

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

echo "==> Building Python backend (${ARCH})"
"$PYTHON" -m PyInstaller \
  --noconfirm \
  --clean \
  --onedir \
  --name "$BACKEND_NAME" \
  --paths src \
  --collect-all scapy \
  packaging/entrypoint.py

BACKEND_DIST="$ROOT/dist/$BACKEND_NAME"
if [ ! -x "$BACKEND_DIST/$BACKEND_NAME" ]; then
  echo "Backend executable was not created: $BACKEND_DIST/$BACKEND_NAME" >&2
  exit 1
fi
"$BACKEND_DIST/$BACKEND_NAME" --version

echo "==> Compiling SwiftUI front-end (${ARCH}, macOS ${MIN_MACOS}+)"
SDK="$(xcrun --sdk macosx --show-sdk-path)"
SWIFTC="${SWIFTC:-$(xcrun --find swiftc)}"
SWIFT_BIN="$ROOT/dist/MulticastUpgradeUI"
"$SWIFTC" -O -parse-as-library \
  -target "${ARCH}-apple-macosx${MIN_MACOS}" \
  -sdk "$SDK" \
  -o "$SWIFT_BIN" \
  macapp/*.swift

echo "==> Assembling ${APP_NAME}.app"
rm -rf "$APP"
CONTENTS="$APP/Contents"
mkdir -p "$CONTENTS/MacOS" "$CONTENTS/Resources"
cp "$SWIFT_BIN" "$CONTENTS/MacOS/$APP_NAME"
chmod +x "$CONTENTS/MacOS/$APP_NAME"
ditto "$BACKEND_DIST" "$CONTENTS/Resources/backend"
cp "$ICON" "$CONTENTS/Resources/AppIcon.icns"

cat > "$CONTENTS/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>CFBundleDevelopmentRegion</key>
	<string>en</string>
	<key>CFBundleDisplayName</key>
	<string>${APP_NAME}</string>
	<key>CFBundleExecutable</key>
	<string>${APP_NAME}</string>
	<key>CFBundleIconFile</key>
	<string>AppIcon</string>
	<key>CFBundleIdentifier</key>
	<string>com.tsanys.multicast-upgrade</string>
	<key>CFBundleInfoDictionaryVersion</key>
	<string>6.0</string>
	<key>CFBundleName</key>
	<string>${APP_NAME}</string>
	<key>CFBundlePackageType</key>
	<string>APPL</string>
	<key>CFBundleShortVersionString</key>
	<string>${VERSION}</string>
	<key>CFBundleVersion</key>
	<string>${VERSION}</string>
	<key>LSMinimumSystemVersion</key>
	<string>${MIN_MACOS}</string>
	<key>NSHighResolutionCapable</key>
	<true/>
	<key>NSLocalNetworkUsageDescription</key>
	<string>Multicast Upgrade Tool sends firmware upgrade and factory reset frames to ONUs on your local network.</string>
	<key>NSPrincipalClass</key>
	<string>NSApplication</string>
	<key>NSHumanReadableCopyright</key>
	<string>Protocol reverse engineered from MulticastUpgradeTool.exe v1.3 (c) 2020 galachip</string>
</dict>
</plist>
PLIST
plutil -lint "$CONTENTS/Info.plist" >/dev/null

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
