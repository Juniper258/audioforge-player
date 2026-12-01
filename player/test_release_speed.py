import sys

import pytest

import playback
import preferences


def test_speed_on_windows(monkeypatch):
    applied = []
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(playback.mpv, "set", lambda *args: applied.append(args))
    monkeypatch.setattr(playback.player_state, "save_settings", lambda patch: patch)
    assert playback.control("speed", {"value": 1.25})["speed"] == 1.25
    assert applied == [("speed", 1.25)]
    with pytest.raises(preferences.HTTPException):
        playback.control("speed", {"value": 1.23})
    with pytest.raises(preferences.HTTPException):
        preferences.put_settings({"speed": 3})
