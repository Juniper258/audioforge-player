import json
import re
import subprocess
import threading
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

import artist_metadata
import disk_runtime
import downloader_bridge
import downloader_updates
import library
import libtools
import lyrics_files
import music_videos
import playback
import playlist_phrase_model
import platform_compat
import player_state
import remote_host
import remote_security
import store
from applications import app, remote_app
from player_settings import DEFAULTS, FILTER_SETTINGS, L_SETTINGS, RELEASE_SETTINGS, audio_filter, validate_lyrics_sources


mobile_router = APIRouter(dependency_overrides_provider=remote_app)
router = APIRouter(dependency_overrides_provider=app)


def _public_settings(s):
    return {k: v for k, v in s.items() if k in DEFAULTS and k not in store.SECRET_KEYS and k != "folder_filesystems"} | {
        "downloader_available": downloader_bridge.DOWNLOADER_AVAILABLE,
        "music_videos_available": music_videos.AVAILABLE,
        "lastfm_connected": bool(s.get("lastfm_session")),
        "lastfm_configured": bool(s.get("lastfm_key") and s.get("lastfm_secret")),
    }


@router.get("/api/downloader-release")
def downloader_release():
    return downloader_updates.status(player_state.DATA, downloader_bridge._downloader_dir,
                                     first_run=player_state.FIRST_LIBRARY)


@router.post("/api/downloader-release/{item}")
def dismiss_downloader_notice(item: str):
    if item not in ("notice", "badge"):
        raise HTTPException(400)
    downloader_updates.dismiss(player_state.DATA, item)
    return {"ok": True}


@router.get("/api/settings")
def get_settings():
    s = player_state.settings()
    if not s.get("lyrics_dir"):
        s["lyrics_dir"] = downloader_bridge._af_config().get("lyrics_dir", "")
    return _public_settings(s) | {"lyrics_sources": lyrics_files._lyrics_sources(s)}


@router.put("/api/settings")
def put_settings(body: dict):
    if body.keys() & {"remote_sync", "dl_services", "sf_quality", "online_recommendations"}:
        downloader_bridge._require_downloader()
    if any(key in body and not isinstance(body[key], bool) for key in ("milkdrop", "music_videos", "online_artist_photos", "online_recommendations")):
        raise HTTPException(400)
    if "folders" in body and (not isinstance(body["folders"], list)
                              or any(not isinstance(folder, str) or not folder for folder in body["folders"])):
        raise HTTPException(400)
    if body.get("tray_color", "default") not in ("default", "white", "black"):
        raise HTTPException(400)
    if "lyrics_sources" in body:
        try:
            body = body | {"lyrics_sources": validate_lyrics_sources(body["lyrics_sources"])}
        except ValueError:
            raise HTTPException(400)
    try:
        body = body | playlist_phrase_model.settings_patch(body)
        body = body | {key: RELEASE_SETTINGS[key](body[key]) for key in body.keys() & RELEASE_SETTINGS.keys()}
    except ValueError:
        raise HTTPException(400)
    if "audio_device" in body:
        playback.apply_audio_device(body["audio_device"])
    s = player_state.save_settings({k: v for k, v in body.items() if k not in ("folder_filesystems", "audio_device")})
    if "prevent_sleep" in body:
        playback.sleep_inhibition.update(playback.mpv.props, s)
    if "folders" in body:
        if s["current"] not in s["folders"]:
            s = player_state.save_settings({"current": s["folders"][0] if s["folders"] else ""})
        disk_runtime._refresh_disks()
        library.rescan()
    if body.get("online_artist_photos") is True:
        threading.Thread(target=artist_metadata.fill_artist_photos, daemon=True).start()
    playback.discord.poke()
    if body.keys() & (FILTER_SETTINGS.keys() | {"bitperfect"}) or any(k.startswith("eq_") for k in body):
        playback.mpv.set("af", audio_filter(s))
    if "speed" in body or "bitperfect" in body:
        playback.mpv.set("speed", playback.playback_speed(s))
    if "bitperfect" in body:
        playback.fx["bp"] = bool(s.get("bitperfect"))
        if s.get("bitperfect") and platform_compat.system_volume_supported():
            out = subprocess.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], capture_output=True, text=True).stdout
            m = re.search(r"([\d.]+)", out)
            s = player_state.save_settings({"sys_volume": round(float(m.group(1)) * 100) if m else 50})
        playback.mpv.set("volume", 100 if s.get("bitperfect") else s["volume"])
    playback.fx.update(cf=s.get("crossfade") or 0, bp=bool(s.get("bitperfect")))
    if "replaygain" in body or "bitperfect" in body:
        playback.mpv.set("volume-gain", playback._track_gain(library.track_by_path(playback.mpv.props.get("path"))) if playback.mpv.props.get("path") else 0)
        if s.get("replaygain") != "off":
            threading.Thread(target=playback.gain_worker, daemon=True).start()
    if "lyrics_dir" in body:
        try:
            cfg = json.loads(downloader_bridge.AF_CONFIG.read_text()) if downloader_bridge.AF_CONFIG.exists() else {}
            cfg["lyrics_dir"] = s.get("lyrics_dir", "")
            downloader_bridge.AF_CONFIG.write_text(json.dumps(cfg, indent=2, ensure_ascii=False))
        except (OSError, ValueError):
            pass
    if "remote_on" in body:
        remote_host.remote_start() if s.get("remote_on") else remote_host.remote_stop()
    if "remote_tunnel" in body and s.get("remote_on"):
        remote_host.tunnel_start() if s.get("remote_tunnel") else remote_host.tunnel_stop()
    return _public_settings(s) | {"lyrics_sources": lyrics_files._lyrics_sources(s)}


