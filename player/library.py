import ntpath
import hashlib
import io
import json
import math
import os
import re
import stat
import subprocess
import threading
import time
import traceback
from pathlib import Path

import mutagen
from mutagen.mp3 import BitrateMode
from PIL import Image
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response

import analysis
import artist_metadata
import blocked_artists
import covers
import disk_runtime
import libtools
import lyrics_files
import music_disks
import platform_compat
import player_state
from applications import app


router = APIRouter(dependency_overrides_provider=app)


scan_state = {"running": False, "done": 0, "total": 0, "last": None}


def _first(tags, key, default=""):
    v = tags.get(key) if tags else None
    return (v[0] if isinstance(v, list) else v) or default if v else default


def _int(s):
    m = re.match(r"\d+", str(s or ""))
    return int(m.group()) if m else 0


def _total(f, t) -> int:
    """Number of tracks on the disc (for "most complete"): "3/12", TRACKTOTAL/TOTALTRACKS or MP4's trkn."""
    try:
        tn = str(_first(t, "tracknumber"))
        if "/" in tn:
            return _int(tn.split("/", 1)[1])
        for k in ("tracktotal", "totaltracks", "TRACKTOTAL", "TOTALTRACKS"):
            v = f.get(k) if hasattr(f, "get") else None
            if v:
                return _int(v[0] if isinstance(v, list) else v)
        if f.tags and "trkn" in f.tags:
            return int(f.tags["trkn"][0][1] or 0)
    except Exception:
        pass
    return 0


def _probe_duration(path: Path) -> float:
    try:
        result = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0",
                                 "-show_entries", "stream=index:format=duration", "-of", "json", str(path)],
                                capture_output=True, check=True, timeout=30)
        info = json.loads(result.stdout)
        duration = float(info["format"]["duration"]) if info.get("streams") else 0.0
        return duration if math.isfinite(duration) and duration > 0 else 0.0
    except (OSError, KeyError, ValueError, subprocess.SubprocessError):
        return 0.0


def _read(path: Path) -> dict | None:
    path = Path(path)
    ext = path.suffix.lower()
    try:
        f = mutagen.File(path)
        e = mutagen.File(path, easy=True)
    except Exception:
        f = e = None
    info = getattr(f, "info", None)
    duration = getattr(info, "length", 0)
    if not duration or (ext == ".mp3" and getattr(info, "bitrate_mode", None) == BitrateMode.UNKNOWN):
        duration = _probe_duration(path) or duration
    if f is None and not duration:
        return None
    t = e.tags if e else None
    artists = t.get("artist", []) if t else []
    stem = path.stem
    title = _first(t, "title") or (stem.split(" - ", 1)[1] if " - " in stem else stem)
    artist = ", ".join(artists) or (stem.split(" - ", 1)[0] if " - " in stem else "")
    comment = ""
    try:
        if ext == ".flac":
            comment = (f.get("comment") or [""])[0]
        elif ext == ".mp3" and f.tags:
            comment = " ".join(str(c) for c in f.tags.getall("COMM"))
        elif ext == ".m4a" and f.tags:
            comment = (f.tags.get("\xa9cmt") or [""])[0]
        elif f.tags:
            comment = (f.tags.get("comment") or [""])[0]
    except Exception:
        pass
    sp = re.search(r"open\.spotify\.com/track/([A-Za-z0-9]{22})", comment or "")
    lyr = lyrics_files.lrc_path(path).exists()
    if not lyr:
        try:
            if ext in (".flac", ".opus", ".ogg"):
                lyr = bool(f.get("lyrics"))
            elif ext == ".m4a":
                lyr = bool(f.tags and f.tags.get("\xa9lyr"))
            elif ext == ".mp3" and f.tags:
                lyr = bool(f.tags.getall("USLT"))
        except Exception:
            pass
    data = covers._cover_bytes(path, f)
    return {
        "title": title, "artist": artist, "album": _first(t, "album"),
        "albumartist": _first(t, "albumartist") or (artists[0] if artists else artist),
        "track": _int(_first(t, "tracknumber")), "disc": _int(_first(t, "discnumber")) or 1,
        "tracktotal": _total(f, t),
        "year": str(_first(t, "date"))[:4], "genre": ", ".join(t.get("genre", [])) if t else "",
        "duration": duration, "isrc": _first(t, "isrc"),
        "spotify": sp.group(1) if sp else "", "cover": covers._save_cover(data) if data else "",
        "lyrics": int(bool(lyr) and not lyrics_files.no_lyrics(_first(t, "album"), path)), "fmt": ext[1:].upper(),
    }


