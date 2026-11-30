import logging
import os

from fastapi import APIRouter, Request

import disk_runtime
import player_state
import remote_security
import requirements_check
from applications import app, remote_app


mobile_router = APIRouter(dependency_overrides_provider=remote_app)
router = APIRouter(dependency_overrides_provider=app)


def _health_check(*, force=False, failure=None):
    s = player_state.settings()
    folders = dict.fromkeys(disk_runtime._physical_path(p) or p for p in [s.get("current"), *(s.get("folders") or [])] if p)
    try:
        return requirements_check.check(player_state.DATA, folders, force=force, failure=failure,
                                        desktop=os.getenv("AF_PLAYER_APP") == "1")
    except (OSError, ValueError):
        logging.getLogger(__name__).exception("Dependency check failed")
        return requirements_check.read(player_state.DATA)


@router.get("/api/health")
def health_local(refresh: bool = False):
    result = _health_check(force=refresh)
    public = {key: result[key] for key in ("fingerprint", "checked_at", "critical", "items", "platform") if key in result}
    return public | {"python": requirements_check.python_status(player_state.DATA, result),
                     "browser_mode": os.getenv("AF_BROWSER_MODE") == "1"}


@router.post("/api/health/install")
def health_install(body: dict):
    item = body.get("id")
    return {"ok": isinstance(item, str) and requirements_check.install(item, player_state.DATA, player_state.tr("Review the command and press Enter to run it."))}


@router.post("/api/health/python")
def health_python(body: dict):
    decision = body.get("decision")
    if decision not in ("always", "install", "decline"):
        return {"ok": False}
    ok = requirements_check.install_python(player_state.DATA, decision)
    if ok:
        _health_check(force=True)
    return {"ok": ok}


@mobile_router.get("/api/l/health")
def health_remote(request: Request):
    remote_security._remote_ok(request)
    result = requirements_check.read(player_state.DATA)
    critical = bool(result.get("critical"))
    return {"critical": critical, "items": [item["name"] for item in result.get("items", [])]}
