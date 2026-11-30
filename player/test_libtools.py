import base64
import json
import os
import sqlite3
import subprocess
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path

from mutagen.flac import FLAC, Picture
from mutagen.id3 import ID3
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from PIL import Image

import libtools
import pytest

REAL_DB = Path(os.environ["AF_TEST_LIBRARY_COPY"]) if os.environ.get("AF_TEST_LIBRARY_COPY") else None
NOW = datetime(2026, 10, 21, 23, 0, 0).timestamp()
DAY0 = datetime(2026, 10, 21)


def at(days, hour=12):
    """Local epoch of «N days ago at H:00» relative to NOW."""
    return int((DAY0 - timedelta(days=days)).replace(hour=hour).timestamp())


SCHEMA = """
CREATE TABLE tracks(
  id INTEGER PRIMARY KEY, path TEXT UNIQUE, mtime REAL, title TEXT, artist TEXT, album TEXT,
  albumartist TEXT, track INTEGER, disc INTEGER, year TEXT, genre TEXT, duration REAL,
  isrc TEXT, spotify TEXT, cover TEXT, lyrics INTEGER, added REAL, fmt TEXT, tracktotal INTEGER);
CREATE TABLE favorites(path TEXT PRIMARY KEY, ts REAL);
CREATE TABLE plays(path TEXT, ts REAL);
CREATE TABLE playlists(id INTEGER PRIMARY KEY, name TEXT, created REAL, cover TEXT);
CREATE TABLE playlist_items(pid INTEGER, path TEXT, pos REAL, added REAL);
"""


def track(conn, media, tid, name, title, artist, **kw):
    row = {"id": tid, "path": str(media / name), "title": title, "artist": artist, "album": "—",
           "albumartist": artist, "duration": 100.0, "fmt": "FLAC", "isrc": "", "cover": "cov",
           "lyrics": 1, "added": NOW - 60 * libtools.DAY, "genre": ""}
    row.update(kw)
    if not row["albumartist"]:
        row["albumartist"] = artist
    conn.execute("INSERT INTO tracks(id, path, mtime, title, artist, album, albumartist, track, disc,"
                 " year, genre, duration, isrc, spotify, cover, lyrics, added, fmt, tracktotal)"
                 " VALUES(:id,:path,0,:title,:artist,:album,:albumartist,1,1,'2010',:genre,:duration,"
                 ":isrc,'',:cover,:lyrics,:added,:fmt,10)", row)
    return row["path"]


