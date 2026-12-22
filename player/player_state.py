import ntpath
import os
import sqlite3
import tempfile
import threading
import time
from pathlib import Path

import libtools
import music_disks
import platform_compat
import store
from player_settings import DEFAULTS, merge_shortcuts


HERE = Path(__file__).resolve().parent


DATA = store.data_dir()


CACHE = store.cache_dir()


COVERS = CACHE / "covers"


SOCK = platform_compat.ipc_path(CACHE)


AUDIO = {".flac", ".mp3", ".m4a", ".opus", ".ogg", ".wav", ".aac"}


store.ensure_data_dir(DATA)


COVERS.mkdir(parents=True, exist_ok=True)


store.migrate_secrets(DATA)


def tr(s: str, **v) -> str:
    """Translate a user-facing backend string (English source) to the UI language."""
    from i18n_es import ES
    r = ES.get(s, s) if settings().get("lang") == "es" else s
    return r.format(**v) if v else r


def settings() -> dict:
    try:
        saved = store.read_settings(DATA, DEFAULTS)
        saved["shortcuts"] = merge_shortcuts(saved["shortcuts"] if isinstance(saved["shortcuts"], dict) else {})
        return saved
    except (OSError, ValueError):
        return dict(DEFAULTS)


_settings_lock = threading.Lock()


def save_settings(changes: dict) -> dict:
    with _settings_lock:
        s = settings() | {k: v for k, v in changes.items() if k in DEFAULTS}
        store.write_settings(DATA, s)
        return s


_db_lock = threading.Lock()


def _fold(v):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", v or "") if not unicodedata.combining(c)).casefold()


def _init_library(conn):
    conn.create_function("fold", 1, _fold, deterministic=True)
    if platform_compat.is_windows():
        conn.create_function("windows_path_key", 1, lambda path: music_disks.path_key(path, ntpath), deterministic=True)
    conn.executescript("""
CREATE TABLE IF NOT EXISTS tracks(
  id INTEGER PRIMARY KEY, path TEXT UNIQUE, mtime REAL, title TEXT, artist TEXT, album TEXT,
  albumartist TEXT, track INTEGER, disc INTEGER, year TEXT, genre TEXT, duration REAL,
  isrc TEXT, spotify TEXT, cover TEXT, lyrics INTEGER, added REAL, fmt TEXT);
CREATE TABLE IF NOT EXISTS music_video_cache(
  path TEXT PRIMARY KEY, signature TEXT NOT NULL, expires REAL NOT NULL,
  candidates TEXT NOT NULL, selected TEXT);
CREATE TABLE IF NOT EXISTS favorites(path TEXT PRIMARY KEY, ts REAL);
CREATE TABLE IF NOT EXISTS plays(path TEXT, ts REAL);
CREATE INDEX IF NOT EXISTS ix_plays_path ON plays(path, ts);
CREATE INDEX IF NOT EXISTS ix_plays_ts ON plays(ts);
CREATE TABLE IF NOT EXISTS artcache(key TEXT PRIMARY KEY, url TEXT);
CREATE INDEX IF NOT EXISTS ix_album ON tracks(album, albumartist);
CREATE TABLE IF NOT EXISTS playlists(id INTEGER PRIMARY KEY, name TEXT, created REAL);
CREATE TABLE IF NOT EXISTS playlist_items(pid INTEGER, path TEXT, pos REAL, added REAL);
""")


    if "cover" not in {r[1] for r in conn.execute("PRAGMA table_info(playlists)")}:
        conn.execute("ALTER TABLE playlists ADD COLUMN cover TEXT")


    if "descr" not in {r[1] for r in conn.execute("PRAGMA table_info(playlists)")}:
        conn.execute("ALTER TABLE playlists ADD COLUMN descr TEXT")
        conn.commit()


    if "tracktotal" not in {r[1] for r in conn.execute("PRAGMA table_info(tracks)")}:
        conn.execute("ALTER TABLE tracks ADD COLUMN tracktotal INTEGER")
        conn.execute("UPDATE tracks SET mtime=0")
        conn.commit()


    if "gain" not in {r[1] for r in conn.execute("PRAGMA table_info(tracks)")}:
        conn.execute("ALTER TABLE tracks ADD COLUMN gain REAL")
        conn.commit()


    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version < 2:
        with conn:
            if version == 0:
                conn.execute("UPDATE tracks SET mtime=NULL WHERE fmt='MP3'")
            conn.execute("UPDATE tracks SET mtime=NULL WHERE fmt IN ('WAV', 'WAVE', 'AIF', 'AIFF')")
            conn.execute("PRAGMA user_version=2")

    libtools.init_duplicate_ignores(conn)


def _open_library(path):
    conn = sqlite3.connect(path, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        _init_library(conn)
    except sqlite3.DatabaseError as exc:
        conn.close()
        if getattr(exc, "sqlite_errorcode", 0) & 255 not in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
            raise
        backup = Path(tempfile.mkdtemp(prefix="library.corrupt-", dir=path.parent))
        for suffix in ("-wal", "-shm", "-journal", ""):
            original = path.with_name(path.name + suffix)
            if original.exists():
                original.replace(backup / original.name)
        _log(f"Damaged library preserved in {backup}")
        conn = sqlite3.connect(path, check_same_thread=False, timeout=30)
        conn.row_factory = sqlite3.Row
        _init_library(conn)
    return conn


def q(sql, args=()):
    with _db_lock:
        return [dict(r) for r in db.execute(sql, args).fetchall()]


COLS = "id,title,artist,album,albumartist,track,disc,year,genre,duration,cover,lyrics,fmt,added,tracktotal"


def _atomic_write(path: Path, data: bytes):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        tmp = Path(file.name)
        try:
            file.write(data)
            file.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def _log(msg: str):
    print(time.strftime("%F %T"), msg, flush=True)


FIRST_LIBRARY = not (DATA / "library.db").exists()
db = _open_library(DATA / "library.db")
