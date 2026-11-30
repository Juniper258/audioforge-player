#!/usr/bin/env bash
set -euo pipefail

ROOT="${1:?installation directory}"
PORT="${2:-47681}"
WORK="$(mktemp -d)"
trap 'kill "${PID:-0}" 2>/dev/null || true; wait "${PID:-0}" 2>/dev/null || true; rm -rf "$WORK"' EXIT

cd "$ROOT/app"
AF_DATA="$WORK/data" AF_CACHE="$WORK/cache" AF_MPV_ARGS=--ao=null AF_PLAYER_APP=1 \
  "$ROOT/venv/bin/python" -m uvicorn server:app --app-dir player --host 127.0.0.1 --port "$PORT" --no-access-log \
  >"$WORK/server.log" 2>&1 &
PID=$!

fetch() {
  "$ROOT/venv/bin/python" -c 'import sys, urllib.request; sys.stdout.buffer.write(urllib.request.urlopen(sys.argv[1], timeout=5).read())' "$1"
}

for _ in $(seq 1 100); do
  fetch "http://127.0.0.1:$PORT/api/health" >"$WORK/health.json" 2>/dev/null && break
  kill -0 "$PID" 2>/dev/null || { cat "$WORK/server.log"; echo "server exited" >&2; exit 1; }
  sleep 0.3
done
fetch "http://127.0.0.1:$PORT/api/state" >"$WORK/state.json"
"$ROOT/venv/bin/python" -c 'import json,sys; h=json.load(open(sys.argv[1])); s=json.load(open(sys.argv[2])); print("health keys:", sorted(h)[:6]); print("state keys:", sorted(s)[:6])' "$WORK/health.json" "$WORK/state.json"
echo "smoke test passed"