@pytest.fixture
def conn(tmp_path):
    media = tmp_path / "media"
    media.mkdir(parents=True, exist_ok=True)
    (media / ".rotos").mkdir(exist_ok=True)
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)

    paths = {}
    paths[1] = track(db, media, 1, "song1.flac", "Canción Ñ (feat. Otro)", "Artista Uno",
                     isrc="ISRC0001", duration=200.0, fmt="FLAC", album="Álbum A",
                     albumartist="Artista Uno", cover="cov1", added=NOW - 5 * libtools.DAY,
                     genre="Pop")
    paths[2] = track(db, media, 2, "song1_copy.opus", "cancion n", "ARTISTA UNO",
                     duration=201.2, fmt="OPUS", album="Album A", albumartist="Artista Uno",
                     added=NOW - 2 * libtools.DAY, genre="Pop")
    paths[3] = track(db, media, 3, "song1_remaster.m4a", "Canción Ñ (Remastered 2011)", "Artista Uno",
                     isrc="ISRC0001", duration=260.0, fmt="M4A", album="Álbum A",
                     added=NOW - 35 * libtools.DAY, genre="Pop")
    paths[4] = track(db, media, 4, "song1_mp3.mp3", "Canción Ñ - Remastered 2011", "artista uno",
                     duration=199.6, fmt="MP3", album="Álbum A", added=NOW - 40 * libtools.DAY,
                     genre="Pop")
    paths[5] = track(db, media, 5, ".rotos/song1_hidden.flac", "Canción Ñ", "Artista Uno",
                     isrc="ISRC0001", duration=200.0, fmt="FLAC", album="Álbum A",
                     added=NOW - 4 * libtools.DAY, genre="Pop")
    paths[6] = track(db, media, 6, "song2.flac", "Otra Canción", "Otro Artista", isrc="ISRC0002",
                     duration=180.0, fmt="FLAC", album="B", albumartist="Otro Artista",
                     cover="cov6", lyrics=0, added=NOW - 1 * libtools.DAY, genre="Rock")
    paths[7] = track(db, media, 7, "song2_dup.flac", "otra cancion", "Otro Artista", duration=181.0,
                     fmt="FLAC", album="B", albumartist="Otro Artista", added=NOW - 3 * libtools.DAY,
                     genre="Rock")
    paths[8] = track(db, media, 8, "song2_lejos.flac", "Otra Canción", "Otro Artista", duration=200.0,
                     fmt="FLAC", album="B", albumartist="Otro Artista", added=NOW - 45 * libtools.DAY,
                     genre="Rock")
    paths[9] = track(db, media, 9, "otra.flac", "Sola", "Uno", duration=100.0, fmt="FLAC", album="D",
                     albumartist="Uno", cover="", lyrics=0, added=NOW - 6 * libtools.DAY, genre="Pop")
    paths[10] = track(db, media, 10, "sin_tags.flac", "", "", duration=90.0, fmt="FLAC", album="E",
                      albumartist="", added=NOW - 7 * libtools.DAY)
    paths[11] = track(db, media, 11, "perdida.flac", "Perdida", "X", duration=80.0, fmt="FLAC",
                      album="F", albumartist="X", added=NOW - 8 * libtools.DAY)
    paths[12] = track(db, media, 12, "fav_never.flac", "Fav nunca", "Nadie", duration=120.0, fmt="FLAC",
                      album="F2", albumartist="Nadie", added=NOW - 10 * libtools.DAY)
    paths[13] = track(db, media, 13, "fav_old.flac", "Fav vieja", "Solitaria", duration=150.0, fmt="FLAC",
                      album="D2", albumartist="Solitaria", added=NOW - 15 * libtools.DAY, genre="Pop")
    paths[14] = track(db, media, 14, "played_recent.flac", "Reciente", "Artista Uno, Dos",
                      duration=200.0, fmt="FLAC", album="Álbum A", albumartist="Artista Uno",
                      added=NOW - 20 * libtools.DAY, genre="Pop, Rock")
    paths[15] = track(db, media, 15, "repeated.flac", "Repetida", "Artista Uno", duration=210.0,
                      fmt="FLAC", album="C", albumartist="Artista Uno",
                      added=NOW - 25 * libtools.DAY, genre="Electrónica")
    paths[16] = track(db, media, 16, "never.flac", "Nunca", "Nadie", duration=130.0, fmt="FLAC",
                      album="G", albumartist="Nadie", added=NOW - 29 * libtools.DAY)
    paths[17] = track(db, media, 17, "played_five.flac", "Cinco dias", "Otro Artista", duration=170.0,
                      fmt="FLAC", album="B", albumartist="Otro Artista",
                      added=NOW - 31 * libtools.DAY, genre="Rock")
    paths[18] = track(db, media, 18, "antiguo.flac", "Antiguo", "Antiguo", duration=140.0, fmt="FLAC",
                      album="H", albumartist="Antiguo", added=NOW - 50 * libtools.DAY)
    paths[19] = track(db, media, 19, "sin_isrc.flac", "Sin Código", "Mismo", duration=170.0, fmt="FLAC",
                      album="I", albumartist="Mismo", added=NOW - 60 * libtools.DAY)
    paths[20] = track(db, media, 20, "sin_isrc_2.flac", "sin codigo", "Mismo", duration=171.0, fmt="FLAC",
                      album="I", albumartist="Mismo", added=NOW - 61 * libtools.DAY)

    for i, name in enumerate(["song1.flac", "song1_copy.opus", "song1_remaster.m4a",
                              "song1_mp3.mp3", ".rotos/song1_hidden.flac", "song2.flac",
                              "song2_dup.flac", "song2_lejos.flac", "otra.flac", "sin_tags.flac",
                              "fav_never.flac", "fav_old.flac", "played_recent.flac",
                              "repeated.flac", "never.flac", "played_five.flac",
                              "antiguo.flac", "sin_isrc.flac", "sin_isrc_2.flac"]):
        (media / name).parent.mkdir(parents=True, exist_ok=True)
        (media / name).write_bytes(b"x")

    playlists = {1: [1, 7], 2: [1, 7], 3: [7]}
    for pid, ids in playlists.items():
        db.execute("INSERT INTO playlists(id, name, created, cover) VALUES(?,?,?, '')",
                     (pid, f"Lista {pid}", NOW))
        for pos, tid in enumerate(ids):
            db.execute("INSERT INTO playlist_items(pid, path, pos, added) VALUES(?,?,?,?)",
                         (pid, paths[tid], pos, NOW))

    for tid, ts in [(12, at(100)), (13, at(50)), (17, at(30))]:
        db.execute("INSERT INTO favorites(path, ts) VALUES(?,?)", (paths[tid], ts))

    plays = [(paths[14], at(0, 10)), (paths[14], at(0, 11)), (paths[14], at(10, 18)),
             (paths[6], at(1, 12)), (paths[15], at(2, 9)), (paths[13], at(100, 8)),
             (paths[17], at(5, 20)), (paths[18], at(400, 14)),
             (str(tmp_path / "missing.flac"), at(0, 13))]
    plays += [(paths[15], at(401 + i, 21)) for i in range(21)]
    db.executemany("INSERT INTO plays(path, ts) VALUES(?,?)", plays)
    db.commit()
    yield db
    db.close()



