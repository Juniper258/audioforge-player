from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse

import player_state
import remote_security
import web_assets
from applications import remote_app


mobile_router = APIRouter(dependency_overrides_provider=remote_app)


@mobile_router.get("/")
def r_index(request: Request):
    return _remote_page(request, "remote.html")


@mobile_router.get("/icon.svg")
def r_icon():
    return web_assets.favicon()


@mobile_router.get("/apple-touch-icon.png")
def r_touch_icon():
    """iPhone home-screen icon (full square: iOS rounds the corners itself)."""
    return FileResponse(Path(__file__).parent / "web/apple-touch-icon.png", media_type="image/png", headers={"Cache-Control": "max-age=86400"})


@mobile_router.get("/listen")
def r_listen(request: Request):
    """Phone player: the music plays on the phone itself (synced lyrics + lyric cards)."""
    return _remote_page(request, "listen.html")


def _set_remote_cookie(request, response):
    cookie = getattr(request.state, "remote_cookie", None)
    if cookie:
        response.set_cookie("afk", cookie, max_age=86400 * 365, samesite="strict", httponly=True,
                            secure=request.url.scheme == "https")


def _remote_page(request: Request, name: str):
    remote_security._remote_ok(request)
    headers = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
    if name == "listen.html":
        headers.update(web_assets.VIDEO_PAGE_HEADERS)
    resp = FileResponse(player_state.HERE / "web" / name, headers=headers)
    _set_remote_cookie(request, resp)
    return resp
