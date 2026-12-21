
import base64
import os
import random
import re
import shutil
import sqlite3
import time
import unicodedata
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import mutagen
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, ID3, ID3NoHeaderError
from mutagen.mp4 import MP4, MP4Cover
from mutagen.oggopus import OggOpus

import store

BACKUP_DIR = Path(os.environ.get("AF_TAG_BACKUP") or store.data_dir() / "tag-backups")
DAY = 86400
FORMAT_RANK = {"FLAC": 4, "M4A": 3, "OPUS": 2, "MP3": 1}
TAG_KEYS = ("title", "artist", "album", "albumartist", "year", "genre", "track", "disc", "composer", "copyright", "isrc", "date")
_EASY = {"title": "title", "artist": "artist", "album": "album", "albumartist": "albumartist",
         "year": "date", "genre": "genre", "track": "tracknumber", "disc": "discnumber",
         "composer": "composer", "copyright": "copyright", "isrc": "isrc", "date": "date"}
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]

_FEAT = re.compile(r"\s*[\(\[]\s*(?:feat|ft|featuring)\b[^)\]]*[\)\]]", re.I)
_FEAT_TAIL = re.compile(r"\s+(?:feat|ft|featuring)\.?\s+.*$", re.I)
_REMASTER = re.compile(r"\s*[-–—]\s*(?:\d{4}\s*)?remaster(?:ed|izado)?\b.*$", re.I)
_PAREN_REMASTER = re.compile(r"\s*[\(\[]\s*[^)\]]*remaster[^)\]]*[\)\]]", re.I)

COMMA_ARTISTS = ["Tyler, The Creator", "Earth, Wind & Fire", "Black Country, New Road",
                 "Crosby, Stills, Nash & Young", "Crosby, Stills & Nash", "Emerson, Lake & Palmer",
                 "Peter, Paul and Mary", "Blood, Sweat & Tears"]
_COMMA_RE = re.compile("|".join(map(re.escape, COMMA_ARTISTS)), re.I)


def _int(s) -> int:
    """First number in a string («3/12» → 3); 0 if there is none."""
    m = re.match(r"\d+", str(s or ""))
    return int(m.group()) if m else 0


def _norm(s) -> str:
    """Lowercase, no accents, no «(feat…)» or « - Remastered…», only letters and spaces."""
    s = "".join(c for c in unicodedata.normalize("NFKD", str(s or ""))
                if not unicodedata.combining(c)).casefold()
    s = _FEAT.sub(" ", s)
    s = _FEAT_TAIL.sub(" ", s)
    s = _PAREN_REMASTER.sub(" ", s)
    s = _REMASTER.sub(" ", s)
    return " ".join(re.sub(r"[^\w]+", " ", s).split())


def _main_artist(s) -> str:
    """Main artist: the first one (tags separate with «, », except COMMA_ARTISTS)."""
    names = _artists(s)
    return names[0] if names else ""


def _artists(s) -> list[str]:
    """Artist names from an «A, B» field (no repeats, without splitting «Tyler, The Creator»)."""
    keep = []

    def hide(m):
        keep.append(m.group(0))
        return f"\x00{len(keep) - 1}\x00"

    out = []
    for part in re.split(r"[,;]", _COMMA_RE.sub(hide, str(s or ""))):
        part = re.sub(r"\x00(\d+)\x00", lambda m: keep[int(m.group(1))], part).strip()
        if part and part not in out:
            out.append(part)
    return out


def _dup_key(artist, title) -> str:
    """Normalized «main artist + title» key; '' if either is missing."""
    a, t = _norm(_main_artist(artist)), _norm(title)
    return f"{a}|{t}" if a and t else ""


def _hidden(path) -> bool:
    """True if any folder in the path starts with «.» (e.g. .rotos)."""
    return any(p.startswith(".") for p in Path(str(path or "")).parts[:-1])


def _genres(s) -> list[str]:
    """Genres from an «A, B» field (no repeats within the same song)."""
    out = []
    for part in re.split(r"[,;]", str(s or "")):
        part = part.strip()
        if part and part.casefold() not in {x.casefold() for x in out}:
            out.append(part)
    return out


