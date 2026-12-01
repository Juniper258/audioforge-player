from collections import OrderedDict

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import downloader_bridge
import library
import lyrics_api
import lyrics_files
import maintenance
import playback
import player_settings
import player_state
import remote_security
import scrobbling
import server
import store


@pytest.mark.parametrize("headers", [
    {"host": "invalid.example"},
    {"origin": "http://invalid.example"},
    {"sec-fetch-site": "cross-site"},
])
def test_local_api_rejects_untrusted_request_metadata(headers):
    client = TestClient(server.app, base_url="http://127.0.0.1:47661")
    assert client.get("/api/settings", headers=headers).status_code == 403


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost"])
def test_local_api_accepts_its_own_origin(host):
    origin = f"http://{host}:47661"
    client = TestClient(server.app, base_url=origin)
    assert client.get("/api/settings", headers={"origin": origin}).status_code == 200


def test_remote_auth_accepts_unicode_input_as_invalid(monkeypatch):
    monkeypatch.setattr(player_state, "settings", lambda: {"remote_token": "example"})
    client = TestClient(server.remote_app, base_url="http://127.0.0.1:47662")
    assert client.get("/listen", params={"k": "ñ"}).status_code == 403


def test_remote_https_cookie_flags(monkeypatch):
    monkeypatch.setattr(player_state, "settings", lambda: {"remote_token": "example"})
    client = TestClient(server.remote_app, base_url="https://127.0.0.1:47662")
    response = client.get("/listen", params={"k": "example"})
    assert response.status_code == 200
    flags = response.headers["set-cookie"].lower()
    assert all(flag in flags for flag in ("secure", "httponly", "samesite=strict"))


def test_track_file_rejects_symlink_outside_library(monkeypatch, tmp_path):
    root = tmp_path / "music"
    root.mkdir()
    outside = tmp_path / "outside.wav"
    outside.touch()
    link = root / "track.wav"
    link.symlink_to(outside)
    monkeypatch.setattr(player_state, "settings", lambda: {"folders": [str(root)]})
    monkeypatch.setattr(player_state, "q", lambda *args: [{"path": str(link)}])
    with pytest.raises(HTTPException) as error:
        library._track_file(1)
    assert error.value.status_code == 404


def test_remote_rejects_unconfigured_hostname(monkeypatch):
    monkeypatch.setattr(player_state, "settings", lambda: {"remote_token": "example"})
    client = TestClient(server.remote_app, base_url="http://127.0.0.1:47662")
    assert client.get("/listen", headers={"host": "invalid.example"}, params={"k": "example"}).status_code == 403


def test_remote_limits_request_body(monkeypatch):
    monkeypatch.setattr(remote_security, "REMOTE_BODY_LIMIT", 16, raising=False)
    client = TestClient(server.remote_app, base_url="http://127.0.0.1:47662")
    assert client.post("/api/l/share", content=b"x" * 17).status_code == 413


def test_settings_http_response_omits_secrets(monkeypatch):
    stored = player_settings.DEFAULTS | dict.fromkeys(store.SECRET_KEYS, "sample-value")
    monkeypatch.setattr(player_state, "settings", lambda: stored.copy())
    monkeypatch.setattr(player_state, "save_settings", lambda body: stored.copy())
    monkeypatch.setattr(playback.discord, "poke", lambda: None)
    client = TestClient(server.app, base_url="http://127.0.0.1:47661")
    for response in [client.get("/api/settings"), client.put("/api/settings", json={"lang": "en"})]:
        assert response.status_code == 200
        assert "sample-value" not in response.text


def test_remote_limits_invalid_keys_without_blocking_valid_key(monkeypatch):
    monkeypatch.setattr(player_state, "settings", lambda: {"remote_token": "example"})
    client = TestClient(server.remote_app, base_url="http://127.0.0.1:47662", client=("127.0.0.7", 50000))
    for _ in range(12):
        assert client.get("/listen").status_code == 403
    assert client.get("/listen").status_code == 429
    assert client.get("/listen", params={"k": "example"}).status_code == 200


def test_lyrics_does_not_read_symlink_outside_library(monkeypatch, tmp_path):
    library = tmp_path / "library"
    library.mkdir()
    audio = library / "track.wav"
    audio.touch()
    outside = tmp_path / "private.txt"
    outside.write_text("private")
    sidecar = audio.with_suffix(".lrc")
    sidecar.symlink_to(outside)
    monkeypatch.setattr(player_state, "q", lambda *args: [{"path": str(audio), "album": ""}])
    monkeypatch.setattr(player_state, "settings", lambda: {"folders": [str(library)]})
    monkeypatch.setattr(downloader_bridge, "_af_config", dict)
    assert lyrics_api._lyrics(1) == {"text": ""}


