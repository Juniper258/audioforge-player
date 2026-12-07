"""Similar songs for AudioForge Player (function library only).

Reads `analysis.db` (written by analyze_worker.py) and `library.db` (read only).
Phase 2 imports it from server.py; it starts nothing on its own.

Everything that goes online uses httpx, short timeouts and never blows up:
without network it returns an empty list (or a dict with "error").
"""
from __future__ import annotations

import difflib
import hashlib
import json
import math
import os
import re
import sqlite3
import subprocess
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np

import store  # noqa: E402

DATA = store.data_dir()
ANALYSIS_DB = Path(os.environ.get("AF_ANALYSIS_DB", DATA / "analysis.db"))
LIBRARY_DB = Path(os.environ.get("AF_LIBRARY_DB", DATA / "library.db"))
PIDFILE = Path(os.environ.get("AF_ANALYSIS_PID", DATA / "analysis-worker.pid"))
LOGFILE = Path(os.environ.get("AF_ANALYSIS_LOG", store.cache_dir() / "logs/analysis.log"))
WORKER = Path(os.environ.get("AF_ANALYZER_WORKER", Path(__file__).with_name("analyze_worker.py")))
ANALYZER_PY = Path(os.environ.get("AF_ANALYZER_PYTHON",
                                  Path(__file__).resolve().parent.parent
                                  / ("analyzer-venv/Scripts/python.exe" if os.name == "nt"
                                     else "analyzer-venv/bin/python")))
VER = 1
E_CORES = "8-11"


def _worker_prefix():
    if os.name == "nt":
        return []
    return ["nice", "-n", "19", "ionice", "-c3", "taskset", "-c", E_CORES]


def _windows_creationflags():
    return 0x08000000 if os.name == "nt" else 0


_windows_worker = None


def _thresholds(strict: float, margin: bool = False) -> dict:
    s = max(0.0, min(1.0, float(strict)))
    t = {
        "cos": 0.60 + 0.18 * s,
        "bpm": 0.17 - 0.06 * s,
        "energy": 0.34 - 0.18 * s,
        "dance": 0.42 - 0.15 * s,
        "mood": 0.72 + 0.16 * s,
        "voice": 0.50 - 0.20 * s,
        "style_n": 3,
    }
    if margin:
        t["cos"] = max(0.45, t["cos"] - 0.16)
        t["bpm"] = min(0.16, t["bpm"] * 1.6)
        t["energy"] = min(0.40, t["energy"] * 1.6)
        t["dance"] = min(0.45, t["dance"] * 1.6)
        t["mood"] -= 0.04
        t["voice"] += 0.10
        t["style_n"] = 5
    return t


CACHE_TTL_REMOTE = 14 * 86400
CACHE_TTL_MISSING = 86400
MAX_PREVIEWS = 40

_last_errors: list[str] = []
_emb_cache: dict = {"key": None, "paths": [], "mat": None}
_emb_lock = threading.Lock()


def _nrm(s) -> str:
    s = "".join(c for c in unicodedata.normalize("NFKD", s or "")
                if not unicodedata.combining(c))
    return " ".join(s.casefold().replace("$", "s").split())


def _norm_title(s) -> str:
    s = _nrm(s)
    s = re.sub(r"\s*[\(\[].*?[\)\]]", " ", s)
    s = re.sub(r"\s*-\s*(remaster(ed)?|deluxe|bonus|single|radio edit|live).*$", " ", s)
    s = re.sub(r"\b(feat\.?|ft\.?|featuring|with)\b.*$", " ", s)
    return " ".join(re.sub(r"[^0-9a-z]+", " ", s).split())


def _f(x, default=None):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def _dec(x) -> str:
    return f"{x:.2f}"


def _settings() -> dict:
    return store.read_settings(Path(os.environ.get("AF_SETTINGS_DIR", DATA)), {})


def _blocked(row, is_blocked) -> bool:
    if is_blocked is None:
        return False
    try:
        return bool(is_blocked(row))
    except Exception:
        return False


def _connect(path: Path, create: bool = False) -> sqlite3.Connection:
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(path, timeout=30)
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA busy_timeout=30000")
        c.execute("""CREATE TABLE IF NOT EXISTS tracks(
            path TEXT PRIMARY KEY, mtime REAL NOT NULL, ver INTEGER NOT NULL,
            dur REAL, emb BLOB, dim INTEGER, bpm REAL, bpm_conf REAL,
            key TEXT, scale TEXT, key_strength REAL, loudness REAL, energy REAL,
            dance REAL, mood_happy REAL, mood_sad REAL, mood_aggr REAL,
            mood_relax REAL, mood_party REAL, voice REAL, female REAL,
            approach REAL, engage REAL, styles TEXT, ok INTEGER NOT NULL DEFAULT 1,
            err TEXT, ts REAL)""")
        c.execute("CREATE TABLE IF NOT EXISTS cache(key TEXT PRIMARY KEY, ts REAL, data TEXT)")
        c.commit()
        return c
    c = sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True, timeout=30)
    c.row_factory = sqlite3.Row
    return c


def _analysis_conn() -> sqlite3.Connection | None:
    if not ANALYSIS_DB.exists():
        return None
    try:
        return _connect(ANALYSIS_DB)
    except sqlite3.Error:
        return None


def _lib_conn() -> sqlite3.Connection | None:
    if not LIBRARY_DB.exists():
        return None
    try:
        return _connect(LIBRARY_DB)
    except sqlite3.Error:
        return None


def _cache_get(key: str, ttl: float):
    c = _analysis_conn()
    if c is None:
        return None
    try:
        row = c.execute("SELECT ts, data FROM cache WHERE key=?", (key,)).fetchone()
        if row and time.time() - row["ts"] <= ttl:
            return json.loads(row["data"])
    except (sqlite3.Error, ValueError):
        return None
    finally:
        c.close()
    return None


def _cache_set(key: str, obj):
    try:
        c = _connect(ANALYSIS_DB, create=True)
        try:
            now = time.time()
            data = json.dumps(obj, ensure_ascii=False)
            if len(data.encode()) > 128 * 1024:
                return
            c.execute("INSERT OR REPLACE INTO cache(key, ts, data) VALUES(?,?,?)", (key, now, data))
            c.execute("DELETE FROM cache WHERE ts < ? OR key IN (SELECT key FROM cache ORDER BY ts DESC LIMIT -1 OFFSET 256)",
                      (now - CACHE_TTL_REMOTE,))
            c.commit()
        finally:
            c.close()
    except (sqlite3.Error, OSError):
        pass


def _library_rows() -> list[dict]:
    c = _lib_conn()
    if c is None:
        return []
    try:
        rows = [dict(r) for r in c.execute(
            "SELECT path, mtime, title, artist, album, albumartist, year, genre, "
            "duration, isrc, tracktotal, track, disc, cover, lyrics FROM tracks")]
        if c.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'plays'").fetchone():
            plays = dict(c.execute("SELECT path, count(*) FROM plays GROUP BY path"))
            for row in rows:
                row["plays"] = plays.get(row["path"], 0)
        return rows
    finally:
        c.close()


def _analysis_map() -> dict[str, dict]:
    c = _analysis_conn()
    if c is None:
        return {}
    try:
        return {r["path"]: dict(r) for r in c.execute("SELECT * FROM tracks").fetchall()}
    finally:
        c.close()


