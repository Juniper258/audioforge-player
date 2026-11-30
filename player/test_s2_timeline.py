import asyncio
import shutil
import subprocess
import time
from array import array
from types import SimpleNamespace

import pytest
import uvloop
from fastapi import HTTPException
from starlette.requests import Request

import library
import phone_stream
import playback
import player_state
import remote_security


def request(token):
    return Request({"type": "http", "headers": [], "query_string": f"c={token}".encode()})


def test_state_timeline_and_reported_clock(monkeypatch):
    now = [100.0]
    c = dict(id=7, tl=[(0, 0, 4), (10, 1, 0), (20, 0, 0)],
             t0=60, pt=None, pcm=22 * phone_stream.S2_PCM, dead=False)
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    monkeypatch.setattr(phone_stream, "_s2", dict(conn=c, ids=[], idx=0, at=0))
    monkeypatch.setattr(remote_security, "_remote_ok", lambda request: None)

    state = phone_stream.l_s2_state(None, 16)
    assert state["conn"] == 7
    assert state["tl"] == [(10, 1, 0), (20, 0, 0)]
    assert (state["index"], state["pos"]) == (1, 6)
    now[0] += 1
    assert phone_stream._s2_heard(c) == (1, 7)
    now[0] += 30
    assert phone_stream._s2_heard(c) == (1, 9)
    phone_stream.l_s2_state(None, 16)
    assert c["last_t_at"] == now[0]
    now[0] += 1
    assert phone_stream._s2_heard(c) == (1, 6)
    phone_stream.l_s2_cmd(None, {"cmd": "pause", "t": 17})
    now[0] += 30
    assert phone_stream._s2_heard(c) == (1, 7)
    phone_stream.l_s2_cmd(None, {"cmd": "play"})
    assert phone_stream._s2_heard(c) == (1, 7)
    assert phone_stream._s2_heard(c, 100) == (0, 2)


def test_feeder_switch_and_duplicate_connection(monkeypatch, tmp_path):
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg is required")
    tracks = {}
    for track, freq, duration in [(1, 440, 20), (3, 880, 10)]:
        path = tracks[track] = tmp_path / f"{track}.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        f"sine=frequency={freq}:duration={duration}", str(path)], check=True)
    monkeypatch.setattr(library, "_track_file", tracks.__getitem__)
    monkeypatch.setattr(remote_security, "_remote_ok", lambda request: None)
    monkeypatch.setattr(phone_stream, "_s2", dict(conn=None, ids=[1, 2, 3], idx=0, at=0, fresh=True))
    monkeypatch.setattr(phone_stream, "S2_LEAD", 60)

    async def capture():
        opening = asyncio.Event()
        release = asyncio.Event()
        spawn = asyncio.create_subprocess_exec

        async def delayed_spawn(*args, **kwargs):
            if not opening.is_set():
                opening.set()
                await release.wait()
            return await spawn(*args, **kwargs)

        monkeypatch.setattr(asyncio, "create_subprocess_exec", delayed_spawn)
        pending = asyncio.create_task(phone_stream.l_stream2(request("first")))
        try:
            await asyncio.wait_for(opening.wait(), timeout=5)
            stream = await asyncio.wait_for(phone_stream.l_stream2(request("first"), i=2), timeout=5)
        finally:
            release.set()
        with pytest.raises(HTTPException) as exc:
            await asyncio.wait_for(pending, timeout=5)
        assert exc.value.status_code == 409
        monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
        c = phone_stream._s2["conn"]
        assert c["start"] == 0 and not c["dead"]
        async with asyncio.timeout(15):
            mp3 = b"".join([chunk async for chunk in stream.body_iterator])
        assert c["tl"] == [(0, 0, 0), (20, 2, 0)]
        assert c["feed_end"] == "queue exhausted"
        assert c["eof"] and c["tok"] == "first"
        return mp3, c["tl"][1][0]

    mp3, start = uvloop.run(capture())
    pcm = subprocess.run(["ffmpeg", "-v", "error", "-f", "mp3", "-i", "-", "-f",
                          "s16le", "-ac", "1", "-"], input=mp3, capture_output=True, check=True)
    samples = array("h", pcm.stdout)
    base = int(start * 44100)
    crossings = [i for i in range(base - 4410, base + 4410) if samples[i - 1] <= 0 < samples[i]]
    switch = next(x for x, y in zip(crossings, crossings[1:]) if y - x < 75)
    offset_ms = 1000 * (switch - base) / 44100
    print(f"MP3 switch={1000 * switch / 44100:.2f} ms, PCM start={1000 * start:.2f} ms, offset={offset_ms:+.2f} ms")
    assert abs(offset_ms) <= 50


