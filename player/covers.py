import hashlib
import io
import json
import os
import re
import shutil
from pathlib import Path

from PIL import Image

import player_state
import store


def _cover_bytes(path: Path, f) -> bytes | None:
    ext = path.suffix.lower()
    try:
        if ext == ".flac" and f.pictures:
            return f.pictures[0].data
        if ext == ".m4a" and f.tags and "covr" in f.tags:
            return bytes(f.tags["covr"][0])
        if ext == ".mp3" and f.tags:
            apic = f.tags.getall("APIC")
            return apic[0].data if apic else None
        if ext in (".opus", ".ogg") and f.tags and "metadata_block_picture" in f.tags:
            import base64
            from mutagen.flac import Picture
            return Picture(base64.b64decode(f.tags["metadata_block_picture"][0])).data
    except Exception:
        return None
    return None


COVER_MAX = 1400
COVER_CACHE_LIMIT = 512 * 1024 * 1024
COVER_CACHE_AGE = 90 * 86400


def custom_dir():
    return player_state.DATA / "custom-covers"


def migrate_custom(keys):
    target = custom_dir()
    for key in keys:
        if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{16}", key):
            continue
        for suffix in ("", "_s"):
            name = f"{key}{suffix}.jpg"
            source, destination = player_state.COVERS / name, target / name
            if source.is_file() and not destination.exists():
                target.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, destination)



def covers_cleanup():
    """Cover cache diet: removes covers nothing uses any more (deleted songs, old versions) and shrinks
    full-size ones bigger than COVER_MAX. Runs a few minutes after start, in the background."""
    used = set()
    with player_state._db_lock:
        for sql in ("SELECT cover FROM tracks", "SELECT cover FROM playlists", "SELECT key FROM artistimg"):
            used |= {r[0] for r in player_state.db.execute(sql) if r[0]}
    settings = player_state.settings()
    custom = {r["cover"] for r in player_state.q("SELECT cover FROM playlists WHERE cover IS NOT NULL")}
    custom.update(settings.get("folder_covers", {}).values())
    migrate_custom(custom)
    blob = json.dumps(settings)
    for f in player_state.DATA.glob("*.json"):
        try:
            blob += f.read_text()
        except OSError:
            pass
    used |= set(re.findall(r"\b[0-9a-f]{16}\b", blob))
    gone = shrunk = 0
    for f in player_state.COVERS.glob("*.jpg"):
        key = f.stem.split("_")[0]
        try:
            if key not in used:
                f.unlink(); gone += 1
            elif "_" not in f.stem and f.stat().st_size > 400_000:
                im = Image.open(f)
                if max(im.size) > COVER_MAX:
                    im = im.convert("RGB"); im.thumbnail((COVER_MAX, COVER_MAX))
                    tmp = f.with_suffix(".tmp"); im.save(tmp, "JPEG", quality=90); os.replace(tmp, f); shrunk += 1
        except Exception:
            pass
    store.trim_cache(player_state.COVERS, "*.jpg", limit=COVER_CACHE_LIMIT, max_age=COVER_CACHE_AGE)
    print(f"covers_cleanup: {gone} removed, {shrunk} shrunk", flush=True)
    return {"removed": gone, "shrunk": shrunk}


def _save_cover(data: bytes, *, custom=False) -> str:
    key = hashlib.sha1(data).hexdigest()[:16]
    directory = custom_dir() if custom else player_state.COVERS
    big, small = directory / f"{key}.jpg", directory / f"{key}_s.jpg"
    if not small.exists() or not big.exists():
        try:
            directory.mkdir(parents=True, exist_ok=True)
            with Image.open(io.BytesIO(data)) as original:
                im = original.convert("RGB")
            for path, size, quality in ((big, COVER_MAX, 90), (small, 300, 88)):
                im.thumbnail((size, size))
                output = io.BytesIO()
                im.save(output, "JPEG", quality=quality)
                player_state._atomic_write(path, output.getvalue())
        except (OSError, ValueError, Image.DecompressionBombError):
            return ""
    return key
