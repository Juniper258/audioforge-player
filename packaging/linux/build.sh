#!/usr/bin/env bash
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$(cd "$HERE/../.." && pwd)"
OUT="${1:-$SRC/dist}"
VERSION="$(tr -d '[:space:]' < "$SRC/VERSION")"
NAME="audioforge-player-$VERSION-linux"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

mkdir -p "$OUT"
"$HERE/../tools/payload.sh" "$WORK/payload"
chmod +x "$WORK/payload/player-app"

python3 "$HERE/../tools/make_zip.py" "$WORK/payload" "$OUT/audioforge-player-linux.zip"

mkdir -p "$WORK/$NAME"
cp -a "$WORK/payload" "$WORK/$NAME/app"
install -m 755 "$HERE/install.sh" "$HERE/uninstall.sh" "$WORK/$NAME/"
cp "$SRC/LICENSE" "$SRC/THIRD_PARTY_NOTICES.md" "$WORK/$NAME/"
tar --sort=name --owner=0 --group=0 --numeric-owner --mtime='2026-01-01 00:00Z' \
  -C "$WORK" -czf "$OUT/$NAME.tar.gz" "$NAME"
echo "$OUT/$NAME.tar.gz"
echo "$OUT/audioforge-player-linux.zip"