def _emb_matrix():
    """Normalised (n,1280) matrix of everything analysed, cached by mtime."""
    with _emb_lock:
        if not ANALYSIS_DB.exists():
            return [], None
        st = ANALYSIS_DB.stat()
        key = (st.st_mtime_ns, st.st_size)
        if _emb_cache["key"] == key:
            return _emb_cache["paths"], _emb_cache["mat"]
        c = _analysis_conn()
        if c is None:
            return [], None
        paths, vecs = [], []
        try:
            for r in c.execute("SELECT path, emb, dim FROM tracks WHERE ok=1 AND emb IS NOT NULL"):
                if not r["emb"] or r["dim"] != 1280:
                    continue
                v = np.frombuffer(r["emb"], dtype=np.float32)
                if v.shape[0] != 1280:
                    continue
                n = float(np.linalg.norm(v))
                if n <= 0:
                    continue
                paths.append(r["path"])
                vecs.append(v / n)
        finally:
            c.close()
        mat = np.vstack(vecs) if vecs else None
        _emb_cache.update(key=key, paths=paths, mat=mat)
        return paths, mat


def _styles(row) -> list[str]:
    try:
        v = row.get("styles")
        if isinstance(v, str):
            v = json.loads(v or "[]")
        return [s["style"] for s in (v or [])]
    except (ValueError, TypeError, KeyError):
        return []


def _style_keys(row, n=3) -> set[str]:
    """Styles by their leaf ("Electronic---Synth-pop" → "synth-pop"): the same
    style hangs off different parents on Discogs."""
    return {s.split("---")[-1].strip().lower() for s in _styles(row)[:n] if s}


def _mood_vec(r) -> np.ndarray:
    v = np.array([_f(r.get(k), 0.0) or 0.0 for k in
                  ("mood_happy", "mood_sad", "mood_aggr", "mood_relax", "mood_party")],
                 dtype=np.float32)
    n = float(np.linalg.norm(v))
    return v / n if n > 0 else v


def _tempo_dev(a, b):
    """Relative tempo deviation folding half/double. (dev, factor)."""
    if not a or not b or a <= 0 or b <= 0:
        return None, 1.0
    r = float(b) / float(a)
    factor = 1.0
    while r < 0.75:
        r *= 2
        factor *= 2
    while r > 1.5:
        r /= 2
        factor /= 2
    return abs(r - 1.0), factor


def _bpm_dev_plain(a, b):
    if not a or not b:
        return None
    return abs(float(b) - float(a)) / max(float(a), 1.0)



CAMELOT_MAJOR = {"C": "8B", "G": "9B", "D": "10B", "A": "11B", "E": "12B", "B": "1B",
                 "F#": "2B", "C#": "3B", "G#": "4B", "D#": "5B", "A#": "6B", "F": "7B"}
CAMELOT_MINOR = {"A": "8A", "E": "9A", "B": "10A", "F#": "11A", "C#": "12A", "G#": "1A",
                 "D#": "2A", "A#": "3A", "F": "4A", "C": "5A", "G": "6A", "D": "7A"}


def _camelot(key, scale):
    if not key:
        return None
    return (CAMELOT_MAJOR if scale == "major" else CAMELOT_MINOR).get(key)


def _camelot_compatible(a, b) -> bool:
    if not a or not b:
        return False
    if a == b:
        return True
    na, la = int(a[:-1]), a[-1]
    nb, lb = int(b[:-1]), b[-1]
    if la == lb and (abs(na - nb) in (1,) or {na, nb} == {1, 12}):
        return True
    return na == nb and la != lb


def _key(key, scale):
    if not key:
        return ""
    return f"{key} {scale or ''}".strip()


def _passes(seed: dict, cand: dict, cos: float, strict: float, margin=False) -> tuple[bool, list[str]]:
    t = _thresholds(strict, margin)
    why = []
    if cos < t["cos"]:
        return False, why
    why.append(f"sounds very similar ({_dec(cos)})" if cos >= 0.9 else f"sounds similar ({_dec(cos)})")

    dev, factor = _tempo_dev(seed.get("bpm"), cand.get("bpm"))
    if dev is None:
        return False, why
    if dev > t["bpm"]:
        return False, why
    if factor != 1.0:
        why.append(f"{seed['bpm']:.0f} vs {cand['bpm']:.0f} BPM (half/double)")
    else:
        why.append(f"{seed['bpm']:.0f} vs {cand['bpm']:.0f} BPM")

    if seed.get("energy") is not None and cand.get("energy") is not None:
        if abs(seed["energy"] - cand["energy"]) > t["energy"]:
            return False, why
    else:
        return False, why

    if seed.get("dance") is not None and cand.get("dance") is not None:
        if abs(seed["dance"] - cand["dance"]) > t["dance"]:
            return False, why
    else:
        return False, why

    ms = _mood_vec(seed)
    mc = _mood_vec(cand)
    mood_cos = float(ms @ mc) if ms.any() and mc.any() else 0.0
    if mood_cos < t["mood"]:
        return False, why
    label = _mood_label(cand)
    if label:
        why.append(label)

    va, vb = seed.get("voice"), cand.get("voice")
    if va is None or vb is None:
        return False, why
    if abs(float(va) - float(vb)) > t["voice"]:
        return False, why
    if (va >= 0.7 and vb <= 0.3) or (vb >= 0.7 and va <= 0.3):
        return False, why

    shared = _style_keys(seed, t["style_n"]) & _style_keys(cand, t["style_n"])
    if not shared:
        return False, why
    st = sorted(shared)[0]
    if st:
        why.append(st)

    if seed.get("key") and cand.get("key") and seed.get("scale") == cand.get("scale") \
            and seed.get("key") == cand.get("key"):
        why.append(f"same key ({_key(cand['key'], cand['scale'])})")
    return True, why


def _mood_label(r) -> str:
    pairs = [("mood_happy", "happy"), ("mood_sad", "sad"),
             ("mood_aggr", "aggressive"), ("mood_relax", "calm"),
             ("mood_party", "party")]
    vals = sorted(((_f(r.get(k), 0.0) or 0.0, n) for k, n in pairs), reverse=True)
    if not vals or vals[0][0] < 0.55:
        return ""
    top = [n for v, n in vals[:2] if v >= 0.55]
    return " and ".join(top)


def _score(seed, cand, cos, strict) -> float:
    t = _thresholds(strict)
    cos_s = max(0.0, min(1.0, (cos - 0.5) / 0.5))
    dev, _ = _tempo_dev(seed.get("bpm"), cand.get("bpm"))
    bpm_s = max(0.0, 1.0 - (dev or 0) / max(t["bpm"], 1e-6))
    e_s = 1.0 - min(1.0, abs((seed.get("energy") or 0) - (cand.get("energy") or 0)) / 0.5)
    d_s = 1.0 - min(1.0, abs((seed.get("dance") or 0) - (cand.get("dance") or 0)) / 0.6)
    mood_s = float(_mood_vec(seed) @ _mood_vec(cand))
    style_s = min(1.0, len(_style_keys(seed, 3) & _style_keys(cand, 3)) / 2.0)
    return round(0.45 * cos_s + 0.15 * bpm_s + 0.12 * e_s + 0.08 * d_s
                 + 0.12 * mood_s + 0.08 * style_s, 4)


def _worker_pid():
    if os.name == "nt":
        worker = _windows_worker
        return worker.pid if worker is not None and worker.poll() is None else None
    try:
        pid = int(PIDFILE.read_text().strip())
    except (OSError, ValueError):
        return None
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            cmd = f.read().decode("utf-8", "replace")
        if "analyze_worker.py" not in cmd:
            return None
        os.kill(pid, 0)
        return pid
    except OSError:
        return None


def status() -> dict:
    lib = _library_rows()
    total = len(lib)
    amap = _analysis_map()
    done = errors = 0
    for r in lib:
        a = amap.get(r["path"])
        if not a:
            continue
        if abs((a.get("mtime") or 0) - (r.get("mtime") or 0)) > 1e-6 or a.get("ver") != VER:
            continue
        if a.get("ok"):
            done += 1
        else:
            errors += 1
    pending = max(0, total - done - errors)
    eta = None
    meta = _cache_get("meta:rate", 3600)
    if meta and meta.get("rate") and not meta.get("finished"):
        eta = int(pending / meta["rate"])
    pid = _worker_pid()
    return {"total": total, "done": done, "pending": pending, "errors": errors,
            "running": pid is not None, "pid": pid, "eta_s": eta}


