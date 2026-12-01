import sys

import mpris


def test_mpris_mapping_is_usable_on_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    state = {"track": {"id": 7, "title": "Title", "artist": "Artist", "album": "Album", "cover": "a b"},
             "paused": True, "duration": 2.5, "pos": 1.5, "volume": 70}
    assert mpris.playback_status({}) == "Stopped"
    assert mpris.playback_status(state) == "Paused"
    assert mpris.playback_status(state | {"paused": False}) == "Playing"
    assert mpris.metadata(state, "http://localhost:47661/") == {
        "mpris:trackid": ("o", "/org/mpris/MediaPlayer2/track/7"),
        "mpris:length": ("x", 2500000),
        "xesam:title": ("s", "Title"),
        "xesam:artist": ("as", ["Artist"]),
        "xesam:album": ("s", "Album"),
        "mpris:artUrl": ("s", "http://localhost:47661/cover/a%20b"),
    }
    assert mpris.create_service(None, None, None, None) is None


def test_mpris_seek_uses_current_track_and_microseconds():
    state = {"track": {"id": 7}, "pos": 2, "duration": 10}
    assert mpris.command("Seek", (500000,), state) == ("seek", {"pos": 2.5})
    assert mpris.command("SetPosition", ("/org/mpris/MediaPlayer2/track/8", 500000), state) is None
    assert mpris.command("SetPosition", ("/org/mpris/MediaPlayer2/track/7", 500000), state) == ("seek", {"pos": 0.5})
