import os
import sqlite3
import time
from contextlib import closing

import artist_metadata
import covers
import player_state


def test_covers_cleanup_keeps_referenced_files(monkeypatch, tmp_path):
    monkeypatch.setattr(player_state, "DATA", tmp_path)
    monkeypatch.setattr(player_state, "COVERS", tmp_path)
    monkeypatch.setattr(player_state, "settings", dict)
    track_key = "0123456789abcdef"
    artist_key = "fedcba9876543210"
    referenced = [tmp_path / f"{key}{suffix}.jpg"
                  for key in (track_key, artist_key) for suffix in ("", "_s", "_t", "_m", "_l")]
    for path in referenced:
        path.write_bytes(b"cover")
        if path.stem.startswith(artist_key):
            os.utime(path, (1, 1))
    orphan = tmp_path / "0000000000000000.jpg"
    orphan.write_bytes(b"orphan")

    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE tracks(cover TEXT)")
        db.execute("CREATE TABLE playlists(cover TEXT)")
        db.execute("CREATE TABLE artistimg(key TEXT)")
        db.execute("INSERT INTO tracks VALUES (?)", (track_key,))
        db.execute("INSERT INTO artistimg VALUES (?)", (artist_key,))
        monkeypatch.setattr(player_state, "db", db)

        assert covers.covers_cleanup() == {"removed": 1, "shrunk": 0}

    assert {path.name for path in tmp_path.glob("*.jpg")} == {path.name for path in referenced}


def test_fill_artist_photos_retries_missing_files(monkeypatch, tmp_path):
    now = time.time()
    (tmp_path / "present.jpg").touch()
    cached = [
        ("Present", "present", "deezer", 0),
        ("Missing", "missing", "deezer", now),
        ("Rejected", "rejected", "rechazada", 0),
        ("Recent miss", "", "", now),
        ("Old miss", "", "", 0),
    ]
    tracks = [dict(artist=name, albumartist=name, spotify="", title="Song", album="Album")
              for name in [row[0] for row in cached] + ["New artist"]]
    rows = [dict(name=name, key=key, src=src, ts=ts) for name, key, src, ts in cached]
    monkeypatch.setattr(player_state, "COVERS", tmp_path)
    monkeypatch.setattr(artist_metadata.blocked_artists, "blocked_names", set)
    monkeypatch.setattr(player_state, "q", lambda sql: tracks if "FROM tracks" in sql else rows)
    fetched = []
    monkeypatch.setattr(artist_metadata, "_one_photo", lambda name, *_: fetched.append(name))

    artist_metadata.fill_artist_photos()

    assert sorted(fetched) == ["Missing", "New artist", "Old miss"]