def test_helpers():
    assert libtools._artists('Tyler, The Creator, Kali Uchis') == ['Tyler, The Creator', 'Kali Uchis'], 'does not split artists with a comma in the name'
    assert libtools._artists('A, B, A') == ['A', 'B'], 'artists without repeats'
    assert libtools._main_artist('Tyler, The Creator, Kali Uchis') == 'Tyler, The Creator', 'main artist with a protected comma'
    assert libtools._norm('Canción Ñ (feat. X) - Remastered 2011') == 'cancion n', 'normalizes accents, feat and remastered'
    assert libtools._hidden('/m/.rotos/a.flac') and (not libtools._hidden('/m/a.flac')), 'detects folders starting with «.»'


def test_duplicates(conn):
    got = libtools.duplicates(conn)
    assert len(got) == 3, '3 duplicate groups'
    assert got[0]['key'] == 'isrc:ISRC0001', 'key of the big group by ISRC'
    assert [t['id'] for t in got[0]['tracks']] == [1, 2, 3, 4], 'ids of the big group'
    assert got[0]['keep'] == 1, 'keep = FLAC in more playlists'
    assert got[1]['key'] == 'isrc:ISRC0002', 'group key (uses the ISRC any member has)'
    assert [t['id'] for t in got[1]['tracks']] == [6, 7], 'ids of the group with a format tie'
    assert got[1]['keep'] == 7, 'keep = same format and more playlists'
    assert got[2]['key'] == 'meta:mismo|sin codigo', 'meta key: no ISRC'
    assert [t['id'] for t in got[2]['tracks']] == [19, 20], 'ids of the group without ISRC'
    assert got[2]['keep'] == 19, 'keep by id when format and playlists tie'
    assert all((t['id'] != 5 for g in got for t in g['tracks'])), 'excludes folders starting with «.»'
    assert all((t['id'] != 8 for g in got for t in g['tracks'])), '±3 s: does not join distant durations'
    assert all((g['keep'] in [t['id'] for t in g['tracks']] for g in got)), 'keep belongs to the group'
    json.dumps(got, ensure_ascii=False)


def test_problems(conn):
    got = libtools.problems(conn)
    assert got['missing_file'] == [11], 'missing_file'
    assert got['no_cover'] == [9], 'no_cover'
    assert got['no_lyrics'] == [6, 9], 'no_lyrics'
    assert got['no_tags'] == [10], 'no_tags'
    json.dumps(got)


def test_smart_lists(conn):
    got = libtools.smart_lists(conn, now=NOW)
    assert [x['key'] for x in got] == ['top_month', 'new', 'forgotten_favs', 'never', 'on_repeat'], 'order of the lists'
    assert [x['name'] for x in got] == ['Most played this month', 'New', 'Forgotten favorites', 'Never played', 'On repeat'], 'list names'
    lists = {x["key"]: x["ids"] for x in got}
    assert lists['top_month'] == [14, 6, 15, 17], 'top_mes (max 50)'
    assert lists['new'][:3] == [6, 2, 7], 'new tracks sorted by added desc'
    assert len(lists['new']) == 13, 'new tracks from the last 30 days'
    assert lists['forgotten_favs'] == [12, 13], 'favorites not played in 60 days'
    assert 16 in lists['never'] and 12 in lists['never'], 'never played includes the silent ones'
    assert 14 not in lists['never'] and 15 not in lists['never'], 'never played excludes played ones'
    assert lists['on_repeat'] == [15], 'on repeat (>20 plays)'
    assert len(lists['never']) <= 100, 'never played returns 100 at most'
    got2 = libtools.smart_lists(conn, now=NOW)
    assert got2[3]['ids'] == lists['never'], 'daily seed: same selection'
    json.dumps(got, ensure_ascii=False)


