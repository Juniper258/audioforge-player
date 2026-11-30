import json
import logging
import threading
import time

from fastapi import APIRouter, HTTPException, Request

import artist_names
import music_videos
import player_state
import remote_security
from applications import app, remote_app


mobile_router = APIRouter(dependency_overrides_provider=remote_app)
router = APIRouter(dependency_overrides_provider=app)


_video_search = threading.Lock()


def _video_track(tid):
    if not music_videos.AVAILABLE or not player_state.settings().get("music_videos", True):
        raise HTTPException(404)
    rows = player_state.q("SELECT path, artist, title, duration FROM tracks WHERE id=?", (tid,))
    if not rows:
        raise HTTPException(404)
    track = rows[0]
    return track, json.dumps([track["artist"], track["title"], track["duration"]])


def _cached_videos(path, signature):
    rows = player_state.q("SELECT * FROM music_video_cache WHERE path=? AND signature=?", (path, signature))
    if not rows or rows[0]["expires"] <= time.time():
        return None
    cached = rows[0]
    videos = json.loads(cached["candidates"])
    selected = cached["selected"]
    return {"videos": videos, "selected": selected if any(v["id"] == selected for v in videos) else None}


@router.get("/api/videos/{tid}")
def get_music_videos(request: Request, tid: int):
    track, signature = _video_track(tid)
    path = track["path"]
    if cached := _cached_videos(path, signature):
        return cached
    remote_security._remote_limit(request, "music-videos", 8)
    if not _video_search.acquire(blocking=False):
        raise HTTPException(429, headers={"Retry-After": "2"})
    try:
        if cached := _cached_videos(path, signature):
            return cached
        try:
            artists = artist_names.artist_names(track["artist"])
            videos = music_videos.resolve(track | {"artist": ", ".join(artists)}) if artists else []
        except Exception as exc:
            logging.getLogger(__name__).warning("Music video search failed: %s", exc)
            raise HTTPException(502, player_state.tr("Music video search is unavailable")) from exc
        expires = time.time() + (7 * 86400 if videos else 4 * 3600)
        ids = {video["id"] for video in videos}
        with player_state._db_lock, player_state.db:
            row = player_state.db.execute("SELECT signature, selected FROM music_video_cache WHERE path=?", (path,)).fetchone()
            preference = row["selected"] if row and row["signature"] == signature else None
            player_state.db.execute("INSERT OR REPLACE INTO music_video_cache VALUES (?, ?, ?, ?, ?)",
                       (path, signature, expires, json.dumps(videos), preference))
        return {"videos": videos, "selected": preference if preference in ids else None}
    finally:
        _video_search.release()


@router.put("/api/videos/{tid}")
def choose_music_video(tid: int, body: dict):
    track, signature = _video_track(tid)
    video_id = body.get("id")
    with player_state._db_lock, player_state.db:
        row = player_state.db.execute("SELECT candidates FROM music_video_cache WHERE path=? AND signature=?",
                         (track["path"], signature)).fetchone()
        if not music_videos.valid_id(video_id) or not row or video_id not in {
                video["id"] for video in json.loads(row["candidates"])}:
            raise HTTPException(400)
        player_state.db.execute("UPDATE music_video_cache SET selected=? WHERE path=?", (video_id, track["path"]))
    return {"selected": video_id}


@mobile_router.get("/api/l/videos/{tid}")
def l_music_videos(request: Request, tid: int):
    remote_security._remote_ok(request)
    return get_music_videos(request, tid)


@mobile_router.put("/api/l/videos/{tid}")
def l_choose_music_video(request: Request, tid: int, body: dict):
    remote_security._remote_ok(request)
    return choose_music_video(tid, body)