def _probe_music_file(path):
    with open(path, "rb") as stream:
        stream.read(1)


_scan_claim = threading.Lock()


def scan():
    if not _scan_claim.acquire(blocking=False):
        return
    scan_state.update(running=True, done=0, total=0)
    try:
        files = {}
        failed = set()
        disk_runtime._refresh_disks()
        st = player_state.settings()
        order = ([st["current"]] if st["current"] else []) + [f for f in st["folders"] if f != st["current"]]
        scanned_roots = {folder: disk_runtime._physical_path(folder) for folder in order}
        for folder, physical in scanned_roots.items():
            if physical is None:
                failed.add(folder)
                continue
            root = Path(physical)
            try:
                lyrics_files.sweep_lyrics(root)
            except OSError:
                failed.add(folder)
                continue
            for directory, subdirs, names in os.walk(root, onerror=lambda exc: failed.add(folder)):
                subdirs[:] = [name for name in subdirs if not name.startswith(".")]
                for name in names:
                    p = Path(directory) / name
                    if (p.suffix.lower() in player_state.AUDIO and not name.startswith(".")
                            and not any(c in p.as_posix() for c in "\r\n") and libtools.inside(p, [root])):
                        files[str(Path(folder) / p.relative_to(root))] = p
        scan_state["total"] = len(files)
        known = {r["path"]: r["mtime"] for r in player_state.q("SELECT path, mtime FROM tracks")}
        seen = set()
        for sp, p in files.items():
            seen.add(sp)
            try:
                mt = p.stat().st_mtime
            except OSError:
                continue
            if known.get(sp) != mt:
                try:
                    info = _read(p)
                    added = os.path.getctime(p)
                except OSError:
                    scan_state["done"] += 1
                    continue
                if info:
                    with player_state._db_lock, player_state.db:
                        if not p.is_file():
                            continue
                        player_state.db.execute("""INSERT INTO tracks(path,mtime,title,artist,album,albumartist,track,disc,year,genre,duration,
                            isrc,spotify,cover,lyrics,added,fmt,tracktotal) VALUES(:path,:mtime,:title,:artist,:album,:albumartist,:track,:disc,
                            :year,:genre,:duration,:isrc,:spotify,:cover,:lyrics,:added,:fmt,:tracktotal)
                            ON CONFLICT(path) DO UPDATE SET mtime=:mtime,title=:title,artist=:artist,album=:album,
                            albumartist=:albumartist,track=:track,disc=:disc,year=:year,genre=:genre,duration=:duration,
                            isrc=:isrc,spotify=:spotify,cover=:cover,lyrics=:lyrics,fmt=:fmt,tracktotal=:tracktotal,
                            gain=CASE WHEN tracks.mtime IS NULL THEN tracks.gain END""",
                                   info | {"path": sp, "mtime": mt, "added": added})
            scan_state["done"] += 1
        gone = set(known) - seen
        if gone:
            disk_runtime._refresh_disks()
            unavailable = failed | {folder for folder, physical in scanned_roots.items()
                                    if disk_runtime._physical_path(folder) != physical}
            gone = {path for path in gone if not any(music_disks.relative(path, folder) is not None
                                                     for folder in unavailable)}
        with player_state._db_lock, player_state.db:
            if gone and len(gone) < len(known) * 0.5:
                player_state.db.executemany("DELETE FROM tracks WHERE path=?", [(g,) for g in gone])
            libtools.refresh_duplicate_ignores(player_state.db)
    except Exception:
        traceback.print_exc()
    finally:
        scan_state.update(running=False, last=time.time())
        _scan_claim.release()
        if player_state.settings().get("online_artist_photos"):
            threading.Thread(target=artist_metadata.fill_artist_photos, daemon=True).start()
        threading.Thread(target=_analysis_kick, daemon=True).start()


