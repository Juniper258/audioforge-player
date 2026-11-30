import json
import os
import socket
import struct
import threading
import time
import warnings

import pytest
from fastapi.testclient import TestClient

import playback
import player_state
import scrobbling
import server


pytestmark = pytest.mark.skipif(bool(os.environ.get("AF_TEST_REAL")), reason="writes settings and Discord ids")


def fds():
    return len(os.listdir("/proc/self/fd"))


def bare_discord():
    d = scrobbling.Discord.__new__(scrobbling.Discord)
    d.rpc = d.cid = d.last = None
    return d


@pytest.fixture
def discord_on(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    player_state.save_settings({"discord": True, "discord_client_id": "111111111111111111"})
    yield tmp_path
    player_state.save_settings({"discord": False, "discord_client_id": ""})


def fake_discord(path, log=None):
    srv = socket.socket(socket.AF_UNIX)
    srv.bind(path)
    srv.listen(8)

    def serve(c):
        with c:
            while True:
                head = c.recv(8, socket.MSG_WAITALL)
                if len(head) < 8:
                    return
                op, n = struct.unpack("<II", head)
                msg = json.loads(c.recv(n, socket.MSG_WAITALL))
                if log is not None:
                    log.append(msg)
                if op == 2:
                    return
                out = json.dumps({"cmd": msg.get("cmd", "DISPATCH"), "evt": "READY" if op == 0 else None,
                                  "nonce": msg.get("nonce"), "data": {}}).encode()
                c.sendall(struct.pack("<II", 1, len(out)) + out)

    def accept():
        while True:
            try:
                c, _ = srv.accept()
            except OSError:
                return
            threading.Thread(target=serve, args=(c,), daemon=True).start()

    threading.Thread(target=accept, daemon=True).start()
    return srv


def test_retrying_while_discord_is_closed_does_not_leak_fds(discord_on):
    d = bare_discord()
    assert d._connect() is False
    before = fds()
    for _ in range(60):
        assert d._connect() is False
    assert fds() - before <= 2


def test_connect_and_close_cycles_do_not_leak_fds(discord_on):
    srv = fake_discord(str(discord_on / "discord-ipc-0"))
    try:
        d = bare_discord()
        assert d._connect() is True
        d._close()
        before = fds()
        for _ in range(30):
            assert d._connect() is True
            d._close()
        assert fds() - before <= 2
    finally:
        srv.close()


def test_close_never_raises_after_discord_vanished(discord_on):
    srv = fake_discord(str(discord_on / "discord-ipc-0"))
    d = bare_discord()
    assert d._connect() is True
    srv.close()
    d.rpc.loop.close()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        d._close()
    assert d.rpc is None
    assert not any("was never awaited" in str(w.message) for w in caught)


def activities(log):
    return [m["args"].get("activity") for m in log if m.get("cmd") == "SET_ACTIVITY"]


def wait_for(cond, secs=5.0):
    end = time.time() + secs
    while time.time() < end and not cond():
        time.sleep(0.05)
    return cond()


def test_web_player_song_shows_and_clears_on_pause(discord_on, monkeypatch):
    log = []
    srv = fake_discord(str(discord_on / "discord-ipc-0"), log)
    (player_state.DATA / "album_covers.json").write_text(json.dumps({"Web Album": "https://example.invalid/c.jpg"}))
    with player_state._db_lock:
        player_state.db.execute("INSERT OR REPLACE INTO tracks(id, path, title, artist, album, duration) "
                          "VALUES(9001, '/x/web.flac', 'Web Song', 'Web Artist', 'Web Album', 200)")
        player_state.db.commit()
    player_state.save_settings({"remote_token": "t" * 16})
    monkeypatch.setattr(scrobbling, "webplay", {})
    web = TestClient(server.remote_app, base_url="http://127.0.0.1:47662")
    try:
        web.post("/api/l/np?k=" + "t" * 16, json={"id": 9001, "playing": True, "pos": 5, "duration": 200})
        assert wait_for(lambda: any(a and a.get("details") == "Web Song" for a in activities(log)))
        shown = [a for a in activities(log) if a][-1]
        assert shown["name"] == "AudioForge (web)" and shown["state"] == "Web Artist"
        web.post("/api/l/np?k=" + "t" * 16, json={"id": 9001, "playing": False, "pos": 6, "duration": 200})
        assert wait_for(lambda: activities(log)[-1] is None)
    finally:
        srv.close()
        player_state.save_settings({"remote_token": ""})


def test_mpv_reads_ahead_and_prefetches_next_track(tmp_path, monkeypatch):
    monkeypatch.setenv("AF_MPV_ARGS", "--ao=null")
    monkeypatch.setattr(player_state, "SOCK", str(tmp_path / "m.sock"))
    m = playback.MPV()
    m.start()
    try:
        got = {p: m.cmd("get_property", p, wait=True)
               for p in ("demuxer-readahead-secs", "prefetch-playlist", "ao")}
    finally:
        m.proc.kill()
        m.proc.wait()
    assert "null" in json.dumps(got["ao"])
    assert got["demuxer-readahead-secs"] >= 30
    assert got["prefetch-playlist"] is True
