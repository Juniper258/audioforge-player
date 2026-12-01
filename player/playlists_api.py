import json
import os
import threading
import time

from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

import artist_names
import blocked_artists
import covers
import downloader_bridge
import library
import m3u
import player_state
import remote_security
from applications import app, remote_app


mobile_router = APIRouter(dependency_overrides_provider=remote_app)
router = APIRouter(dependency_overrides_provider=app)


SPOTIFY_ALBUMS = player_state.DATA / "spotify_saved_albums.json"


@router.get("/api/fav-albums")
def fav_albums():
    fa = player_state.settings()["fav_albums"]
    if fa is None:
        try:
            fa = [{"name": a["name"], "artist": a["artists"][0]} for a in json.loads(SPOTIFY_ALBUMS.read_text())]
        except (OSError, ValueError, KeyError, IndexError):
            fa = []
        player_state.save_settings({"fav_albums": fa})
    return fa


@router.post("/api/fav-albums")
def set_fav_album(body: dict):
    """{name, artist, fav: bool}"""
    fa = [a for a in fav_albums() if not (artist_names._nrm(a["name"]) == artist_names._nrm(body["name"]) and artist_names._nrm(a["artist"]) == artist_names._nrm(body["artist"]))]
    if body.get("fav", True):
        fa.insert(0, {"name": body["name"], "artist": body["artist"]})
    player_state.save_settings({"fav_albums": fa})
    return fa


def playlist_counts() -> dict:
    """Songs that actually play in each playlist: without those no longer in the library or from blocked artists."""
    bl = blocked_artists.blocked_names()
    n: dict = {}
    for r in player_state.q("SELECT i.pid, t.artist, t.albumartist FROM playlist_items i JOIN tracks t ON t.path=i.path"):
        if not blocked_artists.is_blocked(r, bl):
            n[r["pid"]] = n.get(r["pid"], 0) + 1
    return n


@router.get("/api/playlists")
def playlists():
    rows = player_state.q("SELECT id, name, cover, created, descr FROM playlists ORDER BY lower(name)")
    n = playlist_counts()
    for r in rows:
        r["n"] = n.get(r["id"], 0)
        if r["cover"]:
            continue
        c = player_state.q("""SELECT t.cover FROM playlist_items i JOIN tracks t ON t.path=i.path
                 WHERE i.pid=? AND t.cover!='' ORDER BY i.pos LIMIT 1""", (r["id"],))
        r["cover"] = c[0]["cover"] if c else ""
    return rows


@router.post("/api/playlists")
def new_playlist(body: dict):
    name = (body.get("name") or "").strip() or player_state.tr("New playlist")
    with player_state._db_lock, player_state.db:
        cur = player_state.db.execute("INSERT INTO playlists(name, created) VALUES(?,?)", (name, time.time()))
    return {"id": cur.lastrowid, "name": name}


@router.post("/api/playlists/import")
def import_m3u(body: dict):
    source = body.get("text")
    filename = body.get("name")
    path = body.get("path", "")
    if not isinstance(source, str) or not isinstance(filename, str) or not isinstance(path, str):
        raise HTTPException(400)
    name, ext = os.path.splitext(filename.replace("\\", "/").rsplit("/", 1)[-1])
    if ext.lower() not in (".m3u", ".m3u8") or len(source) > 4_000_000:
        raise HTTPException(400)
    tracks = player_state.q("SELECT path, artist, title FROM tracks")
    matched, missing = m3u.match(source, tracks, path)
    now = time.time()
    with player_state._db_lock, player_state.db:
        pid = player_state.db.execute("INSERT INTO playlists(name, created) VALUES(?,?)",
                                      (name.strip() or player_state.tr("Playlist"), now)).lastrowid
        player_state.db.executemany("INSERT INTO playlist_items VALUES(?,?,?,?)",
                                   [(pid, path, pos, now) for pos, path in enumerate(matched, 1)])
    return {"id": pid, "matched": len(matched), "missing": missing}


@router.get("/api/playlists/{pid}/m3u8")
def export_m3u(pid: int):
    playlist = player_state.q("SELECT name FROM playlists WHERE id=?", (pid,))
    if not playlist:
        raise HTTPException(404)
    tracks = player_state.q("""SELECT t.path, t.artist, t.title, t.duration FROM playlist_items i
                              JOIN tracks t ON t.path=i.path WHERE i.pid=? ORDER BY i.pos""", (pid,))
    name = quote(playlist[0]["name"].replace("/", "_").replace("\\", "_"), safe="")
    return Response(m3u.render(tracks), media_type="application/vnd.apple.mpegurl; charset=utf-8",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{name}.m3u8",
                             "Cache-Control": "no-store"})