def test_lastfm_connect_can_reuse_stored_credentials(monkeypatch):
    saved = {"lastfm_key": "sample-key", "lastfm_secret": "sample-secret"}
    monkeypatch.setattr(player_state, "settings", saved.copy)
    monkeypatch.setattr(player_state, "save_settings", saved.update)
    monkeypatch.setattr(scrobbling, "_lastfm", lambda *args: {"token": "test-token"})
    assert scrobbling.lastfm_connect({})["url"].startswith("https://www.last.fm/api/auth/")
    assert saved["lastfm_token"] == "test-token"


def test_cover_does_not_serve_symlink_outside_cache(monkeypatch, tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    outside = tmp_path / "private.jpg"
    outside.touch()
    key = "a" * 16
    (cache / f"{key}.jpg").symlink_to(outside)
    monkeypatch.setattr(player_state, "COVERS", cache)
    with pytest.raises(HTTPException) as error:
        library.cover(key, s=4)
    assert error.value.status_code == 404


def test_pickdir_rejects_non_absolute_start():
    with pytest.raises(HTTPException) as error:
        maintenance.pickdir({"start": "relative"})
    assert error.value.status_code == 400


def test_sweep_does_not_move_lyrics_through_an_outside_link(tmp_path):
    root = tmp_path / "music"
    root.mkdir()
    outside = tmp_path / "private"
    outside.mkdir()
    (root / lyrics_files.LYRICS_DIR).symlink_to(outside, target_is_directory=True)
    sidecar = root / "track.lrc"
    sidecar.write_text("line")
    assert lyrics_files.sweep_lyrics(root) == 0
    assert sidecar.is_file()
    assert not (outside / sidecar.name).exists()


def test_export_does_not_copy_tracks_outside_library(monkeypatch, tmp_path):
    root = tmp_path / "music"
    root.mkdir()
    dest = tmp_path / "export"
    dest.mkdir()
    private = tmp_path / "private.wav"
    private.touch()
    monkeypatch.setattr(player_state, "settings", lambda: {"folders": [str(root)]})
    monkeypatch.setattr(maintenance, "export_state", {})
    maintenance._export([{"path": str(private)}], dest, "original", "playlist")
    assert not (dest / private.name).exists()


def test_stream_queue_rejects_invalid_index(monkeypatch):
    monkeypatch.setattr(remote_security, "_remote_ok", lambda request: None)
    client = TestClient(server.remote_app, base_url="http://127.0.0.1:47662")
    assert client.post("/api/l/s2/queue", json={"ids": [1], "index": "invalid"}).status_code == 400


def test_stream_rejects_nonfinite_seek(monkeypatch):
    monkeypatch.setattr(remote_security, "_remote_ok", lambda request: None)
    client = TestClient(server.remote_app, base_url="http://127.0.0.1:47662")
    assert client.get("/api/l/stream2?at=inf").status_code == 400


@pytest.mark.parametrize("host", ["raspi:47662", "raspi.local:47662", "raspi.tail1234.ts.net:47662", "100.101.102.103:47662"])
def test_remote_accepts_tailnet_and_lan_names(monkeypatch, host):
    monkeypatch.setattr(player_state, "settings", lambda: {"remote_token": "example"})
    client = TestClient(server.remote_app, base_url="http://127.0.0.1:47662")
    assert client.get("/listen", headers={"host": host}, params={"k": "example"}).status_code != 403


@pytest.mark.parametrize("host", ["evil.example:47662", "raspi.ts.net.evil.example:47662", "raspi:8080"])
def test_remote_rejects_public_names_and_other_ports(monkeypatch, host):
    monkeypatch.setattr(player_state, "settings", lambda: {"remote_token": "example"})
    client = TestClient(server.remote_app, base_url="http://127.0.0.1:47662")
    assert client.get("/listen", headers={"host": host}, params={"k": "example"}).status_code == 403


def test_authenticated_cover_requests_allow_fast_scrolling(monkeypatch):
    monkeypatch.setattr(player_state, "settings", lambda: {"remote_token": "example"})
    monkeypatch.setattr(remote_security, "_remote_limits", OrderedDict())
    client = TestClient(server.remote_app, base_url="http://127.0.0.1:47662")
    client.cookies.set("afk", remote_security._remote_cookie("example"))
    for index in range(300):
        response = client.get(f"/cover/missing-{index}")
        assert response.status_code == 404
