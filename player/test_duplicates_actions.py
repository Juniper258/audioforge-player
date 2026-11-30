import sqlite3
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import library as music_library
import libtools
import player_state
import server
from test_libtools import SCHEMA, ffmpeg_audio


BASE = "/api/lib/duplicates"


@pytest.fixture
def library(tmp_path, monkeypatch):
    root = tmp_path / "music"
    root.mkdir()
    db = sqlite3.connect(":memory:", check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    db.execute("ALTER TABLE tracks ADD COLUMN gain REAL")
    libtools.init_duplicate_ignores(db)
    monkeypatch.setattr(player_state, "db", db)
    monkeypatch.setattr(player_state, "settings", lambda: {"folders": [str(root)], "current": str(root)})
    monkeypatch.setattr(music_library, "_analysis_kick", lambda: None)
    calls = []

    for name, codec in [("best.flac", "flac"), ("remaster.mp3", "libmp3lame"), ("other.mp3", "libmp3lame")]:
        ffmpeg_audio(root / name, codec, {"title": "Song", "artist": "Artist", "album": name})

    def trash(cmd, **kwargs):
        assert cmd[:2] == ["gio", "trash"]
        calls.append(cmd[2])
        Path(cmd[2]).unlink()
        return SimpleNamespace(returncode=0)

    music_library.scan()
    monkeypatch.setattr(subprocess, "run", trash)
    client = TestClient(server.app, base_url="http://127.0.0.1:47661")
    rows = {Path(r["path"]).name: r for r in db.execute("SELECT * FROM tracks")}
    yield client, db, rows, calls
    db.close()


def test_ignore_rescan_and_unignore(library):
    client, db, rows, _ = library
    for name in ("best.flac", "remaster.mp3"):
        assert client.post(BASE + "/ignore", json={"id": rows[name]["id"]}).status_code == 200
    music_library.scan()
    assert client.get(BASE).json() == []
    ignored = client.get(BASE + "/ignored").json()
    assert {x["path"] for x in ignored} == {rows[n]["path"] for n in ("best.flac", "remaster.mp3")}
    assert all(x["title"] == "Song" and x["artist"] == "Artist" for x in ignored)
    assert client.post(BASE + "/unignore", json={"key": rows["best.flac"]["path"]}).status_code == 200
    group, = client.get(BASE).json()
    assert len(group["tracks"]) == 2
    assert all(t["size"] > 0 and t["rate"] == 44100 and t["bitrate"] > 0 for t in group["tracks"])


def test_rename_preserves_ignore(library):
    client, _, rows, _ = library
    row = rows["remaster.mp3"]
    assert client.post(BASE + "/ignore", json={"id": row["id"]}).status_code == 200
    path = Path(row["path"])
    moved = path.rename(path.with_name("renamed.mp3"))
    music_library.scan()
    ignored, = client.get(BASE + "/ignored").json()
    assert ignored["key"] == ignored["path"] == str(moved)
    assert str(moved) not in {t["path"] for g in client.get(BASE).json() for t in g["tracks"]}


@pytest.mark.parametrize("body", [None, {}, {"confirm": False}, {"confirm": 1}, {"confirm": "true"}])
def test_delete_requires_boolean_confirmation(library, body):
    client, _, rows, calls = library
    row = rows["remaster.mp3"]
    payload = {} if body is None else {"json": {"id": row["id"]} | body}
    assert client.post(BASE + "/delete", **payload).status_code == 400
    assert Path(row["path"]).exists() and not calls


def test_delete_reassigns_to_ignored_best_copy(library):
    client, db, rows, calls = library
    best, victim = rows["best.flac"], rows["remaster.mp3"]
    assert client.post(BASE + "/ignore", json={"id": best["id"]}).status_code == 200
    db.execute("INSERT INTO plays VALUES (?, 123)", (victim["path"],))
    db.executemany("INSERT INTO favorites VALUES (?, ?)", [(victim["path"], 12), (best["path"], 34)])
    db.execute("INSERT INTO playlist_items VALUES (1, ?, 2, 45)", (victim["path"],))
    db.commit()
    assert client.post(BASE + "/delete", json={"id": victim["id"], "confirm": True}).json() == {"trashed": 1}
    assert calls == [victim["path"]]
    assert not Path(victim["path"]).exists()
    assert client.get(BASE).json() == []
    for table, expected in [
        ("plays", (best["path"], 123)),
        ("favorites", (best["path"], 12)),
        ("playlist_items", (1, best["path"], 2, 45)),
    ]:
        assert [tuple(row) for row in db.execute(f"SELECT * FROM {table}")] == [expected]
    assert {r["path"] for r in db.execute("SELECT path FROM tracks")} == {best["path"], rows["other.mp3"]["path"]}


def test_failed_trash_preserves_file_and_library(library, monkeypatch):
    client, db, rows, _ = library
    victim = rows["remaster.mp3"]
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=1))
    response = client.post(BASE + "/delete", json={"id": victim["id"], "confirm": True, "forever": True})
    assert response.status_code == 409
    assert Path(victim["path"]).exists()
    assert db.execute("SELECT 1 FROM tracks WHERE id=?", (victim["id"],)).fetchone()


def test_delete_refuses_path_outside_library(library):
    client, db, rows, calls = library
    row = rows["remaster.mp3"]
    path = Path(row["path"])
    outside = path.rename(path.parent.parent / path.name)
    path.symlink_to(outside)
    assert client.post(BASE + "/delete", json={"id": row["id"], "confirm": True}).status_code == 403
    assert outside.exists() and not calls


def test_duplicate_actions_are_local_only():
    assert not any(route.path.startswith(BASE) for route in server.remote_app.routes)


def test_delete_without_survivor_preserves_history(library):
    client, db, rows, calls = library
    victim = rows["remaster.mp3"]
    for name in ("best.flac", "other.mp3"):
        Path(rows[name]["path"]).unlink()
    db.execute("INSERT INTO plays VALUES (?, 123)", (victim["path"],))
    db.execute("INSERT INTO favorites VALUES (?, 12)", (victim["path"],))
    db.execute("INSERT INTO playlist_items VALUES (1, ?, 2, 45)", (victim["path"],))
    db.commit()
    assert client.post(BASE + "/delete", json={"id": victim["id"], "confirm": True}).json() == {"trashed": 1}
    assert calls == [victim["path"]]
    assert [tuple(row) for row in db.execute("SELECT * FROM plays")] == [(victim["path"], 123)]
    assert not db.execute("SELECT 1 FROM favorites").fetchone()
    assert not db.execute("SELECT 1 FROM playlist_items").fetchone()
