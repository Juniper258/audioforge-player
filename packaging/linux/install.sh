#!/usr/bin/env bash
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SYSTEM=0
YES=0
AUTOSTART=0
SKIP_DEPS=0
PREFIX=""

usage() {
  cat <<USAGE
AudioForge Player installer

Usage: ./install.sh [options]

  --system        install for all users in /opt (uses sudo; automatic updates need write access to /opt)
  --prefix DIR    install the application into DIR instead of the default
  --autostart     start the player when the desktop session starts
  --skip-deps     do not check or install system packages
  -y, --yes       do not ask for confirmation
  -h, --help      show this help

Default location: ~/.local/share/audioforge-player-app
USAGE
}

while [ $# -gt 0 ]; do
  case "$1" in
    --system) SYSTEM=1 ;;
    --prefix) PREFIX="${2:?--prefix needs a directory}"; shift ;;
    --autostart) AUTOSTART=1 ;;
    --skip-deps) SKIP_DEPS=1 ;;
    -y|--yes) YES=1; export DEBIAN_FRONTEND=noninteractive ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

[ -d "$HERE/app" ] || { echo "Run this script from the unpacked release folder." >&2; exit 1; }

if [ "$SYSTEM" = 1 ]; then
  ROOT="${PREFIX:-/opt/audioforge-player}"
  BIN_DIR=/usr/local/bin
  APPS_DIR=/usr/local/share/applications
  ICON_DIR=/usr/local/share/icons/hicolor/scalable/apps
  SUDO=sudo
else
  ROOT="${PREFIX:-${XDG_DATA_HOME:-$HOME/.local/share}/audioforge-player-app}"
  BIN_DIR="$HOME/.local/bin"
  APPS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
  ICON_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/scalable/apps"
  SUDO=""
fi
if [ "$(id -u)" = 0 ]; then ELEVATE=""; SUDO=""; else ELEVATE="sudo"; fi
AUTOSTART_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/autostart/audioforge-player.desktop"

desktop_entry() {
  cat <<ENTRY
[Desktop Entry]
Type=Application
Name=AudioForge Player
GenericName=Music Player
Comment=Local music with synced lyrics
Exec=$BIN_DIR/audioforge-player
Icon=audioforge-player
Categories=AudioVideo;Audio;Player;
StartupWMClass=audioforge-player
Terminal=false
ENTRY
}

ask() {
  [ "$YES" = 1 ] && return 0
  local reply
  read -r -p "$1 [y/N] " reply || return 1
  case "$reply" in y|Y|yes|YES) return 0 ;; *) return 1 ;; esac
}

distro_ids() {
  local ID="" ID_LIKE=""
  [ -r /etc/os-release ] && . /etc/os-release
  echo "$ID $ID_LIKE"
}

deps_command() {
  local ids
  ids=" $(distro_ids) "
  case "$ids" in
    *" arch "*|*" cachyos "*|*" manjaro "*)
      echo "pacman -S --needed python mpv ffmpeg qrencode gcc python-gobject gtk3 webkit2gtk-4.1 libayatana-appindicator" ;;
    *" debian "*|*" ubuntu "*)
      echo "apt-get install -y python3 python3-venv python3-pip mpv ffmpeg qrencode g++ python3-dev python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1 gir1.2-ayatanaappindicator3-0.1" ;;
    *" fedora "*|*" rhel "*|*" centos "*)
      echo "dnf install -y python3 python3-pip mpv ffmpeg-free qrencode gcc-c++ python3-devel python3-gobject gtk3 webkit2gtk4.1 libayatana-appindicator-gtk3" ;;
    *" suse "*|*" opensuse "*|*" sles "*)
      echo "zypper install -y python3 python3-pip mpv qrencode gcc-c++ python3-devel python3-gobject typelib-1_0-Gtk-3_0 typelib-1_0-WebKit2-4_1 typelib-1_0-AyatanaAppIndicator3-0_1" ;;
    *) echo "" ;;
  esac
}

python_bin() {
  local candidate
  for candidate in python3 python3.14 python3.13 python3.12; do
    if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 12))' 2>/dev/null; then
      command -v "$candidate"
      return 0
    fi
  done
  return 1
}

