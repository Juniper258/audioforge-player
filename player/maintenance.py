import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import traceback
from pathlib import Path

from PIL import Image
from fastapi import APIRouter, Body, HTTPException, Request

import artist_names
import blocked_artists
import disk_runtime
import downloader_bridge
import library
import libtools
import lyrics_api
import lyrics_files
import playback
import player_state
import transfer
from applications import app


router = APIRouter(dependency_overrides_provider=app)


_trash_lock = threading.Lock()


def _blocked_rows():
    bl = blocked_artists.blocked_names()
    return [r for r in player_state.q("SELECT id, path, artist, albumartist FROM tracks") if blocked_artists.is_blocked(r, bl)] if bl else []


@router.get("/api/blocked/songs")
def blocked_songs():
    """Songs of blocked artists still on disk (hidden in the library, but taking space)."""
    rows, size, by = _blocked_rows(), 0, {}
    for r in rows:
        try:
            size += os.path.getsize(r["path"])
        except OSError:
            pass
        by[r["artist"]] = by.get(r["artist"], 0) + 1
    return {"n": len(rows), "bytes": size, "artists": sorted(by.items(), key=lambda x: -x[1])[:30]}


@router.post("/api/blocked/purge")
def blocked_purge(body: dict):
    """Removes ALL the songs of blocked artists: to the trash, or forever ({"forever": true}); also from your playlists
    and liked songs."""
    rows = _blocked_rows()
    r = trash_tracks({"ids": [x["id"] for x in rows], "forever": bool(body.get("forever"))})
    gone = [x["path"] for x in rows if (p := disk_runtime._physical_path(x["path"])) and not os.path.exists(p)]
    with player_state._db_lock:
        for k in range(0, len(gone), 900):
            part = gone[k:k + 900]; marks = ",".join("?" * len(part))
            player_state.db.execute(f"DELETE FROM playlist_items WHERE path IN ({marks})", part)
            player_state.db.execute(f"DELETE FROM favorites WHERE path IN ({marks})", part)
        player_state.db.commit()
    return r


@router.post("/api/blocked")
def set_blocked(body: dict):
    """{name, block: true|false}: blocks or unblocks an artist (for the player and the downloader)."""
    cfg = downloader_bridge._af_config()
    lst = [b for b in cfg.get("blocked_artists", []) if artist_names._nrm(b) != artist_names._nrm(body.get("name", ""))]
    if body.get("block", True) and body.get("name", "").strip():
        lst.append(body["name"].strip())
    cfg["blocked_artists"] = lst
    tmp = downloader_bridge.AF_CONFIG.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(cfg, indent=2, ensure_ascii=False))
    os.replace(tmp, downloader_bridge.AF_CONFIG)
    cur = library.track_by_path(playback.mpv.props.get("path")) if playback.mpv.props.get("path") else None
    if cur and blocked_artists.is_blocked(cur):
        playback.mpv.cmd("playlist-next", "force")
    if body.get("block", True) and body.get("name", "").strip():
        one = {artist_names._nrm(body["name"])}
        downloader_bridge.remote_remove([r for r in player_state.q("SELECT path, spotify, isrc, title, artist, albumartist FROM tracks") if blocked_artists.is_blocked(r, one)])
    return lst


EXPORT_DIR = next((p for p in (Path.home() / "Downloads", Path.home() / "Descargas") if p.is_dir()), Path.home())


@router.post("/api/data/export")
def data_export(body: dict = Body(default={})):
    try:
        out = transfer.export_archive(player_state.DATA, EXPORT_DIR, include_secrets=bool(body.get("include_secrets")),
                                      af_config_dir=downloader_bridge.AF_CONFIG.parent)
    except OSError as e:
        raise HTTPException(500, player_state.tr("Could not write the export: {e}", e=e))
    return {"path": str(out), "include_secrets": bool(body.get("include_secrets"))}


def _restore_library(src):
    with player_state._db_lock:
        src.backup(player_state.db)
        player_state.db.commit()


@router.post("/api/data/import")
def data_import(body: dict):
    path = Path(str(body.get("path") or "")).expanduser()
    if not path.is_file():
        raise HTTPException(400, player_state.tr("File not found"))
    remap = (str(body.get("from_prefix") or "").strip(), str(body.get("to_prefix") or "").strip())
    try:
        return transfer.import_archive(path, player_state.DATA, af_config_dir=downloader_bridge.AF_CONFIG.parent, remap=remap if all(remap) else None,
                                       restore_db={"library.db": _restore_library})
    except transfer.ImportRejected as e:
        raise HTTPException(400, player_state.tr("Import rejected: {e}", e=e))


