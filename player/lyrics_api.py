import functools
import math
import os
import sqlite3
import time
from pathlib import Path

import httpx
import mutagen
from fastapi import APIRouter, HTTPException

import artist_metadata
import artist_names
import disk_runtime
import downloader_bridge
import library
import libtools
import lrc
import lyrics_files
import lyrics_translate
import player_state
from applications import app
from romaji import KANA, to_romaji


router = APIRouter(dependency_overrides_provider=app)


TRANSLATE_LANGS = ("es", "en", "pt", "fr", "de", "it", "ja", "ko")


player_state.db.execute("CREATE TABLE IF NOT EXISTS lyrics_artist_gender(name TEXT PRIMARY KEY, gender TEXT, expires REAL)")


def _lookup_lyrics_artist_gender(name):
    override = artist_metadata._ovr(name)
    if override.get("block"):
        return None
    if override.get("gender") in ("female", "male"):
        return override["gender"]
    if mbid := override.get("mbid"):
        artist = artist_metadata._mb(f"artist/{mbid}", timeout=2, inc="artist-rels")
    else:
        escaped = name.replace("\\", "\\\\").replace('"', '\\"')
        matches = artist_metadata._mb("artist", timeout=2, query=f'artist:"{escaped}"', limit=10).get("artists", [])
        exact = [item for item in matches if item.get("name", "").casefold() == name.casefold()]
        if len(exact) != 1:
            return None
        artist = exact[0]
    if artist.get("type") != "Group":
        gender = (artist.get("gender") or "").casefold()
        return gender if gender in ("female", "male") else None

    if "relations" not in artist:
        artist = artist_metadata._mb(f"artist/{artist['id']}", timeout=2, inc="artist-rels")
    members = [rel for rel in artist.get("relations", [])
               if rel.get("type") == "member of band" and rel.get("direction") == "backward"]
    active = [rel for rel in members if not rel.get("ended")]
    ids = sorted({rel["artist"]["id"] for rel in active or members})
    if not ids or len(ids) > 100:
        return None
    results = artist_metadata._mb("artist", timeout=2, query=" OR ".join(f"arid:{mid}" for mid in ids),
                  limit=len(ids)).get("artists", [])
    genders = {item["id"]: (item.get("gender") or "").casefold() for item in results}
    return lyrics_translate.majority_gender([genders.get(mid) for mid in ids])


def _lyrics_artist_gender(name):
    key = name.casefold()
    try:
        cached = player_state.q("SELECT gender FROM lyrics_artist_gender WHERE name=? AND expires>?", (key, time.time()))
        if cached:
            return cached[0]["gender"]
        ttl = 30 * 86400
        try:
            gender = _lookup_lyrics_artist_gender(name)
        except (httpx.HTTPError, ValueError, LookupError, TypeError, AttributeError) as e:
            player_state._log(f"lyrics artist lookup failed: {e!r}")
            gender, ttl = None, 300
        with player_state._db_lock:
            now = time.time()
            player_state.db.execute("INSERT OR REPLACE INTO lyrics_artist_gender VALUES(?,?,?)",
                                    (key, gender, now + ttl))
            player_state.db.execute(
                "DELETE FROM lyrics_artist_gender WHERE expires <= ? OR name IN "
                "(SELECT name FROM lyrics_artist_gender ORDER BY expires DESC LIMIT -1 OFFSET 4096)", (now,))
            player_state.db.commit()
        return gender
    except sqlite3.Error as e:
        player_state._log(f"lyrics artist cache failed: {e!r}")
        return None


DEEPL_LANG = {"es": "ES", "en": "EN-US", "pt": "PT-BR", "fr": "FR", "de": "DE", "it": "IT", "ja": "JA", "ko": "KO"}


def _deepl(lines, lang, context, hints=()):
    key = player_state.settings().get("deepl_key")
    if not key:
        raise ValueError("DeepL key missing")
    body = {"text": lines, "target_lang": DEEPL_LANG[lang], "context": context,
            "tag_handling": "xml", "ignore_tags": [lyrics_translate.KEEP_TAG]}
    if hints:
        body["custom_instructions"] = list(hints)
    r = httpx.post("https://api-free.deepl.com/v2/translate" if key.endswith(":fx") else "https://api.deepl.com/v2/translate",
                   headers={"Authorization": f"DeepL-Auth-Key {key}"}, json=body, timeout=30)
    r.raise_for_status()
    return [t["text"] for t in r.json()["translations"]]


@functools.lru_cache(maxsize=256)
def translate_lyrics(text, lang, names=(), gender=None):
    hints = lyrics_translate.idiom_hints(text, lang)
    if lang == "es" and gender == "female":
        hints = [lyrics_translate.FEMININE_HINT, *hints[:9]]
    return lyrics_translate.translate_lines(text, lambda lines, context: _deepl(lines, lang, context, hints), names)


@router.get("/api/lyrics/{tid}")
def lyrics(tid: int, romaji: int = 0, translate: str = ""):
    if translate and translate not in TRANSLATE_LANGS:
        raise HTTPException(400, player_state.tr("Language not supported"))
    r = _lyrics(tid)
    jp = bool(KANA.search(r["text"]))
    if romaji and jp:
        r["text"] = to_romaji(r["text"])
    elif translate and r["text"].strip():
        try:
            row = player_state.q("SELECT artist, albumartist, title, album FROM tracks WHERE id=?", (tid,))
            track = row[0] if row else None
            gender = lyrics_translate.track_gender(track, _lyrics_artist_gender, artist_names.split_artists) if translate == "es" else None
            r["text"] = translate_lyrics(r["text"], translate, lyrics_translate.track_names(track), gender)
        except (httpx.HTTPError, ValueError, LookupError, TypeError) as e:
            player_state._log(f"lyrics translate failed: {e!r}")
            raise HTTPException(502, player_state.tr("Could not translate the lyrics")) from e
    return r | {"japanese": jp}


