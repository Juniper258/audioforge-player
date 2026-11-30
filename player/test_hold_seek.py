"""Holding next/previous skips ±HOLD_STEP s (phone and desktop); a tap still changes song."""
import re, pathlib
W = pathlib.Path(__file__).parent / "web"

def test_listen_hold_next_prev_seeks():
    s = (W / "listen.html").read_text()
    assert re.search(r"var HOLD_STEP = 10,", s)
    assert 'holdSkip($("#prev"), -1' in s and 'holdSkip($("#next"), 1' in s
    assert "touch-callout:none" in s[s.index("#prev"):] or re.search(r"\.rbtn\{[^}]*-webkit-touch-callout:none", s)
    assert "contextmenu" in s[s.index("function holdSkip"):]

def test_listen_hold_does_not_double_fire():
    s = (W / "listen.html").read_text()
    f = s[s.index("function holdSkip"):]
    f = f[:f.index("\n  }\n")]
    assert "pointerdown" in f and "pointerup" in f and "pointercancel" in f and "click" in f
    assert re.search(r"if \(held\)", f)

def test_desktop_hold_next_prev_seeks():
    s = (W / "index.html").read_text()
    assert re.search(r"const HOLD_STEP = 10[,;]", s)
    assert 'holdSkip($("#bnext"), 1' in s and 'holdSkip($("#bprev"), -1' in s
    f = s[s.index("function holdSkip"):]
    assert "mousedown" in f or "pointerdown" in f
    assert "/api/control/seek" in f[:f.index("\n}\n")]


def test_listen_hold_logs_and_keeps_bar():
    """iPhone can't be tested here: the hold writes to the phone log (phone-events.log) and, in the stream, keeps the bar from being repainted over."""
    s = (W / "listen.html").read_text()
    f = s[s.index("function holdSkip"):]
    f = f[:f.index("\n  }\n")]
    for e in ("hold-start", "hold-end", "hold-cancel"):
        assert f'"{e}"' in f
    assert "dragging = true" in f and "dragging = false" in f


def _fn(s, start, end):
    f = s[s.index(start):]
    return f[:f.index(end)]


def test_hold_prev_rewinds_mid_song():
    lf = _fn((W / "listen.html").read_text(), "function holdSkip", "\n  }\n")
    df = _fn((W / "index.html").read_text(), "function holdSkip", "\n}\n")
    assert not re.search(r"d < 0 && songT\(\) > 4", lf)
    assert not re.search(r"d < 0 && now\(\) > 4", df)


def test_listen_hold_logs_raw_touch_events():
    s = (W / "listen.html").read_text()
    f = _fn(s, "function holdSkip", "\n  }\n")
    for e in ("pointerdown", "pointerup", "pointercancel", "touchstart", "touchend", "touchcancel", "mousedown", "contextmenu", "click"):
        assert f'"{e}"' in f
    assert "passive: true" in f and "plogSend" in f
    assert re.search(r'plog\("start", \{ v: "[^"]+"', s)
    assert 'plog("js-error"' in s
