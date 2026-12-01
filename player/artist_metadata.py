import json
import re
import threading
import time
import urllib.parse
import urllib.request

import httpx
from fastapi import APIRouter

import artist_names
import blocked_artists
import covers
import downloader_bridge
import player_state
from applications import app


router = APIRouter(dependency_overrides_provider=app)


player_state.db.execute("CREATE TABLE IF NOT EXISTS artistinfo(name TEXT PRIMARY KEY, data TEXT, ts REAL)")


_MB_HDR = {"User-Agent": "AudioForgePlayer/1.1 ( https://github.com/Juniper258/audioforge-player )"}


_mb_lock = threading.Lock()


def _mb(path, *, timeout=15, **params):
    if not _mb_lock.acquire(timeout=timeout if timeout < 15 else -1):
        raise httpx.PoolTimeout("MusicBrainz request pending")
    try:
        time.sleep(1.05)
        r = httpx.get(f"https://musicbrainz.org/ws/2/{path}", params=params | {"fmt": "json"}, headers=_MB_HDR, timeout=timeout)
    finally:
        _mb_lock.release()
    r.raise_for_status()
    return r.json()


def _nname(s):
    return re.sub(r"\W+", "", (s or "").casefold())


def _ovr(name):
    """Exact-name exceptions (artist_overrides.json), reread on every call."""
    try:
        return json.load(open(player_state.DATA / "artist_overrides.json")).get(name) or {}
    except Exception:
        return {}


def _artist_lookup(name, isrc):
    """Deezer photo and fans; type, country and bio from MusicBrainz → Wikidata → Wikipedia.
    The artist is only accepted if the name matches exactly (and by ISRC if the song has one)."""
    d = {"name": name}
    ov = _ovr(name)
    if ov.get("block"):
        return d | {"blocked": True}
    try:
        mine = [r for r in player_state.q("SELECT artist, title, album FROM tracks WHERE artist LIKE ?", (f"%{name}%",))
                if name in artist_names.split_artists(r["artist"])]
        if ov.get("dz"):
            a = httpx.get(f"https://api.deezer.com/artist/{ov['dz']}", timeout=10).json()
            img, fans = a.get("picture_xl"), a.get("nb_fan")
        else:
            img, fans = _deezer_verified(name, {x for r in mine for x in (r["title"], r["album"]) if x})
        if img:
            d |= {"image": img, "fans": fans}
    except Exception:
        pass
    mbid = ov.get("mbid")
    try:
        if isrc and not mbid:
            for rec in _mb(f"isrc/{isrc}", inc="artist-credits").get("recordings", []):
                for c in rec.get("artist-credit", []):
                    if isinstance(c, dict) and _nname(c.get("artist", {}).get("name")) == _nname(name):
                        mbid = c["artist"]["id"]
                if mbid:
                    break
        if not mbid:
            arts = [a for a in _mb("artist", query=f'artist:"{name}"', limit=5).get("artists", [])
                    if a.get("score") == 100 and _nname(a.get("name")) == _nname(name)]
            if len(arts) == 1:
                mbid = arts[0]["id"]
        if mbid:
            a = _mb(f"artist/{mbid}", inc="url-rels")
            d |= {"type": a.get("type"), "country": (a.get("area") or {}).get("name"), "cc": a.get("country"),
                  "begin": (a.get("life-span") or {}).get("begin", "")[:4], "ended": (a.get("life-span") or {}).get("ended")}
            wd = next((u["url"]["resource"].rsplit("/", 1)[-1] for u in a.get("relations", []) if u.get("type") == "wikidata"), None)
            if wd:
                ent = json.load(urllib.request.urlopen(urllib.request.Request(f"https://www.wikidata.org/wiki/Special:EntityData/{wd}.json", headers=_MB_HDR), timeout=15))["entities"][wd]
                bios = {}
                for lang in ("es", "en"):
                    sl = ent.get("sitelinks", {}).get(f"{lang}wiki")
                    if sl:
                        s = httpx.get(f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{urllib.parse.quote(sl['title'].replace(' ', '_'))}",
                                      headers=_MB_HDR, timeout=15, follow_redirects=True).json()
                        if s.get("extract"):
                            bios[lang] = {"bio": s["extract"], "wiki": (s.get("content_urls") or {}).get("desktop", {}).get("page")}
                            d["image"] = d.get("image") or (s.get("originalimage") or {}).get("source")
                d["bios"] = bios
    except Exception:
        pass
    return d


def _in_language(d, lang):
    bios = d.get("bios") or {}
    chosen = bios.get(lang) or next(iter(bios.values()), {})
    return {k: v for k, v in d.items() if k not in ("bios", "bio", "wiki")} | chosen


@router.get("/api/artistinfo")
def artist_info(name: str, isrc: str = "", lang: str = ""):
    settings = player_state.settings()
    if not settings.get("online_artist_photos"):
        return {}
    lang = lang if lang in ("es", "en") else settings.get("lang", "en")
    key = name if _ovr(name) else name.casefold()
    c = player_state.q("SELECT data, ts FROM artistinfo WHERE name=?", (key,))
    cached = json.loads(c[0]["data"]) if c else None
    if cached is not None:
        age = time.time() - c[0]["ts"]
        fresh = "bios" in cached if "bio" in cached or cached.get("bios") else age < 86400
        if fresh and age < 30 * 86400:
            return _in_language(cached, lang)
    d = _artist_lookup(name, isrc)
    if cached and cached.get("bio") and not d.get("bios"):
        return {k: v for k, v in cached.items() if k != "bios"}
    with player_state._db_lock, player_state.db:
        player_state.db.execute("INSERT OR REPLACE INTO artistinfo VALUES(?,?,?)", (key, json.dumps(d), time.time()))
    return _in_language(d, lang)


