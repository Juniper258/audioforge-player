from fastapi import APIRouter

import artist_names
import downloader_bridge
from applications import app


router = APIRouter(dependency_overrides_provider=app)


def blocked_names() -> set:
    return {artist_names._nrm(b) for b in downloader_bridge._af_config().get("blocked_artists", [])}


def is_blocked(row, bl=None) -> bool:
    bl = blocked_names() if bl is None else bl
    return any(artist_names._nrm(p) in bl for f in ("artist", "albumartist") for p in artist_names._parts(row.get(f) or ""))


@router.get("/api/blocked")
def get_blocked():
    return downloader_bridge._af_config().get("blocked_artists", [])


def _isb(row) -> bool:
    return is_blocked(row)
