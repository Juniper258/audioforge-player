import pathlib

import libtools
import lrc


W = pathlib.Path(__file__).parent / "web"
MAINTENANCE = (W.parent / "maintenance.py").read_text()
LYRICS = (W.parent / "lyrics_api.py").read_text()
H = (W / "index.html").read_text()

def test_parse_lrc():
    r = lrc.parse_lrc("[ar:X]\n[offset:+500]\n[00:01.50] a\n[00:02.00][01:00.25] b\nplain line\n[00:03.00] \n")
    assert r["offset"] == 0.5, r
    assert sorted(r["lines"]) == [(1.5, "a"), (2.0, "b"), (3.0, ""), (60.25, "b")]
    assert lrc.parse_lrc("just text\nno tags")["lines"] == []

def test_shift_lrc():
    out = lrc.shift_lrc("[ar:X]\n[00:01.50] a\n[00:00.20] b\nplain\n", -0.5)
    assert out == "[ar:X]\n[00:01.00] a\n[00:00.00] b\nplain\n", repr(out)
    assert lrc.shift_lrc("[01:20.95] x\n", 1.05) == "[01:22.00] x\n"
    assert lrc.shift_lrc("[00:01.00][00:02.00] x", 1) == "[00:02.00][00:03.00] x"

def test_library_path(tmp_path):
    root = tmp_path / "lib"
    (root / "sub").mkdir(parents=True)
    f = root / "sub" / "a.flac"
    f.write_text("x")
    out_ = tmp_path / "otro.flac"
    out_.write_text("x")
    (root / "link.flac").symlink_to(out_)
    roots = [str(root)]
    assert libtools.inside(f, roots)
    assert not libtools.inside(out_, roots)
    assert not libtools.inside(root / ".." / "otro.flac", roots)
    assert not libtools.inside(root / "link.flac", roots), "symlink to outside"
    assert not libtools.inside(root, roots), "root itself"
    assert not libtools.inside(f, []) and not libtools.inside("", roots)
    assert not libtools.inside(tmp_path / "lib2" / "a.flac", roots), "prefix lookalike"

def test_lyrics_and_trash_wiring():
    t = MAINTENANCE[MAINTENANCE.index('@router.post("/api/trash")'):MAINTENANCE.index('_smart_cache =')]
    assert "libtools.inside" in t and "playlist_items" in t and ("logging" in t or "_log(" in t)
    assert '@router.put("/api/lyrics/{tid}")' in LYRICS and '@router.post("/api/lyrics/shift")' in LYRICS
    assert H.count('it("trash", "trash"') >= 2 and 'pageCtx.type === "folder" && isRow ? it("trash"' not in H
    assert "lyEditOpen" in H and "/api/lyrics/shift" in H and "offset" in H
    assert 'e.key !== "Delete"' in H and "Alt+Enter" in H
