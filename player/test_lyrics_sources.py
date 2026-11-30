import httpx
import mutagen
import pytest

import downloader_bridge
import library
import lyrics_api
import lyrics_files
import player_state
import preferences
import remote_security
import server


def source(kind, enabled=True, path=None):
    return {"kind": kind, "enabled": enabled} | ({"path": str(path)} if path is not None else {})


@pytest.fixture
def finder(tmp_path, monkeypatch):
    audio = tmp_path / "Song.flac"
    row = {"title": "Song", "artist": "Artist", "album": "Album", "duration": 120,
           "path": str(audio), "isrc": ""}
    saved = {"folders": [str(tmp_path)]}
    monkeypatch.setattr(player_state, "settings", lambda: saved)
    monkeypatch.setattr(player_state, "q", lambda *args: [row])
    monkeypatch.setattr(library, "_track_file", lambda tid: audio)
    monkeypatch.setattr(downloader_bridge, "_af_config", lambda: {})
    return saved


def test_priority_uses_first_result_and_accepts_plain_files(finder, tmp_path, monkeypatch):
    (tmp_path / "Song.txt").write_text("Folder")
    monkeypatch.setattr(mutagen, "File", lambda path: {"lyrics": ["Embedded"]})
    folder = source("folder", path=tmp_path)
    finder["lyrics_sources"] = [source("embedded"), folder]
    assert lyrics_api._lyrics(1) == {"text": "Embedded"}
    finder["lyrics_sources"].reverse()
    assert lyrics_api._lyrics(1) == {"text": "Folder"}


def test_disabled_sources_are_never_queried(finder, tmp_path, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Disabled source queried")

    monkeypatch.setattr(httpx, "get", unexpected)
    monkeypatch.setattr(lyrics_api, "_tidal_lyrics", unexpected, raising=False)
    monkeypatch.setattr(mutagen, "File", unexpected)
    (tmp_path / "Song.lrc").write_text("Disabled folder")
    finder["lyrics_sources"] = [source("lrclib", False), source("tidal", False),
                                source("embedded", False), source("folder", False, tmp_path)]
    assert lyrics_api._lyrics(1) == {"text": ""}


def test_enabled_provider_is_used_in_order(finder, tmp_path, monkeypatch):
    (tmp_path / "Song.lrc").write_text("Folder")
    calls = []

    def get(url, **kwargs):
        calls.append((url, kwargs["params"]["track_name"]))
        return httpx.Response(200, json={"syncedLyrics": "[00:00.00] Online"})

    monkeypatch.setattr(httpx, "get", get)
    finder["lyrics_sources"] = [source("lrclib"), source("folder", path=tmp_path)]
    assert lyrics_api._lyrics(1) == {"text": "[00:00.00] Online"}
    finder["lyrics_sources"].reverse()
    assert lyrics_api._lyrics(1) == {"text": "Folder"}
    assert calls == [("https://lrclib.net/api/get", "Song")]


def test_legacy_folder_is_first(finder, tmp_path, monkeypatch):
    old = tmp_path / "legacy"
    old.mkdir()
    (old / "Song.lrc").write_text("Legacy")
    (tmp_path / "Song.lrc").write_text("Beside audio")
    monkeypatch.setattr(downloader_bridge, "_af_config", lambda: {"lyrics_dir": str(old)})
    assert preferences.get_settings()["lyrics_sources"][0] == source("folder", path=old)
    assert lyrics_api._lyrics(1) == {"text": "Legacy"}


def test_mobile_folder_changes_stay_inside_music_roots(finder, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    music = tmp_path / "music"
    music.mkdir()
    nested = music / "nested"
    nested.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    finder["folders"] = [str(music)]
    monkeypatch.setattr(remote_security, "_remote_ok", lambda request: None)
    monkeypatch.setattr(preferences, "put_settings", lambda patch: finder.update(patch))
    with TestClient(server.remote_app, base_url="http://127.0.0.1:47662") as client:
        endpoint = "/api/l/lyrics-sources"
        assert client.put(endpoint, json={"folders": [str(outside)]}).status_code == 400
        assert client.put(endpoint, json={"folders": [str(music / "missing")]}).status_code == 400
        response = client.put(endpoint, json={"lyrics_sources": [source("folder", path=music)]})
        assert response.status_code == 200
        assert response.json()["lyrics_sources"][0] == source("folder", path=music)
        response = client.put(endpoint, json={"folders": [str(music), str(nested)]})
        assert response.status_code == 200
        assert response.json()["folders"] == [str(music), str(nested)]
        assert client.get(endpoint).json()["folders"] == [str(music), str(nested)]


@pytest.mark.parametrize("available", [False, True])
def test_tidal_lyrics_source_listed_only_with_downloader(finder, monkeypatch, available):
    monkeypatch.setattr(downloader_bridge, "DOWNLOADER_AVAILABLE", available)
    kinds = [row["kind"] for row in lyrics_files._lyrics_sources(finder)]
    assert ("tidal" in kinds) is available
    finder["lyrics_sources"] = [source("tidal"), source("embedded")]
    kinds = [row["kind"] for row in lyrics_files._lyrics_sources(finder)]
    assert ("tidal" in kinds) is available