@mobile_router.post("/api/l/playlists/import")
def l_import_m3u(request: Request, body: dict):
    remote_security._remote_ok(request)
    return import_m3u(body)


@mobile_router.get("/api/l/playlists/{pid}/m3u8")
def l_export_m3u(request: Request, pid: int):
    remote_security._remote_ok(request)
    return export_m3u(pid)


@router.put("/api/playlists/{pid}")
def rename_playlist(pid: int, body: dict):
    with player_state._db_lock, player_state.db:
        if "name" in body:
            player_state.db.execute("UPDATE playlists SET name=? WHERE id=?", ((body.get("name") or "").strip() or player_state.tr("Playlist"), pid))
        if "descr" in body:
            player_state.db.execute("UPDATE playlists SET descr=? WHERE id=?", ((body.get("descr") or "").strip(), pid))
    return {"ok": True}


@router.delete("/api/playlists/{pid}")
def delete_playlist(pid: int):
    with player_state._db_lock, player_state.db:
        player_state.db.execute("DELETE FROM playlists WHERE id=?", (pid,))
        player_state.db.execute("DELETE FROM playlist_items WHERE pid=?", (pid,))
    return {"ok": True}


@router.get("/api/playlists/{pid}")
def playlist_items(pid: int):
    rows = player_state.q("""SELECT t.id FROM playlist_items i JOIN tracks t ON t.path=i.path WHERE i.pid=? ORDER BY i.pos""", (pid,))
    name = player_state.q("SELECT name, cover, descr FROM playlists WHERE id=?", (pid,))
    if not name:
        raise HTTPException(404)
    return {"id": pid, "name": name[0]["name"], "cover": name[0]["cover"] or "", "descr": name[0]["descr"] or "", "ids": [r["id"] for r in rows]}


@router.post("/api/playlists/{pid}/cover")
def playlist_cover(pid: int, body: dict):
    """{image: "data:image/…;base64,…"} sets the playlist cover; {reset: true} removes it."""
    import base64
    key = ""
    if not body.get("reset"):
        try:
            raw = base64.b64decode(body.get("image", "").split(",", 1)[-1], validate=True)
        except ValueError:
            raise HTTPException(400, player_state.tr("Invalid image"))
        if len(raw) > 20_000_000:
            raise HTTPException(400, player_state.tr("The image is too large (max. 20 MB)"))
        key = covers._save_cover(raw, custom=True)
        if not key:
            raise HTTPException(400, player_state.tr("Could not read the image"))
    with player_state._db_lock, player_state.db:
        player_state.db.execute("UPDATE playlists SET cover=? WHERE id=?", (key, pid))
    return {"cover": key}


@router.post("/api/playlists/add")
def add_to_playlists(body: dict):
    """{pids, ids, mode}: without mode, if any playlist already has songs, returns the duplicates to ask.
    mode = "all" (add anyway) | "new" (only the new ones) | "skip" (not that playlist)."""
    paths = library._paths(body.get("ids") or [])
    modes = body.get("mode") or {}
    dup = {}
    for pid in body.get("pids") or []:
        have = {r["path"] for r in player_state.q("SELECT path FROM playlist_items WHERE pid=?", (pid,))}
        d = [p for p in paths if p in have]
        if d and str(pid) not in modes:
            dup[pid] = len(d)
    if dup:
        return {"duplicates": dup, "total": len(paths)}
    added = {}
    with player_state._db_lock, player_state.db:
        for pid in body.get("pids") or []:
            m = modes.get(str(pid), "all")
            if m == "skip":
                continue
            have = {r[0] for r in player_state.db.execute("SELECT path FROM playlist_items WHERE pid=?", (pid,))}
            top = player_state.db.execute("SELECT coalesce(max(pos),0) FROM playlist_items WHERE pid=?", (pid,)).fetchone()[0]
            n = 0
            for p in paths:
                if m == "new" and p in have:
                    continue
                n += 1
                player_state.db.execute("INSERT INTO playlist_items VALUES(?,?,?,?)", (pid, p, top + n, time.time()))
            added[pid] = n
    return {"added": added}


