import io
import os
import threading

from PIL import Image, ImageOps
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response

import libtools
import player_state
import remote_security
from applications import app, remote_app


mobile_router = APIRouter(dependency_overrides_provider=remote_app)
router = APIRouter(dependency_overrides_provider=app)


PROFILE_DIR = player_state.DATA / "profile"


AVATAR = PROFILE_DIR / "avatar.jpg"


AVATAR_SIDE = 512


def profile_state() -> dict:
    s = player_state.settings()
    return {"name": s.get("user_name") or "", "bio": s.get("user_bio") or "", "avatar": AVATAR.exists(),
            "v": int(AVATAR.stat().st_mtime) if AVATAR.exists() else 0}


def profile_save(body: dict) -> dict:
    name, bio = str(body.get("name") or "").strip(), str(body.get("bio") or "").strip()
    if len(name) > 30 or len(bio) > 160:
        raise HTTPException(400)
    player_state.save_settings({"user_name": name, "user_bio": bio})
    return profile_state()


AVATAR_FORMATS = {"JPEG", "PNG", "WEBP", "GIF"}


AVATAR_MAX_PIXELS = 40_000_000


async def read_limited(request: Request, limit: int) -> bytes:
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise HTTPException(413)
        chunks.append(chunk)
    return b"".join(chunks)


def avatar_save(raw: bytes) -> dict:
    if len(raw) > remote_security.AVATAR_MAX:
        raise HTTPException(413)
    try:
        im = Image.open(io.BytesIO(raw))
        if im.format not in AVATAR_FORMATS or im.width * im.height > AVATAR_MAX_PIXELS:
            raise ValueError
        im = ImageOps.exif_transpose(im).convert("RGB")
    except (OSError, ValueError, Image.DecompressionBombError):
        raise HTTPException(400)
    im = ImageOps.fit(im, (AVATAR_SIDE, AVATAR_SIDE), Image.LANCZOS)
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = AVATAR.with_suffix(f".{threading.get_ident()}.tmp")
    im.save(tmp, "JPEG", quality=88)
    os.replace(tmp, AVATAR)
    return profile_state()


def avatar_delete() -> dict:
    AVATAR.unlink(missing_ok=True)
    return profile_state()


def avatar_image(request: Request):
    if not libtools.inside(AVATAR, [PROFILE_DIR]):
        raise HTTPException(404)
    try:
        st = AVATAR.stat()
    except FileNotFoundError:
        raise HTTPException(404)
    etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
    headers = {"ETag": etag, "Cache-Control": "private, max-age=3600"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return FileResponse(AVATAR, media_type="image/jpeg", headers=headers)


@mobile_router.get("/api/l/profile")
def l_profile_get(request: Request):
    remote_security._remote_ok(request)
    return profile_state()


@mobile_router.put("/api/l/profile")
def l_profile_put(request: Request, body: dict):
    remote_security._remote_ok(request)
    return profile_save(body)


@mobile_router.post("/api/l/profile/avatar")
async def l_avatar_post(request: Request):
    remote_security._remote_ok(request)
    return avatar_save(await read_limited(request, remote_security.AVATAR_MAX))


@mobile_router.delete("/api/l/profile/avatar")
def l_avatar_delete(request: Request):
    remote_security._remote_ok(request)
    return avatar_delete()


@mobile_router.get("/api/l/profile/avatar")
def l_avatar_get(request: Request):
    remote_security._remote_ok(request)
    return avatar_image(request)


router.get("/api/profile")(profile_state)


router.put("/api/profile")(profile_save)


router.delete("/api/profile/avatar")(avatar_delete)


router.get("/api/profile/avatar")(avatar_image)


@router.post("/api/profile/avatar")
async def avatar_post(request: Request):
    return avatar_save(await read_limited(request, remote_security.AVATAR_MAX))
