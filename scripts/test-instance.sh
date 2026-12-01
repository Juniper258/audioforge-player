#!/usr/bin/env bash
set -eu
H=$1; PORT=$2; ROOT=$(cd "$(dirname "$0")/.." && pwd)
PYTHON=${AF_TEST_PYTHON:-"$ROOT/venv/bin/python"}
mkdir -p "$H/music/Artist - Album" "$H/.local/share/audioforge-player"
H=$(cd "$H" && pwd)
for i in 1 2 3; do
  f="$H/music/Artist - Album/0$i - Song $i.flac"
  [ -f "$f" ] || ffmpeg -loglevel error -f lavfi -i anullsrc=r=44100:cl=stereo -t 3 -metadata title="Song $i" -metadata artist=Artist -metadata album=Album -metadata track=$i "$f"
done
S="$H/.local/share/audioforge-player/settings.json"
[ -f "$S" ] || "$PYTHON" -c '
import json, sys
music = sys.argv[1]
json.dump(dict(folders=[music], current=music, discord=False, remote_sync=False,
               remote_on=False, remote_tunnel=False, online_artist_photos=False, online_recommendations=False), sys.stdout)
' "$H/music" > "$S"
if [ -z "${AF_DOWNLOADER_DIR:-}" ]; then
  export AF_NO_DOWNLOADER="${AF_NO_DOWNLOADER:-1}"
fi
cd "$ROOT"
HOME="$H" AF_NO_SYSTEM_SERVICES=1 AF_DATA="${S%/*}" AF_CACHE="$H/.cache/audioforge-player" \
AF_MPV_ARGS="--ao=null" AF_REMOTE_PORT=$((PORT+1)) \
AF_DOWNLOADER_DIR="${AF_DOWNLOADER_DIR:-$ROOT/missing-downloader}" AF_DOWNLOADER_AUTOSTART=0 \
AF_URL="${AF_URL:-http://127.0.0.1:$((PORT+2))}" AF_REMOTE_HOST=127.0.0.1 \
  exec env -u AF_LIBRARY_DB -u AF_ANALYSIS_DB -u AF_ANALYSIS_PID -u AF_ANALYSIS_LOG -u AF_SETTINGS_DIR \
    "$PYTHON" -m uvicorn server:app --app-dir player --host 127.0.0.1 --port "$PORT" --no-access-log
