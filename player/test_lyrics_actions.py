import re, pathlib
W = pathlib.Path(__file__).parent / "web"
I = (W / "index.html").read_text()
LY = I[I.index('<div class="lyfs" id="lyfs">'):]
LY = LY[:LY.index("</div></div></div>") + 18]

def test_lyrics_header_has_no_remove_delete_buttons():
    assert 'id="lyrm"' not in LY and 'id="lydel"' not in LY
    assert '#lyrm' not in I and '#lydel' not in I

def test_i18n_keys_exist():
    t = (W / "i18n.js").read_text()
    for k in ("Remove from playlist", "Delete from disk…", "Not playing from a playlist"):
        assert f'"{k}":' in t

def test_queue_rows_have_actions():
    f = I[I.index("const si = (t, extra"):]
    f = f[:f.index("$(\"#lyqbtn\")")]
    assert "data-lyrm" in f and "data-lydel" in f

def test_handlers_reuse_existing_functions():
    assert re.search(r'data-lydel[^\n]*removeSongs\(\[[^\n]*\], true\)', I)
    assert "function lyRemoveFromPlaylist" in I
    f = I[I.index("function lyRemoveFromPlaylist"):]
    assert "plRemove(" in f[:f.index("\n}\n")]
