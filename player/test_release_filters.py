import sys

from player_settings import audio_filter, eq_filter


def test_filters_preserve_equalizer_and_bypass_bitperfect_on_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    settings = {"eq_on": True, "eq_preamp_db": -2}
    assert audio_filter(settings) == eq_filter(settings) == "lavfi=[volume=-2dB]"
    settings |= {"dynamic_normalization": True, "mono": True, "balance": -0.5}
    assert audio_filter(settings) == (
        "lavfi=[volume=-2dB,dynaudnorm=f=100:g=5,aformat=channel_layouts=mono,"
        "aformat=channel_layouts=stereo,stereotools=balance_out=-0.5]"
    )
    assert audio_filter(settings | {"bitperfect": True}) == ""
    assert audio_filter({"mono": True}) == "lavfi=[aformat=channel_layouts=mono]"
    assert audio_filter({"balance": 0}) == ""
    assert audio_filter({"balance": 0.5, "balance_on": False}) == ""
