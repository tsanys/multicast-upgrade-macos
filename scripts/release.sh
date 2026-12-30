#!/usr/bin/env bash
# Build the current-architecture macOS binary locally and publish a GitHub Release.
# Usage: ./scripts/release.sh 0.1.0
set -euo pipefail

VERSION="${1:-0.4.1}"
TAG="v${VERSION#v}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

PYTHON="${PYTHON:-$ROOT/.venv/bin/python}"
if [ ! -x "$PYTHON" ]; then
  echo "Python interpreter not found: $PYTHON" >&2
  echo "Create the venv and install deps first: uv venv && uv pip install -e '.[dev]'" >&2
  exit 1
fi

ARCH="${ARCH:-$(uname -m)}"
BIN_NAME="multicast-upgrade-macos-${ARCH}"

echo "==> Running tests"
"$PYTHON" -m pytest -q

echo "==> Building ${BIN_NAME}"
"$PYTHON" -m PyInstaller \
  --noconfirm \
  --clean \
  --onefile \
  --name "$BIN_NAME" \
  --paths src \
  --collect-all scapy \
  packaging/entrypoint.py

mkdir -p release
rm -f "release/${BIN_NAME}" "release/${BIN_NAME}.sha256"
cp "dist/${BIN_NAME}" "release/${BIN_NAME}"
chmod +x "release/${BIN_NAME}"
"release/${BIN_NAME}" --version

echo "==> Writing checksum"
(
  cd release
  shasum -a 256 "$BIN_NAME" > "${BIN_NAME}.sha256"
  cat "${BIN_NAME}.sha256"
)

DMG="release/Multicast-Upgrade-Tool-${VERSION}-${ARCH}.dmg"
ASSETS=("release/${BIN_NAME}" "release/${BIN_NAME}.sha256")
if [ -f "$DMG" ]; then
  ASSETS+=("$DMG" "${DMG}.sha256")
else
  echo "Note: ${DMG} not found; run ./scripts/build_dmg.sh ${VERSION} to include the app DMG." >&2
fi

echo "==> Publishing GitHub Release ${TAG}"
if gh release view "$TAG" >/dev/null 2>&1; then
  gh release upload "$TAG" "${ASSETS[@]}" --clobber
else
  gh release create "$TAG" "${ASSETS[@]}" --title "$TAG" --generate-notes
fi

gh release view "$TAG" --json url,assets --jq '{url, assets: [.assets[] | {name, size}]}'
