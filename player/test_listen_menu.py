import pathlib
W = pathlib.Path(__file__).parent / "web"
L = (W / "listen.html").read_text()

def test_multi_artist_menu_is_collapsed():
    assert 'mi("artists", "artist", t("Go to artists"))' in L
    assert 'mi("blockers", "block", t("Block artists"), " red")' in L
    assert 'act === "artists" || act === "blockers"' in L

def test_blocked_section_is_foldable():
    assert 'type: "fold", label: "Blocked artists"' in L
    assert "it.fold && !blkOpen" in L

def test_body_does_not_break_sticky_headers():
    assert "body{ overflow-x:clip; }" in L

def test_i18n_keys_exist():
    t = (W / "i18n.js").read_text()
    for k in ("Go to artists", "Block artists"):
        assert f'"{k}":' in t

def test_live_song_search():
    assert "function srchLive" in L and "sAbort.abort()" in L
    assert 'searchHtml(v, true)' in L
    assert "sData[+mo.dataset.more]" in L
    t = (W / "i18n.js").read_text()
    for k in ("No results", "See all songs"):
        assert f'"{k}":' in t