def _gio_trash(path):
    try:
        return subprocess.run(["gio", "trash", str(path)], capture_output=True).returncode == 0
    except OSError:
        return False


@router.post("/api/trash")
def trash_tracks(body: dict):
    """{ids}: removes songs from the folder → trash (they can be recovered) with their lyrics, and tells
    AudioForge not to download them again (deleted_ids). Only files inside a library folder are touched;
    the song also leaves every playlist."""
    with _trash_lock:
        return _trash_tracks(body)


def _trash_tracks(body):
    raw_ids = body.get("ids", [])
    if not isinstance(raw_ids, list):
        raise HTTPException(400)
    try:
        ids = [int(i) for i in raw_ids]
    except (TypeError, ValueError, OverflowError):
        raise HTTPException(400) from None
    rows = library._tracks_by_ids(ids, "path, spotify, isrc, title, artist")
    forever = bool(body.get("forever"))
    roots = player_state.settings()["folders"]
    gone = []
    cur = playback.mpv.props.get("path")
    physical_roots = [disk_runtime._physical_path(root) for root in roots]
    for r in rows:
        physical = disk_runtime._physical_path(r["path"])
        if physical is None:
            continue
        p = Path(physical)
        if not libtools.inside(p, physical_roots):
            player_state._log(f"trash REFUSED (outside the library): {p}")
            continue
        if cur == r["path"]:
            playback.mpv.cmd("playlist-next", "force")
        if p.exists():
            if forever:
                try:
                    p.unlink()
                except OSError:
                    continue
            elif not _gio_trash(p):
                continue
        lp = lyrics_files.lrc_path(p)
        if lp.exists() and libtools.inside(lp, physical_roots):
            if forever:
                lp.unlink(missing_ok=True)
            else:
                _gio_trash(lp)
        with player_state._db_lock, player_state.db:
            _remove_track_from_library(r)
        player_state._log(f"trash {'FOREVER' if forever else 'to trash'}: {r['artist']} - {r['title']} ({p})")
        gone.append(r)
    _notify_trashed(gone)
    return {"trashed": len(gone)}


def _remove_track_from_library(row, replacement=None):
    path = row["path"]
    player_state.db.execute("DELETE FROM tracks WHERE id=?", (row["id"],))
    if replacement:
        player_state.db.execute("UPDATE plays SET path=? WHERE path=?", (replacement, path))
        player_state.db.execute("""INSERT INTO favorites(path, ts) SELECT ?, ts FROM favorites WHERE path=?
                      ON CONFLICT(path) DO UPDATE SET ts=MIN(favorites.ts, excluded.ts)""", (replacement, path))
        player_state.db.execute("UPDATE playlist_items SET path=? WHERE path=?", (replacement, path))
    else:
        player_state.db.execute("DELETE FROM playlist_items WHERE path=?", (path,))
    player_state.db.execute("DELETE FROM favorites WHERE path=?", (path,))


def _notify_trashed(gone):
    sids = [r["spotify"] for r in gone if r["spotify"]]
    if sids:
        cfg = downloader_bridge._af_config()
        cfg["deleted_ids"] = sorted(set(cfg.get("deleted_ids", [])) | set(sids))
        tmp = downloader_bridge.AF_CONFIG.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(cfg, indent=2, ensure_ascii=False))
        os.replace(tmp, downloader_bridge.AF_CONFIG)
    downloader_bridge.remote_remove(gone)


_smart_cache = {"t": 0, "v": None}


@router.get("/api/lib/duplicates")
def lib_duplicates():
    with player_state._db_lock:
        groups = libtools.duplicates(player_state.db)
    for group in groups:
        for track in group["tracks"]:
            track.update(libtools.duplicate_quality(track))
    return groups


@router.get("/api/lib/duplicates/ignored")
def lib_duplicates_ignored():
    return player_state.q("""SELECT i.key, i.path, COALESCE(t.title, i.title) AS title,
                COALESCE(t.artist, i.artist) AS artist FROM dup_ignored i
                LEFT JOIN tracks t ON t.path=i.path ORDER BY i.ts DESC, i.path""")