def test_recap(conn):
    w = libtools.recap(conn, year=2026)
    assert w['period'] == '2026', 'period of the year'
    assert w['plays'] == 7, 'plays of the year (ignores paths not in tracks)'
    assert w['minutes'] == 21.8, 'minutes played'
    assert [t['id'] for t in w['top_tracks']] == [14, 6, 13, 15, 17], 'top_tracks'
    assert w['top_tracks'][0] == {'id': 14, 'title': 'Reciente', 'artist': 'Artista Uno, Dos', 'plays': 3}, 'top 1 entry'
    assert [a['name'] for a in w['top_artists']] == ['Artista Uno', 'Dos', 'Otro Artista', 'Solitaria'], 'top_artists (splits on commas)'
    assert w['top_artists'][0]['minutes'] == 13.5, 'minutes of the top artist'
    assert [a['album'] for a in w['top_albums']] == ['Álbum A', 'B', 'C', 'D2'], 'top_albums'
    assert [g['genre'] for g in w['top_genres']] == ['Rock', 'Pop', 'Electrónica'], 'top_genres'
    assert sum(w['by_hour']) == 7, 'by_hour adds up the plays'
    assert w['by_hour'][10] == 1, 'by_hour[10]'
    assert w['by_weekday'][2] == 2, 'by_weekday: Wednesday (0 = Monday)'
    assert w['streak_days'] == 3, 'streak of 3 days in a row'
    assert w['first_play'] == datetime.fromtimestamp(at(100, 8)).isoformat(timespec='seconds'), 'first_play in local ISO'
    assert w['new_artists'] == ['Dos', 'Otro Artista', 'Solitaria'], 'new_artists of the period'

    m = libtools.recap(conn, year=2026, month=10)
    assert m['period'] == 'October 2026', 'period of the month'
    assert m['plays'] == 6, 'plays of the month'
    assert m['minutes'] == 19.3, 'minutes of the month'
    assert [t['id'] for t in m['top_tracks']] == [14, 6, 15, 17], 'top_tracks of the month'

    todo = libtools.recap(conn)
    assert todo['period'] == 'All', 'period without filter'
    assert todo['plays'] == 29, 'plays of the whole history'
    assert todo['minutes'] == 97.7, 'minutes of the whole history'
    assert todo['streak_days'] == 22, 'longest streak in history'
    assert todo['first_play'] == datetime.fromtimestamp(at(421, 21)).isoformat(timespec='seconds'), 'first play in history'
    assert set(todo['new_artists']) == {'Artista Uno', 'Dos', 'Otro Artista', 'Solitaria', 'Antiguo'}, 'without a period, every artist is new'

    empty = sqlite3.connect(":memory:")
    empty.row_factory = sqlite3.Row
    empty.executescript(SCHEMA)
    z = libtools.recap(empty, year=2026)
    assert (z['plays'], z['minutes'], z['first_play'], z['streak_days']) == (0, 0.0, None, 0), 'empty database without errors'
    json.dumps([w, m, todo, z], ensure_ascii=False)


def ffmpeg_audio(dst, codec, meta):
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
           "-t", "0.4", "-c:a", codec]
    for k, v in meta.items():
        cmd += ["-metadata", f"{k}={v}"]
    subprocess.run(cmd + [str(dst)], check=True, capture_output=True)
    return dst


def read_cover(path):
    ext = path.suffix.lower()
    if ext == ".flac":
        f = FLAC(str(path))
        return f.pictures[0].data, f.pictures[0].type if f.pictures else None
    if ext == ".opus":
        f = OggOpus(str(path))
        pic = Picture(base64.b64decode(f["metadata_block_picture"][0]))
        return pic.data, pic.type
    if ext == ".mp3":
        apic = ID3(str(path)).getall("APIC")
        return (apic[0].data, apic[0].type) if apic else (b"", None)
    f = MP4(str(path))
    covr = f.get("covr") or []
    return (bytes(covr[0]), 3) if covr else (b"", None)


