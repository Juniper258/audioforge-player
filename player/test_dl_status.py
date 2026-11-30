import time
import types

import httpx

import downloader_bridge
import library
import player_state
import recommendations
import remote
import remote_security


SPID = "4uLU6hMCjMI75M1A2tKUQC"
SHOWN = {"leyendo", "buscando", "descargando", "etiquetando", "error", "no está en Tidal", "cover (buscar original)"}
DONE = {"listo", "listo (YouTube)", "listo (web)"}


def summary(jid, items, done):
    counts = {}
    for it in items:
        counts[it["status"]] = counts.get(it["status"], 0) + 1
    shown = [it for it in items if it["status"] in SHOWN] + [it for it in items if it["status"] in DONE][-25:]
    return {"id": jid, "name": "x", "done": done, "total": len(items), "counts": counts, "items": shown}


class FakeAF:
    def __init__(self, steps):
        self.steps = steps
        self.n = 0

    def post(self, url, **kw):
        return types.SimpleNamespace(status_code=200, json=lambda: {"id": 7})

    def get(self, url, **kw):
        if url.endswith("/api/jobs/7/full"):
            items, done = self.steps[-1]
            return types.SimpleNamespace(json=lambda: {"id": 7, "done": done, "items": items})
        items, done = self.steps[min(self.n, len(self.steps) - 1)]
        self.n += 1
        return types.SimpleNamespace(json=lambda: [summary(7, items, done)])


def run_rec(monkeypatch, steps):
    seen = []
    fake = FakeAF(steps)
    monkeypatch.setattr(httpx, "post", fake.post)
    monkeypatch.setattr(httpx, "get", fake.get)
    monkeypatch.setattr(downloader_bridge, "_af_up", lambda: True)
    monkeypatch.setattr(recommendations, "_rec_source", lambda kind, dzid: {"name": "x", "tracks": [{"id": SPID}]})
    monkeypatch.setattr(library, "scan", lambda *a, **k: None)
    monkeypatch.setattr(time, "sleep", lambda s: seen.append(dict(recommendations.rec_jobs["track:1"])))
    recommendations.rec_jobs["track:1"] = {"key": "track:1", "state": "", "done": 0, "total": 0, "title": "", "ids": [], "error": ""}
    recommendations._rec_run("track:1", "track", 1)
    return recommendations.rec_jobs.pop("track:1"), seen


def test_rec_already_owned_track_ends_done_not_not_found(monkeypatch):
    with player_state._db_lock:
        player_state.db.execute("INSERT INTO tracks(path, title, spotify) VALUES('/m/owned.flac', 'Owned', ?)", (SPID,))
        player_state.db.commit()
    tid = player_state.q("SELECT id FROM tracks WHERE spotify=?", (SPID,))[0]["id"]
    try:
        j, _ = run_rec(monkeypatch, [([{"spotify": {"id": SPID}, "status": "ya estaba", "path": None}], True)])
    finally:
        with player_state._db_lock:
            player_state.db.execute("DELETE FROM tracks WHERE id=?", (tid,))
            player_state.db.commit()
    assert j["state"] == "done" and j["ids"] == [tid]


def test_rec_progress_does_not_count_items_still_being_read(monkeypatch):
    reading = [{"spotify": {"id": SPID}, "status": "leyendo", "path": None}] * 3
    _, seen = run_rec(monkeypatch, [(reading, False), ([{"spotify": {"id": SPID}, "status": "error", "path": None}] * 3, True)])
    polled = [s["done"] for s in seen if s["state"] == "downloading"]
    assert len(polled) == 2 and polled[1] == 0


def test_phone_queue_counts_listo_web_as_done(monkeypatch):
    monkeypatch.setattr(downloader_bridge, "DOWNLOADER_AVAILABLE", True)
    items = [{"spotify": {"title": "a"}, "status": "listo (web)", "path": "/m/a.flac"},
             {"spotify": {"title": "b"}, "status": "listo", "path": "/m/b.flac"}]
    monkeypatch.setattr(remote_security, "_remote_ok", lambda r: None)
    monkeypatch.setattr(httpx, "get", lambda url, **kw: types.SimpleNamespace(json=lambda: [summary(9, items, False)]))
    out = remote.l_dl_jobs(None)[0]
    assert out["ok"] == 2 and out["now"] == []