def _duplicate_action_track(body, roots):
    tid = body.get("id")
    if type(tid) is not int or not 0 < tid < 2**63:
        raise HTTPException(400, player_state.tr("Invalid song ID"))
    row = player_state.db.execute("SELECT * FROM tracks WHERE id=?", (tid,)).fetchone()
    if row is None or ("path" in body and body["path"] != row["path"]):
        raise HTTPException(404, player_state.tr("Song not found"))
    if not libtools.inside(row["path"], roots):
        raise HTTPException(403, player_state.tr("That file is outside the library"))
    return dict(row)


@router.post("/api/lib/duplicates/ignore")
def lib_duplicates_ignore(body: dict):
    roots = player_state.settings()["folders"]
    with player_state._db_lock, player_state.db:
        row = _duplicate_action_track(body, roots)
        path = row["path"]
        try:
            file_info = os.stat(path)
        except OSError:
            raise HTTPException(404, player_state.tr("Song not found")) from None
        player_state.db.execute("""INSERT OR REPLACE INTO dup_ignored(key, path, size, mtime, ts, title, artist)
                      VALUES (?, ?, ?, ?, ?, ?, ?)""",
                   (path, path, file_info.st_size, file_info.st_mtime_ns, time.time(), row["title"], row["artist"]))
    return {"ok": True}


@router.post("/api/lib/duplicates/unignore")
def lib_duplicates_unignore(body: dict):
    key = body.get("key")
    if not isinstance(key, str) or not key:
        raise HTTPException(400, player_state.tr("Invalid ignored song key"))
    with player_state._db_lock, player_state.db:
        player_state.db.execute("DELETE FROM dup_ignored WHERE key=?", (key,))
    return {"ok": True}


@router.post("/api/lib/duplicates/delete")
def lib_duplicates_delete(body: dict | None = None):
    if not body or body.get("confirm") is not True:
        raise HTTPException(400, player_state.tr("Confirm deletion of this song"))
    roots = player_state.settings()["folders"]
    with _trash_lock:
        with player_state._db_lock, player_state.db:
            row = _duplicate_action_track(body, roots)
            path = Path(row["path"])
            replacement = libtools.duplicate_replacement(player_state.db, row["id"], roots)
            if not path.is_file() or not _gio_trash(path):
                raise HTTPException(409, player_state.tr("Could not move the song to the trash"))
            _remove_track_from_library(row, replacement["path"] if replacement else None)
            player_state.db.execute("DELETE FROM dup_ignored WHERE key=?", (row["path"],))
        if playback.mpv.props.get("path") == row["path"]:
            playback.mpv.cmd("playlist-next", "force")
        if not replacement:
            lyrics = lyrics_files.lrc_path(path)
            if lyrics.is_file() and libtools.inside(lyrics, roots):
                _gio_trash(lyrics)
            if downloader_bridge.DOWNLOADER_AVAILABLE:
                _notify_trashed([row])
        library.scan()
    return {"trashed": 1}


@router.get("/api/lib/problems")
def lib_problems():
    return libtools.problems(player_state.db, resolve=disk_runtime._physical_path)


@router.get("/api/lib/smart")
def lib_smart():
    """Smart lists (recomputed at most every 10 min: they take almost a second)."""
    if time.time() - _smart_cache["t"] > 600:
        v = libtools.smart_lists(player_state.db)
        for x in v:
            x["ids"] = x["ids"][:100]
        _smart_cache.update(t=time.time(), v=v)
    return [x | {"name": player_state.tr(x["name"])} for x in _smart_cache["v"]]


@router.get("/api/tags/{tid}")
def get_tags(tid: int):
    path = str(library._track_file(tid))
    return libtools.read_tags(path) | {"path": path}


@router.put("/api/tags/{tid}")
def put_tags(tid: int, body: dict):
    """{title, artist, …}: writes the tags to the file (backup in ~/backups-cachy/audioforge-tags) and rereads it."""
    path = library._track_file(tid)
    keys = {"title", "artist", "album", "albumartist", "year", "genre", "track", "disc"}
    out = libtools.write_tags(path, {k: v for k, v in body.items() if k in keys})
    library.scan()
    return out


