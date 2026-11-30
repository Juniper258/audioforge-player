#!/usr/bin/env bash
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$(cd "$HERE/.." && pwd)"
OUT="${1:-$HOME/Escritorio/audioforge-releases}"
KEY="${MINISIGN_KEY:-$HOME/.minisign/audioforge-player.key}"
VERSION="$(tr -d '[:space:]' < "$SRC/VERSION")"

mkdir -p "$OUT"
"$HERE/linux/build.sh" "$OUT"
if [ -x "$HERE/windows/build.sh" ]; then
  "$HERE/windows/build.sh" "$OUT"
fi

cd "$OUT"
ASSETS=(audioforge-player-"$VERSION"-linux.tar.gz audioforge-player-linux.zip)
for extra in audioforge-player-"$VERSION"-windows-setup.exe audioforge-player-"$VERSION"-windows.zip audioforge-player-windows.zip; do
  [ -f "$extra" ] && ASSETS+=("$extra")
done
sha256sum "${ASSETS[@]}" > SHA256SUMS

if command -v minisign >/dev/null 2>&1 && [ -f "$KEY" ]; then
  for asset in audioforge-player-linux.zip audioforge-player-windows.zip; do
    [ -f "$asset" ] && minisign -S -s "$KEY" -m "$asset" -x "$asset.minisig"
  done
  echo "Signed update archives with $KEY"
else
  echo "UNSIGNED: no minisign or no key at $KEY. Update archives (*.zip) need a .minisig before publishing. See docs/releasing.md." >&2
fi

echo "Release $VERSION built in $OUT"
cat SHA256SUMS