@mobile_router.get("/api/l/settings")
def l_settings_get(request: Request):
    remote_security._remote_ok(request)
    s = player_state.settings()
    return {k: s.get(k) for k in L_SETTINGS} | {
        "downloader_available": downloader_bridge.DOWNLOADER_AVAILABLE, "music_videos_available": music_videos.AVAILABLE,
    }


@mobile_router.put("/api/l/settings")
def l_settings_put(request: Request, body: dict):
    remote_security._remote_ok(request)
    if "remote_sync" in body:
        downloader_bridge._require_downloader()
    try:
        patch = {k: L_SETTINGS[k](v) for k, v in body.items() if k in L_SETTINGS}
    except ValueError:
        raise HTTPException(400)
    if patch:
        put_settings(patch)
    return l_settings_get(request)


@mobile_router.get("/api/l/lyrics-sources")
def l_lyrics_sources(request: Request):
    remote_security._remote_ok(request)
    s = player_state.settings()
    return {"folders": s["folders"], "lyrics_sources": lyrics_files._lyrics_sources(s)}


@mobile_router.put("/api/l/lyrics-sources")
def l_save_lyrics_sources(request: Request, body: dict):
    remote_security._remote_ok(request)
    s = player_state.settings()
    roots = {Path(root).resolve() for folder in s["folders"] if (root := disk_runtime._physical_path(folder))}
    if set(body) == {"folders"}:
        folders = body["folders"]
        if not isinstance(folders, list) or any(not isinstance(path, str) or not path.strip()
                                                or any(mark in path for mark in ("\0", "\n", "\r")) for path in folders):
            raise HTTPException(400)
        paths, existing = folders, set(s["folders"])
        patch = {"folders": folders}
    elif set(body) == {"lyrics_sources"}:
        try:
            sources = validate_lyrics_sources(body["lyrics_sources"])
        except ValueError:
            raise HTTPException(400)
        paths = [source["path"] for source in sources if source["kind"] == "folder"]
        existing = {source["path"] for source in lyrics_files._lyrics_sources(s) if source["kind"] == "folder"}
        patch = {"lyrics_sources": sources}
    else:
        raise HTTPException(400)
    for path in paths:
        if path in existing:
            continue
        physical = disk_runtime._physical_path(path)
        if physical and Path(path).is_absolute():
            folder = Path(physical).resolve()
            if folder.is_dir() and (folder in roots or libtools.inside(folder, roots)):
                continue
        raise HTTPException(400, player_state.tr("Choose a folder inside the music library or add it on the PC."))
    put_settings(patch)
    return l_lyrics_sources(request)
