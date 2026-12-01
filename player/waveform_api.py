import hashlib
import logging
import os
import tempfile
import threading
from pathlib import Path

from fastapi import APIRouter, HTTPException, Response

import disk_runtime
import player_state
from analyze_worker import WAVEFORM_BUCKETS, waveform_peaks
from applications import app


router = APIRouter(dependency_overrides_provider=app)
_decode_lock = threading.Lock()


def _signature(source):
    stat = source.stat()
    return f"1:{stat.st_mtime_ns}:{stat.st_size}".encode()


def _cached_waveform(source, path):
    root = player_state.CACHE / "waveforms"
    target = root / (hashlib.sha256(os.fsencode(path)).hexdigest() + ".peaks")
    signature = _signature(source)
    try:
        header, _, peaks = target.read_bytes().partition(b"\n")
        if header == signature and len(peaks) == WAVEFORM_BUCKETS:
            return peaks
    except FileNotFoundError:
        pass
    peaks = waveform_peaks(source)
    if not peaks or _signature(source) != signature:
        return None
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as cache:
        temporary = Path(cache.name)
        try:
            cache.write(signature + b"\n" + peaks)
            cache.close()
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
    return peaks


@router.get("/api/waveform/{track_id}")
def get_waveform(track_id: int):
    if not player_state.settings().get("waveform"):
        raise HTTPException(404)
    tracks = player_state.q("SELECT path FROM tracks WHERE id=?", (track_id,))
    physical = disk_runtime._physical_path(tracks[0]["path"]) if tracks else None
    if not physical:
        raise HTTPException(404)
    try:
        with _decode_lock:
            peaks = _cached_waveform(Path(physical), tracks[0]["path"])
    except OSError as error:
        logging.debug("Waveform unavailable for track %s: %s", track_id, error)
        peaks = None
    if peaks is None:
        raise HTTPException(404)
    return Response(content=peaks, media_type="application/octet-stream", headers={"Cache-Control": "no-store"})