def start_worker() -> dict:
    global _windows_worker
    pid = _worker_pid()
    if pid:
        return {"running": True, "pid": pid, "started": False}
    if not ANALYZER_PY.exists():
        return {"running": False, "error": "no_analyzer_venv"}
    if not WORKER.exists():
        return {"running": False, "error": "no_worker"}
    LOGFILE.parent.mkdir(parents=True, exist_ok=True)
    cmd = [*_worker_prefix(), str(ANALYZER_PY), str(WORKER), "--db", str(ANALYSIS_DB),
           "--library", str(LIBRARY_DB), "--pause-if-busy", "--threads", "4",
           "--log", str(LOGFILE)]
    env = os.environ | {"AF_ANALYSIS_LOG": str(LOGFILE), "PYTHONDONTWRITEBYTECODE": "1"}
    session = ({"creationflags": _windows_creationflags()} if os.name == "nt"
               else {"start_new_session": True})
    p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         stdin=subprocess.DEVNULL, env=env, **session)
    if os.name == "nt":
        _windows_worker = p
    else:
        PIDFILE.parent.mkdir(parents=True, exist_ok=True)
        PIDFILE.write_text(str(p.pid))
    return {"running": True, "pid": p.pid, "started": True}


def stop_worker() -> dict:
    pid = _worker_pid()
    if not pid:
        try:
            PIDFILE.unlink()
        except OSError:
            pass
        return {"running": False, "stopped": False}
    if os.name == "nt":
        worker = _windows_worker
        if worker is not None and worker.pid == pid and worker.poll() is None:
            worker.terminate()
            try:
                worker.wait(timeout=3)
            except subprocess.TimeoutExpired:
                return {"running": True, "stopped": False, "pid": pid}
    else:
        try:
            os.kill(pid, 15)
        except OSError:
            pass
        for _ in range(150):
            try:
                os.kill(pid, 0)
            except OSError:
                break
            time.sleep(0.1)
        else:
            try:
                os.kill(pid, 9)
            except OSError:
                pass
    try:
        PIDFILE.unlink()
    except OSError:
        pass
    return {"running": False, "stopped": True, "pid": pid}


def similar_local(path: str, strict: float = 0.8, n: int = 25, is_blocked=None) -> list[dict]:
    amap = _analysis_map()
    seed = amap.get(path)
    if not seed or not seed.get("ok"):
        return []
    lib = {r["path"]: r for r in _library_rows()}
    seed_lib = lib.get(path)
    if not seed_lib:
        return []
    if _blocked(seed_lib, is_blocked):
        return []
    paths, mat = _emb_matrix()
    if mat is None or path not in paths:
        return []
    i = paths.index(path)
    cos = mat @ mat[i]

    seed_isrc = (seed_lib.get("isrc") or "").strip().upper()
    seen_titles = {(_norm_title(seed_lib.get("title")), _nrm(seed_lib.get("artist")))}
    artist_count: dict[str, int] = {}
    out = []
    order = np.argsort(-cos)
    for j in order:
        if len(out) >= n:
            break
        p = paths[int(j)]
        if p == path:
            continue
        cand = amap.get(p)
        row = lib.get(p)
        if not cand or not row or not cand.get("ok"):
            continue
        if _blocked(row, is_blocked):
            continue
        c = float(cos[int(j)])
        ok, why = _passes(seed, cand, c, strict)
        if not ok:
            continue
        isrc = (row.get("isrc") or "").strip().upper()
        if isrc and seed_isrc and isrc == seed_isrc:
            continue
        tkey = (_norm_title(row.get("title")), _nrm(row.get("artist")))
        if tkey in seen_titles:
            continue
        art = _nrm(row.get("artist"))
        if artist_count.get(art, 0) >= 2:
            continue
        seen_titles.add(tkey)
        artist_count[art] = artist_count.get(art, 0) + 1
        out.append({"path": p, "score": _score(seed, cand, c, strict), "why": why,
                    "title": row.get("title"), "artist": row.get("artist"),
                    "album": row.get("album")})
    out.sort(key=lambda x: -x["score"])
    return out[:n]


def _http():
    import httpx
    return httpx.Client(timeout=httpx.Timeout(15.0, connect=6.0), follow_redirects=True,
                        headers={"User-Agent": "AudioForgePlayer/1.0 (local)"})


def _get_json(client, url, params=None, quiet=False):
    try:
        r = client.get(url, params=params)
        if r.status_code >= 400:
            if not quiet:
                _last_errors.append(f"{url}: HTTP {r.status_code}")
            return None
        return r.json()
    except Exception as e:
        if not quiet:
            _last_errors.append(f"{url}: {str(e)[:120]}")
        return None


_mb_lock = threading.Lock()
_mb_last = [0.0]


def _mb(client, path, params):
    """MusicBrainz: 1 request per second at most."""
    with _mb_lock:
        wait = 1.1 - (time.time() - _mb_last[0])
        if wait > 0:
            time.sleep(wait)
        _mb_last[0] = time.time()
    params = dict(params or {})
    params["fmt"] = "json"
    return _get_json(client, "https://musicbrainz.org/ws/2/" + path, params, quiet=True)


def _seed_mbids(client, row):
    """Up to 3 recordings for the ISRC: the first one is sometimes an odd version
    that ListenBrainz handles badly; with several we gather more similar tracks."""
    isrc = (row.get("isrc") or "").strip().upper()
    out = []
    if isrc:
        d = _mb(client, f"isrc/{isrc}", {})
        out = [r.get("id") for r in ((d or {}).get("recordings") or []) if r.get("id")][:3]
    if not out:
        title, artist = row.get("title") or "", row.get("artist") or ""
        if title and artist:
            q = f'recording:"{title}" AND artist:"{artist}"'
            d = _mb(client, "recording/", {"query": q, "limit": 1})
            out = [r.get("id") for r in ((d or {}).get("recordings") or []) if r.get("id")][:1]
    return out


def _deezer_search_track(client, title, artist, isrc=None):
    q = f"{artist or ''} {title or ''}".strip()
    d = _get_json(client, "https://api.deezer.com/search", {"q": q, "limit": 8})
    hits = (d or {}).get("data") or []
    if isrc:
        for t in hits:
            if (t.get("isrc") or "").upper() == isrc.upper():
                return t
    return hits[0] if hits else None


def _deezer_by_isrc(client, isrc):
    return None


def _deezer_track_item(t, source):
    album = t.get("album") or {}
    return {
        "title": t.get("title"), "artist": (t.get("artist") or {}).get("name"),
        "album": album.get("title"), "isrc": (t.get("isrc") or "").upper() or None,
        "deezer_id": t.get("id"), "preview": t.get("preview"),
        "cover": album.get("cover_medium") or album.get("cover_big") or album.get("cover"),
        "duration": t.get("duration"), "source": source,
    }


def _listenbrainz_candidates(client, mbid):
    d = _get_json(client, "https://labs.api.listenbrainz.org/similar-recordings/json",
                  {"recording_mbids": mbid,
                   "algorithm": "session_based_days_7500_session_300_contribution_5_threshold_15_limit_50_skip_30"})
    recs = d if isinstance(d, list) else (d or {}).get("recordings") or []
    out = []
    for r in recs:
        if not isinstance(r, dict):
            continue
        out.append({"mbid": r.get("recording_mbid"),
                    "title": r.get("recording_name"),
                    "artist": r.get("artist_credit_name"),
                    "album": r.get("release_name"),
                    "score": r.get("score")})
    return [x for x in out if x.get("title") and x.get("artist")]


