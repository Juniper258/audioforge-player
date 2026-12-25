import json
import os
import re
import secrets
import threading
import time
import traceback
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse

import analysis
import artist_names
import blocked_artists
import downloader_bridge
import library
import lyrics_api
import maintenance
import phone_audio
import playback
import player_state
import playlists_api
import recommendations
import remote_pages
import scrobbling
import updates
from applications import remote_app


mobile_router = APIRouter(dependency_overrides_provider=remote_app)


SHARE_TTL = 7 * 86400


SHARE_MAX = 200


_SHARES = player_state.DATA / "shares.json"


_shares_lock = threading.Lock()


def _shares_load() -> dict:
    try:
        d = json.loads(_SHARES.read_text())
    except (OSError, ValueError):
        return {}
    now = time.time()
    return {c: v for c, v in d.items() if isinstance(v, dict) and v.get("exp", 0) > now}


@mobile_router.post("/api/l/share")
def l_share(body: dict):
    """{kind: "song"|"playlist", id}: short link /s/<code> that opens it in this same phone player (our own server only)."""
    kind = body.get("kind")
    try:
        sid = int(body.get("id"))
    except (TypeError, ValueError):
        raise HTTPException(400, "bad id")
    if kind not in ("song", "playlist"):
        raise HTTPException(400, "bad kind")
    if not player_state.q("SELECT 1 FROM " + ("tracks" if kind == "song" else "playlists") + " WHERE id=?", (sid,)):
        raise HTTPException(404)
    code = secrets.token_urlsafe(6)
    with _shares_lock:
        d = _shares_load()
        d[code] = {"kind": kind, "id": sid, "exp": time.time() + SHARE_TTL}
        for old in sorted(d, key=lambda c: d[c]["exp"])[:max(0, len(d) - SHARE_MAX)]:
            del d[old]
        tmp = _SHARES.with_suffix(".tmp")
        tmp.write_text(json.dumps(d))
        os.replace(tmp, _SHARES)
    return {"path": "/s/" + code}