player_state.db.execute("CREATE TABLE IF NOT EXISTS artistimg(name TEXT PRIMARY KEY, key TEXT, src TEXT, ts REAL)")


_photos_lock = threading.Lock()


_UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36"}


def _tnorm(t):
    t = re.sub(r"\s*[\(\[].*?[\)\]]", "", t or "")
    t = re.split(r"\s+-\s+", t)[0]
    return _nname(t)


def _deezer_verified(name, titles):
    """Deezer artist with that exact name AND some of our songs or albums
    (otherwise it is another artist with the same name). Returns (photo, fans) or (None, None)."""
    want = {_tnorm(t) for t in titles} | {_nname(x) for t in titles for x in re.findall(r"\((.*?)\)", t or "")}
    want.discard("")
    if not want:
        return None, None
    try:
        res = httpx.get("https://api.deezer.com/search/artist", params={"q": name, "limit": 25}, timeout=10).json().get("data", [])
    except Exception:
        return None, None
    for a in sorted((a for a in res if _nname(a.get("name")) == _nname(name)), key=lambda a: -(a.get("nb_fan") or 0)):
        try:
            top = httpx.get(f"https://api.deezer.com/artist/{a['id']}/top", params={"limit": 100}, timeout=10).json().get("data", [])
            alb = httpx.get(f"https://api.deezer.com/artist/{a['id']}/albums", params={"limit": 100}, timeout=10).json().get("data", [])
        except Exception:
            continue
        have = {_tnorm(x.get("title")) for x in top + alb}
        pic = a.get("picture_xl") or ""
        if want & have and pic and "/artist//" not in pic and "d41d8cd98f00b204e9800998ecf8427e" not in pic:
            return a["picture_xl"], a.get("nb_fan")
    return None, None


def _artist_photo(name, sids, titles=()):
    ov = _ovr(name)
    if ov.get("block"):
        return None, ""
    if ov.get("dz"):
        try:
            return httpx.get(f"https://api.deezer.com/artist/{ov['dz']}", timeout=10).json()["picture_xl"], "deezer"
        except Exception:
            return None, ""
    if downloader_bridge._addon is not None:
        if url := downloader_bridge._addon.artist_photo(name, sids, _nname):
            return url, "spotify"
    url, _ = _deezer_verified(name, titles)
    return (url, "deezer") if url else (None, "")


def fill_artist_photos():
    """Download photos for artists that do not have one yet (misses are retried after 30 days)."""
    if not _photos_lock.acquire(blocking=False):
        return
    try:
        sids: dict[str, list] = {}
        titles: dict[str, set] = {}
        bl = blocked_artists.blocked_names()
        for r in player_state.q("SELECT artist, albumartist, spotify, title, album FROM tracks"):
            if blocked_artists.is_blocked(r, bl):
                continue
            for n in artist_names.split_artists(r["artist"]):
                sids.setdefault(n, [])
                titles.setdefault(n, set()).update(x for x in (r["title"], r["album"]) if x)
                if r["spotify"]:
                    sids[n].append(r["spotify"])
        have = {r["name"]: r for r in player_state.q("SELECT name, key, src, ts FROM artistimg")}
        pending = []
        for name, ids in sids.items():
            row = have.get(name)
            if row:
                if row["src"] == "rechazada":
                    continue
                key = row["key"]
                if key:
                    if (player_state.COVERS / f"{key}.jpg").is_file():
                        continue
                elif time.time() - row["ts"] < 30 * 86400:
                    continue
            pending.append((name, ids))
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(4) as ex:
            list(ex.map(lambda nl: _one_photo(nl[0], nl[1], titles.get(nl[0], ())), pending))
    finally:
        _photos_lock.release()


def _one_photo(name, lst, titles=()):
    url, src = _artist_photo(name, lst, titles)
    key = ""
    if url:
        try:
            key = covers._save_cover(httpx.get(url, headers=_UA, timeout=20, follow_redirects=True).content)
        except Exception:
            key = ""
    with player_state._db_lock, player_state.db:
        player_state.db.execute("INSERT OR REPLACE INTO artistimg VALUES(?,?,?,?)", (name, key, src if key else "", time.time()))


@router.get("/api/artist-photos")
def artist_photos():
    return {r["name"]: r["key"] for r in player_state.q("SELECT name, key FROM artistimg WHERE key != ''")}


_dz_lock = threading.Lock()


def _dz(path, **params):
    """Public Deezer API (no key needed). At most ~8 requests per second."""
    for attempt in range(3):
        with _dz_lock:
            time.sleep(0.13)
        d = httpx.get(f"https://api.deezer.com/{path}", params=params, timeout=15).json()
        if isinstance(d, dict) and d.get("error"):
            if d["error"].get("code") == 4:
                time.sleep(5)
                continue
            raise RuntimeError(d["error"].get("message", "Deezer"))
        return d
    raise RuntimeError(player_state.tr("Deezer is not responding"))