def track_by_path(path):
    r = player_state.q("SELECT * FROM tracks WHERE path=?", (path,))
    return r[0] if r else None


def _rescan_loop():
    while True:
        time.sleep(600)
        scan()


def _in_folder(folder):
    if platform_compat.is_windows():
        prefix = music_disks.path_key(folder, ntpath).rstrip(ntpath.sep) + ntpath.sep
        return "WHERE instr(windows_path_key(path), ?) = 1", (prefix,)
    f = folder.rstrip("/") + "/"
    return "WHERE substr(path,1,?)=?", (len(f), f)


def group_albums(rows):
    """Merges the soundtracks of the same game into a single album (two releases of one game become one album).
    Rules in album_groups.json; "sub" = which part it is, to sort the tracks (part, disc, track)."""
    try:
        groups = [(g, [re.compile(p, re.I) for p in g["parts"]])
                  for g in json.loads((player_state.DATA / "album_groups.json").read_text())]
    except (OSError, ValueError, KeyError, re.error):
        return
    for r in rows:
        r["sub"] = 0
        for g, parts in groups:
            i = next((i for i, rx in enumerate(parts) if rx.search(r.get("album") or "")), None)
            if i is not None:
                r["subalbum"], r["album"], r["albumartist"], r["sub"] = r["album"], g["album"], g["artist"], i
                if g.get("cover"):
                    r["acover"] = g["cover"]
                break


@router.get("/api/tracks")
def tracks(folder: str = ""):
    where, args = _in_folder(folder or player_state.settings()["current"] or "/")
    bl = blocked_artists.blocked_names()
    rows = [r for r in player_state.q(f"SELECT {player_state.COLS}, spotify FROM tracks {where} ORDER BY lower(artist), lower(album), disc, track, lower(title)", args)
            if not blocked_artists.is_blocked(r, bl)]
    try:
        order = json.loads((player_state.DATA / "spotify_order.json").read_text())["order"]
    except (OSError, ValueError, KeyError):
        order = {}
    for r in rows:
        r["pos"] = order.get(r.pop("spotify") or "")
    rows.sort(key=lambda r: (0, r["pos"], 0) if r["pos"] is not None else (1, 0, r.get("added") or 0))
    group_albums(rows)
    favs = {r["path"] for r in player_state.q("SELECT path FROM favorites")}
    paths = {r["id"]: r["path"] for r in player_state.q("SELECT id, path FROM tracks")}
    for r in rows:
        r["fav"] = paths.get(r["id"]) in favs
    return rows


@router.get("/api/recent")
def recent():
    rows = player_state.q("SELECT t.id FROM plays p JOIN tracks t ON t.path=p.path GROUP BY t.id ORDER BY max(p.ts) DESC LIMIT 60")
    top = player_state.q("SELECT t.id, count(*) n FROM plays p JOIN tracks t ON t.path=p.path GROUP BY t.id ORDER BY n DESC LIMIT 60")
    return {"recent": [r["id"] for r in rows], "top": [r["id"] for r in top]}


@router.get("/api/scan")
def scan_status():
    return scan_state


@router.post("/api/scan")
def rescan():
    threading.Thread(target=scan, daemon=True).start()
    return scan_state


def _tracks_by_ids(ids, columns):
    ids = [int(i) for i in ids]
    by_id = {}
    for start in range(0, len(ids), 900):
        batch = ids[start:start + 900]
        placeholders = ",".join("?" for _ in batch)
        rows = player_state.q(f"SELECT id, {columns} FROM tracks WHERE id IN ({placeholders})", batch)
        by_id.update((row["id"], row) for row in rows)
    return [by_id[i] for i in ids if i in by_id]