@router.post("/api/playlists/{pid}/move")
def move_in_playlist(pid: int, body: dict):
    """{from, to}: positions in the list (the ones you see)."""
    with player_state._db_lock, player_state.db:
        rows = player_state.db.execute("""SELECT i.rowid FROM playlist_items i JOIN tracks t ON t.path=i.path
                             WHERE i.pid=? ORDER BY i.pos""", (pid,)).fetchall()
        rows = [r[0] for r in rows]
        a, b = int(body["from"]), int(body["to"])
        if not (0 <= a < len(rows) and 0 <= b < len(rows)):
            raise HTTPException(400)
        rows.insert(b, rows.pop(a))
        player_state.db.executemany("UPDATE playlist_items SET pos=? WHERE rowid=?", [(i + 1, r) for i, r in enumerate(rows)])
    return {"ok": True}


_undo_rm = {}


@router.post("/api/playlists/{pid}/remove")
def remove_from_playlist(pid: int, body: dict):
    paths = library._paths(body.get("ids") or [])
    items = []
    with player_state._db_lock, player_state.db:
        for p in paths:
            r = player_state.db.execute("SELECT rowid, pos, added FROM playlist_items WHERE pid=? AND path=? ORDER BY pos LIMIT 1", (pid, p)).fetchone()
            if r:
                player_state.db.execute("DELETE FROM playlist_items WHERE rowid=?", (r[0],))
                items.append({"path": p, "pos": r[1], "added": r[2]})
    name = player_state.q("SELECT name FROM playlists WHERE id=?", (pid,))
    token = os.urandom(6).hex()
    rows = [r for p in paths for r in player_state.q("SELECT path, spotify, isrc, title, artist FROM tracks WHERE path=?", (p,))]
    if name and rows:
        def later():
            if _undo_rm.pop(token, None):
                downloader_bridge.remote_remove(rows, name[0]["name"])
        tm = threading.Timer(15, later); tm.daemon = True
        _undo_rm[token] = tm; tm.start()
    return {"ok": True, "undo": token, "items": items}


@router.post("/api/playlists/{pid}/restore")
def restore_to_playlist(pid: int, body: dict):
    """Ctrl+Z of a removal: puts the songs back in their place and cancels the pending remote removal."""
    tm = _undo_rm.pop(body.get("undo") or "", None)
    if tm:
        tm.cancel()
    n = 0
    with player_state._db_lock, player_state.db:
        for it in body.get("items") or []:
            player_state.db.execute("INSERT INTO playlist_items VALUES(?,?,?,?)", (pid, it["path"], it["pos"], it.get("added") or time.time()))
            n += 1
    return {"restored": n}


def _sorted_playlists():
    """Playlists in the same order as the PC sidebar (pl_sort / pl_order are sent by index.html)."""
    pls = playlists()
    how, order = player_state.settings().get("pl_sort") or "custom", player_state.settings().get("pl_order") or []
    if how == "name":
        pls.sort(key=lambda p: artist_names._nrm(p["name"]))
    elif how == "recent":
        pls.sort(key=lambda p: -(p.get("created") or 0))
    elif how == "size":
        pls.sort(key=lambda p: -p["n"])
    else:
        pls.sort(key=lambda p: order.index(p["id"]) if p["id"] in order else 1e9 + p["id"])
    return pls


def _fav_keys():
    return [(artist_names._nrm(a["name"]), artist_names._nrm(a["artist"])) for a in fav_albums()]


def _is_fav_album(name, artist, favs=None) -> bool:
    """Same album name and the saved artist is part of the album's artist (the PC sidebar's rule)."""
    n, a = artist_names._nrm(name), artist_names._nrm(artist)
    return any(fn == n and (fa in a or a in fa) for fn, fa in (favs if favs is not None else _fav_keys()))


@mobile_router.get("/api/l/favalbum")
def l_favalbum_get(request: Request, name: str, artist: str):
    remote_security._remote_ok(request)
    return {"fav": _is_fav_album(name, artist)}


@mobile_router.post("/api/l/favalbum")
def l_favalbum_set(request: Request, body: dict):
    remote_security._remote_ok(request)
    name, artist = body.get("name") or "", body.get("artist") or ""
    if not body.get("fav"):
        n, a = artist_names._nrm(name), artist_names._nrm(artist)
        keep = [x for x in fav_albums() if not (artist_names._nrm(x["name"]) == n and (artist_names._nrm(x["artist"]) in a or a in artist_names._nrm(x["artist"])))]
        player_state.save_settings({"fav_albums": keep})
    else:
        set_fav_album({"name": name, "artist": artist, "fav": True})
    return {"fav": bool(body.get("fav"))}
