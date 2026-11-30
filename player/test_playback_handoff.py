import pathlib
import re

from playback_handoff import PlaybackHandoff

W = pathlib.Path(__file__).parent / "web"


def test_playing_phone_is_active_with_extrapolated_pos():
    c = PlaybackHandoff()
    c.report("a1", "iPhone", 5, 10.0, True, ids=[4, 5, 6], qi=1, now=100)
    a = c.active(now=104)
    assert a["dev"] == "a1" and a["name"] == "iPhone" and a["id"] == 5
    assert abs(a["pos"] - 14.0) < 0.01


def test_paused_or_stale_phone_is_not_active():
    c = PlaybackHandoff()
    c.report("a1", "iPhone", 5, 10.0, False, now=100)
    assert c.active(now=101) is None
    c.report("a1", "iPhone", 5, 10.0, True, now=100)
    assert c.active(now=100 + PlaybackHandoff.FRESH + 1) is None


def test_take_returns_queue_from_current_song_and_stops_phone_once():
    c = PlaybackHandoff()
    c.report("a1", "iPhone", 5, 10.0, True, ids=[4, 5, 6], qi=1, now=100)
    ids, pos = c.take("a1", now=102)
    assert ids == [5, 6] and abs(pos - 12.0) < 0.01
    assert c.active(now=102) is None
    assert c.report("a1", "iPhone", 5, 13.0, True, qi=1, now=103)["stop"] is True
    assert c.active(now=103) is None
    assert c.report("a1", "iPhone", 5, 13.0, False, qi=1, now=104)["stop"] is False


def test_take_without_queue_uses_current_song():
    c = PlaybackHandoff()
    c.report("a1", "Android", 9, 3.0, True, now=100)
    assert c.take("a1", now=100) == ([9], 3.0)


def test_take_unknown_or_paused_device():
    c = PlaybackHandoff()
    assert c.take("nope", now=1) is None
    c.report("a1", "iPhone", 5, 1.0, False, now=1)
    assert c.take("a1", now=1) is None


def test_queue_index_found_when_qi_is_stale():
    c = PlaybackHandoff()
    c.report("a1", "iPhone", 6, 0.0, True, ids=[4, 5, 6, 7], qi=0, now=1)
    assert c.take("a1", now=1)[0] == [6, 7]


def test_needq_when_server_has_no_queue():
    c = PlaybackHandoff()
    assert c.report("a1", "iPhone", 5, 0.0, True, now=1)["needq"] is True
    assert c.report("a1", "iPhone", 5, 0.0, True, ids=[5], qi=0, now=2)["needq"] is False


def test_bad_input_is_cleaned():
    c = PlaybackHandoff()
    c.report("../<x>" * 20, "<b>" + "n" * 100, 5, -3, True, ids=list(range(9000)), now=1)
    d = next(iter(c.devs.values()))
    dev = next(iter(c.devs))
    assert re.fullmatch(r"[A-Za-z0-9_-]{1,32}", dev)
    assert len(d["name"]) <= 32 and d["pos"] == 0 and len(d["ids"]) <= PlaybackHandoff.MAX_IDS


def test_device_count_is_capped():
    c = PlaybackHandoff()
    for i in range(30):
        c.report(f"d{i}", "x", 1, 0, True, now=i)
    assert len(c.devs) <= PlaybackHandoff.MAX_DEVS and "d29" in c.devs


def test_phone_page_reports_and_obeys_stop():
    s = (W / "listen.html").read_text()
    assert "api/l/where" in s
    m = re.search(r"function stopHere\(\) \{[^\n]*", s)
    assert m and "S.want = false" in m.group(0)


def test_pass_to_pc_stops_the_phone_for_real():
    s = (W / "listen.html").read_text()
    m = re.search(r'\$\("#toPc"\)\.onclick = function \(\) \{.*?\n  \};', s, re.S)
    assert m and "stopHere()" in m.group(0)


def test_desktop_shows_phone_and_takes_it():
    s = (W / "index.html").read_text()
    assert "/api/remote/take" in s and 'id="connbar"' in s
