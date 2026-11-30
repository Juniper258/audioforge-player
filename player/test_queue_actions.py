import re, pathlib
I = (pathlib.Path(__file__).parent / "web" / "index.html").read_text()
RQ = I[I.index("async function renderRight()"):]
RQ = RQ[:RQ.index("const _info = new Map()")]
CM = I[I.index('document.addEventListener("contextmenu"'):]
CM = CM[:CM.index("function openMultiMenu")]
SM = I[I.index("function openSongMenu"):]
SM = SM[:SM.index("async function copyText")]

def test_queue_row_buttons_show_on_hover():
    assert "data-qpl" in RQ and "data-qdel" in RQ
    assert re.search(r"#rbody \.qact \{[^}]*display:\s*none", I)
    assert re.search(r"\.si:hover \+ \.qact[^{]*\{[^}]*display:\s*flex", I)

def test_queue_buttons_use_existing_actions():
    assert re.search(r"data-qpl[^\n]*lyRemoveFromPlaylist\(", I)
    assert re.search(r"data-qdel[^\n]*removeSongs\(\[[^\n]*\], true\)", I)

def test_contextmenu_covers_bar_and_now_playing():
    assert ".pbar" in CM and "preventDefault" in CM
    assert ".si.playing" in CM

def test_menu_has_both_actions_for_queue():
    assert 'it("qpl"' in SM and 'it("trash"' in SM
    assert "lyRemoveFromPlaylist(" in SM
