#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
YES=0
PURGE=0
for arg in "$@"; do
  case "$arg" in
    -y|--yes) YES=1 ;;
    --purge-data) PURGE=1 ;;
    -h|--help) echo "Usage: uninstall.sh [-y|--yes] [--purge-data]  (user data is kept unless --purge-data or you answer yes)"; exit 0 ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done

case "$ROOT" in
  /opt/*|/usr/*) SYSTEM=1; SUDO=sudo; BIN_DIR=/usr/local/bin; APPS_DIR=/usr/local/share/applications; ICON_DIR=/usr/local/share/icons/hicolor/scalable/apps ;;
  *) SYSTEM=0; SUDO=""; BIN_DIR="$HOME/.local/bin"; APPS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"; ICON_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps" ;;
esac
DATA="${XDG_DATA_HOME:-$HOME/.local/share}/audioforge-player"
CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/audioforge-player"
AUTOSTART_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/autostart/audioforge-player.desktop"

ask() {
  [ "$YES" = 1 ] && return 1
  local reply
  read -r -p "$1 [y/N] " reply || return 1
  case "$reply" in y|Y|yes|YES) return 0 ;; *) return 1 ;; esac
}

if [ "$ROOT" = / ] || [ ! -d "$ROOT/app" ]; then
  echo "This does not look like an AudioForge Player installation: $ROOT" >&2
  exit 1
fi

$SUDO rm -f "$BIN_DIR/audioforge-player" "$APPS_DIR/audioforge-player.desktop" "$ICON_DIR/audioforge-player.svg"
rm -f "$AUTOSTART_FILE"
command -v update-desktop-database >/dev/null 2>&1 && $SUDO update-desktop-database "$APPS_DIR" >/dev/null 2>&1 || true

if [ "$PURGE" = 1 ] || ask "Also delete your library, settings and cache ($DATA, $CACHE)? Your music files are never touched."; then
  rm -rf "$DATA" "$CACHE"
  echo "User data deleted."
else
  echo "User data kept in $DATA"
fi

PARENT="$(dirname "$ROOT")"
cd "$PARENT"
$SUDO rm -rf "$ROOT"
echo "AudioForge Player removed."
