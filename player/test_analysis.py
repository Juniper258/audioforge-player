import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

import analysis

_workspace = tempfile.TemporaryDirectory(prefix="af-analysis-")
SIM = Path(_workspace.name)
AUDIO = SIM / "audio"
LIB = SIM / "library.db"
ADB = SIM / "test-analysis.db"
WORKER = Path(analysis.WORKER)

TRACKS = [
    ("Mitski - Nobody.flac", "Nobody", "Mitski", "Be the Cowboy", "Indie Rock", "USJ5G1815001", 2018, 200),
    ("Mitski - Washing Machine Heart.flac", "Washing Machine Heart", "Mitski", "Be the Cowboy",
     "Indie Rock", "USJ5G1815002", 2018, 130),
    ("Outkast - Hey Ya!.flac", "Hey Ya!", "Outkast", "Speakerboxxx/The Love Below", "Pop, Hip Hop",
     "USAR10300924", 2003, 235),
    ("Slowdive - Alison.flac", "Alison", "Slowdive", "Souvlaki", "Shoegaze, Dream Pop",
     "GBAFL9300095", 1993, 232),
    ("Toby Fox - MEGALOVANIA.flac", "MEGALOVANIA", "Toby Fox", "UNDERTALE Soundtrack",
     "Symphonic Metal, Chiptune", "USE831569698", 2015, 156),
    ("Daft Punk - Aerodynamic.flac", "Aerodynamic", "Daft Punk", "Discovery",
     "Electronic, Disco", "USQX91300108", 2001, 212),
]


def _real(path_name: str) -> Path:
    c = sqlite3.connect(f"file:{analysis.LIBRARY_DB}?mode=ro", uri=True)
    try:
        r = c.execute("SELECT path FROM tracks WHERE path LIKE ? LIMIT 1",
                      (f"%/{path_name}",)).fetchone()
    finally:
        c.close()
    if not r:
        pytest.skip(f"not in the library: {path_name}")
    return Path(r[0])


@pytest.fixture(scope="session")
def env():
    if not Path(analysis.LIBRARY_DB).exists():
        pytest.skip("no real library to copy audio from")
    SIM.mkdir(parents=True, exist_ok=True)
    AUDIO.mkdir(parents=True, exist_ok=True)
    rows = []
    for name, title, artist, album, genre, isrc, year, dur in TRACKS:
        src = _real(name)
        dst = AUDIO / name
        if not dst.exists():
            shutil.copy2(src, dst)
        rows.append((str(dst), dst.stat().st_mtime, title, artist, album, artist, year,
                     genre, dur, isrc))

    if LIB.exists():
        LIB.unlink()
    c = sqlite3.connect(LIB)
    c.executescript("""
    CREATE TABLE tracks(id INTEGER PRIMARY KEY, path TEXT UNIQUE, mtime REAL, title TEXT,
      artist TEXT, album TEXT, albumartist TEXT, track INTEGER, disc INTEGER, year TEXT,
      genre TEXT, duration REAL, isrc TEXT, spotify TEXT, cover TEXT, lyrics INTEGER,
      added REAL, fmt TEXT, tracktotal INTEGER, gain REAL);
    CREATE TABLE favorites(path TEXT PRIMARY KEY, ts REAL);
    CREATE TABLE plays(path TEXT, ts REAL);
    """)
    for i, (path, mtime, title, artist, album, albumartist, year, genre, dur, isrc) in enumerate(rows):
        c.execute("INSERT INTO tracks(path,mtime,title,artist,album,albumartist,track,disc,year,"
                  "genre,duration,isrc,fmt,tracktotal,added) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (path, mtime, title, artist, album, albumartist, i + 1, 1, str(year),
                   genre, dur, isrc, "FLAC", len(rows), time.time()))
    c.execute("INSERT INTO favorites VALUES(?,?)", (rows[0][0], time.time()))
    c.execute("INSERT INTO plays VALUES(?,?)", (rows[1][0], time.time() - 3600))
    c.commit()
    c.close()

    have = set()
    if ADB.exists():
        try:
            cc = sqlite3.connect(ADB)
            have = {r[0] for r in cc.execute("SELECT path FROM tracks WHERE ok=1")}
            cc.close()
        except sqlite3.Error:
            have = set()
    pending = [str(r[0]) for r in rows if r[0] not in have]
    if pending:
        lst = SIM / "pending.txt"
        lst.write_text("\n".join(pending))
        p = subprocess.run([sys.executable, str(WORKER), "--db", str(ADB), "--library", str(LIB),
                            "--paths", str(lst), "--threads", "4", "--no-affinity",
                            "--log", str(SIM / "test-worker.log")],
                           capture_output=True, text=True, timeout=900)
        assert p.returncode == 0, p.stdout + p.stderr

    analysis.ANALYSIS_DB = ADB
    analysis.LIBRARY_DB = LIB
    analysis.SETTINGS = SIM / "settings.json"
    analysis.PIDFILE = SIM / "worker.pid"
    analysis.LOGFILE = SIM / "test.log"
    analysis._emb_cache.update(key=None, paths=[], mat=None)
    yield
    analysis._emb_cache.update(key=None, paths=[], mat=None)