@router.post("/api/tags/{tid}/cover")
async def put_cover(tid: int, request: Request):
    """Body = the image (JPEG/PNG/WebP): cropped to a square and saved into the file."""
    path = library._track_file(tid)
    try:
        im = Image.open(io.BytesIO(await request.body())).convert("RGB")
    except Exception:
        raise HTTPException(400, player_state.tr("Could not read the image"))
    side = min(im.size)
    im = im.crop(((im.width - side) // 2, (im.height - side) // 2, (im.width + side) // 2, (im.height + side) // 2))
    im.thumbnail((1400, 1400))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=92)
    libtools.write_cover(path, buf.getvalue())
    library.scan()
    return {"ok": True}


export_state = {"running": False, "done": 0, "total": 0, "dest": "", "error": None, "cancel": False}


EXPORT_FMT = {"mp3": ["-c:a", "libmp3lame", "-b:a", "320k", "-id3v2_version", "3", "-map", "0:v?", "-c:v", "copy", "-disposition:v", "attached_pic", "-f", "mp3"],
              "opus": ["-c:a", "libopus", "-b:a", "160k", "-vn", "-f", "ogg"]}


def _export(rows, dest: Path, fmt: str, name: str):
    export_state.update(running=True, done=0, total=len(rows), dest=str(dest), error=None, cancel=False)
    names = []
    roots = player_state.settings()["folders"]
    dest = dest.resolve()
    try:
        for r in rows:
            if export_state["cancel"]:
                break
            src = library._resolved_audio_path(Path(r["path"]), roots)
            if src is None:
                export_state["done"] += 1
                continue
            out = dest / (src.name if fmt == "original" else src.with_suffix("." + fmt).name)
            if not libtools.inside(out, [dest]):
                raise ValueError("Export file is outside the destination")
            if not out.exists():
                with tempfile.TemporaryDirectory(dir=dest) as workspace:
                    tmp = Path(workspace) / out.name
                    if fmt == "original":
                        shutil.copyfile(src.resolve(), tmp)
                    else:
                        subprocess.run(["nice", "-n", "10", "ffmpeg", "-nostdin", "-loglevel", "error", "-y",
                                        "-i", str(src.resolve()), "-map", "0:a:0", "-map_metadata", "0",
                                        *EXPORT_FMT[fmt], str(tmp)], check=True, timeout=120)
                    os.replace(tmp, out)
                lyrics_in, lyrics_out = lyrics_files.lrc_path(src), lyrics_files.lrc_path(out)
                if (lyrics_api._library_lyrics_path(lyrics_in) and lyrics_in.is_file()
                        and libtools.inside(lyrics_out, [dest]) and not lyrics_out.exists()):
                    lyrics_out.parent.mkdir(exist_ok=True)
                    player_state._atomic_write(lyrics_out, lyrics_in.read_bytes())
            names.append(out.name)
            export_state["done"] += 1
        safe = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name) or "playlist"
        if names:
            player_state._atomic_write(dest / f"{safe}.m3u8", ("#EXTM3U\n" + "\n".join(names) + "\n").encode())
    except Exception as e:
        traceback.print_exc()
        export_state["error"] = str(e)[:300]
    finally:
        export_state["running"] = False


@router.post("/api/export")
def export(body: dict):
    """{ids | pid, dest (folder), fmt: original | mp3 | opus, name}: copies/converts the list and writes an .m3u8."""
    if export_state["running"]:
        raise HTTPException(409, player_state.tr("An export is already running"))
    dest = Path(body.get("dest") or "").expanduser()
    if not dest.is_absolute() or not dest.is_dir():
        raise HTTPException(400, player_state.tr("Choose a folder that exists"))
    fmt = body.get("fmt") or "original"
    if fmt not in ("original", *EXPORT_FMT):
        raise HTTPException(400)
    if body.get("pid"):
        rows = player_state.q("SELECT t.path FROM playlist_items i JOIN tracks t ON t.path=i.path WHERE i.pid=? ORDER BY i.pos", (int(body["pid"]),))
    else:
        rows = [{"path": row["path"]} for row in library._tracks_by_ids(body.get("ids") or [], "path")]
    if not rows:
        raise HTTPException(400, player_state.tr("The list is empty"))
    threading.Thread(target=_export, args=(rows, dest, fmt, body.get("name") or "playlist"), daemon=True).start()
    return export_state


@router.get("/api/export")
def export_status():
    return export_state


@router.post("/api/export/cancel")
def export_cancel():
    export_state["cancel"] = True
    return export_state


@router.post("/api/pickdir")
def pickdir(body: dict | None = None):
    start = (body or {}).get("start") or str(Path.home())
    if not isinstance(start, str) or not Path(start).is_absolute() or "\x00" in start:
        raise HTTPException(400, player_state.tr("Choose a folder that exists"))
    r = subprocess.run(["kdialog", "--getexistingdirectory", start, "--title", player_state.tr("Choose folder")],
                       capture_output=True, text=True)
    return {"path": r.stdout.strip() if r.returncode == 0 else ""}