def _lastfm_candidates(client, row, key):
    d = _get_json(client, "https://ws.audioscrobbler.com/2.0/",
                  {"method": "track.getsimilar", "artist": row.get("artist") or "",
                   "track": row.get("title") or "", "api_key": key, "format": "json",
                   "limit": 30, "autocorrect": 1})
    out = []
    for t in ((d or {}).get("similartracks") or {}).get("track") or []:
        out.append({"title": t.get("name"), "artist": (t.get("artist") or {}).get("name"),
                    "score": t.get("match")})
    return out


def _deezer_artist_id(client, row):
    """The artist comes from the song itself: searching the artist by name sometimes
    returns another one with the same name and no tracks (e.g. "Twice" != TWICE)."""
    first = re.split(r"\s*(?:,|;|/| & | feat\.? | ft\.? | x )\s*", row.get("artist") or "", flags=re.I)[0]
    t = _deezer_search_track(client, row.get("title"), first, row.get("isrc"))
    if t and _nrm((t.get("artist") or {}).get("name")) == _nrm(first):
        return (t.get("artist") or {}).get("id")
    d = _get_json(client, "https://api.deezer.com/search/artist", {"q": first, "limit": 5})
    arts = [a for a in (d or {}).get("data") or [] if _nrm(a.get("name")) == _nrm(first)]
    arts.sort(key=lambda a: -(a.get("nb_fan") or 0))
    return arts[0].get("id") if arts else None


def _deezer_related_candidates(client, row, limit=60):
    aid = _deezer_artist_id(client, row)
    if not aid:
        return []
    out = []
    radio = _get_json(client, f"https://api.deezer.com/artist/{aid}/radio", {"limit": 25})
    for t in (radio or {}).get("data") or []:
        out.append({"deezer": t, "score": 0.5, "source": "deezer"})
    rel = _get_json(client, f"https://api.deezer.com/artist/{aid}/related", {"limit": 8})
    for a in (rel or {}).get("data") or []:
        top = _get_json(client, f"https://api.deezer.com/artist/{a['id']}/top", {"limit": 5})
        for t in (top or {}).get("data") or []:
            out.append({"deezer": t, "score": 0.4, "source": "deezer"})
            if len(out) >= limit:
                return out
    return out


def _analyze_preview(url: str) -> dict | None:
    key = "preview:" + hashlib.sha1(url.encode()).hexdigest()
    cached = _cache_get(key, CACHE_TTL_REMOTE)
    if cached:
        return cached
    cmd = [*_worker_prefix(), str(ANALYZER_PY), str(WORKER), "--preview", url, "--threads", "2",
           "--no-affinity", "--log", os.devnull]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=180,
                           creationflags=_windows_creationflags())
        lines = [ln for ln in (p.stdout or "").splitlines() if ln.strip().startswith("{")]
        if not lines:
            _last_errors.append(f"preview without output: {url}")
            return None
        d = json.loads(lines[-1])
        if not d.get("ok"):
            return None
        _cache_set(key, d)
        return d
    except Exception as e:
        _last_errors.append(f"preview {url}: {str(e)[:120]}")
        return None


def _preview_row(d: dict) -> dict:
    """Turn the worker output (emb as a list) into a comparable row."""
    out = dict(d)
    emb = d.get("emb")
    if isinstance(emb, list):
        v = np.array(emb, dtype=np.float32)
        n = float(np.linalg.norm(v))
        out["emb_vec"] = v / n if n > 0 else v
    return out


def _ensure_analyzed(path: str) -> dict | None:
    amap = _analysis_map()
    if path in amap and amap[path].get("ok"):
        return amap[path]
    try:
        subprocess.run([*_worker_prefix(), str(ANALYZER_PY), str(WORKER), "--db", str(ANALYSIS_DB),
                        "--library", str(LIBRARY_DB), "--path", path, "--threads", "2",
                        "--no-affinity", "--log", os.devnull],
                       capture_output=True, timeout=300, creationflags=_windows_creationflags())
    except Exception:
        return None
    return _analysis_map().get(path)


def similar_remote(path: str, strict: float = 0.8, n: int = 15,
                   is_blocked=None, lastfm_key=None) -> list[dict]:
    global _last_errors
    _last_errors = []
    lib = {r["path"]: r for r in _library_rows()}
    row = lib.get(path)
    if not row or _blocked(row, is_blocked):
        return []
    key = f"remote:{path}:{strict:.2f}"
    cached = _cache_get(key, CACHE_TTL_REMOTE)
    if cached is not None:
        return [x for x in cached
                if not _blocked({"artist": x.get("artist")}, is_blocked)][:n]

    seed = _ensure_analyzed(path)
    if not seed or not seed.get("ok"):
        return []

    settings = _settings()
    lf_key = lastfm_key or settings.get("lastfm_key") or ""
    candidates: list[dict] = []
    try:
        with _http() as client:
            for mbid in _seed_mbids(client, row):
                for c in _listenbrainz_candidates(client, mbid):
                    c["source"] = "listenbrainz"
                    candidates.append(c)
            if lf_key:
                for c in _lastfm_candidates(client, row, lf_key):
                    c["source"] = "lastfm"
                    candidates.append(c)
            for c in _deezer_related_candidates(client, row):
                candidates.append(c)
    except Exception as e:
        _last_errors.append(str(e)[:160])

    if not candidates:
        return []

    own_isrc = {(r.get("isrc") or "").strip().upper() for r in lib.values() if r.get("isrc")}
    own_pairs = {(_norm_title(r.get("title")), _nrm(r.get("artist"))) for r in lib.values()}
    seed_isrc = (row.get("isrc") or "").strip().upper()
    seen = set()
    filtered = []
    for c in candidates:
        if c.get("deezer"):
            item = _deezer_track_item(c["deezer"], c.get("source", "deezer"))
        else:
            item = {"title": c.get("title"), "artist": c.get("artist"),
                    "album": None, "isrc": None, "deezer_id": None,
                    "preview": None, "cover": None, "source": c.get("source")}
        if not item.get("title") or not item.get("artist"):
            continue
        pair = (_norm_title(item["title"]), _nrm(item["artist"]))
        if pair in own_pairs or pair in seen:
            continue
        if item.get("isrc") and (item["isrc"] in own_isrc or item["isrc"] == seed_isrc):
            continue
        if _blocked({"artist": item["artist"]}, is_blocked):
            continue
        seen.add(pair)
        item["_score_hint"] = c.get("score") or 0
        filtered.append(item)
    filtered.sort(key=lambda x: -(x.get("_score_hint") or 0))

    resolved = []
    try:
        with _http() as client:
            for item in filtered[:MAX_PREVIEWS]:
                if item.get("preview") and item.get("isrc"):
                    resolved.append(item)
                    continue
                t = _deezer_search_track(client, item["title"], item["artist"], item.get("isrc"))
                if not t:
                    continue
                r = _deezer_track_item(t, item.get("source", "deezer"))
                r["_score_hint"] = item.get("_score_hint")
                resolved.append(r)
    except Exception as e:
        _last_errors.append(str(e)[:160])

    pending = [x for x in resolved if x.get("preview")][:MAX_PREVIEWS]
    feats: dict[str, dict] = {}
    if pending:
        with ThreadPoolExecutor(max_workers=2) as ex:
            futs = {ex.submit(_analyze_preview, x["preview"]): x["preview"] for x in pending}
            for fu in as_completed(futs):
                u = futs[fu]
                d = fu.result()
                if d:
                    feats[u] = _preview_row(d)

    seed_row = dict(seed)
    seed_vec = np.frombuffer(seed["emb"], dtype=np.float32) if seed.get("emb") else None
    if seed_vec is not None:
        nn = float(np.linalg.norm(seed_vec))
        seed_vec = seed_vec / nn if nn > 0 else seed_vec

    out = []
    for item in pending:
        d = feats.get(item.get("preview"))
        if not d:
            continue
        cos = 0.0
        if seed_vec is not None and d.get("emb_vec") is not None:
            cos = float(seed_vec @ d["emb_vec"])
        ok, why = _passes(seed_row, d, cos, strict, margin=True)
        if not ok:
            continue
        item = dict(item)
        item.pop("_score_hint", None)
        item["score"] = _score(seed_row, d, cos, strict)
        item["why"] = why
        out.append(item)
    out.sort(key=lambda x: -x["score"])
    out = out[:n]
    if out or (pending and not _last_errors):
        _cache_set(key, out)
    return out


