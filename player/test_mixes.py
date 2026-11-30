import time

import recommendations


def row(i, artist, dec, **extra):
    base = {"id": i, "path": f"/m/{i}.flac", "arts": [artist], "gs": set(), "cover": "", "dec": dec, "added": 0,
            "p30": 0, "pall": 0, "last": 0, "fav": False, "jp": False, "kr": False, "acount": 4}
    base.update(extra)
    return base


def library(monkeypatch, rows):
    monkeypatch.setattr(recommendations, "_rows_for_mixes", lambda: rows)
    monkeypatch.setattr(recommendations, "_mixrows", {"key": None, "rows": [], "gfreq": {}})
    monkeypatch.setattr(recommendations, "_mix_face", lambda ids: ("", []))
    monkeypatch.setattr(recommendations, "_my_artists", lambda: {})
    monkeypatch.setattr(recommendations, "_mix_cache", {"key": None, "data": []})
    monkeypatch.setattr(recommendations.player_state, "q", lambda *a, **k: [])
    monkeypatch.setattr(recommendations.library, "scan_state", {"last": time.time()})


def test_small_library_gets_every_decade_with_enough_songs(monkeypatch):
    rows = [row(i, f"A{i % 8}", 2010) for i in range(7)] + [row(100 + i, f"B{i % 8}", 2020) for i in range(121)]
    library(monkeypatch, rows)
    groups = {m["key"] for m in recommendations.build_mixes() if m["group"] == "decade"}
    assert groups == {"dec2010", "dec2020"}


def test_small_library_fills_a_mix_despite_few_artists(monkeypatch):
    rows = [row(i, f"A{i % 3}", 2020, added=time.time()) for i in range(40)]
    library(monkeypatch, rows)
    assert len(recommendations.pick({"only": "recent"}, "seed")) >= 20


def test_you_group_is_not_empty_with_history(monkeypatch):
    rows = [row(i, f"A{i % 10}", 2020, added=time.time(), fav=i % 2 == 0) for i in range(60)]
    library(monkeypatch, rows)
    keys = {m["key"] for m in recommendations.build_mixes() if m["group"] == "you"}
    assert {"recent", "unplayed", "favmix"} <= keys
