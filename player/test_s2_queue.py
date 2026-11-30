import phone_stream
import playback
import player_state
import remote
import remote_security


def post(ids, index):
    remote_security._remote_ok = lambda request: None
    phone_stream.l_s2_queue(None, {"ids": ids, "index": index, "at": 0})
    return phone_stream._s2


def test_index_past_5000_is_kept():
    s = post(list(range(1, 7601)), 6500)
    assert s["idx"] == 6500 and len(s["ids"]) == 7600


def test_whole_playlist_is_kept():
    s = post(list(range(1, 9001)), 0)
    assert len(s["ids"]) == 9000


def test_pc_play_keeps_long_queue(monkeypatch):
    monkeypatch.setattr(remote_security, "_remote_ok", lambda request: None)
    seen = {}
    monkeypatch.setattr(player_state, "q", lambda sql, args=(): [{"id": i, "path": f"/p/{i}"} for i in args])
    monkeypatch.setattr(playback, "play_context", lambda paths, *a, **k: seen.update(n=len(paths)))
    remote.l_pc_play(None, {"ids": list(range(1, 7001))})
    assert seen["n"] == 7000
