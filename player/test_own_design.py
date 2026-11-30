"""No third-party branding or skins in the player; the equalizer ships its own presets."""
import pathlib
import re
import sys

import player_settings


HERE = pathlib.Path(__file__).parent
FILES = [*(p for p in HERE.glob("*.py") if not p.name.startswith("test_")),
         HERE / "web/index.html", HERE / "web/i18n.js",
         HERE / "web/listen.html", HERE / "web/listen2.html", HERE / "web/remote.html", HERE.parent / "player-app"]
BANNED = re.compile(r"spotifast|miku|soft v|\.wsz|webamp|winamp", re.I)


def test_no_banned_words():
    hits = [f"{f.name}:{i}" for f in FILES for i, line in enumerate(f.read_text().splitlines(), 1) if BANNED.search(line)]
    assert not hits, hits


def test_no_skin_assets():
    assert not list((HERE / "web/vendor").glob("*webamp*"))


def test_eq_defaults_flat_and_own_bands():
    sys.path.insert(0, str(HERE))
    d = player_settings.DEFAULTS
    assert all(g == 0 for g in d["eq_bands_db"]) and d["eq_preamp_db"] == 0
    assert player_settings.EQ_FREQS == [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]


def test_eq_filter_applies_bands():
    s = {"eq_on": True, "eq_preamp_db": -2.0, "eq_bands_db": [3, 0, 0, 0, 0, 0, 0, 0, 0, -1.5]}
    f = player_settings.eq_filter(s)
    assert "equalizer=f=31:t=o:w=1:g=3" in f and "f=16000" in f and "volume=-2dB" in f
    assert player_settings.eq_filter({**s, "eq_on": False}) == ""


def test_ui_presets_match_band_count():
    s = (HERE / "web/index.html").read_text()
    block = re.search(r"const EQ_PRESETS = \{(.*?)\n\};", s, re.S).group(1)
    rows = re.findall(r'"([^"]+)": \[(-?[\d.]+), \[([^\]]+)\]\]', block)
    assert {r[0] for r in rows} >= {"Flat", "Warm", "Bright", "Vocal"}
    assert all(len(r[2].split(",")) == 10 for r in rows)
    assert rows[0][0] == "Flat"
