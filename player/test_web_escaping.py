import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).parent / "web"


def test_cover_keys_are_encoded_in_html_attributes():
    desktop = (WEB / "index.html").read_text()
    listen = (WEB / "listen.html").read_text()
    assert '/cover/${encodeURIComponent(key)}?s=' in desktop
    assert 'lyricsCover((key, size) => "/cover/" + encodeURIComponent(key) + "?s=" + size, 2)' in desktop
    assert '/cover/${encodeURIComponent(t.cover)}?s=3' in desktop
    assert '"cover/" + encodeURIComponent(k) + "?s="' in listen


def test_stream_playlist_escapes_all_values_in_options():
    html = (WEB / "listen2.html").read_text()
    assert '\"pl:\' + esc(p.id)' in html
    assert 'esc(p.name) + " (" + esc(p.n)' in html


def test_remote_queue_escapes_titles_and_artists():
    html = (WEB / "remote.html").read_text()
    assert "esc(it.title)" in html and "esc(it.artist)" in html
    assert "esc(t)" in html and "esc(a)" in html
    assert "encodeURIComponent(cover)" in html


def test_web_and_readme_have_no_emoji_codepoints():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required for Unicode emoji properties")
    suffixes = {".html", ".js", ".css", ".svg", ".json"}
    files = sorted(path for path in WEB.rglob("*") if path.suffix in suffixes)
    files.append(WEB.parents[1] / "README.md")
    subprocess.run(
        [node, "-e", r"""
const fs = require("node:fs");
const emoji = /(?:(?![#*0-9])\p{Emoji}|\uFE0F|\u20E3)/gu;
const matches = process.argv.slice(1).flatMap(path => {
  const found = fs.readFileSync(path, "utf8").match(emoji);
  return found ? [path + ": " + [...new Set(found)].join(" ")] : [];
});
if (matches.length) {
  console.error(matches.join("\n"));
  process.exitCode = 1;
}
""", *map(str, files)],
        check=True,
    )


def test_desktop_escapes_empty_lyrics_in_both_views():
    html = (WEB / "index.html").read_text()
    assert html.count('${esc(lyr.joke)}') == 2