def test_pc_snapshot_waits_for_audio_clock():
    mpv = playback.MPV()
    mpv.playing = (1, "previous", 18.0)
    mpv.props.update(playlist=[dict(id=1, filename="previous"), dict(id=2, filename="next")],
                     path="next", pause=False, **{"playlist-pos": 1})
    mpv._loading, mpv._loaded, mpv._restarted, mpv._gapless = 2, True, True, True
    mpv._update_playing()
    assert mpv.playing == (1, "previous", 18.0)
    mpv.props["pause"] = True
    mpv._update_playing()
    assert mpv.playing == (1, "previous", 18.0)
    mpv.props["pause"] = False
    mpv._position = 0.06
    mpv._update_playing()
    assert mpv.playing == (2, "next", 0.06)


@pytest.mark.parametrize("buffered", [False, True])
def test_queue_edit_invalidates_removed_decoder(monkeypatch, buffered):
    c = dict(tl=[(0, 0, 2)] + ([(10, 1, 0)] if buffered else []), i=1,
             t0=0, pt=None, pcm=(12 if buffered else 10) * phone_stream.S2_PCM, dead=False)
    monkeypatch.setattr(phone_stream, "_s2", dict(conn=c, ids=[11, 22, 33], idx=0, at=2))
    monkeypatch.setattr(remote_security, "_remote_ok", lambda request: None)

    edit = {"ids": [11, 33], "keep": 1, "index": 0, "t": 6}
    result = phone_stream.l_s2_queue(None, edit)
    assert result["reconnect"] and c["dead"]
    assert phone_stream._s2_heard(c, 11) == (0, 8)
    assert phone_stream.l_s2_queue(None, edit)["pos"] == 8


def test_queue_edit_preserves_buffered_track_order(monkeypatch):
    c = dict(tl=[(0, 1, 0), (10, 2, 0)], i=2, t0=0, pt=None, pcm=12 * phone_stream.S2_PCM, dead=False)
    monkeypatch.setattr(phone_stream, "_s2", dict(conn=c, ids=[11, 22, 33, 44], idx=1, at=0))
    monkeypatch.setattr(remote_security, "_remote_ok", lambda request: None)

    result = phone_stream.l_s2_queue(None, {"ids": [22, 33, 44], "keep": 1, "index": 0, "t": 6})
    assert result["ok"] and not c["dead"]
    assert c["tl"] == [(0, 0, 0), (10, 1, 0)]
    assert c["i"] + 1 == 2
    assert phone_stream._s2_heard(c, 11) == (1, 1)


def test_disconnect_before_stream_body_reaps_encoder(monkeypatch):
    monkeypatch.setattr(phone_stream, "_s2", dict(conn=None, ids=[1], idx=0, at=0, fresh=True))
    monkeypatch.setattr(remote_security, "_remote_ok", lambda request: None)

    async def check():
        reaped = asyncio.Event()

        class Encoder:
            returncode = None

            def kill(self):
                self.returncode = -9

            async def wait(self):
                reaped.set()
                return self.returncode

        async def read():
            return b""

        async def spawn(*args, **kwargs):
            return enc

        async def disconnect():
            return {"type": "http.disconnect"}

        async def send(message):
            assert message["type"] == "http.response.start"
            await asyncio.Future()

        enc = Encoder()
        enc.stdout = SimpleNamespace(read=read)
        monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
        response = await phone_stream.l_stream2(request("early"))
        await response({"type": "http"}, disconnect, send)
        await asyncio.wait_for(reaped.wait(), 1)
        assert enc.returncode == -9
        assert phone_stream._s2["conn"]["dead"]

    asyncio.run(check())



def test_mpv_replacement_clears_old_entry(monkeypatch, tmp_path):
    mpv = playback.MPV()
    mpv.proc = SimpleNamespace(poll=lambda: 1)
    mpv.playing = (1, "previous", 18.0)
    mpv._loading, mpv._loaded, mpv._restarted, mpv._gapless, mpv._position = 1, True, True, True, 18.0
    mpv.props["playlist"] = [dict(id=1, filename="previous")]
    monkeypatch.setattr(player_state, "SOCK", str(tmp_path / "mpv.sock"))

    def spawn(*args, **kwargs):
        assert mpv.playing == (None, None, 0.0)
        assert mpv._loading is None
        assert not mpv._loaded and not mpv._restarted and not mpv._gapless
        assert mpv._position == 0.0
        assert not mpv.props
        raise FileNotFoundError("mpv")

    monkeypatch.setattr(subprocess, "Popen", spawn)
    with pytest.raises(FileNotFoundError, match="mpv"):
        mpv.start()
    mpv.props["playlist"] = [dict(id=1, filename="replacement")]
    mpv._loading, mpv._loaded, mpv._restarted = 1, True, True
    mpv._update_playing()
    assert mpv.playing == (1, "replacement", 0.0)
