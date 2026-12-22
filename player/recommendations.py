import datetime as _dt
import json
import math
import os
import random
import re
import threading
import time
import traceback
import unicodedata
from collections import Counter, deque

import httpx
from fastapi import APIRouter, Depends, HTTPException

import analysis
import playlist_assistant
import playlist_phrase_model
import artist_metadata
import artist_names
import blocked_artists
import downloader_bridge
import library
import playback
import player_state
from applications import app
from i18n_es import LEGACY_KEYS as _LEGACY_KEYS, MOOD_ES as _MOOD_ES, WHY_ES as _WHY_ES
from romaji import KANA


router = APIRouter(dependency_overrides_provider=app)


def _deezer_artist(name, titles):
    """The Deezer artist that is really ours (same name and some song or album in common)."""
    want = {artist_metadata._tnorm(t) for t in titles} | {artist_metadata._nname(x) for t in titles for x in re.findall(r"\((.*?)\)", t or "")}
    want.discard("")
    if not want:
        return None
    try:
        res = artist_metadata._dz("search/artist", q=name, limit=25).get("data", [])
    except Exception:
        return None
    for a in sorted((a for a in res if artist_metadata._nname(a.get("name")) == artist_metadata._nname(name)), key=lambda a: -(a.get("nb_fan") or 0)):
        try:
            have = {artist_metadata._tnorm(x.get("title")) for x in artist_metadata._dz(f"artist/{a['id']}/top", limit=100).get("data", []) +
                    artist_metadata._dz(f"artist/{a['id']}/albums", limit=100).get("data", [])}
        except Exception:
            continue
        if want & have:
            return a
    return None


def _my_artists():
    bl = blocked_artists.blocked_names()
    plays = {r["path"]: r["n"] for r in player_state.q("SELECT path, count(*) n FROM plays WHERE ts > ? GROUP BY path", (time.time() - 90 * 86400,))}
    favs = {r["path"] for r in player_state.q("SELECT path FROM favorites")}
    A = {}
    for r in player_state.q("SELECT id, path, artist, albumartist, title, album, genre, cover FROM tracks"):
        if blocked_artists.is_blocked(r, bl):
            continue
        for n in artist_names.split_artists(r["artist"]):
            a = A.setdefault(n, {"name": n, "n": 0, "plays": 0, "fav": 0, "titles": set(), "genres": Counter(), "covers": Counter()})
            a["n"] += 1
            a["plays"] += plays.get(r["path"], 0)
            a["fav"] += r["path"] in favs
            a["titles"].update(x for x in (r["title"], r["album"]) if x)
            a["genres"].update(g.strip() for g in (r["genre"] or "").split(",") if g.strip())
            if r["cover"]:
                a["covers"][r["cover"]] += 1
    for a in A.values():
        a["score"] = a["plays"] * 3 + a["fav"] * 4 + min(a["n"], 40) * 0.5
    return A


REC_F = player_state.DATA / "recs.json"


rec_state = {"building": False, "error": ""}


def _today():
    return _dt.date.today().isoformat()


