"""No third-party branding or skins in the player; the equalizer ships its own presets."""
import pathlib
import re
import shutil
import subprocess
import sys

import pytest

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


def test_listen_has_no_classic_design_toggle():
    html = (HERE / "web/listen.html").read_text()
    for marker in ("classic", "Previous design", "New design", "data-theme", "setDlg",
                   'k: "design"', "setDesign", "af_design", "NEWUI"):
        assert marker not in html


def test_listen_starts_with_stale_classic_design_preference():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required to execute the player startup script")
    subprocess.run(
        [node, "-e", r"""
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const vm = require("node:vm");
const html = readFileSync(process.argv[1], "utf8");
const noop = () => {};
const element = () => ({
  dataset: {}, style: { setProperty: noop }, paused: true,
  classList: { add: noop, remove: noop, toggle: noop },
  addEventListener: noop, setAttribute: noop, getAttribute: () => null,
  canPlayType: () => "", querySelector: () => null, querySelectorAll: () => [],
});
const root = element();
const classes = new Set(html.match(/<html[^>]* class="([^"]+)"/)[1].split(/\s+/));
root.classList = {
  add: name => classes.add(name), contains: name => classes.has(name),
  toggle: (name, on) => on ? classes.add(name) : classes.delete(name),
};
const elements = new Map();
const storage = new Map([["af_design", "classic"]]);
const context = vm.createContext({
  document: {
    documentElement: root, body: element(), addEventListener: noop,
    querySelectorAll: () => [],
    querySelector(selector) {
      if (!elements.has(selector)) elements.set(selector, element());
      return elements.get(selector);
    },
  },
  localStorage: { getItem: key => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, value) },
  navigator: { language: "en", userAgent: "" }, location: { hostname: "localhost", search: "" },
  HTMLMediaElement: function () {}, URLSearchParams, matchMedia: () => ({ matches: false }),
  setInterval: noop, setTimeout: noop, clearTimeout: noop, addEventListener: noop, scrollTo: noop,
  fetch: () => new Promise(noop),
  applyI18n: noop, lyricsCover: noop, t: key => key, watchMusicDisks: noop,
  MusicVideo: { create: () => ({ sync: noop }) },
});
context.window = context;
const { dirname, join } = require("node:path");
for (const filename of ["changelog.js", "updates.js"]) {
  vm.runInContext(readFileSync(join(dirname(process.argv[1]), filename), "utf8"), context);
}
for (const [, script] of html.matchAll(/<script>([\s\S]*?)<\/script>/g)) {
  vm.runInContext(script, context);
}
assert(classes.has("theme-app"));
assert.equal(root.dataset.v, "home");
assert.equal(elements.get("#home").hidden, false);
assert.equal(elements.get("#lib").hidden, true);
assert.equal(elements.get("#au").playbackRate, 1);
elements.get("#phoneSpeed").value = "1.25";
elements.get("#phoneSpeed").onchange();
assert.equal(elements.get("#au").playbackRate, 1.25);
assert.equal(storage.get("af_phone_speed"), 1.25);
elements.get("#phoneSpeedReset").onclick();
assert.equal(elements.get("#au").playbackRate, 1);
""", str(HERE / "web/listen.html")],
        check=True,
    )