@pytest.fixture(autouse=True)
def reset_errors():
    analysis._last_errors = []
    yield


def test_status(env):
    st = analysis.status()
    assert st["total"] == len(TRACKS)
    assert st["done"] >= len(TRACKS) - 1
    assert st["running"] is False
    assert st["pending"] >= 0 and st["errors"] >= 0


def test_tempo_half_double():
    dev, factor = analysis._tempo_dev(79.5, 159.0)
    assert dev < 0.02 and factor == 0.5
    dev, factor = analysis._tempo_dev(124, 126)
    assert dev < 0.02 and factor == 1.0
    dev, _ = analysis._tempo_dev(120, 140)
    assert dev > 0.1


def test_camelot():
    assert analysis._camelot_compatible("8A", "8A")
    assert analysis._camelot_compatible("8A", "9A")
    assert analysis._camelot_compatible("8A", "8B")
    assert not analysis._camelot_compatible("8A", "2B")


def test_passes_hard_filter():
    base = {"bpm": 120.0, "energy": 0.6, "dance": 0.7, "voice": 0.9,
            "mood_happy": 0.7, "mood_sad": 0.1, "mood_aggr": 0.1,
            "mood_relax": 0.3, "mood_party": 0.4,
            "styles": json.dumps([{"style": "Rock---Indie Rock", "p": 0.5},
                                  {"style": "Pop---Indie Pop", "p": 0.3},
                                  {"style": "Rock---Alternative Rock", "p": 0.2}])}
    ok, why = analysis._passes(base, dict(base), 0.95, 0.8)
    assert ok and why and "similar" in why[0]

    bad = dict(base, bpm=160.0)
    assert not analysis._passes(base, bad, 0.95, 0.8)[0]

    bad = dict(base, voice=0.1)
    assert not analysis._passes(base, bad, 0.95, 0.8)[0]

    bad = dict(base, styles=json.dumps([{"style": "Jazz---Bop", "p": 0.9}]))
    assert not analysis._passes(base, bad, 0.95, 0.8)[0]

    assert not analysis._passes(base, dict(base), 0.50, 0.8)[0]


def test_thresholds_monotonic():
    a = analysis._thresholds(0.2)
    b = analysis._thresholds(0.9)
    assert b["cos"] > a["cos"] and b["bpm"] < a["bpm"]


def test_similar_local(env):
    seed = str(AUDIO / "Mitski - Nobody.flac")
    out = analysis.similar_local(seed, strict=0.0, n=10)
    assert isinstance(out, list)
    assert all(set(("path", "score", "why")) <= set(x) for x in out)
    assert all(x["path"] != seed for x in out)
    scores = [x["score"] for x in out]
    assert scores == sorted(scores, reverse=True)
    assert all(x["why"] for x in out)
    arts = [analysis._nrm(x["artist"]) for x in out]
    assert all(arts.count(a) <= 2 for a in set(arts))


def test_similar_local_blocked(env):
    seed = str(AUDIO / "Mitski - Nobody.flac")
    assert analysis.similar_local(seed, strict=0.0, is_blocked=lambda r: True) == []


