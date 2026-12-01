import subprocess
import sys
from array import array

import pytest
from fastapi import HTTPException

import analyze_worker
import waveform_api


def test_waveform_ffmpeg_and_cache_on_windows(tmp_path, monkeypatch):
    music = tmp_path / "track.flac"
    music.write_bytes(b"audio")
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(waveform_api.player_state, "CACHE", tmp_path)
    monkeypatch.setattr(waveform_api.player_state, "settings", lambda: {"waveform": True})
    monkeypatch.setattr(waveform_api.player_state, "q", lambda *args: [{"path": str(music)}])
    monkeypatch.setattr(waveform_api.disk_runtime, "_physical_path", lambda p: p)
    calls = []

    def decode(args, **kwargs):
        assert args[0] == "ffmpeg" and args[args.index("-i") + 1] == str(music)
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, array("h", [-32768, 0] * 300).tobytes())

    monkeypatch.setattr(analyze_worker.subprocess, "run", decode)
    assert waveform_api.get_waveform(7).body == b"\xff" * 300
    assert waveform_api.get_waveform(7).body == b"\xff" * 300
    assert len(calls) == 1
    music.write_bytes(b"new audio")
    assert waveform_api.get_waveform(7).body == b"\xff" * 300
    assert len(calls) == 2


def test_waveform_off_never_starts_decoder(monkeypatch):
    monkeypatch.setattr(waveform_api.player_state, "settings", lambda: {"waveform": False})
    with pytest.raises(HTTPException) as error:
        waveform_api.get_waveform(7)
    assert error.value.status_code == 404
