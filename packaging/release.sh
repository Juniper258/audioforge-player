#!/usr/bin/env bash
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$(cd "$HERE/.." && pwd)"
OUT="${1:-$HOME/audioforge-releases}"
KEY="${AF_SIGNING_KEY:-$HOME/.minisign/audioforge-player.key}"
VERSION="$(tr -d '[:space:]' < "$SRC/VERSION")"

IMAGE="AudioForge_Player-$VERSION-x86_64.AppImage"
mkdir -p "$OUT"
"$HERE/appimage/build.sh" "$OUT"
"$HERE/linux/build.sh" "$OUT"
if [ -x "$HERE/windows/build.sh" ]; then
  "$HERE/windows/build.sh" "$OUT"
fi

cd "$OUT"
ASSETS=(audioforge-player-"$VERSION"-linux.tar.gz audioforge-player-linux.zip "$IMAGE" "$IMAGE.zsync")
for extra in audioforge-player-"$VERSION"-windows-setup.exe audioforge-player-"$VERSION"-windows.zip audioforge-player-windows.zip; do
  [ -f "$extra" ] && ASSETS+=("$extra")
done
sha256sum "${ASSETS[@]}" > SHA256SUMS

PYTHON="$SRC/venv/bin/python"
[ -x "$PYTHON" ] || PYTHON=python3
if [ -f "$KEY" ]; then
  for asset in audioforge-player-linux.zip audioforge-player-windows.zip "$IMAGE"; do
    [ -f "$asset" ] && "$PYTHON" "$HERE/tools/minisign_tool.py" sign "$KEY" "$asset"
  done
  echo "Signed update archives and AppImage with $KEY"
else
  echo "UNSIGNED: no signing key at $KEY. The AppImage and update archives need a .minisig before publishing. See docs/releasing.md." >&2
fi

echo "Release $VERSION built in $OUT"
cat SHA256SUMS