@router.put("/api/lyrics/{tid}")
def save_lyrics(tid: int, body: dict):
    audio = library._track_file(tid)
    lp = lyrics_files.lrc_path(audio)
    if not _library_lyrics_path(lp):
        raise HTTPException(400, player_state.tr("That file is outside the library"))
    text = str(body.get("text") or "").replace("\r\n", "\n").strip("\n")
    if lp.exists():
        backup = lp.with_name(lp.name + ".bak")
        if _library_lyrics_path(backup):
            player_state._atomic_write(backup, lp.read_bytes())
    if text.strip():
        lp.parent.mkdir(exist_ok=True)
        player_state._atomic_write(lp, (text + "\n").encode())
    else:
        lp.unlink(missing_ok=True)
    with player_state._db_lock:
        player_state.db.execute("UPDATE tracks SET lyrics=? WHERE id=?", (int(bool(text.strip())), tid))
        player_state.db.commit()
    player_state._log(f"lyrics saved: {lp}")
    return {"ok": True}


@router.post("/api/lyrics/shift")
def shift_lyrics(body: dict):
    """{text, ms}: the same LRC text with every time tag moved ``ms`` milliseconds (the editor's «+/- 0.5 s»)."""
    try:
        ms = float(body.get("ms") or 0)
        if not math.isfinite(ms):
            raise ValueError
        return {"text": lrc.shift_lrc(str(body.get("text") or ""), ms / 1000)}
    except (TypeError, ValueError, OverflowError):
        raise HTTPException(400)


def _library_lyrics_path(path: Path) -> bool:
    s = player_state.settings()
    roots = [disk_runtime._physical_path(root) for root in s["folders"]]
    roots.extend(Path(os.path.expanduser(source["path"])) for source in lyrics_files._lyrics_sources(s)
                 if source["kind"] == "folder" and source["enabled"])
    return libtools.inside(path, roots)


def _lyrics(tid: int):
    rows = player_state.q("SELECT path, album, title, artist, duration, isrc FROM tracks WHERE id=?", (tid,))
    if not rows:
        raise HTTPException(404)
    track = dict(rows[0])
    if lyrics_files.no_lyrics(track["album"], track["path"]):
        return {"text": ""}
    audio = library._track_file(tid)
    s = player_state.settings()
    for source in lyrics_files._lyrics_sources(s):
        if not source["enabled"]:
            continue
        kind = source["kind"]
        if kind in ("folder", "sidecar"):
            roots = ([Path(os.path.expanduser(source["path"]))] if kind == "folder"
                     else [disk_runtime._physical_path(root) for root in s["folders"]])
            text = _read_lyrics_files(lyrics_files._source_lyrics_paths(source, audio), roots)
        elif kind == "embedded":
            text = _embedded_lyrics(audio)
        elif kind == "lrclib":
            text = _lrclib_lyrics(track)
        else:
            text = _tidal_lyrics(track)
        if isinstance(text, str) and text.strip():
            return {"text": text}
    return {"text": ""}


def _read_lyrics_files(paths, roots):
    for path in paths:
        if not libtools.inside(path, roots) or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        if text.strip():
            return text
    return ""


def _lrclib_lyrics(track):
    artists = artist_names.split_artists(track["artist"])
    params = {"artist_name": artists[0] if artists else "", "track_name": track["title"],
              "album_name": track["album"] or "", "duration": round(track["duration"] or 0)}
    try:
        response = httpx.get("https://lrclib.net/api/get", params=params, timeout=5)
        if response.status_code == 200:
            result = response.json()
            return result.get("syncedLyrics") or result.get("plainLyrics") or ""
        if response.status_code == 404:
            params = {key: params[key] for key in ("artist_name", "track_name")}
            response = httpx.get("https://lrclib.net/api/search", params=params, timeout=5)
            if response.status_code == 200:
                hits = [hit for hit in response.json() if not hit.get("instrumental")
                        and abs((hit.get("duration") or 0) - (track["duration"] or 0)) <= 3
                        and artist_names._nrm(hit.get("trackName")) == artist_names._nrm(track["title"])
                        and artist_names._nrm(hit.get("artistName")) == artist_names._nrm(params["artist_name"])]
                hits.sort(key=lambda hit: not hit.get("syncedLyrics"))
                if hits:
                    return hits[0].get("syncedLyrics") or hits[0].get("plainLyrics") or ""
    except (httpx.HTTPError, AttributeError, TypeError, ValueError):
        pass
    return ""


def _tidal_lyrics(track):
    if downloader_bridge._addon is None:
        return ""
    try:
        from audioforge import tidal
        link, _ = downloader_bridge._addon.tidal_link(track, artist_names.split_artists, player_state.tr)
        if link:
            lyrics = tidal.session.track(int(link.rsplit("/", 1)[-1])).lyrics()
            return lyrics.subtitles or lyrics.text or ""
    except Exception as exc:
        player_state._log(f"Tidal lyrics lookup failed: {type(exc).__name__}")
    return ""


def _embedded_lyrics(p):
    ext = p.suffix.lower()
    try:
        f = mutagen.File(p)
        if ext in (".flac", ".opus", ".ogg"):
            txt = (f.get("lyrics") or [""])[0]
        elif ext == ".m4a":
            txt = (f.tags.get("\xa9lyr") or [""])[0]
        elif ext == ".mp3":
            txt = "\n".join(str(x) for x in f.tags.getall("USLT"))
        else:
            txt = ""
    except Exception:
        txt = ""
    return txt
