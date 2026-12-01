import sys

import pytest

import player_settings


def test_shortcut_validation_on_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    validate = player_settings.RELEASE_SETTINGS["shortcuts"]
    assert validate({})["next"] == "Ctrl+ArrowRight"
    assert validate({"next": "Alt+KeyN", "volume_up": "NumpadAdd"})["volume_up"] == "NumpadAdd"
    assert validate({"play": None})["play"] is None
    for invalid in ({"next": "Space"}, {"next": "Ctrl+KeyF"}, {"next": "Escape"},
                    {"next": "Shift+Ctrl+KeyN"}, {"x": "KeyX"}, {"next": []}):
        with pytest.raises(ValueError):
            validate(invalid)
