import sys

import playback
from player_settings import RELEASE_SETTINGS


def test_autodj_appends_at_threshold_on_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    settings = {"autodj_on": True, "autodj_when": 2, "autodj_count": 3}
    playlist = [{"filename": name} for name in ("a", "b", "c", "d")]
    props = {"playlist": playlist, "playlist-pos": 0}
    monkeypatch.setattr(playback.mpv, "props", props)
    monkeypatch.setattr(playback, "ctx", {})
    monkeypatch.setattr(playback.player_state, "settings", lambda: settings)
    monkeypatch.setattr(playback.time, "sleep", lambda _: None)
    commands = []
    monkeypatch.setattr(playback.mpv, "cmd", lambda *args: commands.append(args))

    def recommend(recent, *, n, exclude, **kwargs):
        assert recent == ["a", "b"]
        assert n == 3 and exclude == {"a", "b", "c", "d"}
        return ["x", "y", "z"]

    monkeypatch.setattr(playback.analysis, "continue_queue", recommend)
    assert RELEASE_SETTINGS["autodj_when"](2) == 2
    assert RELEASE_SETTINGS["autodj_when"](30) == 30
    playback._maybe_continue()
    assert not commands
    props["playlist-pos"] = 1
    playback._maybe_continue()
    assert commands == [("loadfile", name, "append") for name in ("x", "y", "z")]


def test_autodj_migrates_the_old_toggle(tmp_path):
    (tmp_path / "settings.json").write_text('{"autocontinue": false}')
    assert playback.store.read_settings(tmp_path, playback.player_state.DEFAULTS)["autodj_on"] is False
