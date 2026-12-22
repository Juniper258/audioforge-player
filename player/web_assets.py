import json
import subprocess
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, Response

import player_options
import platform_compat
import player_state
from applications import app, remote_app


mobile_router = APIRouter(dependency_overrides_provider=remote_app)
router = APIRouter(dependency_overrides_provider=app)


def _i18n_js() -> Response:
    lang = "es" if player_state.settings().get("lang") == "es" else "en"
    body = f"window.LANG = {json.dumps(lang)};\n" + (player_state.HERE / "web" / "i18n.js").read_text(encoding="utf-8")
    return Response(body, media_type="text/javascript", headers={"Cache-Control": "no-store"})


def _searchcmd_js() -> Response:
    return Response((player_state.HERE / "web/searchcmd.js").read_text(), media_type="text/javascript", headers={"Cache-Control": "no-store"})


def _music_video_js() -> FileResponse:
    return FileResponse(player_state.HERE / "web/music-video.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"})


def _lyrics_cover_js() -> FileResponse:
    return FileResponse(player_state.HERE / "web/lyrics-cover.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"})


def _music_video_css() -> FileResponse:
    return FileResponse(player_state.HERE / "web/music-video.css", media_type="text/css", headers={"Cache-Control": "no-cache"})


def _folder_settings_asset(filename, media_type):
    return FileResponse(player_state.HERE / "web" / filename, media_type=media_type, headers={"Cache-Control": "no-cache"})


def _folder_settings_js():
    return _folder_settings_asset("folder-settings.js", "text/javascript")


def _folder_settings_css():
    return _folder_settings_asset("folder-settings.css", "text/css")


def _changelog_js():
    return _folder_settings_asset("changelog.js", "text/javascript")


def _changelog_css():
    return _folder_settings_asset("changelog.css", "text/css")


def _escape_js():
    return _folder_settings_asset("escape.js", "text/javascript")


def _player_controls_js():
    return _folder_settings_asset("player-controls.js", "text/javascript")


def _m3u_js():
    return _folder_settings_asset("m3u.js", "text/javascript")


def _download_quality_js():
    return _folder_settings_asset("download-quality.js", "text/javascript")


def _download_quality_css():
    return _folder_settings_asset("download-quality.css", "text/css")


for asset_router in (router, mobile_router):
    asset_router.get("/download-quality.css")(_download_quality_css)
    asset_router.get("/download-quality.js")(_download_quality_js)
    asset_router.get("/player-controls.js")(_player_controls_js)
    asset_router.get("/m3u.js")(_m3u_js)
    asset_router.get("/escape.js")(_escape_js)
    asset_router.get("/changelog.js")(_changelog_js)
    asset_router.get("/changelog.css")(_changelog_css)


VIDEO_PAGE_HEADERS = {"Content-Security-Policy": "frame-src https://www.youtube-nocookie.com"}


router.get("/i18n.js")(_i18n_js)


router.get("/searchcmd.js")(_searchcmd_js)


router.get("/folder-settings.js")(_folder_settings_js)


router.get("/folder-settings.css")(_folder_settings_css)


@router.get("/butterchurn.min.js")
def butterchurn():
    return FileResponse(player_state.HERE / "web/butterchurn.min.js", media_type="text/javascript")


router.get("/lyrics-cover.js")(_lyrics_cover_js)


router.get("/music-video.js")(_music_video_js)


router.get("/music-video.css")(_music_video_css)


@router.get("/")
def index():
    return FileResponse(player_state.HERE / "web/index.html", headers=VIDEO_PAGE_HEADERS)


@router.get("/favicon.ico")
def favicon():
    return FileResponse(Path(__file__).parent / "web/icon.svg", media_type="image/svg+xml", headers={"Cache-Control": "max-age=86400"})


@router.post("/api/clientlog")
def clientlog(body: dict):
    """Errors and freezes from the page (to find bugs that do not reproduce in tests)."""
    player_state._log("page: " + " ".join(str(body.get("msg", ""))[:2000].split()))
    return {"ok": True}


@router.get("/api/systheme")
def systheme():
    """KDE theme colors (kdeglobals): accent, light/dark and backgrounds, so the UI follows the system."""
    import configparser
    if platform_compat.is_windows():
        return platform_compat.windows_theme()
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    cp.optionxform = str
    try:
        cp.read(Path.home() / ".config/kdeglobals", encoding="utf-8")
    except (OSError, configparser.Error):
        return {}

    def rgb(sec, key):
        try:
            v = [int(x) for x in cp.get(sec, key).split(",")[:3]]
            return "#%02x%02x%02x" % tuple(v) if len(v) == 3 else None
        except (configparser.Error, ValueError):
            return None

    win = rgb("Colors:Window", "BackgroundNormal")
    dark = None
    if win:
        r, g, b = (int(win[i:i + 2], 16) for i in (1, 3, 5))
        dark = (0.2126 * r + 0.7152 * g + 0.0722 * b) < 128
    try:
        font = cp.get("General", "font").split(",")[0].strip() or None
    except configparser.Error:
        font = None
    return {"omarchy": player_options.omarchy_colors(), "accent": rgb("General", "AccentColor") or rgb("Colors:Selection", "BackgroundNormal"),
            "dark": dark, "window": win, "view": rgb("Colors:View", "BackgroundNormal"),
            "text": rgb("Colors:Window", "ForegroundNormal"), "font": font}


_fonts: list | None = None


@router.get("/api/fonts")
def fonts():
    """Installed font families (fc-list), to pick a custom one in Settings."""
    global _fonts
    if _fonts is None and platform_compat.is_windows():
        _fonts = platform_compat.font_families()
    if _fonts is None:
        try:
            out = subprocess.run(["fc-list", "--format", "%{family[0]}\n"], capture_output=True, text=True, timeout=15).stdout
        except (OSError, subprocess.SubprocessError):
            return []
        _fonts = sorted({f.strip() for f in out.splitlines() if f.strip() and not f.startswith(".")}, key=str.casefold)
    return _fonts


@router.post("/api/copy")
def copy_text(body: dict):
    """In case the browser will not let you copy: to the KDE clipboard (Klipper)."""
    return {"ok": platform_compat.copy_to_clipboard(body.get("text", ""))}


mobile_router.get("/i18n.js")(_i18n_js)


mobile_router.get("/searchcmd.js")(_searchcmd_js)


mobile_router.get("/folder-settings.js")(_folder_settings_js)


mobile_router.get("/folder-settings.css")(_folder_settings_css)


mobile_router.get("/lyrics-cover.js")(_lyrics_cover_js)


mobile_router.get("/music-video.js")(_music_video_js)


mobile_router.get("/music-video.css")(_music_video_css)


@router.get("/library-options.js")
def library_options_js():
    return _folder_settings_asset("library-options.js", "text/javascript")


@router.get("/library-options.css")
def library_options_css():
    return _folder_settings_asset("library-options.css", "text/css")
