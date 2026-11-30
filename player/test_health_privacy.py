import re
import secrets
import stat
import subprocess

import pytest
from fastapi.testclient import TestClient

import artist_metadata
import downloader_bridge
import lifecycle
import playback
import player_health
import player_settings
import player_state
import profile_api
import remote
import remote_host
import remote_security
import server
import store


PUBLIC = {"/icon.svg", "/apple-touch-icon.png", "/i18n.js", "/searchcmd.js", "/music-video.js", "/music-video.css"}


def test_remote_routes_require_key(monkeypatch):
    monkeypatch.setattr(player_state, "settings", lambda: player_settings.DEFAULTS | {"remote_token": "fixture"})
    monkeypatch.setattr(remote_security, "_remote_limit", lambda *args: None)
    web = TestClient(server.remote_app, base_url="http://127.0.0.1:47662")
    for route in server.remote_app.routes:
        if route.path in PUBLIC:
            continue
        path = re.sub(r"{[^}]+}", "1", route.path)
        for method in route.methods:
            assert web.request(method, path).status_code == 403, (method, path)


def test_remote_gets_omit_secrets(monkeypatch, tmp_path):
    sentinels = {key: "secret-fixture-" + key for key in store.SECRET_KEYS}
    monkeypatch.setattr(player_state, "settings", lambda: player_settings.DEFAULTS | sentinels)
    monkeypatch.setattr(remote_security, "_remote_limit", lambda *args: None)
    monkeypatch.setattr(player_state, "DATA", tmp_path)
    monkeypatch.setattr(remote, "_shares_load", lambda: {"1": {"kind": "song", "id": 1}})
    monkeypatch.setattr(downloader_bridge, "_require_downloader", lambda: None)
    monkeypatch.setattr(downloader_bridge, "_af_up", lambda: False)
    web = TestClient(server.remote_app, base_url="http://127.0.0.1:47662", raise_server_exceptions=True)
    for route in server.remote_app.routes:
        if "GET" not in route.methods:
            continue
        path = re.sub(r"{[^}]+}", "1", route.path)
        response = web.get(path, params={"k": sentinels["remote_token"]}, follow_redirects=False)
        assert all(value not in response.text and value not in response.headers.get("location", "")
                   and value not in response.headers.get("set-cookie", "")
                   for value in sentinels.values()), path


def test_docs_disabled_and_remote_default(monkeypatch, tmp_path):
    monkeypatch.setattr(player_state, "DATA", tmp_path)
    monkeypatch.setattr(remote_host, "remote_start", lambda: (_ for _ in ()).throw(AssertionError("remote started")))
    assert player_settings.DEFAULTS["remote_on"] is False
    remote_host._remote_boot()
    for app, port in [(server.app, 47661), (server.remote_app, 47662)]:
        web = TestClient(app, base_url=f"http://127.0.0.1:{port}")
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert web.get(path).status_code == 404


def test_fresh_private_files_and_new_token(monkeypatch, tmp_path):
    data = tmp_path / "fresh"
    monkeypatch.setattr(player_state, "DATA", data)
    store.ensure_data_dir(data)
    remote_host.remote_newkey()
    assert stat.S_IMODE(data.stat().st_mode) == 0o700
    assert stat.S_IMODE((data / "secrets.json").stat().st_mode) == 0o600
    assert stat.S_IMODE((data / "settings.json").stat().st_mode) == 0o600
    token = player_state.settings()["remote_token"]
    assert len(token) == len(secrets.token_urlsafe(24))


def test_artist_photo_migration_preserves_existing_libraries(monkeypatch, tmp_path):
    monkeypatch.setattr(player_state, "DATA", tmp_path)
    assert player_state.settings()["online_artist_photos"] is False
    lifecycle._preserve_online_settings()
    assert player_state.settings()["online_artist_photos"] is False
    player_state.save_settings({"folders": ["/existing-library"]})
    saved = store.read_settings(tmp_path, {})
    saved.pop("online_artist_photos")
    store.write_settings(tmp_path, saved)
    lifecycle._preserve_online_settings()
    assert player_state.settings()["online_artist_photos"] is True
    player_state.save_settings({"online_artist_photos": False})
    lifecycle._preserve_online_settings()
    assert player_state.settings()["online_artist_photos"] is False


def test_remote_assets_reject_outside_files(monkeypatch, tmp_path):
    library = tmp_path / "music"
    library.mkdir()
    outside = tmp_path / "private.wav"
    outside.write_bytes(b"private")
    path = library / "song.wav"
    path.symlink_to(outside)
    avatar = library / "avatar.jpg"
    avatar.symlink_to(outside)
    monkeypatch.setattr(profile_api, "PROFILE_DIR", library)
    monkeypatch.setattr(profile_api, "AVATAR", avatar)
    monkeypatch.setattr(player_state, "settings", lambda: player_settings.DEFAULTS | {"remote_token": "fixture", "folders": [str(library)]})
    monkeypatch.setattr(player_state, "q", lambda *args: [{"path": str(path), "album": ""}])
    web = TestClient(server.remote_app, base_url="http://127.0.0.1:47662")
    for url in ("/api/l/audio/1", "/api/l/profile/avatar", "/cover/invalid", "/s/invalid"):
        assert web.get(url, params={"k": "fixture"}).status_code == 404
    assert web.get("/api/l/lyrics/1", params={"k": "fixture"}).status_code == 404
    assert web.post("/api/l/s2/queue?k=fixture", json={"ids": ["invalid"]}).status_code == 400


def test_online_artist_lookup_requires_setting(monkeypatch):
    monkeypatch.setattr(player_state, "settings", lambda: player_settings.DEFAULTS.copy())
    monkeypatch.setattr(player_state, "q", lambda *args: [])
    monkeypatch.setattr(artist_metadata, "_artist_lookup", lambda *args: (_ for _ in ()).throw(AssertionError("online lookup")))
    assert artist_metadata.artist_info("Test Artist") == {}


def test_mpv_start_failure_requests_health_check(monkeypatch):
    failures = []
    monkeypatch.setattr(player_health, "_health_check", lambda **kwargs: failures.append(kwargs))

    def unavailable(*args, **kwargs):
        raise FileNotFoundError("mpv")

    monkeypatch.setattr(subprocess, "Popen", unavailable)
    with pytest.raises(FileNotFoundError):
        playback.MPV().start()
    assert failures == [{"failure": "audio"}]
