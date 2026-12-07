#!/usr/bin/env bash
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$(cd "$HERE/../.." && pwd)"
OUT="${1:-$SRC/dist}"
CACHE="${AF_PKG_CACHE:-$HOME/.cache/audioforge-packaging}"
PYTHON="${AF_BUILD_PYTHON:-$SRC/venv/bin/python}"
[ -x "$PYTHON" ] || PYTHON=python3
VERSION_FILE="$HERE/VERSION"
[ -f "$VERSION_FILE" ] || VERSION_FILE="$SRC/VERSION"
VERSION="$(tr -d '[:space:]' < "$VERSION_FILE")"
NAME="audioforge-player-$VERSION-windows"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
# shellcheck disable=SC1091
. "$HERE/runtime.lock"

fetch() {
  local url="$1" hash="$2" file="$CACHE/$(basename "$1")"
  mkdir -p "$CACHE"
  [ -f "$file" ] || curl -fL --retry 3 -o "$file" "$url"
  echo "$hash  $file" | sha256sum -c --quiet - || { echo "Checksum mismatch for $file" >&2; exit 1; }
  echo "$file"
}

PY_ZIP="$(fetch "$PYTHON_URL" "$PYTHON_SHA256")"
MPV_7Z="$(fetch "$MPV_URL" "$MPV_SHA256")"
FFMPEG_ZIP="$(fetch "$FFMPEG_URL" "$FFMPEG_SHA256")"

PKG="$WORK/$NAME"
mkdir -p "$PKG/runtime/python" "$PKG/runtime/bin" "$PKG/runtime/licenses"

"$HERE/../tools/payload.sh" "$WORK/payload"
cp "$VERSION_FILE" "$WORK/payload/VERSION"
cp -a "$WORK/payload" "$PKG/app"

unzip -q "$PY_ZIP" -d "$PKG/runtime/python"
PTH="$(ls "$PKG/runtime/python"/python*._pth)"
ZIPNAME="$(basename "$PTH" ._pth).zip"
printf '%s\n.\nLib\\site-packages\nimport site\n' "$ZIPNAME" > "$PTH"

SITE="$PKG/runtime/python/Lib/site-packages"
mkdir -p "$SITE" "$WORK/wheels"
PLATFORM=(--platform win_amd64 --python-version 3.13 --implementation cp --abi cp313 --only-binary=:all: -d "$WORK/wheels")
grep -vE '^(uvloop|mojimoji)' "$SRC/requirements.txt" | grep -v '^unidic' > "$WORK/requirements.txt"
"$PYTHON" -m pip download "${PLATFORM[@]}" --no-deps -r "$WORK/requirements.txt" -q
grep -vE '^(proxy_tools|bottle)' "$HERE/requirements-windows.txt" > "$WORK/requirements-windows.txt"
"$PYTHON" -m pip download "${PLATFORM[@]}" --no-deps -r "$WORK/requirements-windows.txt" -q
"$PYTHON" -m pip wheel --no-deps -w "$WORK/wheels" -q "$(grep '^unidic' "$SRC/requirements.txt")" proxy_tools==0.1.0 bottle==0.13.5
for wheel in "$WORK"/wheels/*.whl; do unzip -q -o "$wheel" -d "$SITE"; done
cp "$HERE/shims/mojimoji.py" "$SITE/mojimoji.py"
mkdir -p "$SITE/mojimoji-0.0.13.dist-info"
printf 'Metadata-Version: 2.1\nName: mojimoji\nVersion: 0.0.13\nSummary: pure Python replacement built on jaconv\n' > "$SITE/mojimoji-0.0.13.dist-info/METADATA"
: > "$SITE/mojimoji-0.0.13.dist-info/RECORD"
find "$SITE" -name '__pycache__' -type d -prune -exec rm -rf {} +

7z x -y -o"$WORK/mpv" "$MPV_7Z" >/dev/null
cp "$WORK/mpv/mpv.exe" "$PKG/runtime/bin/"
find "$WORK/mpv" -maxdepth 2 \( -iname 'COPYING*' -o -iname 'LICENSE*' \) -exec cp {} "$PKG/runtime/licenses/" \;
unzip -q -o -j "$FFMPEG_ZIP" '*/bin/ffmpeg.exe' '*/bin/ffprobe.exe' -d "$PKG/runtime/bin"
unzip -q -o -j "$FFMPEG_ZIP" '*/LICENSE' -d "$WORK/ffl" && mv "$WORK/ffl/LICENSE" "$PKG/runtime/licenses/FFMPEG-LICENSE.txt"
cp "$WORK/payload/player/web/apple-touch-icon.png" "$WORK/icon.png"
"$PYTHON" "$HERE/icon.py" "$WORK/icon.png" "$PKG/app-icon.ico"

for script in install.ps1 uninstall.ps1 install.cmd "AudioForge Player (debug).cmd"; do
  sed 's/\r$//; s/$/\r/' "$HERE/$script" > "$PKG/$script"
  chmod 644 "$PKG/$script"
done
cp "$SRC/LICENSE" "$SRC/THIRD_PARTY_NOTICES.md" "$PKG/"
{
  echo "python $PYTHON_VERSION $PYTHON_SHA256 $PYTHON_URL"
  echo "mpv $MPV_VERSION $MPV_SHA256 $MPV_URL"
  echo "ffmpeg $FFMPEG_VERSION $FFMPEG_SHA256 $FFMPEG_URL"
  (cd "$WORK/wheels" && sha256sum ./*.whl | sed 's|\./||')
} > "$PKG/runtime/COMPONENTS.txt"

mkdir -p "$OUT"
"$PYTHON" "$HERE/../tools/make_zip.py" "$PKG" "$OUT/$NAME.zip.tmp" "$NAME"
mv "$OUT/$NAME.zip.tmp" "$OUT/$NAME.zip"
"$PYTHON" "$HERE/../tools/make_zip.py" "$WORK/payload" "$OUT/audioforge-player-windows.zip"
echo "$OUT/$NAME.zip"
echo "$OUT/audioforge-player-windows.zip"