@mobile_router.get("/s/{code}")
def r_share(request: Request, code: str):
    v = _shares_load().get(code)
    if not v:
        raise HTTPException(404)
    h = "#song=" if v["kind"] == "song" else "#pl="
    response = RedirectResponse("/listen" + h + str(int(v["id"])), status_code=302,
                                headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
    remote_pages._set_remote_cookie(request, response)
    return response


@mobile_router.get("/api/state")
def r_state():
    s = playback.state()
    t = s["track"]
    return {k: s[k] for k in ("pos", "duration", "paused", "volume", "sleep", "error")} | {
        "track": {k: t.get(k) for k in ("title", "artist", "album", "cover", "duration")} if t else None,
        "installed_update": updates.installed_update()}


@mobile_router.get("/api/queue")
def r_queue():
    p = playback.mpv.props
    idx = p.get("playlist-pos") or 0
    paths = [e.get("filename") for e in (p.get("playlist") or [])]
    items = []
    for i in range(max(0, idx), min(len(paths), idx + 40)):
        t = library.track_by_path(paths[i])
        if t:
            items.append({"i": i, "title": t["title"], "artist": t["artist"], "cover": t["cover"]})
    return {"index": idx, "items": items}


@mobile_router.post("/api/queue/jump")
def r_jump(body: dict):
    return playback.queue_jump(body)


@mobile_router.post("/api/control/{action}")
def r_control(action: str, body: dict | None = None):
    if action not in ("toggle", "next", "prev", "seek", "volume"):
        raise HTTPException(404)
    return playback.control(action, body)


@mobile_router.post("/api/sleep")
def r_sleep(body: dict):
    return playback.set_sleep(body)


@mobile_router.get("/cover/{key}")
def r_cover(key: str, s: int = 0):
    return library.cover(key, s)


@mobile_router.get("/api/library")
def r_library():
    pls = [{"id": r["id"], "name": r["name"], "n": r["n"], "cover": r["cover"], "created": r.get("created"), "descr": r.get("descr") or ""} for r in playlists_api._sorted_playlists()]
    albums = []
    for a in playlists_api.fav_albums():
        r = player_state.q("SELECT cover FROM tracks WHERE album=? COLLATE NOCASE AND (albumartist=? COLLATE NOCASE OR artist LIKE ?) LIMIT 1",
              (a["name"], a["artist"], f"%{a['artist']}%"))
        if r:
            albums.append({"name": a["name"], "artist": a["artist"], "cover": r[0]["cover"]})
    return {"playlists": pls, "albums": albums, "liked": player_state.q("SELECT count(*) n FROM favorites")[0]["n"]}


@mobile_router.post("/api/playctx")
def r_playctx(body: dict):
    if body.get("type") == "playlist":
        name = player_state.q("SELECT name FROM playlists WHERE id=?", (int(body["id"]),))
        paths = [r["path"] for r in player_state.q("SELECT i.path FROM playlist_items i JOIN tracks t ON t.path=i.path WHERE i.pid=? ORDER BY i.pos",
                                      (int(body["id"]),))]
        label = name[0]["name"] if name else ""
    else:
        art = artist_names._nrm(body.get("artist", ""))
        rows = player_state.q("SELECT path, artist, albumartist FROM tracks WHERE album=? COLLATE NOCASE ORDER BY disc, track", (body.get("name", ""),))
        paths = [r["path"] for r in rows if art in artist_names._nrm(r["albumartist"] or r["artist"] or "") or art in artist_names._nrm(r["artist"] or "")]
        label = body.get("name", "")
    if not paths:
        raise HTTPException(404, player_state.tr("Not in your library"))
    playback.play_context(paths, None, "playlist" if body.get("type") == "playlist" else "album", label)
    return {"ok": True}


@mobile_router.get("/api/l/tracks")
def l_tracks(type: str, id: int = 0, name: str = "", artist: str = "", text: str = "", field: str = ""):
    if type == "playlist":
        rows = player_state.q(f"SELECT {', '.join('t.' + c for c in library.L_COLS.split(','))} FROM playlist_items i JOIN tracks t ON t.path=i.path "
                 "WHERE i.pid=? ORDER BY i.pos", (id,))
    elif type == "album":
        art = artist_names._nrm(artist)
        rows = [r for r in player_state.q(f"SELECT {library.L_COLS} FROM tracks WHERE album=? COLLATE NOCASE ORDER BY disc, track", (name,))
                if art in artist_names._nrm(r["albumartist"] or r["artist"] or "") or art in artist_names._nrm(r["artist"] or "")]
    elif type == "genre":
        rows = [r for r in player_state.q(f"SELECT {library.L_COLS}, genre FROM tracks WHERE genre LIKE ? ORDER BY artist, album, disc, track", (f"%{name}%",))
                if name.casefold() in [g.casefold() for g in re.split(r",\s*", r.pop("genre") or "")]]
    elif type == "song":
        rows = player_state.q(f"SELECT {library.L_COLS} FROM tracks WHERE id=?", (id,))
    elif type == "liked":
        rows = player_state.q(f"SELECT {', '.join('t.' + c for c in library.L_COLS.split(','))} FROM favorites f JOIN tracks t ON t.path=f.path ORDER BY f.ts DESC")
    elif type == "search":
        words = [w for w in text.split() if w][:6]
        if not words:
            return []
        col = {"title": "title", "artist": "artist", "album": "album"}.get(field, "(title || ' ' || artist || ' ' || album)")
        where = " AND ".join(f"fold({col}) LIKE ?" for _ in words)
        rows = player_state.q(f"SELECT {library.L_COLS} FROM tracks WHERE {where} ORDER BY artist, album, disc, track LIMIT 200", [f"%{player_state._fold(w)}%" for w in words])
    else:
        raise HTTPException(400)
    bl = blocked_artists.blocked_names()
    return [r for r in rows if not blocked_artists.is_blocked(r, bl)] if bl else rows


@mobile_router.get("/api/l/browse")
def l_browse(kind: str, sort: str = "name", rev: int = 0, offset: int = 0, limit: int = 200, fav: int = 0):
    """Library tabs for the phone, grouped like the PC player: albums | artists | genres | songs.
    sort: name | artist | album | year | recent | count | plays | duration (depends on the tab); rev=1 flips it."""
    rows = player_state.q("SELECT id, title, artist, album, albumartist, cover, duration, lyrics, fmt, year, genre, added, path, spotify, track, disc, tracktotal FROM tracks")
    bl = blocked_artists.blocked_names()
    if bl:
        rows = [r for r in rows if not blocked_artists.is_blocked(r, bl)]
    plays = {r["path"]: r["n"] for r in player_state.q("SELECT path, count(*) n FROM plays GROUP BY path")}
    for r in rows:
        r["plays"] = plays.get(r.pop("path"), 0)
    if kind == "albums":
        A = {}
        for r in rows:
            k = (r["album"] or "") + "\1" + (r["albumartist"] or r["artist"] or "")
            a = A.setdefault(k, {"name": r["album"] or "", "artist": r["albumartist"] or r["artist"] or "", "year": r["year"],
                                 "cover": r["cover"], "n": 0, "added": 0, "plays": 0, "tot": {}})
            a["n"] += 1
            a["tot"][r["disc"] or 0] = max(a["tot"].get(r["disc"] or 0, 0), r["tracktotal"] or 0)
            a["plays"] += r["plays"]
            a["cover"] = a["cover"] or r["cover"]
            a["added"] = max(a["added"], r["added"] or 0)
        out = [a for a in A.values() if a["name"]]
        favs = playlists_api._fav_keys()
        for a in out:
            totals = a.pop("tot").values()
            total = sum(totals)
            if all(totals) and total >= a["n"]:
                a["total"] = total   # the phone shows it like the PC (incomplete albums stand out)
            a["fav"] = playlists_api._is_fav_album(a["name"], a["artist"], favs)
        if fav:
            out = [a for a in out if a["fav"]]
        key = {"artist": lambda a: (artist_names._nrm(a["artist"]), artist_names._nrm(a["name"])), "year": lambda a: str(a["year"] or ""),
               "recent": lambda a: a["added"], "count": lambda a: a["n"], "plays": lambda a: a["plays"],
               "complete": lambda a: -(a["n"] / a["total"]) if a.get("total") else 1}.get(sort, lambda a: artist_names._nrm(a["name"]))
        out.sort(key=key, reverse=sort in ("year", "recent", "count", "plays"))
    elif kind == "artists":
        R = {}
        for r in rows:
            for n in artist_names.artist_names(r["artist"]):
                a = R.setdefault(n, {"name": n, "n": 0, "cover": r["cover"], "plays": 0, "added": 0})
                a["n"] += 1
                a["plays"] += r["plays"]
                a["added"] = max(a["added"], r["added"] or 0)
                a["cover"] = a["cover"] or r["cover"]
        photos = {r["name"]: r["key"] for r in player_state.q("SELECT name, key FROM artistimg WHERE key != ''")}
        for a in R.values():
            if photos.get(a["name"]):
                a["cover"], a["photo"] = photos[a["name"]], True
        key = {"name": lambda a: artist_names._nrm(a["name"]), "plays": lambda a: -a["plays"], "recent": lambda a: -a["added"]}.get(sort, lambda a: -a["n"])
        out = sorted(R.values(), key=key)
    elif kind == "genres":
        G = {}
        for r in rows:
            for g in [x for x in re.split(r",\s*", r["genre"] or "") if x]:
                a = G.setdefault(g, {"name": g, "n": 0, "cover": r["cover"]})
                a["n"] += 1
                a["cover"] = a["cover"] or r["cover"]
        out = sorted(G.values(), key=(lambda a: artist_names._nrm(a["name"])) if sort == "name" else (lambda a: -a["n"]))
    elif kind == "songs":
        key = {"recent": lambda r: -(r["added"] or 0), "artist": lambda r: (artist_names._nrm(r["artist"]), artist_names._nrm(r["album"])),
               "album": lambda r: (artist_names._nrm(r["album"]), artist_names._nrm(r["artist"])), "plays": lambda r: -r["plays"],
               "duration": lambda r: -(r["duration"] or 0), "year": lambda r: -int(str(r["year"] or 0)[:4] or 0)}.get(sort, lambda r: artist_names._nrm(r["title"]))
        out = [{k: r[k] for k in library.L_COLS.split(",") + ["plays"]} for r in sorted(rows, key=key)]
    else:
        raise HTTPException(400)
    if rev:
        out.reverse()
    return {"total": len(out), "items": out[offset:offset + limit]}


@mobile_router.get("/api/l/artist")
def l_artist(name: str):
    """Artist page for the phone: their albums and their songs (most played first)."""
    me = artist_names._nrm(name)
    rows = player_state.q(f"SELECT {library.L_COLS}, year, path FROM tracks WHERE artist LIKE ? OR albumartist LIKE ?", (f"%{name}%", f"%{name}%"))
    bl = blocked_artists.blocked_names()
    rows = [r for r in rows if me in [artist_names._nrm(a) for a in artist_names.artist_names(r["artist"]) + artist_names.artist_names(r["albumartist"])] and not blocked_artists.is_blocked(r, bl)]
    plays = {r["path"]: r["n"] for r in player_state.q("SELECT path, count(*) n FROM plays GROUP BY path")}
    albums = {}
    for r in rows:
        a = albums.setdefault(artist_names._nrm(r["album"] or ""), {"name": r["album"], "artist": r["albumartist"] or r["artist"],
                                                       "cover": r["cover"], "year": r["year"], "n": 0})
        a["n"] += 1
        a["cover"] = a["cover"] or r["cover"]
    rows.sort(key=lambda r: (-plays.get(r["path"], 0), artist_names._nrm(r["title"] or "")))
    for r in rows:
        r["plays"] = plays.get(r.pop("path"), 0)
        r.pop("year")
    return {"name": name, "tracks": rows,
            "albums": sorted((a for a in albums.values() if a["name"]), key=lambda a: str(a["year"] or ""), reverse=True)}


@mobile_router.get("/api/l/lyrics/{tid}")
def l_lyrics(tid: int, romaji: int = 0, translate: str = ""):
    return lyrics_api.lyrics(tid, romaji, translate)


@mobile_router.get("/api/l/dl/album", dependencies=[Depends(downloader_bridge._require_downloader)])
def l_album_full(name: str, artist: str):
    rows = l_tracks(type="album", name=name, artist=artist)
    if not rows or len(rows) > 200:
        return {"tracks": []}
    result = recommendations.album_full({"ids": [row["id"] for row in rows]})
    active = [t["deezer_id"] for t in result["tracks"] if not t["have"] and
              recommendations.rec_jobs.get(f"track:{t['deezer_id']}", {}).get("state")
              not in (None, "done", "error", "not_found")]
    return {**result, "active": active}


@mobile_router.post("/api/l/dl/album", dependencies=[Depends(downloader_bridge._require_downloader)])
def l_album_download(name: str, artist: str, ids: list[int]):
    album = l_album_full(name, artist)
    wanted = set(ids)
    queued = []
    for track in album["tracks"]:
        tid = track.get("deezer_id")
        if tid and tid in wanted and not track["have"]:
            recommendations.rec_get({"kind": "track", "id": tid, "title": track["title"]})
            wanted.remove(tid)
            queued.append(tid)
    return queued


@mobile_router.post("/api/l/dl/album/status", dependencies=[Depends(downloader_bridge._require_downloader)])
def l_album_status(ids: list[int]):
    return {tid: recommendations.rec_jobs.get(f"track:{tid}", {}).get("state", "error")
            for tid in ids[:200]}


@mobile_router.post("/api/l/dl/find")
def l_dl_find(body: dict):
    """Resolve a link or search the music catalog."""
    downloader_bridge._require_downloader()
    text = (body.get("text") or "").strip()
    if not text:
        raise HTTPException(400)
    src = downloader_bridge._af("POST", "resolve", {"url": text}) if downloader_bridge._URL.match(text) else \
        downloader_bridge._af("POST", "search", {"q": text, "where": "auto"})
    have = set(recommendations.dl_have({"tracks": src.get("tracks") or []})["have"])
    return src | {"have": sorted(have)}


@mobile_router.post("/api/l/dl/start")
def l_dl_start(body: dict):
    """{source, track_ids}: queue them in AudioForge (usual folder, usual quality)."""
    downloader_bridge._require_downloader()
    if not body.get("source") or not body.get("track_ids"):
        raise HTTPException(400)
    return downloader_bridge._af("POST", "download", {
        "source": body["source"], "track_ids": body["track_ids"], "automatic": True,
    })


_DL_CONFIG = ("quality", "normal_quality", "youtube_format", "provider_order", "extension_quality")


@mobile_router.get("/api/l/dl/config")
@mobile_router.put("/api/l/dl/config")
def l_dl_config(body: dict | None = None):
    downloader_bridge._require_downloader()
    if body is None:
        config = downloader_bridge._af("GET", "config")
    else:
        config = downloader_bridge._af("PUT", "config", {k: body[k] for k in _DL_CONFIG if k in body})
    return {k: config[k] for k in (*_DL_CONFIG, 'extensions', 'extensions_error', 'netease_available') if k in config}


@mobile_router.get("/api/l/dl/account")
def l_dl_account():
    downloader_bridge._require_downloader()
    return {"connected": bool(downloader_bridge._af("GET", "status").get("tidal", {}).get("logged_in"))}


@mobile_router.post("/api/l/dl/account/login")
def l_dl_account_login():
    downloader_bridge._require_downloader()
    return downloader_bridge._af("GET", "tidal/pkce")


@mobile_router.post("/api/l/dl/account")
def l_dl_account_connect(body: dict):
    downloader_bridge._require_downloader()
    try:
        result = downloader_bridge._af("POST", "tidal/pkce", {"url": body.get("url")})
    except HTTPException as exc:
        raise HTTPException(exc.status_code, "Could not connect the account") from None
    return {"connected": bool(result.get("logged_in"))}


_dl_scanned: set = set()


_dl_scanned_init = [False]


@mobile_router.get("/api/l/dl/jobs")
def l_dl_jobs():
    """Download queue, short: per job how many are done / failed / left."""
    downloader_bridge._require_downloader()
    try:
        jobs = httpx.get(f"{downloader_bridge.AF}/api/jobs", timeout=10).json()
    except httpx.HTTPError:
        return []
    for j in jobs:
        if j.get("done") and j["id"] not in _dl_scanned:
            _dl_scanned.add(j["id"])
            if _dl_scanned_init[0]:
                threading.Thread(target=library.scan, daemon=True).start()
    _dl_scanned_init[0] = True
    ok_st, bad_st = downloader_bridge.DL_OK, downloader_bridge.DL_FAILED
    out = []
    for j in jobs[:15]:
        c = j.get("counts") or {}
        active = [it for it in j.get("items") or [] if it.get("status") not in ok_st + bad_st and it.get("status") != "en cola"]
        out.append({"id": j["id"], "name": j.get("name"), "cover": j.get("cover"), "done": j.get("done"), "total": j.get("total", 0),
                    "youtube": c.get("listo (YouTube)", 0),
                    "using_youtube": any(it.get("web_fallback") for it in active),
                    "ok": sum(c.get(k, 0) for k in ok_st), "failed": sum(c.get(k, 0) for k in bad_st),
                    "now": [{"title": (it.get("spotify") or {}).get("title"), "progress": it.get("progress", 0)} for it in active[:3]]})
    return out


@mobile_router.post("/api/l/favorite/{tid}")
def l_favorite(tid: int):
    return library.favorite(tid)


@mobile_router.get("/api/l/song/{tid}")
def l_song(tid: int):
    """Menu details: is it in Liked songs, which playlists have it."""
    r = player_state.q("SELECT path FROM tracks WHERE id=?", (tid,))
    if not r:
        raise HTTPException(404)
    p = r[0]["path"]
    return {"liked": bool(player_state.q("SELECT 1 FROM favorites WHERE path=?", (p,))),
            "in": [x["pid"] for x in player_state.q("SELECT DISTINCT pid FROM playlist_items WHERE path=?", (p,))]}


@mobile_router.get("/api/l/info/{tid}")
def l_info(tid: int):
    out = library.track_info(tid)
    path = out.pop("path", "")
    out["codec"] = out.get("codec") or Path(path).suffix.lstrip(".").upper()
    return out


@mobile_router.post("/api/l/playlists/add")
def l_pl_add(body: dict):
    """{pid, ids}: add to that playlist (songs already in it are not repeated)."""
    pid = int(body["pid"])
    return playlists_api.add_to_playlists({"pids": [pid], "ids": body.get("ids") or [], "mode": {str(pid): "new"}})


@mobile_router.post("/api/l/playlists/{pid}/remove")
def l_pl_remove(pid: int, body: dict):
    return playlists_api.remove_from_playlist(pid, body)


@mobile_router.get("/api/l/dl/services")
def l_dl_services_get():
    downloader_bridge._require_downloader()
    s = player_state.settings()
    return {"dl_services": s.get("dl_services") or {"tidal": False, "youtube": True},
            "sf_quality": s.get("sf_quality") or "FLAC"}


@mobile_router.put("/api/l/dl/services")
def l_dl_services_put(body: dict):
    downloader_bridge._require_downloader()
    changes = {}
    if "dl_services" in body:
        changes["dl_services"] = body["dl_services"]
    if "sf_quality" in body:
        changes["sf_quality"] = body["sf_quality"]
    if changes:
        player_state.save_settings(changes)
    s = player_state.settings()
    return {"dl_services": s.get("dl_services") or {"tidal": False, "youtube": True},
            "sf_quality": s.get("sf_quality") or "FLAC"}


@mobile_router.post("/api/l/block")
def l_block(body: dict):
    """{name}: block that artist (hidden in the player, never downloaded). Undo it in the PC player's Settings."""
    return maintenance.set_blocked({"name": body.get("name", ""), "block": True})


@mobile_router.get("/api/l/blocked")
def l_blocked():
    return blocked_artists.get_blocked()


@mobile_router.post("/api/l/unblock")
def l_unblock(body: dict):
    name = body.get("name")
    if not isinstance(name, str) or not name.strip():
        raise HTTPException(400)
    maintenance.set_blocked({"name": name, "block": False})
    return blocked_artists.get_blocked()


@mobile_router.post("/api/l/scan")
def l_scan():
    return library.rescan()


@mobile_router.post("/api/l/playlists")
def l_pl_new(body: dict):
    r = playlists_api.new_playlist({"name": body.get("name")})
    if body.get("descr"):
        playlists_api.rename_playlist(r["id"], {"descr": body["descr"]})
    if body.get("image"):
        r |= playlists_api.playlist_cover(r["id"], {"image": body["image"]})
    return r


@mobile_router.put("/api/l/playlists/{pid}")
def l_pl_edit(pid: int, body: dict):
    if body.get("name"):
        playlists_api.rename_playlist(pid, {"name": body["name"]})
    if "descr" in body:
        playlists_api.rename_playlist(pid, {"descr": body["descr"]})
    if body.get("image"):
        playlists_api.playlist_cover(pid, {"image": body["image"]})
    elif body.get("reset_cover"):
        playlists_api.playlist_cover(pid, {"reset": True})
    return {"ok": True}


@mobile_router.post("/api/l/more")
def l_more(body: dict):
    """The phone's queue ran out: 10 similar songs (same logic as the PC's autocontinue), not already in the queue."""
    seeds = [int(x) for x in (body.get("ids") or []) if str(x).isdigit()][-5:]
    excl = {int(x) for x in (body.get("exclude") or []) if str(x).isdigit()}
    if not seeds:
        return {"tracks": []}
    ph = ",".join("?" * len(seeds))
    recent = [r["path"] for r in player_state.q(f"SELECT path FROM tracks WHERE id IN ({ph})", seeds)]
    excl_paths = {r["path"] for r in player_state.q(f"SELECT path FROM tracks WHERE id IN ({','.join('?' * len(excl))})", list(excl))} if excl else set()
    try:
        new = analysis.continue_queue(recent, n=10, strict=.75, exclude=excl_paths | set(recent), is_blocked=blocked_artists._isb)
    except Exception:
        traceback.print_exc()
        return {"tracks": []}
    if not new:
        return {"tracks": []}
    ph2 = ",".join("?" * len(new))
    by = {r["path"]: r for r in player_state.q(f"SELECT {library.L_COLS}, path FROM tracks WHERE path IN ({ph2})", list(new))}
    tracks = [{k: v for k, v in by[x].items() if k != "path"} for x in new if x in by]
    return {"tracks": tracks}


@mobile_router.get("/api/l/pc")
def l_pc(limit: int = 1000):
    """What the PC is playing: the song, the second, play/pause and the queue from that song on."""
    p = playback.mpv.props
    entry, path, pos = playback.mpv.playing
    if not path:
        return {"tracks": [], "pos": 0, "paused": True, "label": ""}
    pl = p.get("playlist") or []
    idx = next((i for i, item in enumerate(pl) if item.get("id") == entry), len(pl))
    by = {r["path"]: r for r in player_state.q(f"SELECT {library.L_COLS}, path FROM tracks")}
    if path not in by:
        return {"tracks": [], "pos": pos, "paused": bool(p.get("pause")), "label": playback.ctx.get("name") or ""}
    paths = [path] + [e.get("filename") for e in pl[idx + 1:idx + limit]]
    tracks = [{k: v for k, v in by[x].items() if k != "path"} for x in paths[:max(0, limit)] if x in by]
    return {"tracks": tracks, "pos": pos, "paused": bool(p.get("pause")), "label": playback.ctx.get("name") or ""}


@mobile_router.post("/api/l/pc/play")
def l_pc_play(body: dict):
    """{ids, pos, label}: the PC plays those songs (in that order) starting at the first one, from second pos."""
    ids = [int(i) for i in (body.get("ids") or [])][:phone_audio.MAX_QUEUE]
    if not ids:
        raise HTTPException(400)
    by = {r["id"]: r["path"] for r in player_state.q(f"SELECT id, path FROM tracks WHERE id IN ({','.join('?' * len(ids))})", ids)}
    paths = [by[i] for i in ids if i in by]
    if not paths:
        raise HTTPException(404)
    playback.play_context(paths, 0, "phone", body.get("label") or player_state.tr("From the phone"), shuffle=False, pos=float(body.get("pos") or 0))
    return {"ok": True}


@mobile_router.post("/api/l/np")
def l_nowplaying(body: dict):
    """The web page tells what it plays (on play/pause/seek/new song and every 15 s) → Discord "AudioForge (web)"."""
    r = player_state.q("SELECT * FROM tracks WHERE id=?", (int(body.get("id") or 0),))
    if not r:
        return {"ok": False}
    playing = bool(body.get("playing"))
    poke = scrobbling.webplay.get("id") != r[0]["id"] or scrobbling.webplay.get("playing") != playing or \
        abs((scrobbling.webplay.get("pos", 0) + (time.time() - scrobbling.webplay.get("ts", 0) if scrobbling.webplay.get("playing") else 0)) - float(body.get("pos") or 0)) > 3
    scrobbling.webplay.update(id=r[0]["id"], track=r[0], playing=playing, pos=float(body.get("pos") or 0),
                   duration=float(body.get("duration") or 0) or r[0].get("duration") or 0, ts=time.time())
    if poke:
        playback.discord.poke()
    return {"ok": True}


@mobile_router.post("/api/l/where")
def l_where(body: dict):
    """The phone page, every ~4 s: {d, name, id, pos, playing, qi, ids?} (ids = its queue order, only when it changed).
    Answer: what the PC plays (for "Play here"), stop = the PC took the music (pause now), needq = send the queue."""
    try:
        ids = body.get("ids")
        with playback._connect_lock:
            r = playback.conn.report(body.get("d"), body.get("name"), int(body.get("id") or 0), float(body.get("pos") or 0),
                            body.get("playing"), ids=[int(x) for x in ids] if isinstance(ids, list) else None,
                            qi=int(body.get("qi") or 0), now=time.time())
    except (TypeError, ValueError, OverflowError):
        raise HTTPException(400)
    p, pc = playback.mpv.props, None
    _, path, pos = playback.mpv.playing
    t = library.track_by_path(path) if path else None
    if t:
        pc = {k: t.get(k) for k in ("id", "title", "artist", "cover", "duration")} | {
            "pos": pos, "paused": bool(p.get("pause"))}
    return r | {"pc": pc, "installed_update": updates.installed_update()}


@mobile_router.post("/api/l/pc/pause")
def l_pc_pause():
    """The music went to the phone: pause the PC (no toggle, always pause)."""
    if not playback.mpv.props.get("idle-active"):
        playback.mpv.set("pause", True)
    return {"ok": True}