def build_recs():
    """Albums and songs you don't have, from artists similar to the ones you play most (Deezer "related")."""
    if rec_state["building"]:
        return
    rec_state.update(building=True, error="")
    try:
        A = _my_artists()
        bl = blocked_artists.blocked_names()
        mine = {artist_metadata._nname(n): a for n, a in A.items()}
        my_albums = {artist_metadata._tnorm(r["album"]) for r in player_state.q("SELECT DISTINCT album FROM tracks") if r["album"]}
        my_songs = {(artist_metadata._nname(a), artist_metadata._tnorm(r["title"])) for r in player_state.q("SELECT artist, title FROM tracks") for a in artist_names.split_artists(r["artist"])}
        rng = random.Random(_today())
        top = [a for a in sorted(A.values(), key=lambda a: -a["score"]) if a["n"] >= 3][:40]
        seeds = top[:8] + rng.sample(top[8:], min(6, max(0, len(top) - 8)))
        per_seed, seen = [], set()
        for s in seeds:
            dz = _deezer_artist(s["name"], s["titles"])
            if not dz:
                continue
            lst = []
            for r in artist_metadata._dz(f"artist/{dz['id']}/related", limit=15).get("data", []):
                own = mine.get(artist_metadata._nname(r["name"]))
                if (own and own["n"] >= 8) or artist_names._nrm(r["name"]) in bl or r["id"] in seen:
                    continue
                seen.add(r["id"])
                lst.append({"id": r["id"], "name": r["name"], "because": [s["name"]]})
            rng.shuffle(lst)
            per_seed.append(lst)
        picks = []
        while len(picks) < 28 and any(per_seed):
            for lst in per_seed:
                if lst and len(picks) < 28:
                    picks.append(lst.pop(0))
        versions = re.compile(r"\b(remix|sped ?up|slowed|nightcore|live|en vivo|acoustic|instrumental|karaoke|mix\))", re.I)
        albums, tracks = [], []
        for c in picks:
            because = c["because"][0]
            try:
                als = [x for x in artist_metadata._dz(f"artist/{c['id']}/albums", limit=50).get("data", [])
                       if x.get("record_type") in ("album", "ep") and artist_metadata._tnorm(x["title"]) not in my_albums
                       and not re.search(r"\b(best of|greatest hits|the essential|collection|hits|anthology|live)\b", x["title"], re.I)]
                if als:
                    al = max(als, key=lambda x: x.get("fans") or 0)
                    albums.append({"id": al["id"], "title": al["title"], "artist": c["name"], "cover": al.get("cover_medium"),
                                   "cover_xl": al.get("cover_xl"), "year": (al.get("release_date") or "")[:4], "because": because})
                n = 0
                for t in artist_metadata._dz(f"artist/{c['id']}/top", limit=6).get("data", []):
                    if (artist_metadata._nname(c["name"]), artist_metadata._tnorm(t["title"])) in my_songs or n >= 2 or versions.search(t["title"]):
                        continue
                    tracks.append({"id": t["id"], "title": t["title"], "artist": c["name"], "album": t["album"]["title"],
                                   "cover": t["album"].get("cover_medium"), "duration": t.get("duration"), "because": because})
                    n += 1
            except Exception:
                continue
        data = {"date": _today(), "albums": albums[:20], "tracks": tracks[:30]}
        tmp = REC_F.with_suffix(f".{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False))
        os.replace(tmp, REC_F)
    except Exception as e:
        traceback.print_exc()
        rec_state["error"] = str(e)
    finally:
        rec_state["building"] = False


@router.get("/api/recs", dependencies=[Depends(downloader_bridge._require_downloader)])
def get_recs():
    try:
        data = json.loads(REC_F.read_text())
    except (OSError, ValueError):
        data = {"date": "", "albums": [], "tracks": []}
    if player_state.settings().get("online_recommendations") and data.get("date") != _today() and not rec_state["building"]:
        threading.Thread(target=build_recs, daemon=True).start()
        rec_state["building"] = True
    return data | {"building": rec_state["building"], "error": rec_state["error"]}


@router.post("/api/recs/refresh", dependencies=[Depends(downloader_bridge._require_downloader)])
def refresh_recs():
    if not rec_state["building"]:
        threading.Thread(target=build_recs, daemon=True).start()
        rec_state["building"] = True
    return {"building": True}


@router.get("/api/recs/album/{dzid}", dependencies=[Depends(downloader_bridge._require_downloader)])
def rec_album(dzid: int):
    al = artist_metadata._dz(f"album/{dzid}")
    return {"id": al["id"], "title": al["title"], "artist": al["artist"]["name"], "cover": al.get("cover_xl"),
            "date": al.get("release_date"), "year": (al.get("release_date") or "")[:4], "label": al.get("label"), "genres": [g["name"] for g in (al.get("genres") or {}).get("data", [])],
            "tracks": [{"id": t["id"], "title": t["title"], "duration": t["duration"], "artist": t["artist"]["name"]} for t in al["tracks"]["data"]]}


@router.get("/api/recs/preview/{dztrack}", dependencies=[Depends(downloader_bridge._require_downloader)])
def rec_preview(dztrack: int):
    """Deezer's 30 s links expire: they are requested on the spot."""
    return {"url": artist_metadata._dz(f"track/{dztrack}").get("preview")}


_artdisc_cache: dict[str, tuple] = {}


def _trim(cache, limit):
    while len(cache) > limit:
        cache.pop(next(iter(cache)), None)


_vers = re.compile(r"\b(remix|sped ?up|slowed|nightcore|live|en vivo|acoustic|instrumental|karaoke|mix\))", re.I)


@router.get("/api/artist-discover", dependencies=[Depends(downloader_bridge._require_downloader)])
def artist_discover(name: str):
    """Menu for an artist page: popular, releases, what's missing, similar."""
    ov = artist_metadata._ovr(name)
    key = name if ov else name.casefold()
    hit = _artdisc_cache.get(key)
    if hit and time.time() - hit[0] < 12 * 3600:
        return hit[1]
    try:
        rows = [r for r in player_state.q("SELECT id, artist, title, album FROM tracks WHERE artist LIKE ?", (f"%{name}%",))
                if name in artist_names.split_artists(r["artist"])]
        titles = [x for r in rows for x in (r["title"], r["album"]) if x]
        have = {}
        for r in rows:
            if r["title"]:
                have.setdefault(artist_metadata._tnorm(r["title"]), r["id"])
        my_albums = {artist_metadata._tnorm(r["album"]) for r in rows if r["album"]}
        if ov.get("block"):
            dza = None
        elif ov.get("dz"):
            dza = artist_metadata._dz(f"artist/{ov['dz']}")
        else:
            dza = _deezer_artist(name, titles)
        if not dza:
            out = {"found": False}
            _artdisc_cache[key] = (time.time(), out)
            _trim(_artdisc_cache, 128)
            return out
        aid = dza["id"]

        def tr(t, **extra):
            al = t.get("album") or {}
            return {"id": t["id"], "title": t["title"], "album": al.get("title"), "cover": al.get("cover_medium"),
                    "duration": t.get("duration"), "have": have.get(artist_metadata._tnorm(t["title"])), **extra}

        tops = artist_metadata._dz(f"artist/{aid}/top", limit=50).get("data", [])
        top, seen = [], set()
        for t in tops:
            if artist_metadata._tnorm(t["title"]) not in seen and len(top) < 10:
                seen.add(artist_metadata._tnorm(t["title"]))
                top.append(t)
        missing = [tr(t, artist=name) for t in tops
                   if artist_metadata._tnorm(t["title"]) not in have and artist_metadata._tnorm(t["title"]) not in seen and not _vers.search(t["title"])][:15]
        rel, seen_al = [], set()
        for a in sorted(artist_metadata._dz(f"artist/{aid}/albums", limit=50).get("data", []), key=lambda a: a.get("release_date") or "", reverse=True):
            if artist_metadata._tnorm(a["title"]) not in seen_al and len(rel) < 12:
                seen_al.add(artist_metadata._tnorm(a["title"]))
                rel.append(a)
        bl = blocked_artists.blocked_names()

        def own(n):
            return {artist_metadata._tnorm(r["title"]) for r in player_state.q("SELECT artist, title FROM tracks WHERE artist LIKE ?", (f"%{n}%",))
                    if n in artist_names.split_artists(r["artist"])}

        related, recs = [], []
        for i, r in enumerate(x for x in artist_metadata._dz(f"artist/{aid}/related", limit=12).get("data", []) if artist_names._nrm(x["name"]) not in bl):
            mine = own(r["name"])
            related.append({"id": r["id"], "name": r["name"], "picture": r.get("picture_medium"), "inlib": bool(mine)})
            n = 0
            for t in (artist_metadata._dz(f"artist/{r['id']}/top", limit=5).get("data", []) if i < 4 else []):
                if n >= 2 or artist_metadata._tnorm(t["title"]) in mine or _vers.search(t["title"]):
                    continue
                al = t.get("album") or {}
                recs.append({"id": t["id"], "title": t["title"], "artist": r["name"], "album": al.get("title"),
                             "cover": al.get("cover_medium"), "duration": t.get("duration"), "because": name})
                n += 1
        out = {"found": True, "fans": dza.get("nb_fan"), "top": [tr(t, artist=name) for t in top], "missing": missing,
               "releases": [{"id": a["id"], "title": a["title"], "cover": a.get("cover_medium"),
                             "date": a.get("release_date"), "year": (a.get("release_date") or "")[:4], "type": a.get("record_type"),
                             "have": artist_metadata._tnorm(a["title"]) in my_albums} for a in rel],
               "related": related, "recs": recs}
    except Exception as e:
        return {"found": False, "error": str(e)}
    _artdisc_cache[key] = (time.time(), out)
    _trim(_artdisc_cache, 128)
    return out


def _dz_track(t, al):
    return {"id": f"dz{t['id']}", "title": t["title"], "artists": [c["name"] for c in (t.get("contributors") or [t["artist"]])],
            "album": al["title"], "album_artists": [al["artist"]["name"]], "cover": al.get("cover_xl"),
            "release_date": al.get("release_date"), "total_tracks": al.get("nb_tracks"), "track_number": t.get("track_position"),
            "disc_number": t.get("disk_number") or 1, "duration_ms": (t.get("duration") or 0) * 1000,
            "explicit": bool(t.get("explicit_lyrics")), "isrc": t.get("isrc")}


def _rec_source(kind, dzid):
    """What AudioForge needs to download it: with Spotify data when possible (same tags as the rest)."""
    if kind == "album":
        al = artist_metadata._dz(f"album/{dzid}")
        r = downloader_bridge._addon.catalog_search("search", q=f'album:"{al["title"]}" artist:"{al["artist"]["name"]}"', type="album", limit=5) if downloader_bridge._addon else None
        for x in (r or {}).get("albums", {}).get("items", []):
            if artist_metadata._tnorm(x["name"]) == artist_metadata._tnorm(al["title"]) and any(artist_metadata._nname(a["name"]) == artist_metadata._nname(al["artist"]["name"]) for a in x["artists"]):
                try:
                    src = httpx.post(downloader_bridge.AF + "/api/resolve", json={"url": f"https://open.spotify.com/album/{x['id']}"}, timeout=120).json()
                    if src.get("tracks"):
                        return src
                except Exception:
                    break
        tracks = [_dz_track(artist_metadata._dz(f"track/{t['id']}"), al) for t in al["tracks"]["data"]]
        return {"kind": "album", "id": f"dz{dzid}", "name": al["title"], "cover": al.get("cover_xl"), "tracks": tracks}
    t = artist_metadata._dz(f"track/{dzid}")
    al = artist_metadata._dz(f"album/{t['album']['id']}")
    r = downloader_bridge._addon.catalog_search("search", q=f"isrc:{t.get('isrc')}", type="track", limit=5) if downloader_bridge._addon and t.get("isrc") else None
    for x in (r or {}).get("tracks", {}).get("items", []):
        if any(artist_metadata._nname(a["name"]) == artist_metadata._nname(t["artist"]["name"]) for a in x["artists"]):
            try:
                src = httpx.post(downloader_bridge.AF + "/api/resolve", json={"url": f"https://open.spotify.com/track/{x['id']}"}, timeout=60).json()
                if src.get("tracks"):
                    return src
            except Exception:
                break
    return {"kind": "track", "id": f"dz{dzid}", "name": t["title"], "cover": al.get("cover_xl"), "tracks": [_dz_track(t, al)]}


def _track_ids_for(items):
    """player ids for what was downloaded (or was already there)."""
    out = []
    for it in items:
        sp = it.get("spotify") or {}
        r = []
        if it.get("path"):
            r = player_state.q("SELECT id FROM tracks WHERE path=?", (it["path"],))
        if not r and re.fullmatch(r"[A-Za-z0-9]{22}", str(sp.get("id") or "")):
            r = player_state.q("SELECT id FROM tracks WHERE spotify=?", (sp["id"],))
        if not r and sp.get("isrc"):
            r = player_state.q("SELECT id FROM tracks WHERE upper(isrc)=?", (sp["isrc"].upper(),))
        if r:
            out.append(r[0]["id"])
    return out


rec_jobs: dict[str, dict] = {}


def _rec_run(key, kind, dzid):
    j = rec_jobs[key]
    try:
        if not downloader_bridge._af_up():
            raise RuntimeError(downloader_bridge._startup_error("AudioForge won't start"))
        j["state"] = player_state.tr("Preparing")
        src = _rec_source(kind, dzid)
        j.update(total=len(src["tracks"]), title=src["name"])
        r = httpx.post(downloader_bridge.AF + "/api/download", json={"source": src, "track_ids": [t["id"] for t in src["tracks"]]}, timeout=30)
        if r.status_code != 200:
            raise RuntimeError(r.json().get("detail") or r.text)
        af_id = r.json()["id"]
        j["state"] = "downloading"
        while True:
            time.sleep(3)
            job = next((x for x in httpx.get(downloader_bridge.AF + "/api/jobs", timeout=10).json() if x["id"] == af_id), None)
            if not job:
                raise RuntimeError(player_state.tr("AudioForge lost the job"))
            c = job["counts"]
            j["done"] = sum(v for k, v in c.items() if k not in downloader_bridge.DL_BUSY)
            if job["done"]:
                break
        j["state"] = player_state.tr("Adding to your library")
        time.sleep(4)
        library.scan()
        ids = _track_ids_for(httpx.get(f"{downloader_bridge.AF}/api/jobs/{af_id}/full", timeout=10).json()["items"])
        j.update(state="done" if ids else "not_found", ids=ids)
    except Exception as e:
        traceback.print_exc()
        j.update(state="error", error=str(e))


_rec_lock = threading.Lock()
_rec_pending = deque()
_rec_workers = 0


def _drain_recommendations():
    global _rec_workers
    while True:
        with _rec_lock:
            if not _rec_pending:
                _rec_workers -= 1
                return
            args = _rec_pending.popleft()
        _rec_run(*args)


@router.post("/api/recs/get", dependencies=[Depends(downloader_bridge._require_downloader)])
def rec_get(body: dict):
    kind, dzid = body.get("kind"), int(body.get("id") or 0)
    if kind not in ("album", "track") or not dzid:
        raise HTTPException(400)
    key = f"{kind}:{dzid}"
    global _rec_workers
    with _rec_lock:
        if key not in rec_jobs or rec_jobs[key]["state"] in ("error", "not_found"):
            rec_jobs[key] = {"key": key, "state": player_state.tr("Queued"), "done": 0, "total": 0, "title": body.get("title", ""), "ids": [], "error": ""}
            _rec_pending.append((key, kind, dzid))
            if _rec_workers < 2:
                _rec_workers += 1
                threading.Thread(target=_drain_recommendations, daemon=True).start()
    return rec_jobs[key]


@router.get("/api/recs/jobs", dependencies=[Depends(downloader_bridge._require_downloader)])
def rec_jobs_list():
    return rec_jobs


_KANA = re.compile(r"[぀-ヿ]")


_HANGUL = re.compile(r"[가-힯ᄀ-ᇿ]")


FAMILIES = {
    "Alternative Rock": ["alternative rock", "indie rock", "grunge", "britpop", "=alternative", "post-grunge", "art rock", "garage rock"],
    "Metal": ["metal"],
    "Hip hop": ["hip hop", "=rap", "trap", "horrorcore", "g-funk", "boom bap", "cloud rap", "gangsta rap", "pop rap"],
    "K-pop": ["k-pop", "korean", "k-indie"],
    "J-pop & J-rock": ["j-pop", "j-rock", "visual kei", "yakousei", "city pop", "shibuya-kei", "denpa", "anime", "vocaloid", "kawaii"],
    "Latin": ["latin", "reggaeton", "salsa", "bolero", "cumbia", "canción melódica", "bachata", "merengue", "mexican", "rock en español"],
    "Pop": ["=pop", "dance-pop", "electropop", "teen pop", "=pop rock", "art pop", "alternative pop"],
    "Indie & Dream Pop": ["indie pop", "dream pop", "shoegaze", "bedroom pop", "jangle pop", "slowcore", "noise pop", "hypnagogic pop"],
    "Electronic": ["electronic", "=electro", "house", "edm", "techno", "drum and bass", "future bass", "hyperpop", "breakcore", "idm", "trance", "uk garage", "breakbeat"],
    "R&B & Soul": ["r&b", "soul", "=funk", "new jack swing", "motown", "disco"],
    "Classic Rock": ["classic rock", "hard rock", "progressive rock", "psychedelic rock", "blues rock", "glam rock", "arena rock", "rock & roll", "rock and roll"],
    "Punk & Emo": ["punk", "emo", "post-hardcore", "post-punk"],
    "Jazz": ["jazz", "bossa nova", "swing", "big band"],
    "Soundtracks": ["soundtrack", "film scores", "chiptune", "cinematic", "orchestral", "musical"],
    "New Wave & Synth-pop": ["new wave", "synth-pop", "synthwave", "darkwave", "dark wave", "italo"],
}


MOODS = {
    "Energy": ["metal", "punk", "hard rock", "hardcore", "drum and bass", "edm", "electro house", "=trap", "breakcore", "hyperpop", "grunge", "rap rock", "big beat", "dubstep"],
    "Chill": ["bossa nova", "acoustic", "=folk", "indie folk", "dream pop", "slowcore", "ambient", "lo-fi", "=soul", "neo soul", "jazz pop", "city pop", "singer-songwriter", "bedroom pop", "chillwave", "downtempo", "soft rock", "easy listening"],
    "Focus": ["soundtrack", "film scores", "classical", "ambient", "post-rock", "instrumental", "=jazz", "hard bop", "cool jazz", "lo-fi hip hop", "idm", "cinematic", "orchestral", "chiptune"],
    "Party": ["=dance", "dance-pop", "disco", "=house", "reggaeton", "salsa", "=funk", "electropop", "k-pop", "eurodance", "edm", "latin pop", "hip house", "future funk", "cumbia"],
    "Late Night": ["trip hop", "dream pop", "shoegaze", "darkwave", "dark wave", "synthwave", "cloud rap", "alternative r&b", "yakousei", "chillwave", "gothic", "post-punk"],
    "Melancholy": ["slowcore", "=emo", "midwest emo", "ballad", "sadcore", "singer-songwriter", "indie folk", "shoegaze", "korean ballad"],
}


ONLY = {"fav": "Favorites only", "unplayed": "Never Played", "recent": "Just Added", "old": "Not played in a while",
        "hidden": "Hidden Gems", "top": "Your most played"}


_mixrows = {"key": None, "rows": [], "gfreq": Counter()}


def _kw_hit(gs: set, kws) -> bool:
    for k in kws:
        if k.startswith("="):
            if k[1:] in gs:
                return True
        elif any(k in g for g in gs):
            return True
    return False


def _family_hit(r, name):
    if name == "J-pop & J-rock" and r["jp"]:
        return True
    if name == "K-pop" and r["kr"]:
        return True
    return _kw_hit(r["gs"], FAMILIES[name])


def _rows_for_mixes():
    key = library.scan_state.get("last")
    if _mixrows["key"] == key and _mixrows["rows"]:
        return _mixrows["rows"]
    bl = blocked_artists.blocked_names()
    now = time.time()
    p30, pall, last = Counter(), Counter(), {}
    for r in player_state.q("SELECT path, ts FROM plays"):
        pall[r["path"]] += 1
        if r["ts"] > now - 30 * 86400:
            p30[r["path"]] += 1
        last[r["path"]] = max(last.get(r["path"], 0), r["ts"])
    favs = {r["path"] for r in player_state.q("SELECT path FROM favorites")}
    rows = []
    for r in player_state.q("SELECT id, path, title, artist, albumartist, album, genre, year, cover, added FROM tracks"):
        if blocked_artists.is_blocked(r, bl):
            continue
        txt = f"{r['title']} {r['artist']} {r['album']}"
        gs = {g.strip().lower() for g in (r["genre"] or "").split(",") if g.strip()}
        y = (r["year"] or "")[:4]
        rows.append({"id": r["id"], "path": r["path"], "arts": artist_names.split_artists(r["artist"]), "gs": gs, "cover": r["cover"],
                     "dec": int(y) // 10 * 10 if y.isdigit() and int(y) > 1900 else None, "added": r["added"] or 0,
                     "p30": p30[r["path"]], "pall": pall[r["path"]], "last": last.get(r["path"], 0), "fav": r["path"] in favs,
                     "jp": bool(KANA.search(txt)) or _kw_hit(gs, FAMILIES["J-pop & J-rock"]),
                     "kr": bool(_HANGUL.search(txt)) or _kw_hit(gs, FAMILIES["K-pop"])})
    acount = Counter(a for r in rows for a in r["arts"][:1])
    for r in rows:
        r["acount"] = acount[r["arts"][0]] if r["arts"] else 0
    _mixrows.update(key=key, rows=rows, gfreq=Counter(g for r in rows for g in r["gs"]))
    return rows


def _only_ok(r, only, now):
    if not only:
        return True
    return {"fav": r["fav"], "unplayed": r["pall"] == 0, "recent": r["added"] > now - 30 * 86400,
            "old": r["pall"] > 0 and r["last"] < now - 60 * 86400, "hidden": r["acount"] <= 4 and r["pall"] <= 1,
            "top": r["pall"] >= 3}.get(only, True)


def pick(spec: dict, seed) -> list[int]:
    """Songs for a recipe: genres/families/moods (any), artists (always in), decades and filter."""
    rows = _rows_for_mixes()
    rng = random.Random(seed)
    now = time.time()
    n = max(10, min(int(spec.get("n") or 50), 300))
    genres = {g.lower() for g in spec.get("genres") or []}
    fams = [_LEGACY_KEYS.get(f, f) for f in spec.get("families") or []]
    fams = [f for f in fams if f in FAMILIES]
    moods = [_LEGACY_KEYS.get(m, m) for m in spec.get("moods") or []]
    moods = [m for m in moods if m in MOODS]
    arts = set(spec.get("artists") or [])
    decs = {int(d) for d in spec.get("decades") or []}
    only = spec.get("only") or ""
    exclude = set(spec.get("exclude") or [])
    tagged = bool(genres or fams or moods)
    pool = []
    for r in rows:
        if r["id"] in exclude or (decs and r["dec"] not in decs) or not _only_ok(r, only, now):
            continue
        mine = bool(arts & set(r["arts"]))
        if not mine:
            if arts and not tagged:
                continue
            if tagged and not ((genres & r["gs"]) or any(_family_hit(r, f) for f in fams) or any(_kw_hit(r["gs"], MOODS[m]) for m in moods)):
                continue
        sc = rng.random() * 1.6 + 0.5 * math.log1p(r["p30"]) + 0.25 * math.log1p(r["pall"]) + (0.4 if r["fav"] else 0) + (0.8 if mine else 0)
        if only == "unplayed" or only == "hidden":
            sc = rng.random()
        pool.append((sc, r, mine))
    pool.sort(key=lambda x: -x[0])
    seedcap, cap = max(12, n // 4), max(3, n // 15)
    distinct = len({r["arts"][0] if r["arts"] else "" for _, r, _ in pool})
    cap = max(cap, -(-min(n, len(pool)) // max(distinct, 1)))
    per, out = Counter(), []
    for sc, r, mine in pool:
        a = r["arts"][0] if r["arts"] else ""
        if per[a] >= (seedcap if mine else cap):
            continue
        per[a] += 1
        out.append(r)
        if len(out) >= n:
            break
    by_path = {r["path"]: r["id"] for r in out}
    return [by_path[p] for p in playback.artist_spread_shuffle([r["path"] for r in out], rng)]


def _mix_face(ids):
    """Mix cover: the photo of the most frequent artist (or the most repeated cover)."""
    rows = {r["id"]: r for r in _rows_for_mixes()}
    arts = Counter(rows[i]["arts"][0] for i in ids if i in rows and rows[i]["arts"])
    photos = {r["name"]: r["key"] for r in player_state.q("SELECT name, key FROM artistimg WHERE key != ''")}
    for a, _ in arts.most_common(3):
        if photos.get(a):
            return photos[a], [x for x, _ in arts.most_common(4)]
    covers = Counter(rows[i]["cover"] for i in ids if i in rows and rows[i]["cover"])
    return (covers.most_common(1)[0][0] if covers else ""), [x for x, _ in arts.most_common(4)]


def _sub(names, extra=""):
    return (extra + " · " if extra else "") + ", ".join(names[:3]) + (player_state.tr(" and more") if names else "")


_mix_cache = {"key": None, "data": []}


def _disp(name: str) -> str:
    return player_state.tr(name)


def _why_tr(w: str) -> str:
    """Translate an analysis.py "why" reason (English) to the UI language."""
    if player_state.settings().get("lang") != "es" or not isinstance(w, str):
        return w
    for pat, es in _WHY_ES:
        m = re.match(pat, w)
        if m:
            return es.format(*m.groups())
    if all(p in _MOOD_ES for p in w.split(" and ")):
        return " y ".join(_MOOD_ES[p] for p in w.split(" and "))
    return player_state.tr(w)


def _mix_key():
    return _today(), library.scan_state.get("last"), len(rec_jobs), player_state.settings().get("lang")


def build_mixes():
    key = _mix_key()
    if _mix_cache["key"] == key:
        return _mix_cache["data"]
    rows = _rows_for_mixes()
    gfreq = _mixrows["gfreq"]
    A = _my_artists()
    photos = {r["name"]: r["key"] for r in player_state.q("SELECT name, key FROM artistimg WHERE key != ''")}
    out = []
    color = iter(range(10_000))

    size = len(rows)
    floor_you = max(6, min(15, size // 16))
    floor_group = max(6, min(25, size // 12))
    floor_decade = max(5, min(25, size // 20))

    def add(key, name, group, spec, sub="", cover=None, minimum=None):
        minimum = minimum or {"you": floor_you, "decade": floor_decade}.get(group, floor_group)
        ids = pick(spec, f"{_today()}-{key}")
        if len(ids) < minimum:
            return
        face, names = _mix_face(ids)
        out.append({"key": key, "name": name, "group": group, "kind": group, "color": next(color), "spec": spec,
                    "sub": sub or _sub(names), "cover": cover or face, "ids": ids})

    def key_genres(a, k=2):
        cand = [(c * math.log(len(rows) / gfreq[g.lower()]), g) for g, c in a["genres"].items()
                if c >= max(2, .15 * a["n"]) and gfreq.get(g.lower())]
        return [g for _, g in sorted(cand, reverse=True)[:k]]
    used, seeds = set(), []
    for a in sorted(A.values(), key=lambda a: -a["score"]):
        if a["n"] < 6:
            continue
        g = (key_genres(a, 1) or [None])[0]
        if g and g in used:
            continue
        used.add(g)
        seeds.append(a)
        if len(seeds) == 6:
            break
    for i, s in enumerate(seeds):
        ids = pick({"artists": [s["name"]], "genres": key_genres(s)}, f"{_today()}-{s['name']}")
        if len(ids) < 15:
            continue
        _, names = _mix_face(ids)
        others = [x for x in names if x != s["name"]][:2]
        out.append({"key": f"daily{i + 1}", "name": player_state.tr("Daily Mix {n}", n=i + 1), "group": "daily", "kind": "daily", "color": next(color),
                    "spec": {"artists": [s["name"]], "genres": key_genres(s)},
                    "sub": ", ".join([s["name"]] + others) + player_state.tr(" and more"),
                    "cover": photos.get(s["name"]) or (s["covers"].most_common(1)[0][0] if s["covers"] else ""), "ids": ids})
    for m in MOODS:
        add("mood-" + m, _disp(m), "mood", {"moods": [m]})
    fam_score = []
    for f in FAMILIES:
        hit = [r for r in rows if _family_hit(r, f)]
        if len(hit) >= floor_group:
            fam_score.append((len(hit) + 4 * sum(r["p30"] for r in hit), f))
    for _, f in sorted(fam_score, reverse=True)[:10]:
        add("fam-" + f, player_state.tr("{name} Mix", name=_disp(f)), "genre", {"families": [f]})
    decs = Counter(r["dec"] for r in rows if r["dec"])
    for d in sorted(d for d, c in decs.items() if c >= floor_decade):
        name = player_state.tr("The {d}s", d=str(d)[2:] if d < 2000 else d)
        add(f"dec{d}", name, "decade", {"decades": [d]})
    rep = sorted((r for r in rows if r["p30"] >= 2), key=lambda r: -r["p30"])[:50]
    if len(rep) >= max(5, floor_you - 5):
        out.append({"key": "repeat", "name": player_state.tr("On Repeat"), "group": "you", "kind": "repeat", "color": next(color),
                    "sub": player_state.tr("What you've played the most this month"), "cover": rep[0]["cover"], "ids": [r["id"] for r in rep]})
    add("rediscover", player_state.tr("Rediscover"), "you", {"only": "old"}, player_state.tr("Yours, not played in a long time"))
    add("recent", player_state.tr("Just Added"), "you", {"only": "recent"}, player_state.tr("The latest arrivals in your library"))
    add("unplayed", player_state.tr("Never Played"), "you", {"only": "unplayed"}, player_state.tr("In your library and never played"))
    add("hidden", player_state.tr("Hidden Gems"), "you", {"only": "hidden"}, player_state.tr("Artists you barely have anything from"))
    add("favmix", player_state.tr("Your Favorites, Shuffled"), "you", {"only": "fav"}, player_state.tr("Songs with ♥, in a different order every day"))
    _mix_cache.update(key=key, data=out)
    return out


_mix_refresh = threading.Lock()


def _refresh_mixes():
    with _mix_refresh:
        build_mixes()


def warm_mixes():
    threading.Thread(target=_refresh_mixes, daemon=True).start()


@router.get("/api/mixes")
def get_mixes():
    if _mix_cache["data"] and _mix_cache["key"] != _mix_key():
        if not _mix_refresh.locked():
            threading.Thread(target=_refresh_mixes, daemon=True).start()
        return _mix_cache["data"]
    with _mix_refresh:
        return build_mixes()


@router.post("/api/mixes/reroll")
def reroll_mix(body: dict):
    """"Another mix": the same recipe with another seed."""
    m = next((x for x in build_mixes() if x["key"] == body.get("key")), None)
    if not m:
        raise HTTPException(404)
    if not m.get("spec"):
        rng = random.Random()
        ids = list(m["ids"])
        rng.shuffle(ids)
    else:
        ids = pick(m["spec"], random.random())
    m["ids"] = ids
    m["cover"] = m["cover"] if m["group"] == "daily" else _mix_face(ids)[0] or m["cover"]
    return m


@router.get("/api/mixes/options")
def mix_options():
    rows = _rows_for_mixes()
    gf = Counter()
    for r in rows:
        gf.update(r["gs"])
    names = {}
    for r in player_state.q("SELECT genre FROM tracks"):
        for g in (r["genre"] or "").split(","):
            if g.strip():
                names.setdefault(g.strip().lower(), g.strip())
    decs = Counter(r["dec"] for r in rows if r["dec"])
    return {"families": [{"name": f, "label": _disp(f), "n": sum(_family_hit(r, f) for r in rows)} for f in FAMILIES],
            "moods": [{"name": m, "label": _disp(m), "n": sum(_kw_hit(r["gs"], MOODS[m]) for r in rows)} for m in MOODS],
            "genres": [{"name": names.get(g, g), "n": c} for g, c in gf.most_common(120) if c >= 5],
            "decades": [{"d": d, "n": decs[d]} for d in sorted(decs) if decs[d] >= 5],
            "only": [{"k": k, "name": player_state.tr(v)} for k, v in ONLY.items()]}


@router.post("/api/mixes/custom")
def custom_mix(spec: dict):
    ids = pick(spec, random.random())
    face, names = _mix_face(ids) if ids else ("", [])
    return {"ids": ids, "cover": face, "sub": _sub(names)}


@router.get("/api/radio")
def radio(artist: str = "", id: int = 0):
    """Radio: the artist (or song) and what resembles it in your library, by its distinctive genres."""
    rows = _rows_for_mixes()
    gfreq = _mixrows["gfreq"]
    if id:
        r = next((x for x in rows if x["id"] == id), None)
        if not r:
            raise HTTPException(404)
        seed_arts = r["arts"][:1]
        gs = sorted(r["gs"], key=lambda g: gfreq.get(g, 1))[:3]
        name = player_state.tr("{name} Radio", name=player_state.q("SELECT title FROM tracks WHERE id=?", (id,))[0]["title"] or player_state.tr("the song"))
    else:
        mine = [x for x in rows if artist in x["arts"]]
        if not mine:
            raise HTTPException(404)
        gc = Counter(g for x in mine for g in x["gs"])
        cand = [(c * math.log(len(rows) / gfreq[g]), g) for g, c in gc.items() if c >= max(1, .15 * len(mine)) and gfreq.get(g)]
        gs = [g for _, g in sorted(cand, reverse=True)[:3]]
        seed_arts, name = [artist], player_state.tr("{name} Radio", name=artist)
    ids = pick({"artists": seed_arts, "genres": gs, "n": 60}, random.random())
    if id and id in ids:
        ids.remove(id)
    if id:
        ids.insert(0, id)
    face, names = _mix_face(ids)
    return {"name": name, "ids": ids, "cover": face, "sub": _sub(names, " · ".join(g.title() for g in gs[:2]))}


def _rows_with(items):
    """[{path, score, why}] → the usual song rows + score + why (same order)."""
    if not items:
        return []
    ph = ",".join("?" * len(items))
    rows = {r["path"]: r for r in player_state.q(f"SELECT {player_state.COLS}, path FROM tracks WHERE path IN ({ph})", [x["path"] for x in items])}
    out = []
    for x in items:
        r = rows.get(x["path"])
        if r:
            r = dict(r); r.pop("path", None)
            metadata = {k: x[k] for k in ("styles", "original_year", "instrumental", "mood_fit") if k in x}
            out.append(r | metadata | {"score": x.get("score"), "why": [_why_tr(w) for w in x.get("why") or []]})
    return out


def _path_of(id_: int) -> str:
    r = player_state.q("SELECT path FROM tracks WHERE id=?", (int(id_),))
    if not r:
        raise HTTPException(404)
    return r[0]["path"]


def _strict(v):
    return max(0.0, min(1.0, float(player_state.settings().get("sim_strict", .8) if v is None else v)))


@router.get("/api/similar")
def similar(id: int, strict: float | None = None):
    path = _path_of(id)
    if path not in analysis._analysis_map():
        analysis._ensure_analyzed(path)
    st = analysis.status()
    items = analysis.similar_local(path, strict=_strict(strict), n=25, is_blocked=blocked_artists._isb)
    analyzed = path in analysis._analysis_map()
    return {"items": _rows_with(items), "analyzed": analyzed, "status": st}


@router.get("/api/similar/remote", dependencies=[Depends(downloader_bridge._require_downloader)])
def similar_remote(id: int, strict: float | None = None):
    s = player_state.settings()
    items = analysis.similar_remote(_path_of(id), strict=_strict(strict), n=15, is_blocked=blocked_artists._isb,
                                    lastfm_key=s.get("lastfm_key") or None)
    return {"items": items, "error": analysis.last_error()}


_GYM_JOKE = re.compile(r"\b(?:gym|gimnasio)\s+bien\s+pesad[oa]s?\b")


def _gym_joke(text):
    plain = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return "jpop alegre y fiestero" if _GYM_JOKE.search(plain) else None


@router.post("/api/playlist/build")
def playlist_build(body: dict):
    spec = dict(body or {})
    joke = _gym_joke(spec.get("text") if isinstance(spec.get("text"), str) else "")
    if joke:
        spec["text"] = joke
    if not downloader_bridge.DOWNLOADER_AVAILABLE:
        spec["new_ratio"] = 0
    settings = player_state.settings()
    spec.setdefault("strict", settings.get("sim_strict", .8))
    if spec.get("artist_ids"):
        spec["artists"] = list(spec.get("artists") or []) + list(spec.pop("artist_ids"))
    for key in ("_existing_paths", "_replace_index"):
        spec.pop(key, None)
    if "intent" in spec:
        try:
            spec["intent"] = playlist_assistant.validate_intent(spec["intent"])
        except ValueError:
            raise HTTPException(422, "Invalid playlist intent")
    if "replace" in spec:
        ids, index = spec.get("existing_ids"), spec["replace"]
        if (not isinstance(ids, list) or not 1 <= len(ids) <= 200 or
                any(type(i) is not int or not 0 < i < 2**63 for i in ids) or
                type(index) is not int or not 0 <= index < len(ids)):
            raise HTTPException(422, "Invalid replacement request")
        paths = {r["id"]: r["path"] for r in player_state.q(
            f"SELECT id, path FROM tracks WHERE id IN ({','.join('?' for _ in ids)})", ids)}
        if any(i not in paths for i in ids):
            raise HTTPException(404, "Song not found")
        spec.update(_existing_paths=[paths[i] for i in ids], _replace_index=index)
    if not spec.get("text") and "intent" not in spec and not spec.get("new_ratio"):
        spec["intent"] = {}
    blocked = blocked_artists.blocked_names()
    res = analysis.build_playlist(spec, is_blocked=(lambda row: blocked_artists.is_blocked(row, blocked))
                                  if blocked else None,
                                  llm=lambda text, catalog: playlist_phrase_model.parse_local(text, catalog, settings))
    if res.get("error") == "phrase_not_understood":
        return {"error": res["error"], "spec": res["spec"],
                "message": player_state.tr("I didn't understand the phrase. Try “quiet jazz for reading” or “rock from the 90s”.")}
    if res.get("error"):
        return {"error": res["error"], "spec": res.get("spec")}
    details = res.get("details", [{"path": p} for p in res.get("paths") or []])
    items = _rows_with(details)
    interpretation = res.get("interpretation")
    notices = []
    missing = set(res.get("missing_genres", []))
    if interpretation:
        labels = []
        for index, chip in enumerate(interpretation["chips"]):
            name = chip.get("name", chip.get("value"))
            if chip["key"] == "exclude" and chip["field"] != "artists":
                name = player_state.tr(str(name))
            label = player_state.tr(chip["label"], name=name)
            if chip.get("range"):
                start, end = chip["range"]
                label += f" ({start}–{end})" if end != 9999 else f" (≥{start})"
            chip["text"] = label
            labels.append(label)
            if chip["key"] == "genres" and chip["value"] in missing:
                notice = "Your library has no {name} tracks"
                notices.append({"label": notice, "name": chip["value"], "chip": index,
                                "text": player_state.tr(notice, name=label)})
        interpretation["summary"] = " · ".join(labels)
        if joke:
            interpretation["summary"] = "💪 " + player_state.tr("Heavy gym session") + " · " + interpretation["summary"]
    relaxed = res.get("relaxed", [])
    return {"items": items, "remote": res.get("remote") or [], "spec": res.get("spec"),
            "interpretation": interpretation, "notices": notices,
            "relaxed": [player_state.tr(r) for r in relaxed], "relaxed_labels": relaxed}


@router.post("/api/playlist/build/save")
def playlist_build_save(body: dict):
    name = (body.get("name") or "").strip() or player_state.tr("New playlist")
    paths = library._paths([int(i) for i in body.get("ids") or []])
    with player_state._db_lock, player_state.db:
        cur = player_state.db.execute("INSERT INTO playlists(name, created) VALUES(?,?)", (name, time.time()))
        pid, now = cur.lastrowid, time.time()
        player_state.db.executemany("INSERT INTO playlist_items(pid, path, pos, added) VALUES(?,?,?,?)",
                       [(pid, p, i, now) for i, p in enumerate(paths)])
    return {"id": pid, "name": name, "n": len(paths)}


@router.get("/api/missing", dependencies=[Depends(downloader_bridge._require_downloader)])
def missing_tracks():
    return analysis.missing(n=12, is_blocked=blocked_artists._isb)


@router.post("/api/album/full", dependencies=[Depends(downloader_bridge._require_downloader)])
def album_full(body: dict):
    """{ids} of your songs from an album → the album's full track list including the ones you're missing."""
    ids = [int(i) for i in body.get("ids") or []][:200]
    if not ids:
        return {"tracks": []}
    rows = player_state.q(f"SELECT id, title, isrc, artist, albumartist, album FROM tracks WHERE id IN ({','.join('?' * len(ids))})", ids)
    if not rows:
        return {"tracks": []}
    r0 = rows[0]
    return analysis.album_full(rows, r0["album"] or "", r0["albumartist"] or r0["artist"] or "")


@router.get("/api/analysis/status")
def analysis_status():
    return analysis.status()


@router.post("/api/analysis/start")
def analysis_start():
    return analysis.start_worker()


_kick_t = threading.Timer(120, library._analysis_kick)


_kick_t.daemon = True


_kick_t.start()


@router.post("/api/dl/have", dependencies=[Depends(downloader_bridge._require_downloader)])
def dl_have(body: dict):
    """Which songs of a Spotify list you already have (same link, same ISRC or same artist + title ±3 s)."""
    sp, isrc, names = set(), set(), {}
    for r in player_state.q("SELECT spotify, isrc, artist, title, duration FROM tracks"):
        if r["spotify"]:
            sp.add(r["spotify"])
        if r["isrc"]:
            isrc.add(r["isrc"].upper())
        for a in artist_names.split_artists(r["artist"])[:1]:
            names.setdefault((artist_metadata._nname(a), artist_metadata._tnorm(r["title"])), []).append(r["duration"] or 0)
    have = []
    for t in body.get("tracks") or []:
        d = (t.get("duration_ms") or 0) / 1000
        k = (artist_metadata._nname((t.get("artists") or [""])[0]), artist_metadata._tnorm(t.get("title") or ""))
        if t.get("id") in sp or (t.get("isrc") or "").upper() in isrc or any(abs(x - d) <= 3 for x in names.get(k, [])):
            have.append(t["id"])
    return {"have": have}


dl_done: dict[str, list] = {}


@router.post("/api/dl/done/{jid}", dependencies=[Depends(downloader_bridge._require_downloader)])
def dl_finished(jid: int, name: str = ""):
    """An AudioForge job finished: read the new files and return their ids so they can be played.
    (AudioForge restarts counting from 1 when restarted: that's why the key also includes the name.)"""
    k = f"{jid}:{name}"
    if k not in dl_done:
        if not downloader_bridge._af_up():
            raise HTTPException(503, downloader_bridge._startup_error("AudioForge is not starting"))
        job = httpx.get(f"{downloader_bridge.AF}/api/jobs/{jid}/full", timeout=30).json()
        time.sleep(2)
        library.scan()
        dl_done[k] = _track_ids_for(job.get("items") or [])
    return {"ids": dl_done[k]}