def test_similar_strict_is_subset(env):
    seed = str(AUDIO / "Mitski - Nobody.flac")
    loose = {x["path"] for x in analysis.similar_local(seed, strict=0.0, n=20)}
    tight = {x["path"] for x in analysis.similar_local(seed, strict=0.95, n=20)}
    assert tight <= loose


def test_order_sequence_preserves_directed_costs_without_rescanning_every_candidate(monkeypatch):
    calls = 0

    def cost(left, right):
        nonlocal calls
        calls += 1
        return ((left["id"] * 17 + right["id"] * 3) % 19) / 10

    monkeypatch.setattr(analysis, "_adj_cost", cost)
    tracks = [{"id": i, "energy": (i % 7) / 7} for i in range(24)]
    assert [track["id"] for track in analysis._order_sequence(tracks)] == [
        3, 21, 14, 4, 9, 0, 19, 13, 10, 20, 7, 5, 11, 1, 2, 8, 6, 23, 22, 15, 17, 12, 16, 18,
    ]
    assert calls < 6000


def test_continue_queue(env):
    seed = str(AUDIO / "Mitski - Nobody.flac")
    out = analysis.continue_queue([seed], n=3, strict=0.0)
    assert isinstance(out, list) and len(out) <= 3
    assert seed not in out
    out2 = analysis.continue_queue([seed], n=3, strict=0.0, exclude={out[0]}) if out else []
    assert out[0] not in out2


def test_build_playlist_genre(env):
    res = analysis.build_playlist({"genres": ["Indie Rock"], "minutes": 10, "strict": 0.0})
    assert set(res) >= {"paths", "remote", "spec"}
    assert res["spec"]["minutes"] == 10
    assert all(p.startswith(str(AUDIO)) for p in res["paths"])
    assert len(res["paths"]) >= 1


def test_build_playlist_artist(env):
    res = analysis.build_playlist({"artists": ["Mitski"], "minutes": 10, "strict": 0.0})
    assert len(res["paths"]) >= 1
    c = sqlite3.connect(f"file:{LIB}?mode=ro", uri=True)
    got = {r[0] for r in c.execute("SELECT path FROM tracks WHERE artist='Mitski'")}
    c.close()
    assert set(res["paths"]) <= got


@pytest.fixture
def phrase_library(monkeypatch):
    library = [
        {"path": "/rock", "genre": "Indie Rock, K-Pop", "artist": "Beyoncé", "year": "2005"},
        {"path": "/reggaeton", "genre": "Reggaetón", "artist": "Bad Bunny, Feid"},
        {"path": "/dance", "albumartist": "Daft Punk"},
        {"path": "/metal", "artist": "Dark Tranquillity"},
        {"path": "/beatles", "artist": "The Beatles"},
    ]
    features = {"/dance": {"styles": [{"style": "Electronic---Synth-pop"}]}}
    monkeypatch.setattr(analysis, "_library_rows", lambda: library)
    monkeypatch.setattr(analysis, "_analysis_map", lambda: features)
    monkeypatch.setattr(analysis, "_emb_matrix", lambda: ([], None))
    return library, features


@pytest.mark.parametrize(("phrase", "expected"), [
    ("canciones tristes de los 2000", {"moods": ["triste"], "years": [2000, 2009]}),
    ("rock rápido para entrenar", {"genres": ["rock"], "bpm": [120, 300], "energy": [0.6, 1]}),
    ("algo tranquilo sin voz para estudiar", {"moods": ["tranquila"], "voice": "instrumental"}),
    ("reggaeton de Bad Bunny y Feid", {"genres": ["Reggaetón"], "artists": ["Bad Bunny", "Feid"]}),
    ("20 canciones alegres de k-pop", {"count": 20, "moods": ["alegre"], "genres": ["K-Pop"]}),
    ("música oscura de los 80", {"moods": ["oscura"], "years": [1980, 1989]}),
    ("30 minutes of calm synth pop from 90s", {"minutes": 30, "moods": ["tranquila"],
                                              "genres": ["Synth-pop"], "years": [1990, 1999]}),
    ("2 tracks by Daft Pnk from 2010-2015", {"count": 2, "artists": ["Daft Punk"], "years": [2010, 2015]}),
    ("Beyonce antes de 2000", {"artists": ["Beyoncé"], "years": [1, 1999]}),
    ("songs from 2000", {"years": [2000, 2000]}),
    ("20 sad songs from the 2000s", {"count": 20, "moods": ["triste"], "years": [2000, 2009]}),
    ("fiesta a 125 bpm con voz", {"moods": ["fiestera"], "bpm": [125, 125], "voice": "vocal"}),
    ("quiet music for sleep", {"moods": ["tranquila"], "energy": [0, 0.4]}),
    ("rapido, energia media", {"bpm": [120, 300], "energy": [0.35, 0.7]}),
    ("nothing slow", {"bpm": [91, 300]}),
    ("songs by Dark Tranquillity", {"artists": ["Dark Tranquillity"]}),
    ("songs by The Beatles", {"artists": ["The Beatles"]}),
    ("asdkj qzxv", None),
])
def test_phrase_spec(phrase_library, phrase, expected):
    assert analysis._phrase_spec(phrase, *phrase_library) == expected