def _windows_queue_paths(rows, roots):
    # Windows directory entries already carry the attributes needed for ordinary files.
    # Resolve each directory once and check reparse points individually.
    directory_cache = {}
    paths = []
    for row in rows:
        logical = row["path"]
        path = Path(logical)
        if not path.is_absolute() or path.suffix.lower() not in player_state.AUDIO or any(c in logical for c in "\r\n\x00"):
            continue
        parent = str(path.parent)
        if parent not in directory_cache:
            directory_cache[parent] = None
            physical = disk_runtime._physical_path(parent)
            if physical is None:
                continue
            allowed = [disk_runtime._physical_path(root) for root in roots
                       if music_disks.relative(parent, root) is not None]
            resolved = os.path.normcase(os.path.realpath(physical))
            targets = [os.path.normcase(os.path.realpath(root)) for root in allowed if root]
            if not any(resolved == root or resolved.startswith(root.rstrip(os.path.sep) + os.path.sep)
                       for root in targets):
                continue
            try:
                with os.scandir(physical) as entries:
                    directory_cache[parent] = {entry.name: entry for entry in entries}
            except OSError:
                continue
        entries = directory_cache[parent]
        if not entries:
            continue
        entry = entries.get(path.name)
        if entry is None:
            if _library_audio_path(path, roots):
                paths.append(logical)
            continue
        try:
            info = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            if _library_audio_path(path, roots):
                paths.append(logical)
        elif stat.S_ISREG(info.st_mode):
            paths.append(logical)
    return paths


def _paths(ids):
    rows = _tracks_by_ids(ids, "path")
    roots = player_state.settings()["folders"]
    if platform_compat.is_windows() and len(rows) >= 32:
        return _windows_queue_paths(rows, roots)
    return [row["path"] for row in rows if _library_audio_path(Path(row["path"]), roots)]


@router.post("/api/favorite/{tid}")
def favorite(tid: int):
    r = player_state.q("SELECT path FROM tracks WHERE id=?", (tid,))
    if not r:
        raise HTTPException(404)
    p = r[0]["path"]
    with player_state._db_lock, player_state.db:
        if player_state.db.execute("SELECT 1 FROM favorites WHERE path=?", (p,)).fetchone():
            player_state.db.execute("DELETE FROM favorites WHERE path=?", (p,))
            fav = False
        else:
            player_state.db.execute("INSERT INTO favorites VALUES(?,?)", (p, time.time()))
            fav = True
    return {"fav": fav}


def _embedded_cover(key):
    for track in player_state.q("SELECT id FROM tracks WHERE cover=? LIMIT 4", (key,)):
        try:
            path = _track_file(track["id"])
            data = covers._cover_bytes(path, mutagen.File(path))
        except (OSError, HTTPException, mutagen.MutagenError):
            continue
        if data and hashlib.sha1(data).hexdigest()[:16] == key:
            return data
    return None


@router.get("/cover/{key}")
def cover(key: str, s: int = 0):
    if not re.fullmatch(r"[0-9a-f]{16}", key):
        raise HTTPException(404)
    if s == 5 and (data := _embedded_cover(key)):
        try:
            with Image.open(io.BytesIO(data)) as original:
                media = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp",
                         "GIF": "image/gif", "AVIF": "image/avif"}.get(original.format)
            if media:
                return Response(data, media_type=media, headers={"Cache-Control": "max-age=31536000"})
        except (OSError, ValueError, Image.DecompressionBombError):
            pass
    cache, custom = player_state.COVERS, covers.custom_dir()
    name = f"{key}_s.jpg" if s in (1, 2) else f"{key}.jpg"
    source = custom / name if (custom / name).is_file() else cache / name
    if not libtools.inside(source, [cache, custom]):
        raise HTTPException(404)
    if not source.is_file():
        data = _embedded_cover(key)
        if data:
            covers._save_cover(data)
    variant = {2: "t", 3: "m", 4: "l"}.get(s)
    f = cache / f"{key}_{variant}.jpg" if variant else source
    if not libtools.inside(f, [cache, custom]):
        raise HTTPException(404)
    if variant and not f.exists() and source.is_file():
        try:
            with Image.open(source) as original:
                im = original.convert("RGB")
            side = {2: 128, 3: 640, 4: 1280}[s]
            if s != 2 and max(im.size) <= side:
                f = source
            else:
                im.thumbnail((side, side), Image.LANCZOS)
                output = io.BytesIO()
                im.save(output, "JPEG", quality={2: 86, 3: 90, 4: 93}[s], subsampling=0 if s == 4 else -1)
                player_state._atomic_write(f, output.getvalue())
        except (OSError, ValueError, Image.DecompressionBombError):
            f = source
    if not f.is_file():
        raise HTTPException(404)
    if f.parent == cache:
        try:
            if time.time() - f.stat().st_mtime > 86400:
                os.utime(f)
        except OSError:
            pass
    return FileResponse(f.resolve(), headers={"Cache-Control": "max-age=31536000"})


