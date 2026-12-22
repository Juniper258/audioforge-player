#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
src=$(cd "$here/../.." && pwd)
out=$(realpath -m "${1:-$HOME/audioforge-releases}")
cache=${AF_PKG_CACHE:-$HOME/.cache/audioforge-packaging}/appimage
version=$(<"$src/VERSION")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$out" "$cache"
cache=$(realpath "$cache")
cd "$work"
while read -r hash url; do
    file="$cache/$hash"
    if [[ ! -f $file ]]; then
        curl --fail --location --retry 3 --silent --show-error "$url" -o "$work/download"
        echo "$hash  $work/download" | sha256sum -c --quiet
        mv "$work/download" "$file"
    fi
    echo "$hash  $file" | sha256sum -c --quiet
    case "${url##*/}" in
        mpv-*) mpv=$file ;;
        appimagetool-*) tool=$file ;;
        runtime-*) runtime=$file ;;
        cpython-*) python=$file ;;
        ffmpeg-*) ffmpeg=$file ;;
    esac
done < "$here/assets.lock"
app="$work/AudioForge.AppDir"
mkdir -p "$app/usr/bin" "$app/media" "$app/usr/share/icons/hicolor/scalable/apps"
"$src/packaging/tools/payload.sh" "$app/app"
mkdir -p "$app/app/packaging/appimage"
cp "$here/"{assets,requirements}.lock "$app/app/packaging/appimage/"
tar -xzf "$python" -C "$app"
uv pip install --link-mode copy --python "$app/python/bin/python3" --require-hashes --python-platform x86_64-manylinux_2_28 -r "$here/requirements.lock"
# Generated console entry points refer to the temporary staging directory.
find "$app/python/bin" -type f ! -name python3.13 -delete
find "$app/python/bin" -xtype l -delete
find "$app/python" -name '*.pyc' -delete
strip --strip-debug "$app"/python/lib/python3.13/site-packages/mojimoji*.so
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1
"$app/python/bin/python3" -c 'import fastapi, uvicorn, numpy, PIL, mutagen, fugashi, mojimoji'
install -m755 "$mpv" mpv.AppImage
./mpv.AppImage --appimage-extract >/dev/null
# Exclude upstream GUI helpers, download hooks and self-updaters.
cp -a squashfs-root/lib "$app/media/"
cp squashfs-root/shared/bin/mpv "$app/media/mpv"
mkdir -p "$app/media/share"
cp -a squashfs-root/share/{alsa,licenses} "$app/media/share/"
tar -xJf "$ffmpeg" --strip-components=1 --wildcards '*/bin/ffmpeg' '*/bin/ffprobe' '*/LICENSE.txt'
cp bin/{ffmpeg,ffprobe} "$app/usr/bin/"
cp LICENSE.txt "$app/media/share/licenses/ffmpeg.txt"
install -m755 "$here/mpv" "$app/usr/bin/mpv"
install -m755 "$here/AppRun" "$app/AppRun"
cp "$here/audioforge-player.desktop" "$app/"
cp "$app/app/player/web/apple-touch-icon.png" "$app/audioforge-player.png"
ln -s audioforge-player.png "$app/.DirIcon"
cp "$app/app/player/web/icon.svg" "$app/usr/share/icons/hicolor/scalable/apps/audioforge-player.svg"
AF_PORTABLE_ROOT="$app" "$app/usr/bin/mpv" --version | sed -n '1p'
"$app/usr/bin/ffmpeg" -version | sed -n '1p'
"$app/usr/bin/ffprobe" -version | sed -n '1p'
if grep -arlF -- "$HOME/" "$app" >"$work/paths"; then
    echo "Build home path embedded in payload" >&2
    cat "$work/paths" >&2
    exit 1
fi
install -m755 "$tool" tool.AppImage
export ARCH=x86_64 VERSION="$version"
export SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH:-$(git -C "$src" log -1 --format=%ct)}
name="AudioForge_Player-$version-x86_64.AppImage"
channel='gh-releases-zsync|Juniper258|audioforge-player|latest|AudioForge_Player-*-x86_64.AppImage.zsync'
# appimagetool writes X-AppImage-Version from VERSION and runs its bundled zsyncmake.
./tool.AppImage --appimage-extract-and-run -u "$channel" --runtime-file "$runtime" --comp zstd "$app" "$work/$name"
python3 "$here/check-updates.py" "$work/$name"
install -m644 "$work/$name.zsync" "$out/$name.zsync"
install -m755 "$work/$name" "$out/$name"
echo "$out/$name"