missing_system() {
  local missing=()
  command -v mpv >/dev/null 2>&1 || missing+=(mpv)
  command -v ffmpeg >/dev/null 2>&1 || missing+=(ffmpeg)
  PY="$(python_bin)" || missing+=("python>=3.12")
  if [ -n "${PY:-}" ] && ! "$PY" -c 'import venv, ensurepip' 2>/dev/null; then missing+=(python-venv); fi
  if [ -n "${PY:-}" ] && ! "$PY" -c 'import gi' 2>/dev/null; then missing+=(python-gobject); fi
  if [ -n "${PY:-}" ] && "$PY" -c 'import sys; sys.exit(sys.version_info < (3, 14))' 2>/dev/null && ! command -v g++ >/dev/null 2>&1 && ! command -v c++ >/dev/null 2>&1; then missing+=(c++-compiler); fi
  printf '%s\n' "${missing[@]:-}" | sed '/^$/d'
}

PY=""
if [ "$SKIP_DEPS" = 0 ]; then
  MISSING="$(missing_system)"
  if [ -n "$MISSING" ]; then
    echo "Missing system components: $(echo "$MISSING" | tr '\n' ' ')"
    CMD="$(deps_command)"
    if [ "$YES" = 1 ]; then CMD="${CMD/pacman -S/pacman -S --noconfirm}"; fi
    if [ -z "$CMD" ]; then
      echo "Unknown distribution. Install mpv, ffmpeg, Python 3.12+ with venv, PyGObject, GTK 3, WebKit2GTK 4.1 and AyatanaAppIndicator3, then run again with --skip-deps." >&2
      exit 1
    fi
    echo "Command to run:  ${ELEVATE:+$ELEVATE }$CMD"
    if ask "Run it now${ELEVATE:+ with sudo}?"; then
      # shellcheck disable=SC2086
      $ELEVATE $CMD
    else
      echo "Skipped. The window needs GTK/WebKit; without them the player opens in your browser."
    fi
  fi
fi

PY="$(python_bin)" || { echo "Python 3.12 or newer is required." >&2; exit 1; }
command -v mpv >/dev/null 2>&1 || echo "Warning: mpv is not installed; playback will not work until it is." >&2
command -v ffmpeg >/dev/null 2>&1 || echo "Warning: ffmpeg is not installed; phone streaming and conversions will not work." >&2

echo "Installing into $ROOT"
$SUDO mkdir -p "$ROOT"
$SUDO rm -rf "$ROOT/app.new"
$SUDO cp -a "$HERE/app" "$ROOT/app.new"
if [ -d "$ROOT/app" ]; then
  $SUDO rm -rf "$ROOT/app.old"
  $SUDO mv "$ROOT/app" "$ROOT/app.old"
fi
$SUDO mv "$ROOT/app.new" "$ROOT/app"
$SUDO rm -rf "$ROOT/app.old"

if [ ! -x "$ROOT/venv/bin/python" ]; then
  $SUDO "$PY" -m venv --system-site-packages "$ROOT/venv"
fi
$SUDO "$ROOT/venv/bin/python" -m pip install --quiet --disable-pip-version-check -r "$ROOT/app/requirements.txt"

$SUDO install -m 755 "$HERE/uninstall.sh" "$ROOT/uninstall.sh"
$SUDO mkdir -p "$BIN_DIR" "$APPS_DIR" "$ICON_DIR"
$SUDO tee "$BIN_DIR/audioforge-player" >/dev/null <<LAUNCHER
#!/bin/sh
exec "$ROOT/venv/bin/python" "$ROOT/app/player-app" "\$@"
LAUNCHER
$SUDO chmod 755 "$BIN_DIR/audioforge-player"
$SUDO install -m 644 "$ROOT/app/player/web/icon.svg" "$ICON_DIR/audioforge-player.svg"
desktop_entry | $SUDO tee "$APPS_DIR/audioforge-player.desktop" >/dev/null
$SUDO chmod 644 "$APPS_DIR/audioforge-player.desktop"
command -v update-desktop-database >/dev/null 2>&1 && $SUDO update-desktop-database "$APPS_DIR" >/dev/null 2>&1 || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && $SUDO gtk-update-icon-cache -q -t "$(dirname "$(dirname "$ICON_DIR")")" >/dev/null 2>&1 || true

if [ "$AUTOSTART" = 1 ]; then
  mkdir -p "$(dirname "$AUTOSTART_FILE")"
  desktop_entry > "$AUTOSTART_FILE"
  echo "Autostart enabled: $AUTOSTART_FILE"
fi

case ":$PATH:" in *":$BIN_DIR:"*) ;; *) echo "Note: $BIN_DIR is not in PATH; use the launcher from your applications menu." ;; esac
echo "Installed AudioForge Player $(cat "$ROOT/app/VERSION"). Run: audioforge-player"