@router.post("/api/open")
def open_folder(body: dict):
    try:
        tid = int(body["id"])
    except (KeyError, TypeError, ValueError, OverflowError):
        raise HTTPException(400) from None
    platform_compat.reveal(_track_file(tid))
    return {"ok": True}


@router.get("/api/folders")
def folders():
    st = player_state.settings()
    out = []
    for f in st["folders"]:
        where, args = _in_folder(f)
        bl = blocked_artists.blocked_names()
        n = sum(1 for r in player_state.q(f"SELECT artist, albumartist FROM tracks {where}", args) if not blocked_artists.is_blocked(r, bl))
        cov = player_state.q(f"SELECT cover FROM tracks {where} AND cover!='' ORDER BY added DESC LIMIT 1", args)
        custom = st["folder_covers"].get(f, "")
        out.append({"path": f, "name": Path(f).name or f, "count": n, "exists": disk_runtime._physical_path(f) is not None,
                    "cover": custom or (cov[0]["cover"] if cov else ""), "custom_cover": bool(custom)})
    return {"current": st["current"], "folders": out}


@router.post("/api/folders")
def add_folder(body: dict):
    chosen = os.path.realpath(os.path.expanduser(body.get("path", "")))
    st = player_state.settings()
    disk_runtime._refresh_disks()
    def path_key(path):
        return music_disks.path_key(path, ntpath) if path and platform_compat.is_windows() else path

    chosen_key = path_key(chosen)
    p = next((folder for folder in st["folders"]
              if chosen_key in (path_key(folder), path_key(disk_runtime._physical_path(folder)))), chosen)
    physical = disk_runtime._physical_path(p)
    if physical is None or not os.path.isdir(physical):
        raise HTTPException(400, player_state.tr("That folder does not exist"))
    fl = [p] + [f for f in st["folders"] if f != p]
    player_state.save_settings({"folders": fl, "current": p})
    disk_runtime._refresh_disks()
    disk_runtime._disk_wake.set()
    threading.Thread(target=scan, daemon=True).start()
    return folders()


@router.post("/api/folders/cover")
def folder_cover(body: dict):
    """{path, image: "data:image/…;base64,…"} sets the cover; {path, reset: true} removes it."""
    import base64
    p = body.get("path", "")
    covers = dict(player_state.settings()["folder_covers"])
    if body.get("reset"):
        covers.pop(p, None)
    else:
        data = body.get("image", "")
        try:
            raw = base64.b64decode(data.split(",", 1)[-1], validate=True)
        except ValueError:
            raise HTTPException(400, player_state.tr("Invalid image"))
        if len(raw) > 20_000_000:
            raise HTTPException(400, player_state.tr("The image is too large (max. 20 MB)"))
        key = covers._save_cover(raw, custom=True)
        if not key:
            raise HTTPException(400, player_state.tr("Could not read the image"))
        covers[p] = key
    player_state.save_settings({"folder_covers": covers})
    return folders()


@router.delete("/api/folders")
def remove_folder(body: dict):
    st = player_state.settings()
    fl = [f for f in st["folders"] if f != body.get("path")]
    player_state.save_settings({"folders": fl, "current": st["current"] if st["current"] in fl else (fl[0] if fl else "")})
    disk_runtime._refresh_disks()
    disk_runtime._disk_wake.set()
    return folders()


