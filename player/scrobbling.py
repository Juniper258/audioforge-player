import asyncio
import hashlib
import json
import re
import threading
import time
import traceback
import urllib.parse
import urllib.request

import httpx
from fastapi import APIRouter, HTTPException

import artist_names
import player_state
import remote_host
from applications import app


router = APIRouter(dependency_overrides_provider=app)


class Discord:
    def __init__(self, get_state):
        self.get_state = get_state
        self.rpc = None
        self.cid = None
        self.last = None
        self.dirty = threading.Event()
        threading.Thread(target=self._loop, daemon=True).start()

    def poke(self):
        self.dirty.set()

    def _connect(self):
        cid = player_state.settings()["discord_client_id"].strip()
        if not cid or not player_state.settings()["discord"]:
            self._close()
            return False
        if self.rpc and self.cid == cid:
            return True
        self._close()
        from pypresence import Presence
        rpc = Presence(cid)
        rpc.loop.close()
        try:
            rpc.connect()
        except Exception:
            self._drop(rpc)
            return False
        self.rpc, self.cid = rpc, cid
        return True

    @staticmethod
    def _drop(rpc):
        if rpc.sock_writer:
            rpc.sock_writer.close()
            rpc.loop.run_until_complete(asyncio.sleep(0))
        rpc.loop.close()

    def _close(self):
        if self.rpc and not self.rpc.loop.is_closed():
            try:
                self.rpc.clear()
            except Exception:
                pass
            try:
                self._drop(self.rpc)
            except Exception:
                traceback.print_exc()
        self.rpc = None
        self.last = None

    def _cache(self, key, url):
        with player_state._db_lock:
            player_state.db.execute("INSERT OR REPLACE INTO artcache VALUES(?,?)", (key, url or ""))
            player_state.db.commit()
        return url

    def _art(self, t):
        """Cover for Discord (must be a public URL): album_covers.json → Spotify → official game cover
        (Nintendo Music wiki) → Apple Music if the artist matches → no image."""
        try:
            albums = json.loads((player_state.DATA / "album_covers.json").read_text())
        except (OSError, ValueError):
            albums = {}
        alb = (t.get("album") or "").casefold()
        for k in sorted(albums, key=len, reverse=True):
            if k.casefold() in alb:
                return albums[k]
        sp = [t.get("spotify")] if t.get("spotify") else []
        if t.get("album"):
            sp += [r["spotify"] for r in player_state.q("SELECT spotify FROM tracks WHERE album=? AND IFNULL(albumartist,'')=IFNULL(?,'') "
                                          "AND spotify<>'' AND spotify IS NOT NULL LIMIT 4", (t["album"], t.get("albumartist")))
                   if r["spotify"] not in sp]
        for sid in sp:
            key = "sp:" + sid
            c = player_state.q("SELECT url FROM artcache WHERE key=?", (key,))
            if c and c[0]["url"]:
                return c[0]["url"]
            try:
                r = httpx.get("https://open.spotify.com/oembed", params={"url": f"https://open.spotify.com/track/{sid}"}, timeout=10)
                url = r.json().get("thumbnail_url") if r.status_code == 200 else None
            except Exception:
                url = None
            if url:
                return self._cache(key, url)
        m = re.search(r'\(From "([^"]+)"\)\s*$', t.get("title") or "")
        if m:
            try:
                games = json.loads((player_state.DATA / "game_covers.json").read_text())
            except (OSError, ValueError):
                games = {}
            g = {k.casefold(): v for k, v in games.items()}.get(m.group(1).casefold())
            if g:
                return g
        key = "it:" + t["path"]
        c = player_state.q("SELECT url FROM artcache WHERE key=?", (key,))
        if c and c[0]["url"]:
            return c[0]["url"]
        url = ""
        try:
            artist = (artist_names.split_artists(t.get("artist")) or [""])[0]
            title = re.sub(r"\s*[\(\[].*$", "", t.get("title") or "")
            r = httpx.get("https://itunes.apple.com/search", params={"term": f"{artist} {title}", "entity": "song", "limit": 10}, timeout=10)
            for x in r.json().get("results", []):
                if artist_names._nrm(x.get("artistName")) == artist_names._nrm(artist) and artist_names._nrm(x.get("trackName", "")).startswith(artist_names._nrm(title)[:20]):
                    url = (x.get("artworkUrl100") or "").replace("100x100bb", "600x600bb")
                    break
        except Exception:
            pass
        if url:
            return self._cache(key, url)
        turl = remote_host._tunnel["url"]
        if turl and t.get("cover"):
            return f"{turl}/cover/{t['cover']}?s=4"
        return None

    def _loop(self):
        while True:
            self.dirty.wait(15)
            self.dirty.clear()
            time.sleep(0.4)
            try:
                s = self.get_state()
                name = None
                web = webplay.get("track") and time.time() - webplay.get("ts", 0) < 40
                if web and (not s["track"] or s["paused"]):
                    el = time.time() - webplay["ts"] if webplay.get("playing") else 0
                    s = {"track": webplay["track"], "paused": not webplay.get("playing"), "pos": webplay.get("pos", 0) + el,
                         "duration": webplay.get("duration") or webplay["track"].get("duration") or 0}
                    name = "AudioForge (web)"
                t = s["track"]
                if not self._connect():
                    continue
                if not t or s["paused"]:
                    if self.last is not None:
                        self.rpc.clear()
                        self.last = None
                    continue
                now = time.time()
                start = int(now - s["pos"])
                key = (t["path"], start // 2, name)
                if key == self.last:
                    continue
                from pypresence import ActivityType, StatusDisplayType
                dtxt = lambda x: (x or "").strip()[:128].ljust(2, "\u2800")
                kw = dict(activity_type=ActivityType.LISTENING,
                          status_display_type=StatusDisplayType.STATE, details=dtxt(t["title"]),
                          state=dtxt(t["artist"] or player_state.tr("Unknown")), large_image=self._art(t),
                          large_text=dtxt(t["album"] or t["title"]), start=start)
                if s["duration"]:
                    kw["end"] = int(start + s["duration"])
                if not kw["large_image"]:
                    del kw["large_image"], kw["large_text"]
                if name:
                    kw["name"] = name
                self.rpc.update(**kw)
                self.last = key
            except Exception:
                traceback.print_exc()
                self._close()


webplay: dict = {}


def _listenbrainz(t, ts, now_playing=False):
    tok = player_state.settings().get("listenbrainz_token")
    if not tok or not t:
        return
    meta = {"artist_name": t["artist"] or "", "track_name": t["title"] or "", "release_name": t["album"] or "",
            "additional_info": {"duration_ms": int((t["duration"] or 0) * 1000), "media_player": "AudioForge Player"}}
    listen = {"track_metadata": meta} if now_playing else {"listened_at": int(ts), "track_metadata": meta}
    try:
        httpx.post("https://api.listenbrainz.org/1/submit-listens", timeout=15, headers={"Authorization": f"Token {tok}"},
                   json={"listen_type": "playing_now" if now_playing else "single", "payload": [listen]})
    except Exception:
        traceback.print_exc()


def _lastfm(method: str, params: dict, sign=True) -> dict:
    """Call the Last.fm API (signed with md5 of the parameters + the secret, as their API asks)."""
    s = player_state.settings()
    params = params | {"method": method, "api_key": s["lastfm_key"]}
    if s.get("lastfm_session") and method.startswith("track."):
        params["sk"] = s["lastfm_session"]
    if sign:
        params["api_sig"] = hashlib.md5(("".join(k + str(params[k]) for k in sorted(params)) + s["lastfm_secret"]).encode()).hexdigest()
    return httpx.post("https://ws.audioscrobbler.com/2.0/", data=params | {"format": "json"}, timeout=15).json()


def _scrobble(t, ts, now_playing=False):
    _listenbrainz(t, ts, now_playing)
    if not t or not player_state.settings().get("lastfm_session"):
        return
    p = {"artist": (t["artist"] or "").split(",")[0].strip(), "track": t["title"] or "", "album": t["album"] or "",
         "duration": int(t["duration"] or 0)}
    try:
        _lastfm("track.updateNowPlaying" if now_playing else "track.scrobble", p if now_playing else p | {"timestamp": int(ts)})
    except Exception:
        traceback.print_exc()


def lastfm_connect(body: dict):
    if "key" in body or "secret" in body:
        key, secret = body.get("key"), body.get("secret")
        if not all(isinstance(v, str) and v.strip() for v in (key, secret)):
            raise HTTPException(400, player_state.tr("Paste the API key and the shared secret"))
        key = key.strip()
        player_state.save_settings({"lastfm_key": key, "lastfm_secret": secret.strip()})
    else:
        s = player_state.settings()
        key = s.get("lastfm_key")
        if not key or not s.get("lastfm_secret"):
            raise HTTPException(400, player_state.tr("Paste the API key and the shared secret"))
    tok = _lastfm("auth.getToken", {})["token"]
    player_state.save_settings({"lastfm_token": tok})
    query = urllib.parse.urlencode({"api_key": key, "token": tok})
    return {"url": f"https://www.last.fm/api/auth/?{query}"}


def lastfm_finish():
    r = _lastfm("auth.getSession", {"token": player_state.settings()["lastfm_token"]})
    if "session" not in r:
        raise HTTPException(400, r.get("message") or player_state.tr("Last.fm did not return the session: did you authorize the app?"))
    player_state.save_settings({"lastfm_session": r["session"]["key"], "lastfm_user": r["session"]["name"], "lastfm_token": ""})
    return {"user": r["session"]["name"]}


router.post("/api/lastfm/connect")(lastfm_connect)


router.post("/api/lastfm/finish")(lastfm_finish)