def _feature(row) -> dict:
    return {"path": row.get("path"), "bpm": _f(row.get("bpm")), "key": row.get("key"),
            "scale": row.get("scale"), "energy": _f(row.get("energy")),
            "dance": _f(row.get("dance"))}


def _adj_cost(a, b) -> float:
    cost = 0.0
    dev, _ = _tempo_dev(a.get("bpm"), b.get("bpm"))
    cost += 2.0 * min(1.0, (dev or 0) / 0.12)
    ca, cb = _camelot(a.get("key"), a.get("scale")), _camelot(b.get("key"), b.get("scale"))
    if ca and cb and not _camelot_compatible(ca, cb):
        cost += 0.8
    if a.get("energy") is not None and b.get("energy") is not None:
        cost += 1.2 * abs(a["energy"] - b["energy"])
    return cost


def _order_sequence(items: list[dict], start: dict | None = None) -> list[dict]:
    """Greedy + 2-opt: matching BPM/key and an energy curve."""
    if len(items) <= 1:
        return list(items)
    n = len(items)
    rest = list(items)
    seq = []
    if start:
        seq.append(start)
    else:
        target = 0.45
        rest.sort(key=lambda x: abs((x.get("energy") or 0.5) - target))
        seq.append(rest.pop(0))
    peak = max(1, int(n * 0.65))
    while rest:
        i = len(seq)
        target = 0.45 + 0.45 * (i / peak) if i < peak else 0.9 - 0.45 * ((i - peak) / max(1, n - peak))
        best = min(rest, key=lambda x: _adj_cost(seq[-1], x)
                   + 1.5 * abs((x.get("energy") or 0.5) - target))
        rest.remove(best)
        seq.append(best)

    def reversal_costs():
        costs = [0.0]
        for left, right in zip(seq, seq[1:]):
            costs.append(costs[-1] + _adj_cost(right, left) - _adj_cost(left, right))
        return costs

    costs = reversal_costs()
    improved = True
    passes = 0
    while improved and passes < 3:
        improved = False
        passes += 1
        for i in range(1, len(seq) - 1):
            previous, first = seq[i - 1], seq[i]
            for j in range(i + 1, len(seq)):
                last = seq[j]
                change = costs[j] - costs[i] + _adj_cost(previous, last) - _adj_cost(previous, first)
                if j + 1 < len(seq):
                    following = seq[j + 1]
                    change += _adj_cost(first, following) - _adj_cost(last, following)
                if change < -1e-9:
                    seq[i:j + 1] = reversed(seq[i:j + 1])
                    first = last
                    costs = reversal_costs()
                    improved = True
    return seq


def continue_queue(recent_paths, n: int = 10, strict: float = 0.75,
                   exclude=(), is_blocked=None) -> list[str]:
    amap = _analysis_map()
    lib = {r["path"]: r for r in _library_rows()}
    recent = [p for p in list(recent_paths)[:5] if p in amap and amap[p].get("ok")]
    if not recent:
        return []
    vecs = []
    for p in recent:
        v = np.frombuffer(amap[p]["emb"], dtype=np.float32)
        nn = float(np.linalg.norm(v))
        if nn > 0:
            vecs.append(v / nn)
    if not vecs:
        return []
    centroid = np.mean(vecs, axis=0)
    centroid /= max(float(np.linalg.norm(centroid)), 1e-9)

    played = set()
    c = _lib_conn()
    if c is not None:
        try:
            played = {r["path"] for r in c.execute(
                "SELECT DISTINCT path FROM plays WHERE ts > ?", (time.time() - 86400,))}
        except sqlite3.Error:
            pass
        finally:
            c.close()
    skip = set(played) | set(exclude) | set(recent)

    paths, mat = _emb_matrix()
    if mat is None:
        return []
    cos = mat @ centroid
    cands = []
    for i, p in enumerate(paths):
        if p in skip:
            continue
        row = lib.get(p)
        a = amap.get(p)
        if not row or not a or _blocked(row, is_blocked):
            continue
        if float(cos[i]) < _thresholds(strict)["cos"] - 0.03:
            continue
        f = _feature(a)
        f["cos"] = float(cos[i])
        f["score"] = float(cos[i])
        cands.append(f)
    cands.sort(key=lambda x: -x["cos"])
    cands = cands[:max(n * 4, 40)]
    seq = _order_sequence(cands[:max(n * 2, n)])
    return [x["path"] for x in seq[:n]]


SPEC_KEYS = {"text", "genres", "artists", "moods", "bpm", "years", "energy",
             "voice", "minutes", "new_ratio", "strict"}


def _as_list(v):
    if v is None:
        return []
    if isinstance(v, str):
        return [v]
    if isinstance(v, (list, tuple, set)):
        return list(v)
    return [v]


def _norm_spec(spec: dict | None) -> dict:
    spec = dict(spec or {})
    minutes = _f(spec.get("minutes"), 60) or 60
    out = {
        "text": str(spec.get("text") or "").strip(),
        "genres": [str(x).strip() for x in _as_list(spec.get("genres")) if str(x).strip()],
        "artists": [str(x).strip() for x in _as_list(spec.get("artists")) if str(x).strip()],
        "moods": [str(x).strip().lower() for x in _as_list(spec.get("moods")) if str(x).strip()],
        "bpm": None, "years": None, "energy": None,
        "voice": str(spec.get("voice") or "any").lower(),
        "minutes": max(1, min(600, int(minutes))) if math.isfinite(minutes) else 60,
        "new_ratio": max(0.0, min(1.0, _f(spec.get("new_ratio"), 0.0) or 0.0)),
        "strict": max(0.0, min(1.0, _f(spec.get("strict"), 0.8) if _f(spec.get("strict"), 0.8) is not None else 0.8)),
    }
    count = _f(spec.get("count"))
    if count is not None and math.isfinite(count) and count >= 1:
        out["count"] = min(200, int(count))
    for k in ("bpm", "years", "energy"):
        v = spec.get(k)
        if isinstance(v, (list, tuple)) and len(v) == 2:
            a, b = _f(v[0]), _f(v[1])
            if a is not None and b is not None and math.isfinite(a) and math.isfinite(b):
                out[k] = [min(a, b), max(a, b)]
    if out["voice"] not in ("any", "vocal", "instrumental"):
        out["voice"] = "any"
    return out


_PHRASE_MOODS = {
    "alegre": r"alegres?|feliz|felices|happy|cheerful|joyful",
    "triste": r"tristes?|sad|heartbroken",
    "agresiva": r"agresiv[oa]s?|caner[oa]s?|aggressive",
    "tranquila": r"tranquil[oa]s?|relajad[oa]s?|calmad[oa]s?|calm|relax(?:ed|ing)?|chill|quiet",
    "fiestera": r"fiester[oa]s?|fiestas?|party|partying",
    "melancolica": r"melancolic[oa]s?|melanchol(?:ic|y)",
    "oscura": r"oscur[oa]s?|dark|gloomy",
}
_PHRASE_FILLER = set(
    "a al algo an and by cancion canciones con de del el en for from give haz in la las los me "
    "music musica of or o para playlist play por que quiero some something song songs the to "
    "track tracks un una with y e minutes minutos hours horas bpm anos years nada nothing".split()
)
_PHRASE_GENRES = {
    "rock": "rock", "pop": "pop", "metal": "metal", "jazz": "jazz", "punk": "punk",
    "electronica": "electronic", "clasica": "classical", "ambiental": "ambient",
    "kpop": "k pop", "jrock": "j rock", "hiphop": "hip hop",
    "japanese rock": "j rock", "rock japones": "j rock",
}


