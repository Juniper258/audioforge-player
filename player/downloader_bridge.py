import atexit
import json
import os
import re
import subprocess
import sys as _sys
import threading
import time
import traceback
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException, Request

import artist_names
import music_videos
import platform_compat
import player_state
import windows_startup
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
    candidates = [local]
    if platform_compat.is_windows():
        candidates.append(local.parent.parent / "downloader")
    if fallback:
        candidates.append(Path(fallback).expanduser())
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


with player_state._db_lock, player_state.db:
    player_state.db.execute("CREATE TABLE IF NOT EXISTS links(path TEXT PRIMARY KEY, spotify TEXT, tidal TEXT, ts REAL)")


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
        with player_state._db_lock, player_state.db:
            player_state.db.execute("INSERT OR REPLACE INTO links VALUES(?,?,?,?)", (row["path"], out["spotify"], out["tidal"], time.time()))
    return out | {"notes": notes}


AF = os.environ.get("AF_URL", "http://127.0.0.1:47660")


DL_BUSY = ("en cola", "leyendo", "buscando", "descargando", "etiquetando")


DL_OK = ("listo", "listo (YouTube)", "listo (web)", "ya estaba", "repetida")


DL_FAILED = ("error", "no está en Tidal")


_downloader_lock = threading.Lock()
_downloader_process = None
_downloader_error = ""
_downloader_stopping = False


def _downloader_log():
    return windows_startup.log_dir() / "downloader.log"


def _start_windows_downloader():
    endpoint = urlsplit(AF)
    if endpoint.scheme != "http" or endpoint.hostname not in ("127.0.0.1", "localhost") or endpoint.path not in ("", "/"):
        raise ValueError(f"Cannot start a local downloader for {AF}")
    log = _downloader_log()
    log.parent.mkdir(parents=True, exist_ok=True)
    runtime = Path(_sys.executable).with_name("python.exe")
    python = str(runtime if runtime.is_file() else _sys.executable)
    command = [python, "-u", str(Path(__file__).with_name("windows_downloader.py")), str(os.getpid()),
               str(_downloader_dir), str(endpoint.port or 80)]
    env = os.environ | {"PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1",
                        "AF_PLAYER_LIBRARY_DB": str(player_state.DATA / "library.db")}
    with log.open("wb") as sink:
        return subprocess.Popen(command, cwd=_downloader_dir, env=env, stdin=subprocess.DEVNULL,
                                stdout=sink, stderr=subprocess.STDOUT, **platform_compat.process_flags())


def _downloader_ready():
    try:
        return httpx.get(AF + "/api/status", timeout=1).is_success
    except httpx.HTTPError:
        return False


def _af_up_windows():
    global _downloader_process, _downloader_error
    if _downloader_ready():
        return True
    if os.environ.get("AF_DOWNLOADER_AUTOSTART") == "0":
        return False
    with _downloader_lock:
        if _downloader_stopping:
            return False
        if _downloader_ready():
            return True
        _downloader_error = ""
        if _downloader_process is None or _downloader_process.poll() is not None:
            try:
                _downloader_process = _start_windows_downloader()
            except (OSError, ValueError) as exc:
                _downloader_error = str(exc)
                return False
        deadline = time.monotonic() + 30
        while not _downloader_stopping and _downloader_process.poll() is None and time.monotonic() < deadline:
            if _downloader_ready():
                return True
            time.sleep(0.1)
        return _downloader_ready()


def stop_downloader():
    global _downloader_process, _downloader_stopping
    if not platform_compat.is_windows():
        return
    _downloader_stopping = True
    with _downloader_lock:
        process, _downloader_process = _downloader_process, None
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()


atexit.register(stop_downloader)


def _startup_error(linux_message):
    if not platform_compat.is_windows():
        return player_state.tr(linux_message)
    log = _downloader_log()
    lines = windows_startup.tail(log).splitlines()
    detail = _downloader_error or next((line.strip() for line in reversed(lines) if line.strip()), "")
    if not detail:
        detail = player_state.tr("No startup output was recorded.")
    return player_state.tr("AudioForge Downloader failed to start. Log: {path}. {detail}", path=log, detail=detail).rstrip()


def _af_up():
    if not DOWNLOADER_AVAILABLE:
        return False
    if platform_compat.is_windows():
        return _af_up_windows()
    try:
        httpx.get(AF + "/api/status", timeout=3)
        return True
    except httpx.HTTPError:
        if os.environ.get("AF_DOWNLOADER_AUTOSTART") == "0":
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
        raise HTTPException(503, _startup_error("AudioForge is not starting"))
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
        raise HTTPException(503, _startup_error("AudioForge doesn't start"))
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