def _play_counts(conn, since=None, until=None, having=0, limit=None) -> list[dict]:
    """[(id, n)] of plays joined to tracks, optionally within a ts range."""
    sql = ("SELECT t.id AS id, COUNT(*) AS n FROM plays p JOIN tracks t ON t.path = p.path"
           " WHERE 1 = 1")
    args = []
    if since is not None:
        sql += " AND p.ts >= ?"
        args.append(since)
    if until is not None:
        sql += " AND p.ts < ?"
        args.append(until)
    sql += " GROUP BY t.id"
    if having:
        sql += " HAVING n > ?"
        args.append(having)
    sql += " ORDER BY n DESC, t.id"
    if limit:
        sql += " LIMIT ?"
        args.append(int(limit))
    return [{"id": r["id"], "n": r["n"]} for r in conn.execute(sql, args)]



def init_duplicate_ignores(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS dup_ignored(
        key TEXT PRIMARY KEY, path TEXT NOT NULL, size INTEGER NOT NULL, mtime INTEGER NOT NULL,
        ts REAL NOT NULL, title TEXT, artist TEXT)""")


def refresh_duplicate_ignores(conn):
    entries = list(conn.execute("SELECT * FROM dup_ignored"))
    missing = {}
    for entry in entries:
        if not os.path.lexists(entry["path"]):
            missing.setdefault((entry["size"], entry["mtime"]), []).append(entry)
    if not missing:
        return
    paths = {entry["path"] for entry in entries}
    seconds = {mtime // 1_000_000_000 for _, mtime in missing}
    for row in conn.execute("SELECT path, mtime, title, artist FROM tracks ORDER BY path"):
        path = row["path"]
        if path in paths or row["mtime"] is None:
            continue
        second = int(row["mtime"])
        if second not in seconds and second - 1 not in seconds:
            continue
        try:
            stat = os.stat(path)
        except OSError:
            continue
        matches = missing.get((stat.st_size, stat.st_mtime_ns))
        if matches:
            entry = matches.pop(0)
            conn.execute("UPDATE dup_ignored SET key=?, path=?, title=?, artist=? WHERE key=?",
                         (path, path, row["title"], row["artist"], entry["key"]))


@lru_cache(maxsize=2048)
def _duplicate_audio_info(path, size, mtime, duration):
    bitrate = round(size * 8 / duration) if duration else 0
    rate = 0
    try:
        with open(path, "rb") as audio:
            info = mutagen.File(audio).info
        bitrate = getattr(info, "bitrate", 0) or bitrate
        rate = getattr(info, "sample_rate", 0) or 0
    except (OSError, mutagen.MutagenError, AttributeError, ValueError):
        pass
    return {"size": size, "bitrate": bitrate, "rate": rate}


def duplicate_quality(track):
    try:
        stat = os.stat(track["path"])
    except OSError:
        return {"size": None, "bitrate": None, "rate": None}
    return _duplicate_audio_info(track["path"], stat.st_size, stat.st_mtime_ns, track["duration"])


def _duplicate_rank(track, in_lists):
    return (-FORMAT_RANK.get((track["fmt"] or "").upper(), 0),
            -in_lists.get(track["path"], 0), track["id"])


def _playlist_counts(conn):
    return {r["path"]: r["n"] for r in conn.execute(
        "SELECT path, COUNT(*) AS n FROM playlist_items GROUP BY path")}


def duplicate_replacement(conn, victim_id, roots):
    for group in duplicates(conn, include_ignored=True):
        if any(track["id"] == victim_id for track in group["tracks"]):
            candidates = [track for track in group["tracks"] if track["id"] != victim_id
                          and inside(track["path"], roots) and os.path.isfile(track["path"])]
            counts = _playlist_counts(conn)
            return min(candidates, key=lambda track: _duplicate_rank(track, counts), default=None)
    return None


def duplicates(conn: sqlite3.Connection, *, include_ignored=False) -> list[dict]:
    """Groups of repeated songs (same ISRC or same artist+title and ±3 s).

    keep = best format (FLAC>M4A>OPUS>MP3) and, on a tie, the one in more playlists.
    Paths with any folder starting with «.» are excluded. key = «isrc:…» or «meta:…».
    """
    rows = [r for r in conn.execute(
        "SELECT id, path, title, artist, isrc, duration, fmt, album FROM tracks ORDER BY id")
        if not _hidden(r["path"])]
    n = len(rows)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)

    by_isrc = {}
    for i, r in enumerate(rows):
        isrc = (r["isrc"] or "").strip().upper()
        if isrc:
            by_isrc.setdefault(isrc, []).append(i)
    for group in by_isrc.values():
        for j in group[1:]:
            union(group[0], j)

    by_meta = {}
    for i, r in enumerate(rows):
        key = _dup_key(r["artist"], r["title"])
        if key:
            by_meta.setdefault(key, []).append(i)
    for group in by_meta.values():
        for a in range(len(group)):
            da = rows[group[a]]["duration"] or 0
            if not da:
                continue
            for b in range(a + 1, len(group)):
                db = rows[group[b]]["duration"] or 0
                if db and abs(da - db) <= 3:
                    union(group[a], group[b])

    ignored = set()
    if not include_ignored and conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='dup_ignored'"
    ).fetchone():
        ignored = {r["path"] for r in conn.execute("SELECT path FROM dup_ignored")}
    in_lists = _playlist_counts(conn)

    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)

    out = []
    for members in groups.values():
        visible = [i for i in members if rows[i]["path"] not in ignored]
        if len(visible) < 2:
            continue
        tracks = [{"id": r["id"], "path": r["path"], "fmt": r["fmt"] or "",
                   "title": r["title"] or Path(r["path"]).name, "artist": r["artist"] or "",
                   "duration": round(float(r["duration"] or 0), 2), "album": r["album"] or ""}
                  for r in (rows[i] for i in visible)]
        keep = min(tracks, key=lambda track: _duplicate_rank(track, in_lists))
        isrc = next(((rows[i]["isrc"] or "").strip().upper() for i in sorted(members)
                     if (rows[i]["isrc"] or "").strip()), "")
        key = f"isrc:{isrc}" if isrc else "meta:" + _dup_key(rows[members[0]]["artist"],
                                                             rows[members[0]]["title"])
        out.append({"key": key, "tracks": tracks, "keep": keep["id"]})
    out.sort(key=lambda g: (-len(g["tracks"]), g["key"]))
    return out



def problems(conn: sqlite3.Connection, *, resolve=lambda path: path) -> dict:
    """Ids with problems: missing file, no cover, no lyrics or no title/artist."""
    out = {"missing_file": [], "no_cover": [], "no_lyrics": [], "no_tags": []}
    for r in conn.execute("SELECT id, path, cover, lyrics, title, artist FROM tracks ORDER BY id"):
        path = resolve(r["path"]) if r["path"] else ""
        if path is not None and not os.path.exists(path):
            out["missing_file"].append(r["id"])
        if not (r["cover"] or "").strip():
            out["no_cover"].append(r["id"])
        if not r["lyrics"]:
            out["no_lyrics"].append(r["id"])
        if not (r["title"] or "").strip() or not (r["artist"] or "").strip():
            out["no_tags"].append(r["id"])
    return out



def smart_lists(conn: sqlite3.Connection, now: float | None = None) -> list[dict]:
    now = time.time() if now is None else float(now)
    month = now - 30 * DAY

    top_month = [x["id"] for x in _play_counts(conn, since=month, until=now, limit=50)]

    new_tracks = [r["id"] for r in conn.execute(
        "SELECT id FROM tracks WHERE added >= ? ORDER BY added DESC, id", (month,))]

    forgotten = [r["id"] for r in conn.execute(
        "SELECT t.id AS id, MAX(p.ts) AS last FROM favorites f"
        " JOIN tracks t ON t.path = f.path LEFT JOIN plays p ON p.path = f.path"
        " GROUP BY t.id HAVING last IS NULL OR last < ?"
        " ORDER BY COALESCE(last, 0), t.id", (now - 60 * DAY,))]

    never_played = [r["id"] for r in conn.execute(
        "SELECT t.id AS id FROM tracks t WHERE NOT EXISTS"
        " (SELECT 1 FROM plays p WHERE p.path = t.path) ORDER BY t.id")]
    rng = random.Random(int(now // DAY))
    never_played = rng.sample(never_played, min(100, len(never_played)))

    on_repeat = [x["id"] for x in _play_counts(conn, having=20, limit=50)]

    return [
        {"key": "top_month", "name": "Most played this month", "ids": top_month},
        {"key": "new", "name": "New", "ids": new_tracks},
        {"key": "forgotten_favs", "name": "Forgotten favorites", "ids": forgotten},
        {"key": "never", "name": "Never played", "ids": never_played},
        {"key": "on_repeat", "name": "On repeat", "ids": on_repeat},
    ]



def recap(conn: sqlite3.Connection, year=None, month=None) -> dict:
    """Summary for a local year/month (no year = everything): minutes, tops, hours and streaks.

    «period» is the English label («All», «2026», «October 2026»); «first_play»
    is a local ISO date (or None) and «new_artists» is a list of names whose first
    play falls inside the period. Plays of paths no longer in tracks are ignored.
    """
    year = int(year) if year else None
    try:
        month = int(month) if month else None
    except (TypeError, ValueError):
        month = None
    if month not in range(1, 13):
        month = None

    start = end = None
    label = "All"
    if year and month:
        start = datetime(year, month, 1).astimezone()
        end = datetime(year + (month == 12), month % 12 + 1, 1).astimezone()
        label = f"{MONTHS[month - 1]} {year}"
    elif year:
        start = datetime(year, 1, 1).astimezone()
        end = datetime(year + 1, 1, 1).astimezone()
        label = str(year)

    sql = ("SELECT p.ts AS ts, t.id AS id, t.title AS title, t.artist AS artist,"
           " t.album AS album, t.albumartist AS albumartist, t.genre AS genre,"
           " t.duration AS duration FROM plays p JOIN tracks t ON t.path = p.path")
    args = ()
    if start:
        sql += " WHERE p.ts >= ? AND p.ts < ?"
        args = (start.timestamp(), end.timestamp())
    rows = conn.execute(sql + " ORDER BY p.ts", args).fetchall()

    by_hour = [0] * 24
    by_weekday = [0] * 7
    days = set()
    tracks = {}
    artists = {}
    albums = {}
    genres = {}
    total_sec = 0.0
    plays = 0
    first = None

    for r in rows:
        ts = float(r["ts"] or 0)
        if not ts:
            continue
        dur = max(0.0, float(r["duration"] or 0))
        total_sec += dur
        plays += 1
        dt = datetime.fromtimestamp(ts)
        by_hour[dt.hour] += 1
        by_weekday[dt.weekday()] += 1
        days.add(dt.date())
        if first is None or ts < first:
            first = ts

        t = tracks.setdefault(r["id"], {"id": r["id"], "title": r["title"] or "",
                                        "artist": r["artist"] or "", "plays": 0})
        t["plays"] += 1

        for name in _artists(r["artist"]):
            key = _norm(name)
            if not key:
                continue
            a = artists.setdefault(key, {"name": name, "plays": 0, "minutes": 0.0})
            a["plays"] += 1
            a["minutes"] += dur / 60

        if (r["album"] or "").strip():
            name = r["album"].strip()
            artist = (r["albumartist"] or r["artist"] or "").strip()
            key = (name, artist)
            al = albums.setdefault(key, {"album": name, "artist": artist, "plays": 0, "minutes": 0.0})
            al["plays"] += 1
            al["minutes"] += dur / 60

        for name in _genres(r["genre"]):
            g = genres.setdefault(name.casefold(), {"genre": name, "plays": 0, "minutes": 0.0})
            g["plays"] += 1
            g["minutes"] += dur / 60

    top_tracks = sorted(tracks.values(), key=lambda x: (-x["plays"], x["id"]))[:10]
    top_artists = sorted(artists.values(), key=lambda x: (-x["plays"], x["name"].casefold()))[:10]
    top_albums = sorted(albums.values(), key=lambda x: (-x["plays"], x["album"].casefold()))[:5]
    top_genres = sorted(genres.values(), key=lambda x: (-x["plays"], x["genre"].casefold()))[:5]
    for item in top_artists + top_albums + top_genres:
        item["minutes"] = round(item["minutes"], 1)

    streak = 0
    if days:
        ordered = sorted(days)
        run = best = 1
        for before, after in zip(ordered, ordered[1:]):
            run = run + 1 if (after - before).days == 1 else 1
            best = max(best, run)
        streak = best

    firsts = {}
    for r in conn.execute("SELECT p.ts AS ts, t.artist AS artist FROM plays p"
                          " JOIN tracks t ON t.path = p.path"):
        ts = float(r["ts"] or 0)
        for name in _artists(r["artist"]):
            key = _norm(name)
            if key and (key not in firsts or ts < firsts[key][0]):
                firsts[key] = (ts, name)

    lo = start.timestamp() if start else float("-inf")
    hi = end.timestamp() if end else float("inf")
    new_artists = [{"name": artists[key]["name"], "plays": artists[key]["plays"]}
                   for key, (ts, _) in firsts.items()
                   if lo <= ts < hi and key in artists]
    new_artists.sort(key=lambda x: (-x["plays"], x["name"].casefold()))

    return {
        "period": label,
        "minutes": round(total_sec / 60, 1),
        "plays": plays,
        "top_tracks": top_tracks,
        "top_artists": top_artists,
        "top_albums": top_albums,
        "top_genres": top_genres,
        "by_hour": by_hour,
        "by_weekday": by_weekday,
        "first_play": datetime.fromtimestamp(first).isoformat(timespec="seconds") if first else None,
        "streak_days": streak,
        "new_artists": [x["name"] for x in new_artists],
    }



def _backup(path: Path) -> Path:
    """Copy the file to BACKUP_DIR/<name>.bak-<date> (never overwrite older copies)."""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dst = BACKUP_DIR / f"{path.name}.bak-{stamp}"
    n = 1
    while dst.exists():
        dst = BACKUP_DIR / f"{path.name}.bak-{stamp}-{n}"
        n += 1
    shutil.copy2(path, dst)
    return dst


def read_tags(path) -> dict:
    """Basic tags with mutagen easy; if the file can't be read, everything empty."""
    out = {"title": "", "artist": "", "album": "", "albumartist": "", "year": "",
           "genre": "", "track": 0, "disc": 0, "composer": "", "copyright": "", "isrc": "", "date": ""}
    try:
        f = mutagen.File(str(path), easy=True)
    except Exception:
        return out
    tags = getattr(f, "tags", None) or {}

    def one(key):
        v = tags.get(key)
        if isinstance(v, (list, tuple)):
            v = v[0] if v else ""
        return str(v).strip() if v is not None else ""

    for key in ("composer", "copyright", "isrc", "date"):
        out[key] = one(key)
    out["title"] = one("title")
    out["artist"] = one("artist")
    out["album"] = one("album")
    out["albumartist"] = one("albumartist")
    out["genre"] = one("genre")
    year = one("date") or one("year")
    m = re.match(r"\d{4}", year)
    out["year"] = m.group() if m else ""
    out["track"] = _int(one("tracknumber"))
    out["disc"] = _int(one("discnumber"))
    return out


def write_tags(path, changes: dict) -> dict:
    """Write only the given keys (title/artist/album/albumartist/year/genre/track/disc).

    The file is copied to BACKUP_DIR first. An empty or None value deletes that tag.
    Unknown keys are ignored. Returns read_tags() of the file already written.
    """
    p = Path(path)
    wanted = {k: v for k, v in (changes or {}).items() if k in TAG_KEYS}
    if not wanted:
        return read_tags(p)
    if not p.is_file():
        raise FileNotFoundError(str(p))
    _backup(p)
    f = mutagen.File(str(p), easy=True)
    if f is None:
        raise ValueError(f"can't write tags to {p.name}")
    if f.tags is None:
        f.add_tags()
    for key, value in wanted.items():
        easy = _EASY[key]
        if value is None or str(value).strip() == "":
            if easy in f.tags:
                del f.tags[easy]
        else:
            f.tags[easy] = str(value).strip()
    f.save()
    return read_tags(p)


def write_cover(path, jpeg_bytes: bytes) -> bool:
    """Set a JPEG cover as the front image (type 3) in FLAC/Opus/MP3/M4A.

    The file is copied to BACKUP_DIR first. Returns True.
    """
    p = Path(path)
    ext = p.suffix.lower()
    if ext not in (".flac", ".opus", ".mp3", ".m4a"):
        raise ValueError(f"format does not support a cover: {ext}")
    if not p.is_file():
        raise FileNotFoundError(str(p))
    if not jpeg_bytes:
        raise ValueError("the cover is empty")
    _backup(p)

    if ext == ".flac":
        f = FLAC(str(p))
        pic = Picture()
        pic.type, pic.mime, pic.desc, pic.data = 3, "image/jpeg", "", jpeg_bytes
        f.clear_pictures()
        f.add_picture(pic)
        f.save()
    elif ext == ".opus":
        f = OggOpus(str(p))
        pic = Picture()
        pic.type, pic.mime, pic.desc, pic.data = 3, "image/jpeg", "", jpeg_bytes
        f["metadata_block_picture"] = [base64.b64encode(pic.write()).decode("ascii")]
        f.save()
    elif ext == ".mp3":
        try:
            tags = ID3(str(p))
        except ID3NoHeaderError:
            tags = ID3()
        tags.delall("APIC")
        tags.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="", data=jpeg_bytes))
        tags.save(str(p))
    else:
        f = MP4(str(p))
        f["covr"] = [MP4Cover(jpeg_bytes, imageformat=MP4Cover.FORMAT_JPEG)]
        f.save()
    return True


def inside(path, roots) -> bool:
    """True if ``path`` (symlinks resolved) is a file/folder strictly inside one of the library ``roots``."""
    if not path or not roots:
        return False
    p = os.path.normcase(os.path.realpath(path))
    resolved = (os.path.normcase(os.path.realpath(root)) for root in roots if root)
    return any(p != root and p.startswith(root.rstrip(os.path.sep) + os.path.sep) for root in resolved)
