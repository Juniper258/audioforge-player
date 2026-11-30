import pytest
from fastapi.testclient import TestClient

import player_settings
import player_state
import preferences
import profile_api
import remote_security
import server


@pytest.fixture
def client(monkeypatch):
    saved = {}
    monkeypatch.setattr(remote_security, "_remote_ok", lambda request: None)
    monkeypatch.setattr(player_state, "settings", lambda: {**player_settings.DEFAULTS, **saved})
    monkeypatch.setattr(preferences, "put_settings", lambda patch: saved.update(patch))
    return TestClient(server.remote_app, base_url="http://127.0.0.1:47662"), saved


def test_get_exposes_only_whitelisted_keys(client):
    c, _ = client
    body = c.get("/api/l/settings").json()
    assert set(body) == set(player_settings.L_SETTINGS) | {"downloader_available", "music_videos_available"}
    assert "listenbrainz_token" not in body and "folders" not in body


def test_put_applies_valid_values(client):
    c, saved = client
    r = c.put("/api/l/settings", json={"crossfade": 4.5, "replaygain": "album", "eq_on": False, "eq_bands_db": [0] * 10})
    assert r.status_code == 200
    assert saved == {"crossfade": 4.5, "replaygain": "album", "eq_on": False, "eq_bands_db": [0.0] * 10}


@pytest.mark.parametrize("patch", [{"crossfade": 99}, {"replaygain": "loud"}, {"eq_on": "yes"}, {"eq_bands_db": [0] * 3}, {"lang": "xx"}])
def test_put_rejects_invalid_values(client, patch):
    c, saved = client
    assert c.put("/api/l/settings", json=patch).status_code == 400
    assert saved == {}


def test_put_ignores_unlisted_keys(client):
    c, saved = client
    c.put("/api/l/settings", json={"folders": ["/"], "listenbrainz_token": "x", "discord": True})
    assert saved == {"discord": True}


def test_audio_rejects_unknown_quality(client):
    c, _ = client
    assert c.get("/api/l/audio/1?small=9").status_code == 400


@pytest.fixture
def profile(monkeypatch, tmp_path):
    saved = {}
    monkeypatch.setattr(remote_security, "_remote_ok", lambda request: None)
    monkeypatch.setattr(player_state, "settings", lambda: {**player_settings.DEFAULTS, **saved})
    monkeypatch.setattr(player_state, "save_settings", lambda patch: saved.update(patch))
    monkeypatch.setattr(profile_api, "PROFILE_DIR", tmp_path)
    monkeypatch.setattr(profile_api, "AVATAR", tmp_path / "avatar.jpg")
    return TestClient(server.remote_app, base_url="http://127.0.0.1:47662"), saved


def png(size=(300, 200)):
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", size, (200, 30, 90)).save(buf, "PNG")
    return buf.getvalue()


def test_profile_roundtrip(profile):
    c, saved = profile
    assert c.get("/api/l/profile").json() == {"name": "", "bio": "", "avatar": False, "v": 0}
    r = c.put("/api/l/profile", json={"name": "  Ana ", "bio": "hola"}).json()
    assert saved == {"user_name": "Ana", "user_bio": "hola"} and r["avatar"] is False
    assert c.put("/api/l/profile", json={"name": "x" * 31}).status_code == 400


def test_avatar_is_cropped_served_with_etag_and_removed(profile):
    import io
    from PIL import Image
    c, _ = profile
    assert c.post("/api/l/profile/avatar", content=png()).json()["avatar"] is True
    r = c.get("/api/l/profile/avatar")
    assert Image.open(io.BytesIO(r.content)).size == (512, 512)
    assert c.get("/api/l/profile/avatar", headers={"if-none-match": r.headers["etag"]}).status_code == 304
    assert c.delete("/api/l/profile/avatar").json()["avatar"] is False
    assert c.get("/api/l/profile/avatar").status_code == 404


def test_avatar_rejects_non_images_and_big_files(profile):
    c, _ = profile
    assert c.post("/api/l/profile/avatar", content=b"not an image").status_code == 400
    assert c.post("/api/l/profile/avatar", content=b"0" * (remote_security.AVATAR_MAX + 1)).status_code == 413
