import json
import os
import re
import subprocess
import sys as _sys
import threading
import time
import traceback
from pathlib import Path

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException, Request

import artist_names
import music_videos
import platform_compat
import player_state
from applications import app


router = APIRouter(dependency_overrides_provider=app)


AF_CONFIG = Path.home() / ".config/audioforge/config.json"


def _af_config() -> dict:
    try:
        return json.loads(AF_CONFIG.read_text())
    except (OSError, ValueError):
        return {}


def remote_remove(rows, playlist=None):
    """Passes the songs to AudioForge so it removes them from your Spotify and Tidal playlists
    (from all of them, or only from the one named "playlist")."""
    if not DOWNLOADER_AVAILABLE or not rows or not player_state.settings().get("remote_sync"):
        return
    try:
        tmap = json.loads((player_state.DATA / "tidal-map.json").read_text())
    except (OSError, ValueError):
        tmap = {}
    links = {r["path"]: r["tidal"].rstrip("/").split("/")[-1] for r in player_state.q("SELECT path, tidal FROM links WHERE tidal IS NOT NULL")}
    items = [{"spotify": r.get("spotify"), "isrc": r.get("isrc"), "tidal": links.get(r["path"]) or tmap.get(r["path"]),
              "title": r.get("title"), "artist": r.get("artist")} for r in rows]

    def send():
        try:
            if _af_up():
                httpx.post(AF + "/api/remote/remove", json={"items": items, "playlist": playlist}, timeout=20)
        except Exception:
            traceback.print_exc()
    threading.Thread(target=send, daemon=True).start()


def _find_downloader(local: Path, fallback: str | None) -> Path | None:
    candidates = [local, Path(fallback).expanduser()] if fallback else [local]
    for candidate in candidates:
        package = candidate / "audioforge"
        if all((package / module).is_file() for module in ("app.py", "spotify.py", "tidal.py")):
            return candidate.resolve()
    return None


_downloader_dir = None if os.environ.get("AF_NO_DOWNLOADER") == "1" else _find_downloader(
    Path(__file__).resolve().parents[1] / "downloader", os.environ.get("AF_DOWNLOADER_DIR")
)


DOWNLOADER_AVAILABLE = _downloader_dir is not None


_addon = None


if _downloader_dir is not None:
    _sys.path.insert(0, str(_downloader_dir))
    from importlib.util import find_spec

    if find_spec("audioforge.player_integrations") is not None:
        from audioforge import player_integrations as _addon

        music_videos.addon_resolver = _addon.resolve_video
        music_videos.AVAILABLE = music_videos.AVAILABLE or _addon.video_available


def _require_downloader():
    if not DOWNLOADER_AVAILABLE:
        raise HTTPException(404)


with player_state._db_lock:
    player_state.db.execute("CREATE TABLE IF NOT EXISTS links(path TEXT PRIMARY KEY, spotify TEXT, tidal TEXT, ts REAL)")
    player_state.db.commit()


_links_lock = threading.Lock()


def _provider_note(message, **values):
    if message == "spotify_offline":
        return player_state.tr("Spotify is not connected in AudioForge")
    if message == "spotify_limit":
        return player_state.tr("Spotify won't let us search right now (about {n} min)", **values)
    return player_state.tr("Tidal is not connected in AudioForge")


@router.get("/api/links/{tid}", dependencies=[Depends(_require_downloader)])
def song_links(tid: int):
    r = player_state.q("SELECT path,title,artist,album,duration,isrc,spotify FROM tracks WHERE id=?", (tid,))
    if not r:
        raise HTTPException(404)
    row = r[0]
    c = player_state.q("SELECT spotify,tidal FROM links WHERE path=?", (row["path"],))
    if c and c[0]["spotify"] and c[0]["tidal"]:
        return {"spotify": c[0]["spotify"], "tidal": c[0]["tidal"], "notes": {}}
    notes, out = {}, {}
    for name in ("spotify", "tidal"):
        if c and c[0][name]:
            out[name] = c[0][name]
            continue
        try:
            if _addon:
                out[name], note = getattr(_addon, f"{name}_link")(row, artist_names.split_artists, _provider_note)
            else:
                out[name], note = None, None
                if name == "spotify" and row["spotify"]:
                    out[name] = f"https://open.spotify.com/track/{row['spotify']}"
        except Exception as e:
            out[name], note = None, f"error: {e}"
        if note:
            notes[name] = note
    if out["spotify"] or out["tidal"]:
        with player_state._db_lock:
            player_state.db.execute("INSERT OR REPLACE INTO links VALUES(?,?,?,?)", (row["path"], out["spotify"], out["tidal"], time.time()))
            player_state.db.commit()
    return out | {"notes": notes}


AF = os.environ.get("AF_URL", "http://127.0.0.1:47660")


DL_BUSY = ("en cola", "leyendo", "buscando", "descargando", "etiquetando")


DL_OK = ("listo", "listo (YouTube)", "listo (web)", "ya estaba", "repetida")


DL_FAILED = ("error", "no está en Tidal")


def _af_up():
    if not DOWNLOADER_AVAILABLE:
        return False
    try:
        httpx.get(AF + "/api/status", timeout=3)
        return True
    except httpx.HTTPError:
        if os.environ.get("AF_DOWNLOADER_AUTOSTART") == "0":
            return False
        if platform_compat.is_windows():
            return False
        subprocess.run(["systemctl", "--user", "start", "audioforge-server"], check=False)
        for _ in range(30):
            time.sleep(1)
            try:
                httpx.get(AF + "/api/status", timeout=3)
                return True
            except Exception:
                pass
    return False


_AF_OK = re.compile(r"^(status|config|tidal/(pkce|logout)|spotify/(login|logout)|resolve|search|download|jobs(/\d+/(cancel|full))?|open|open-url|remote/status|watched(/check)?|newreleases)$")


@router.api_route("/api/af/{path:path}", methods=["GET", "POST", "PUT"], dependencies=[Depends(_require_downloader)])
def af_proxy(path: str, request: Request, body: dict | None = Body(None)):
    if not _AF_OK.match(path):
        raise HTTPException(404)
    if path == "jobs":
        try:
            return httpx.get(f"{AF}/api/jobs", timeout=10).json()
        except httpx.HTTPError:
            return []
    if not _af_up():
        raise HTTPException(503, player_state.tr("AudioForge is not starting"))
    try:
        r = httpx.request(request.method, f"{AF}/api/{path}", json=body if request.method != "GET" else None, timeout=300)
    except httpx.HTTPError as e:
        raise HTTPException(502, player_state.tr("AudioForge is not responding: {e}", e=e))
    try:
        data = r.json()
    except ValueError:
        data = {"detail": r.text}
    if r.status_code >= 400:
        raise HTTPException(r.status_code, data.get("detail") if isinstance(data, dict) else str(data))
    return data


_URL = re.compile(r"^https?://", re.I)


def _af(method: str, path: str, body=None, timeout=300):
    if not _af_up():
        raise HTTPException(503, player_state.tr("AudioForge doesn't start"))
    try:
        r = httpx.request(method, f"{AF}/api/{path}", json=body, timeout=timeout)
    except httpx.HTTPError as e:
        raise HTTPException(502, str(e))
    try:
        data = r.json()
    except ValueError:
        data = {"detail": r.text}
    if r.status_code >= 400:
        raise HTTPException(r.status_code, data.get("detail") if isinstance(data, dict) else str(data))
    return data
