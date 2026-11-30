#!/usr/bin/env bash
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DEST="${1:?destination directory}"

mapfile -t FILES < <(git -C "$SRC" ls-files --cached --others --exclude-standard \
  | grep -vE '^(downloader|venv|analyzer-venv|analyzer-models|docs|scripts|packaging|\.github)(/|$)' \
  | grep -vE '(^|/)(__pycache__|\.pytest_cache|test_[^/]*\.py|conftest\.py)(/|$)|^(i18n-check\.sh|\.gitignore|CHANGELOG\.md)$' \
  | while read -r f; do [ -f "$SRC/$f" ] && printf '%s\n' "$f"; done)

rm -rf "$DEST"
mkdir -p "$DEST"
printf '%s\n' "${FILES[@]}" | rsync -a --files-from=- "$SRC/" "$DEST/"