def test_tags(tmp_path, monkeypatch):
    monkeypatch.setattr(libtools, "BACKUP_DIR", tmp_path / "backups")
    folder = tmp_path / "tags"
    folder.mkdir(parents=True, exist_ok=True)
    meta = {"title": "Original", "artist": "Artista Original", "album": "Álbum Original",
            "date": "2001-05-03", "genre": "Rock", "track": "3/12", "disc": "1/2"}
    codecs = {"flac": "flac", "opus": "libopus", "mp3": "libmp3lame", "m4a": "aac"}
    audios = {}
    for ext, codec in codecs.items():
        extra = {"albumartist" if ext in ("flac", "opus") else "album_artist": "Artista Original"}
        audios[ext] = ffmpeg_audio(folder / f"prueba.{ext}", codec, meta | extra)

    for ext, path in audios.items():
        tags = libtools.read_tags(path)
        assert (tags['title'], tags['artist'], tags['album'], tags['albumartist']) == ('Original', 'Artista Original', 'Álbum Original', 'Artista Original'), f'read_tags {ext}'
        assert (tags['year'], tags['track'], tags['disc'], tags['genre']) == ('2001', 3, 1, 'Rock'), f'read_tags {ext}: year/track/disc/genre'

    empty = libtools.read_tags(str(tmp_path / "missing.flac"))
    assert set(empty) == set(libtools.TAG_KEYS), 'read_tags of a missing file returns every key'
    assert empty['title'] == '', 'read_tags of a missing file stays empty'

    changes = {"title": "Nuevo Título", "artist": "Otro Artista", "year": "1999", "track": 7,
               "disc": 2, "genre": "Jazz"}
    for ext, path in audios.items():
        got = libtools.write_tags(path, changes | {"comentario": "ignorada"})
        assert (got['title'], got['artist'], got['album'], got['year'], got['track'], got['disc'], got['genre']) == ('Nuevo Título', 'Otro Artista', 'Álbum Original', '1999', 7, 2, 'Jazz'), f'write_tags {ext} (keeps album and ignores unknown keys)'
        assert got == libtools.read_tags(path), f'write_tags {ext} returns read_tags'
        copy_path = next(libtools.BACKUP_DIR.glob(f"prueba.{ext}.bak-*"))
        assert copy_path.stat().st_size > 0, f'backup {ext} created'

    n = len(list(libtools.BACKUP_DIR.iterdir()))
    libtools.write_tags(audios["flac"], {"genre": ""})
    assert libtools.read_tags(audios['flac'])['genre'] == '', 'empty value deletes the tag'
    libtools.write_tags(audios["flac"], {"titulo": "no existe"})
    assert len(list(libtools.BACKUP_DIR.iterdir())) == n + 1, 'no real changes means no backup'

    jpg = BytesIO()
    Image.new("RGB", (16, 16), (30, 90, 200)).save(jpg, "JPEG")
    jpg = jpg.getvalue()
    for ext, path in audios.items():
        assert libtools.write_cover(path, jpg) == True, f'write_cover {ext}'
        data, kind = read_cover(path)
        assert (data, kind) == (jpg, 3), f'cover {ext} saved as front (type 3)'

    bad = folder / "no-soportado.wav"
    bad.write_bytes(b"x")
    with pytest.raises(ValueError):
        libtools.write_cover(bad, jpg)
    assert bad.exists() and bad.stat().st_size == 1, 'does not touch unsupported files'



def test_real_copy():
    if REAL_DB is None or not REAL_DB.exists():
        pytest.skip("Set AF_TEST_LIBRARY_COPY to a library database fixture")
    conn = sqlite3.connect(f"file:{REAL_DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        dup = libtools.duplicates(conn)
        assert all((len(g['tracks']) >= 2 for g in dup)), 'duplicates: groups with 2+ tracks'
        assert all((g['keep'] in {t['id'] for t in g['tracks']} for g in dup)), 'duplicates: valid keep'
        prob = libtools.problems(conn)
        lists = libtools.smart_lists(conn)
        w = libtools.recap(conn, year=datetime.now().year)
        assert sum(w['by_hour']) == w['plays'], 'recap: by_hour adds up'
        assert sum(w['by_weekday']) == w['plays'], 'recap: by_weekday adds up'
        json.dumps([dup, prob, lists, w], ensure_ascii=False)
    finally:
        conn.close()
