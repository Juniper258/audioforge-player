import logging
import threading
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

import player_state
import remote_security
import update_engine
from applications import app, remote_app

router = APIRouter(dependency_overrides_provider=app)
mobile_router = APIRouter(dependency_overrides_provider=remote_app)
_lock = threading.Lock()
_release = None
_error = False
_busy = False


def _installed_version():
    try:
        return update_engine.version(update_engine.ROOT)
    except (OSError, UnicodeError):
        return None


RUNNING_VERSION = _installed_version()


def installed_update():
    installed = _installed_version()
    try:
        if update_engine.version_tuple(installed) > update_engine.version_tuple(RUNNING_VERSION):
            return installed
    except ValueError:
        pass
    return None


class UpdateSettings(BaseModel):
    mode: Literal["notify", "auto", "off"]


def _mode():
    return player_state.settings().get("update_mode", "notify")


def _installable():
    return bool(update_engine.PUBLIC_KEY) and update_engine.eligible(update_engine.ROOT)


def _status():
    with _lock:
        mode = _mode()
        available = ({key: _release[key] for key in ("version", "changes")}
                     if _release and mode != "off" else None)
        return {"version": update_engine.version(update_engine.ROOT), "mode": mode,
                "available": available, "busy": _busy, "error": _error and mode != "off",
                "pending": (player_state.CACHE / update_engine.PENDING).is_dir(),
                "installable": _installable()}


def _work(check):
    global _busy, _error, _release
    try:
        if check:
            release = update_engine.check(player_state.CACHE, update_engine.version(update_engine.ROOT),
                                          allowed=lambda: _mode() != "off")
            with _lock:
                _release = release
        if _release and _installable() and (_mode() == "auto" if check else _mode() != "off"):
            _error = not update_engine.stage(player_state.CACHE, update_engine.ROOT, _release,
                                             allowed=lambda: _mode() != "off")
    except OSError:
        logging.getLogger(__name__).exception("Update operation failed")
        _error = True
    finally:
        with _lock:
            _busy = False


def _schedule(check=True):
    global _busy, _error
    with _lock:
        if (_busy or _mode() == "off" or not update_engine.OWNER or not update_engine.REPO
                or (not check and (not _release or not _installable()))):
            return
        _busy = True
        _error = False
        threading.Thread(target=_work, args=(check,), daemon=True).start()


def _set(body):
    with _lock:
        player_state.save_settings({"update_mode": body.mode})
    if body.mode != "off":
        _schedule()
    return _status()


@router.get("/api/updates")
def status():
    return _status()


@router.put("/api/updates")
def set_mode(body: UpdateSettings):
    return _set(body)


@router.post("/api/updates/install", status_code=202)
def install():
    _schedule(check=False)
    return _status()


def _authorize(request):
    remote_security._remote_ok(request)


@mobile_router.get("/api/l/updates")
def mobile_status(request: Request):
    _authorize(request)
    return _status()


@mobile_router.put("/api/l/updates")
def mobile_set_mode(request: Request, body: UpdateSettings):
    _authorize(request)
    return _set(body)


@mobile_router.post("/api/l/updates/install", status_code=202)
def mobile_install(request: Request):
    _authorize(request)
    return install()


@router.get("/updates.js")
@mobile_router.get("/updates.js")
def script():
    return FileResponse(player_state.HERE / "web/updates.js", media_type="text/javascript")