def _tag_list(f, keys):
    """First value of several possible keys (Vorbis, ID3, MP4)."""
    tags = getattr(f, "tags", None)
    if not tags:
        return ""
    for k in keys:
        try:
            v = tags.getall(k) if hasattr(tags, "getall") else tags.get(k)
        except Exception:
            v = None
        if v:
            v = v[0] if isinstance(v, list) else v
            v = getattr(v, "text", v)
            v = v[0] if isinstance(v, list) else v
            if v:
                return str(v).strip()
    return ""


@router.get("/api/info/{tid}")
def track_info(tid: int):
    r = player_state.q("SELECT path, isrc, added FROM tracks WHERE id=?", (tid,))
    if not r:
        raise HTTPException(404)
    path = Path(r[0]["path"])
    out = {"isrc": r[0]["isrc"], "added": r[0]["added"], "path": str(path)}
    try:
        st = path.stat()
        out["size"] = st.st_size
        f = mutagen.File(path)
        i = f.info
        out |= {"rate": getattr(i, "sample_rate", 0), "bits": getattr(i, "bits_per_sample", 0),
                "bitrate": getattr(i, "bitrate", 0) or (st.st_size * 8 / i.length if getattr(i, "length", 0) else 0),
                "channels": getattr(i, "channels", 0), "codec": {"alac": "ALAC", "mp4a": "AAC"}.get((getattr(i, "codec", "") or "")[:4], "")}
        out["credits"] = {k: v for k, v in {
            player_state.tr("Composer"): _tag_list(f, ["composer", "TCOM", "\xa9wrt"]),
            player_state.tr("Lyrics"): _tag_list(f, ["lyricist", "TEXT"]),
            player_state.tr("Production"): _tag_list(f, ["producer", "TIPL"]),
            player_state.tr("Label"): _tag_list(f, ["label", "organization", "publisher", "TPUB"]),
            "©": _tag_list(f, ["copyright", "TCOP", "cprt"]),
        }.items() if v}
    except Exception:
        pass
    p = player_state.q("SELECT count(*) n, max(ts) last FROM plays WHERE path=?", (str(path),))[0]
    out |= {"plays": p["n"], "last": p["last"]}
    out["lists"] = [x["name"] for x in player_state.q("SELECT DISTINCT p.name FROM playlist_items i JOIN playlists p ON p.id=i.pid WHERE i.path=? ORDER BY p.name", (str(path),))]
    return out


def _analysis_kick():
    try:
        st = analysis.status()
        if st.get("pending") and not st.get("running"):
            last = player_state.settings().get("analysis_kick", 0)
            if time.time() - last > 20 * 3600 or scan_state.get("last"):
                player_state.save_settings({"analysis_kick": time.time()})
                analysis.start_worker()
    except Exception:
        traceback.print_exc()


L_COLS = "id,title,artist,album,albumartist,cover,duration,lyrics,fmt,spotify,track,disc"


def _library_audio_path(path: Path, roots) -> bool:
    return _resolved_audio_path(path, roots) is not None


def _resolved_audio_path(path, roots):
    if not path.is_absolute() or path.suffix.lower() not in player_state.AUDIO or any(c in str(path) for c in "\r\n\x00"):
        return None
    physical = disk_runtime._physical_path(path)
    physical_roots = [disk_runtime._physical_path(root) for root in roots
                      if music_disks.relative(str(path), str(root)) is not None]
    if physical and libtools.inside(Path(physical), [Path(root) for root in physical_roots if root]):
        candidate = Path(physical)
        if candidate.is_file():
            return candidate.resolve()
    return None


def _track_file(tid: int) -> Path:
    r = player_state.q("SELECT path FROM tracks WHERE id=?", (tid,))
    p = Path(r[0]["path"]) if r else None
    if p is not None:
        physical = _resolved_audio_path(p, player_state.settings()["folders"])
        if physical is not None:
            return physical
        disk_runtime._refresh_disks()
        physical = _resolved_audio_path(p, player_state.settings()["folders"])
        if physical is not None:
            return physical
        if disk_runtime._physical_path(p) is None:
            disk_runtime._disk_wake.set()
            raise HTTPException(503, player_state.tr(disk_runtime.DISK_IO_NOTICE))
    raise HTTPException(404)
