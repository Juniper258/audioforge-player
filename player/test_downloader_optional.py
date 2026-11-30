import subprocess

import httpx
import pytest
from fastapi.testclient import TestClient

import blocked_artists
import downloader_bridge
import player_state
import recommendations
import remote_security
import server


@pytest.mark.parametrize("available", [False, True])
def test_downloader_flag(monkeypatch, available):
    monkeypatch.setattr(downloader_bridge, "DOWNLOADER_AVAILABLE", available, raising=False)
    local = TestClient(server.app, base_url="http://127.0.0.1:47661")
    remote = TestClient(server.remote_app, base_url="http://127.0.0.1:47662")
    monkeypatch.setattr(remote_security, "_remote_ok", lambda request: None)
    assert local.get("/api/settings").json()["downloader_available"] is available
    assert remote.get("/api/l/settings").json()["downloader_available"] is available


def test_absent_downloader_short_circuits(monkeypatch):
    monkeypatch.setattr(downloader_bridge, "DOWNLOADER_AVAILABLE", False, raising=False)

    def unexpected(*args, **kwargs):
        pytest.fail("contacted or started the downloader")

    monkeypatch.setattr(httpx, "get", unexpected)
    monkeypatch.setattr(subprocess, "run", unexpected)
    assert not downloader_bridge._af_up()
    local = TestClient(server.app, base_url="http://127.0.0.1:47661")
    for path in ("/api/af/jobs", "/api/recs", "/api/links/1", "/api/similar/remote?id=1"):
        assert local.get(path).status_code == 404
    remote = TestClient(server.remote_app, base_url="http://127.0.0.1:47662")
    monkeypatch.setattr(remote_security, "_remote_ok", lambda request: None)
    assert remote.get("/api/l/dl/jobs").status_code == 404


def test_downloader_path_prefers_project_folder(tmp_path):
    local, fallback, empty = [tmp_path / name for name in ("downloader", "fallback", "empty")]
    empty.mkdir()
    assert downloader_bridge._find_downloader(local, str(empty)) is None
    for candidate in (fallback, local):
        package = candidate / "audioforge"
        package.mkdir(parents=True)
        for name in ("app.py", "spotify.py", "tidal.py"):
            (package / name).touch()
        assert downloader_bridge._find_downloader(local, str(fallback)) == candidate


def test_local_mixes_for_an_unplayed_track(monkeypatch):
    track = dict(id=1, path="/music/song.flac", title="Song", artist="Artist",
                 albumartist="Artist", album="Album", genre="", year="", cover=None, added=0)
    monkeypatch.setattr(recommendations, "_mixrows", {"key": None, "rows": []})
    monkeypatch.setattr(blocked_artists, "blocked_names", lambda: set())
    monkeypatch.setattr(player_state, "q", lambda sql: [track] if "FROM tracks" in sql else [])
    rows = recommendations._rows_for_mixes()
    assert rows[0]["pall"] == rows[0]["p30"] == 0
    assert rows[0]["acount"] == 1


def test_all_downloader_routes_are_absent(monkeypatch):
    import re

    monkeypatch.setattr(downloader_bridge, "DOWNLOADER_AVAILABLE", False)
    monkeypatch.setattr(remote_security, "_remote_ok", lambda request: None)
    for app, port in [(server.app, 47661), (server.remote_app, 47662)]:
        client = TestClient(app, base_url=f"http://127.0.0.1:{port}")
        routes = [r for r in app.routes if re.search(r"/(?:af|dl|spotify|tidal|recs|links|remote-sync|artist-discover|missing)(?:/|$)|/similar/remote$|/album/full$", r.path)]
        assert routes
        for route in routes:
            path = re.sub(r"{[^}]+}", "1", route.path)
            for method in route.methods:
                kwargs = {"json": {}} if method in {"POST", "PUT", "PATCH"} else {}
                assert client.request(method, path, **kwargs).status_code == 404, (method, path)
    local = TestClient(server.app, base_url="http://127.0.0.1:47661")
    assert local.put("/api/settings", json={"remote_sync": True}).status_code == 404
    assert client.put("/api/l/settings", json={"remote_sync": False}).status_code == 404
