import sys

import playback


def test_wasapi_device_and_disconnection(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    props = {"audio-device-list": [{"name": "auto"}, {"name": "wasapi/output", "description": "Speakers"}]}
    settings = {"audio_device": "wasapi/output", "bitperfect": True}
    applied = []
    monkeypatch.setattr(playback.mpv, "props", props)
    monkeypatch.setattr(playback.mpv, "set", lambda *args: applied.append(args))
    monkeypatch.setattr(playback.player_state, "settings", lambda: settings)
    monkeypatch.setattr(playback.player_state, "save_settings", settings.update)
    assert playback.get_audio_devices()["devices"][1]["name"] == "wasapi/output"
    playback.apply_audio_device()
    props["audio-device-list"].pop()
    playback.apply_audio_device()
    assert applied == [("audio-device", "wasapi/output"), ("audio-device", "auto")]
    assert settings == {"audio_device": "auto", "bitperfect": True}