def _phrase_words(text: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", _nrm(text)))


def _phrase_catalog(lib, amap) -> dict:
    genres, artists = set(), set()
    for row in lib:
        genres.update(re.split(r"[,;]", row.get("genre") or ""))
        for style in _styles(amap.get(row["path"], {})):
            genres.update(style.split("---"))
        for field in ("artist", "albumartist"):
            name = row.get(field) or ""
            artists.add(name)
            artists.update(re.split(r"[,;]|\s+(?:&|feat\.?|ft\.?)\s+", name, flags=re.I))
    catalog = {}
    for field, values in (("artists", artists), ("genres", genres)):
        for value in sorted(values, reverse=True):
            key = _phrase_words(value)
            if key and key not in _PHRASE_FILLER and not key.isdigit():
                catalog[key] = (field, value.strip())
    for alias, genre in _PHRASE_GENRES.items():
        if genre in catalog and catalog[genre][0] == "genres":
            catalog.setdefault(alias, catalog[genre])
        elif any(field == "genres" and f" {genre} " in f" {key} "
                 for key, (field, _) in catalog.items()):
            catalog[alias] = ("genres", genre)
    return catalog


def _phrase_names(text, catalog, spec, *, multiword_only=False):
    words = text.split(" ")
    max_words = max((key.count(" ") + 1 for key in catalog), default=0)
    fuzzy_candidates = {}
    if not multiword_only:
        for name in catalog:
            fuzzy_candidates.setdefault((name[0], name.count(" ")), []).append(name)
    for exact in ((True,) if multiword_only else (True, False)):
        for start, first in enumerate(words):
            if not first or (not exact and first in _PHRASE_FILLER):
                continue
            last = start + (1 if multiword_only else 0)
            for end in range(min(len(words), start + max_words), last, -1):
                span = words[start:end]
                if "" in span or (not exact and span[-1] in _PHRASE_FILLER):
                    continue
                key = " ".join(span)
                match = catalog.get(key)
                if not exact and match is None and len(key) >= 5:
                    candidates = fuzzy_candidates.get((key[0], len(span) - 1), ())
                    close = difflib.get_close_matches(
                        key, (name for name in candidates if abs(len(name) - len(key)) <= 3),
                        n=2, cutoff=0.86,
                    )
                    if len(close) == 1:
                        match = catalog[close[0]]
                if match:
                    field, value = match
                    values = spec.setdefault(field, [])
                    if value not in values:
                        values.append(value)
                    words[start:end] = [""] * (end - start)
                    break
    return " ".join(words)


def _phrase_spec(text: str, lib, amap, *, catalog=None) -> dict | None:
    if len(text) > 512:
        return None
    text = _nrm(text).translate(str.maketrans("–—’", "--'"))
    spec = {}

    def take(pattern):
        nonlocal text
        found = re.search(rf"\b(?:{pattern})\b", text)
        if found:
            text = text[:found.start()] + " " + text[found.end():]
        return found

    duration = take(r"([1-9]\d{0,3})\s*(minutes?|minutos?|mins?|hours?|horas?|hrs?|h)")
    if duration:
        spec["minutes"] = min(600, int(duration[1]) * (60 if duration[2].startswith("h") else 1))
    tempo = take(r"(\d{2,3})(?:\s*(?:-|a|to)\s*(\d{2,3}))?\s*bpm")
    if tempo:
        spec["bpm"] = sorted([int(tempo[1]), int(tempo[2] or tempo[1])])

    count = take(r"([1-9]\d{0,2})(?=\s+(?:[^\W\d_]+(?:-[^\W\d_]+)?\s+){0,4}(?:songs?|tracks?|canciones|cancion|temas?|pistas?)\b)")
    if count:
        spec["count"] = min(200, int(count[1]))

    year = r"(?:18|19|20|21)\d{2}"
    span = take(rf"({year})\s*(?:-|a|to|hasta)\s*({year})")
    bound = take(rf"(antes de|before|despues de|after|desde|since)\s+({year})") if not span else None
    decade = take(rf"(?:(?:los|anos|the)\s+('?(?:{year}|\d{{2}}))|('?(?:{year}|\d{{2}}))'?s)") if not (span or bound) else None
    if span:
        spec["years"] = sorted([int(span[1]), int(span[2])])
    elif bound:
        value = int(bound[2])
        spec["years"] = ([1, value - 1] if bound[1] in ("antes de", "before")
                         else [value + (bound[1] in ("despues de", "after")), 9999])
    elif decade:
        value = int((decade[1] or decade[2]).lstrip("'"))
        if value < 100:
            value += 1900 if value >= 30 else 2000
        start = value - value % 10
        spec["years"] = [start, start + 9] if value == start else [value, value]
    elif exact_year := take(rf"({year})"):
        spec["years"] = [int(exact_year[1])] * 2

    if catalog is None:
        catalog = _phrase_catalog(lib, amap)
    text = _phrase_names(_phrase_words(text), catalog, spec, multiword_only=True)
    if take(r"sin (?:voz|voces|letra)|(?:without|no) (?:vocals?|singing|lyrics)|instrumental(?:es|s)?"):
        spec["voice"] = "instrumental"
    elif take(r"con (?:voz|voces|letra)|with (?:vocals?|singing|lyrics)|vocals?|vocales"):
        spec["voice"] = "vocal"

    if "bpm" not in spec:
        for value, pattern in (
            ([91, 300], r"(?:nada (?:de )?|no |nothing |not )lent[oa]s?|(?:nothing |not |no )slow"),
            ([120, 300], r"rapid[oa]s?|fast|upbeat|uptempo|up tempo"),
            ([1, 90], r"lent[oa]s?|slow|downtempo|low tempo"),
        ):
            if take(pattern):
                spec["bpm"] = value
                break

    for value, pattern in (
        ([0, 0.4], r"(?:energia baja|baja energia|low energy)"),
        ([0.35, 0.7], r"(?:energia media|media energia|medium energy|moderate energy)"),
        ([0.6, 1], r"alta energia|energia alta|energic[oa]s?|high energy|energetic"),
    ):
        if take(pattern):
            spec["energy"] = value
            break
    moods = [mood for mood, pattern in _PHRASE_MOODS.items() if take(pattern)]
    if take(r"estudiar|study(?:ing)?|concentrarse|focus(?:ing)?") and not moods:
        moods = ["tranquila"]
    if take(r"dormir|sleep(?:ing)?"):
        moods = moods or ["tranquila"]
        spec.setdefault("energy", [0, 0.4])
    if take(r"entrenar|entrenamiento|ejercicio|gimnasio|work ?out|training|exercise|gym"):
        spec.setdefault("energy", [0.6, 1])
    if moods:
        spec["moods"] = moods
    _phrase_names(text, catalog, spec)
    return spec or None


MOOD_KEYS = {
    "alegre": ["mood_happy"], "feliz": ["mood_happy"], "happy": ["mood_happy"],
    "triste": ["mood_sad"], "sad": ["mood_sad"],
    "aggressive": ["mood_aggr"], "agresiva": ["mood_aggr"], "agresivo": ["mood_aggr"], "cañera": ["mood_aggr"],
    "calm": ["mood_relax"], "tranquila": ["mood_relax"], "relajada": ["mood_relax"], "calmada": ["mood_relax"],
    "fiestera": ["mood_party"], "party": ["mood_party"],
    "melancholic": ["mood_sad", "mood_relax"], "melancolica": ["mood_sad", "mood_relax"], "melancólica": ["mood_sad", "mood_relax"],
    "dark": ["mood_sad", "mood_aggr"], "oscura": ["mood_sad", "mood_aggr"],
}


def _row_styles(row) -> list[str]:
    return _styles(row)


def _matches_spec(row, spec, arow) -> bool:
    def matches_any(field, text):
        return any(value.lower() in text.lower() for value in spec[field])

    if spec["genres"]:
        hay = " ".join(filter(None, [row.get("genre") or "",
                                     " ".join(_row_styles(arow) if arow else [])])).lower()
        if not matches_any("genres", hay):
            return False
    if spec["artists"]:
        hay = f"{row.get('artist') or ''} {row.get('albumartist') or ''}".lower()
        if not matches_any("artists", hay):
            return False
    if spec["moods"]:
        if not arow:
            return False
        keys = []
        for m in spec["moods"]:
            keys += MOOD_KEYS.get(m, [m])
        if not any((_f(arow.get(k), 0) or 0) >= 0.45 for k in keys):
            return False
    if spec["bpm"]:
        b = _f(arow.get("bpm") if arow else None)
        if b is None or not (spec["bpm"][0] <= b <= spec["bpm"][1]):
            return False
    if spec["years"]:
        y = _f((row.get("year") or "")[:4])
        if y is None or not (spec["years"][0] <= y <= spec["years"][1]):
            return False
    if spec["energy"]:
        e = _f(arow.get("energy") if arow else None)
        if e is None or not (spec["energy"][0] <= e <= spec["energy"][1]):
            return False
    if spec["voice"] != "any":
        v = _f(arow.get("voice") if arow else None)
        if v is None:
            return False
        if spec["voice"] == "vocal" and v < 0.5:
            return False
        if spec["voice"] == "instrumental" and v >= 0.5:
            return False
    return True


def build_playlist(spec: dict | None, is_blocked=None, llm=None) -> dict:
    global _last_errors
    _last_errors = []
    manual = spec or {}
    spec = _norm_spec(manual)
    if spec["text"] or "intent" in manual:
        import playlist_assistant

        return playlist_assistant.build(manual, is_blocked, llm=llm)
    lib = _library_rows()
    amap = _analysis_map()
    use_duration = not spec.get("count") or "minutes" in manual

    if not lib:
        return {"paths": [], "remote": [], "spec": spec, "error": "no_library"}

    rows = []
    for r in lib:
        if _blocked(r, is_blocked):
            continue
        a = amap.get(r["path"])
        if not _matches_spec(r, spec, a):
            continue
        rows.append((r, a))
    if not rows:
        return {"paths": [], "remote": [], "spec": spec, "error": "no_results"}

    seeds = [r for r, a in rows if spec["artists"] and
             any(x.lower() in f"{r.get('artist') or ''} {r.get('albumartist') or ''}".lower()
                 for x in spec["artists"])]
    if not seeds:
        seeds = [r for r, a in rows if spec["genres"] and
                 any(g.lower() in (r.get("genre") or "").lower() for g in spec["genres"])]
    if not seeds:
        seeds = [r for r, a in rows][:40]

    centroid = None
    vecs = []
    for r in seeds[:30]:
        a = amap.get(r["path"])
        if a and a.get("emb"):
            v = np.frombuffer(a["emb"], dtype=np.float32)
            nn = float(np.linalg.norm(v))
            if nn > 0:
                vecs.append(v / nn)
    if vecs:
        centroid = np.mean(vecs, axis=0)
        centroid /= max(float(np.linalg.norm(centroid)), 1e-9)

    paths, mat = _emb_matrix()
    idx = {p: i for i, p in enumerate(paths)}
    strict = spec["strict"]
    cos_min = _thresholds(strict)["cos"] - 0.05
    scored = []
    for r, a in rows:
        analyzed = a and a.get("ok") and r["path"] in idx
        if not analyzed:
            continue
        c = 1.0 if analyzed else 0.5
        if analyzed and centroid is not None:
            c = float(mat[idx[r["path"]]] @ centroid)
            if c < cos_min:
                continue
        f = _feature(a or {})
        f["path"] = r["path"]
        f["cos"] = c
        f["score"] = 0.65 * max(0.0, (c - 0.5) / 0.5) + 0.35 * _spec_fit(r, a, spec)
        f["artist"] = r.get("artist")
        f["dur"] = _f(r.get("duration"), 0) or 0
        scored.append(f)
    if not scored:
        return {"paths": [], "remote": [], "spec": spec, "error": "no_results"}
    scored.sort(key=lambda x: -x["score"])

    per_artist = spec.get("count") or (8 if spec["artists"] else 2)
    picked, counts, total_s = [], {}, 0.0
    for f in scored:
        art = _nrm(f.get("artist"))
        if counts.get(art, 0) >= per_artist:
            continue
        picked.append(f)
        counts[art] = counts.get(art, 0) + 1
        total_s += f["dur"] or 180
        if len(picked) == spec.get("count") or (use_duration and total_s >= spec["minutes"] * 60):
            break

    has_features = any(any(f.get(key) is not None for key in ("bpm", "key", "energy")) for f in picked)
    seq = _order_sequence(picked) if has_features else picked
    out_paths = [x["path"] for x in seq]

    remote = []
    if spec["new_ratio"] > 0 and seeds:
        want = max(3, int(round(spec["new_ratio"] * max(1, len(out_paths)))))
        seed_paths = [r["path"] for r in seeds[:2]]
        for sp in seed_paths:
            if len(remote) >= want:
                break
            try:
                remote += similar_remote(sp, strict=strict, n=want - len(remote),
                                         is_blocked=is_blocked)
            except Exception:
                pass
        seen = set()
        dedup = []
        for x in remote:
            k = (_norm_title(x.get("title")), _nrm(x.get("artist")))
            if k in seen:
                continue
            seen.add(k)
            dedup.append(x)
        remote = dedup[:want]

    res = {"paths": out_paths, "remote": remote, "spec": spec}
    if _last_errors:
        res["error"] = "red"
    return res


def _spec_fit(row, a, spec) -> float:
    score = 0.5
    if spec["bpm"] and a:
        b = _f(a.get("bpm"))
        if b:
            mid = (spec["bpm"][0] + spec["bpm"][1]) / 2
            span = max(1.0, (spec["bpm"][1] - spec["bpm"][0]) / 2)
            score += 0.25 * max(0.0, 1 - abs(b - mid) / span)
    if spec["energy"] and a:
        e = _f(a.get("energy"))
        if e is not None:
            mid = (spec["energy"][0] + spec["energy"][1]) / 2
            score += 0.25 * max(0.0, 1 - abs(e - mid) / 0.5)
    if spec["moods"] and a:
        keys = []
        for m in spec["moods"]:
            keys += MOOD_KEYS.get(m, [m])
        if keys:
            score += 0.25 * max((_f(a.get(k), 0) or 0) for k in keys)
    return min(1.0, score)


def missing(n: int = 30, is_blocked=None) -> dict:
    global _last_errors
    _last_errors = []
    key = f"missing:{n}"
    cached = _cache_get(key, CACHE_TTL_MISSING)
    if cached is not None:
        return cached
    lib = [r for r in _library_rows() if not _blocked(r, is_blocked)]
    if not lib:
        return {"albums": [], "artists": [], "error": "no_library"}

    play_score: dict[str, float] = {}
    c = _lib_conn()
    if c is not None:
        try:
            now = time.time()
            for r in c.execute("SELECT path, ts FROM plays"):
                play_score[r["path"]] = play_score.get(r["path"], 0) + math.exp(-(now - r["ts"]) / (30 * 86400))
            for r in c.execute("SELECT path FROM favorites"):
                play_score[r["path"]] = play_score.get(r["path"], 0) + 3.0
        except sqlite3.Error:
            pass
        finally:
            c.close()

    albums_out = []
    groups: dict[tuple, list] = {}
    for r in lib:
        k = (_nrm(r.get("album")), _nrm(r.get("albumartist") or r.get("artist")))
        if k[0]:
            groups.setdefault(k, []).append(r)

    cands = []
    for (album_n, artist_n), rows in groups.items():
        total = max((int(_f(r.get("tracktotal"), 0) or 0) for r in rows), default=0)
        owned = len({_norm_title(r.get("title")) for r in rows})
        plays = sum(play_score.get(r["path"], 0) for r in rows)
        if total and owned / total >= 0.5 and 0 < total - owned <= 5:
            cands.append((total - owned, -plays, album_n, rows, total))
        elif not total and owned >= 4:
            cands.append((6, -plays, album_n, rows, 0))
    cands.sort(key=lambda x: (x[0], x[1]))

    try:
        with _http() as client:
            for _missing_n, _plays, album_n, rows, total in cands[:60]:
                album = rows[0].get("album")
                artist = rows[0].get("albumartist") or rows[0].get("artist")
                owned = len({_norm_title(r.get("title")) for r in rows})
                d = _get_json(client, "https://api.deezer.com/search/album",
                              {"q": f"{artist} {album}", "limit": 3}, quiet=True)
                dz = None
                for a in (d or {}).get("data") or []:
                    if _nrm(a.get("title")) == album_n:
                        dz = a
                        break
                if not dz:
                    continue
                full = _get_json(client, f"https://api.deezer.com/album/{dz['id']}", None, quiet=True)
                if not full:
                    continue
                have = {_norm_title(r.get("title")) for r in rows}
                miss = []
                for t in ((full.get("tracks") or {}).get("data") or []):
                    if _norm_title(t.get("title")) in have:
                        continue
                    item = _deezer_track_item(t, "deezer")
                    item["album"] = item.get("album") or album
                    item["cover"] = item.get("cover") or (full.get("cover_medium") or full.get("cover"))
                    miss.append(item)
                dz_total = len((full.get("tracks") or {}).get("data") or []) or total
                if not total and dz_total and not (owned / dz_total >= 0.5 and 0 < dz_total - owned <= 5):
                    continue
                if miss:
                    albums_out.append({"album": album, "artist": artist,
                                       "owned": max(0, (dz_total or owned + len(miss)) - len(miss)),
                                       "total": dz_total or owned + len(miss),
                                       "missing": miss[:10]})
                if len(albums_out) >= n:
                    break
    except Exception as e:
        _last_errors.append(str(e)[:160])

    by_artist: dict[str, dict] = {}
    for r in lib:
        a = r.get("albumartist") or r.get("artist")
        if not a:
            continue
        d = by_artist.setdefault(_nrm(a), {"name": a, "owned": 0, "score": 0.0,
                                           "isrcs": set(), "titles": set(), "row": r})
        d["owned"] += 1
        d["score"] += play_score.get(r["path"], 0)
        if r.get("isrc"):
            d["isrcs"].add(r["isrc"].upper())
        d["titles"].add(_norm_title(r.get("title")))
    top_artists = sorted((a for a in by_artist.values() if a["score"] >= 3 and a["owned"] <= 15),
                         key=lambda x: -x["score"] / (x["owned"] ** 0.7))[:40]

    artists_out = []
    try:
        with _http() as client:
            for a in top_artists:
                if _blocked({"artist": a["name"]}, is_blocked):
                    continue
                aid = _deezer_artist_id(client, a["row"])
                if not aid:
                    continue
                top = _get_json(client, f"https://api.deezer.com/artist/{aid}/top",
                                {"limit": 10}, quiet=True)
                tracks = []
                for t in (top or {}).get("data") or []:
                    if (t.get("isrc") or "").upper() in a["isrcs"]:
                        continue
                    if _norm_title(t.get("title")) in a["titles"]:
                        continue
                    tracks.append(_deezer_track_item(t, "deezer"))
                if tracks:
                    artists_out.append({"artist": a["name"], "owned": a["owned"],
                                        "tracks": tracks[:8]})
                if len(artists_out) >= n:
                    break
    except Exception as e:
        _last_errors.append(str(e)[:160])

    res = {"albums": albums_out[:n], "artists": artists_out[:n]}
    if _last_errors:
        res["error"] = "red"
    else:
        _cache_set(key, res)
    return res



def album_full(rows: list[dict], album: str, artist: str) -> dict:
    """Full track list of the album on Deezer, marking which songs you already have.
    rows: your songs from that album (id, title, isrc). 7-day cache."""
    key = f"albumfull:{_nrm(artist)}|{_nrm(album)}"
    full = _cache_get(key, 7 * 86400)
    if full is None:
        full = {}
        first = re.split(r"\s*(?:,|;|/| & | feat\.? | ft\.? | x )\s*", artist or "", flags=re.I)[0]
        try:
            with _http() as client:
                d = _get_json(client, "https://api.deezer.com/search/album", {"q": f"{first} {album}", "limit": 10}, quiet=True)
                cands = [a for a in (d or {}).get("data") or []
                         if _nrm((a.get("artist") or {}).get("name")) == _nrm(first)]
                exact = [a for a in cands if _nrm(a.get("title")) == _nrm(album)]
                loose = [a for a in cands if _norm_title(a.get("title")) == _norm_title(album)]
                pick = (exact or loose or [None])[0]
                if pick:
                    al = _get_json(client, f"https://api.deezer.com/album/{pick['id']}", None, quiet=True) or {}
                    full = {"deezer_id": pick["id"], "title": al.get("title"), "cover": al.get("cover_medium"),
                            "tracks": [{"title": t.get("title"), "artist": (t.get("artist") or {}).get("name"),
                                        "duration": t.get("duration"), "deezer_id": t.get("id"),
                                        "isrc": (t.get("isrc") or "").upper() or None, "disc": t.get("disk_number")}
                                       for t in (al.get("tracks") or {}).get("data") or []]}
            if full or not _last_errors:
                _cache_set(key, full)
        except Exception as e:
            _last_errors.append(str(e)[:160])
            return {"tracks": [], "error": "red"}
    if not full.get("tracks"):
        return {"tracks": []}
    by_isrc = {(r.get("isrc") or "").upper(): r for r in rows if r.get("isrc")}
    def core(x):
        x = re.sub(r"\s*[\(\[].*?[\)\]]", " ", _nrm(x))
        return " ".join(re.sub(r"[^0-9a-z]+", " ", re.sub(r"\s+-\s+.*$", "", x)).split())
    by_title = {_norm_title(r.get("title")): r for r in rows}
    by_core = {core(r.get("title")): r for r in rows}
    out, used = [], set()
    for i, t in enumerate(full["tracks"]):
        r = by_isrc.get(t.get("isrc") or "") or by_title.get(_norm_title(t["title"])) or by_core.get(core(t["title"]))
        if r and r.get("id") not in used:
            used.add(r.get("id"))
            out.append(t | {"n": i + 1, "id": r.get("id"), "have": True})
        else:
            out.append(t | {"n": i + 1, "id": None, "have": False, "cover": full.get("cover"), "album": full.get("title")})
    return {"deezer_id": full["deezer_id"], "title": full["title"], "tracks": out,
            "missing": sum(not t["have"] for t in out)}

def last_error() -> str | None:
    return _last_errors[-1] if _last_errors else None