def test_build_playlist_unknown_phrase(phrase_library):
    res = analysis.build_playlist({"text": "asdkj qzxv", "minutes": 45})
    assert res["error"] == "phrase_not_understood"
    assert res["paths"] == [] and res["remote"] == []


def test_build_playlist_phrase_count_and_manual_overrides(phrase_library):
    library, _ = phrase_library
    library.append(dict(library[0], path="/second", artist="Mitski"))
    res = analysis.build_playlist({"text": "1 song from 1993, 30 minutes", "years": [2005, 2005]})
    assert res["paths"] == ["/rock"]
    assert res["spec"]["years"] == [2005, 2005]
    assert res["spec"]["minutes"] == 30
    assert res["spec"]["text"] == ""


def test_build_playlist_phrase_count_can_use_one_artist(phrase_library):
    library, _ = phrase_library
    library.extend(dict(library[0], path=f"/track-{i}") for i in range(10))
    res = analysis.build_playlist({"text": "10 songs by Beyonce"})
    assert len(res["paths"]) == 10


def test_build_playlist_blocked(env):
    res = analysis.build_playlist({"artists": ["Mitski"], "strict": 0.0},
                                  is_blocked=lambda r: True)
    assert res["paths"] == []


def test_missing_without_network(env, monkeypatch):
    def boom():
        raise OSError("no network")
    monkeypatch.setattr(analysis, "_http", boom)
    res = analysis.missing(n=5)
    assert res["albums"] == [] and res["artists"] == []
    assert res.get("error") == "red"


def test_similar_remote_without_network(env, monkeypatch):
    seed = str(AUDIO / "Mitski - Nobody.flac")
    monkeypatch.setattr(analysis, "_cache_get", lambda *a, **k: None)
    monkeypatch.setattr(analysis, "_ensure_analyzed", lambda p: analysis._analysis_map().get(p))
    monkeypatch.setattr(analysis, "_http", lambda: (_ for _ in ()).throw(OSError("no network")))
    assert analysis.similar_remote(seed, strict=0.8) == []


def test_preview_worker(env):
    p = subprocess.run([sys.executable, str(WORKER), "--preview",
                        str(AUDIO / "Mitski - Nobody.flac"), "--threads", "2",
                        "--no-affinity", "--log", "/dev/null"],
                       capture_output=True, text=True, timeout=300)
    assert p.returncode == 0, p.stderr
    lines = [ln for ln in p.stdout.splitlines() if ln.strip().startswith("{")]
    d = json.loads(lines[-1])
    assert d["ok"] == 1
    assert len(d["emb"]) == 1280
    for k in ("bpm", "key", "scale", "energy", "dance", "voice", "styles"):
        assert k in d
    assert 0 <= d["energy"] <= 1


def test_worker_does_not_touch_library(env):
    before = LIB.stat().st_mtime_ns
    subprocess.run([sys.executable, str(WORKER), "--db", str(ADB), "--library", str(LIB),
                    "--paths", str(SIM / "pending.txt"), "--threads", "2", "--no-affinity",
                    "--log", "/dev/null"], capture_output=True, timeout=300)
    assert LIB.stat().st_mtime_ns == before
