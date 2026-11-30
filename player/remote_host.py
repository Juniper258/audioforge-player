import os
import secrets
import socket
import subprocess
import threading
from pathlib import Path

from fastapi import APIRouter

import disk_runtime
import player_state
from applications import app, remote_app


router = APIRouter(dependency_overrides_provider=app)


REMOTE_PORT = int(os.environ.get("AF_REMOTE_PORT", 47662))


_remote = {"srv": None}


def _lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as so:
            so.connect(("192.168.1.1", 9))
            return so.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def remote_start():
    import uvicorn
    if _remote["srv"]:
        return
    if not player_state.settings().get("remote_token"):
        player_state.save_settings({"remote_token": secrets.token_urlsafe(24)})
    srv = _remote["srv"] = uvicorn.Server(uvicorn.Config(
        remote_app, host=os.environ.get("AF_REMOTE_HOST", "0.0.0.0"),
        port=REMOTE_PORT, log_level="warning", access_log=False, timeout_keep_alive=10,
        proxy_headers=True, forwarded_allow_ips="127.0.0.1,::1",
    ))
    threading.Thread(target=srv.run, daemon=True).start()
    if player_state.settings().get("remote_tunnel"):
        tunnel_start()


def remote_stop():
    tunnel_stop()
    if _remote["srv"]:
        _remote["srv"].should_exit = True
        _remote["srv"] = None
        disk_runtime._notify_disk_listeners()


@router.get("/api/remote")
def remote_info():
    on = bool(player_state.settings().get("remote_on"))
    url = f"http://{_lan_ip()}:{REMOTE_PORT}/?k={player_state.settings().get('remote_token')}" if on else ""
    out = f"{_tunnel['url']}/listen?k={player_state.settings().get('remote_token')}" if on and _tunnel["url"] else ""
    return {"on": on, "url": url, "qr": _qr(url), "tunnel": bool(player_state.settings().get("remote_tunnel")),
            "url_out": out, "qr_out": _qr(out)}


def _qr(url: str) -> str:
    if not url:
        return ""
    try:
        return subprocess.run(["qrencode", "-t", "SVG", "-m", "1", "-o", "-", url],
                              capture_output=True, text=True).stdout
    except OSError:
        return ""


@router.post("/api/remote/newkey")
def remote_newkey():
    """New key: the old link (and the phones that had it) stops working."""
    player_state.save_settings({"remote_token": secrets.token_urlsafe(24)})
    return remote_info()


def _remote_boot():
    if player_state.settings().get("remote_on"):
        remote_start()


TUNNEL_BASE = Path.home() / ".local/state/audioforge-tunnel"


class _TunnelUrl(dict):
    """_tunnel["url"] = the current address (read from the service's file)."""
    def __getitem__(self, k):
        if k == "url":
            try:
                return TUNNEL_BASE.read_text().strip()
            except OSError:
                return ""
        return super().__getitem__(k)


_tunnel = _TunnelUrl()


def tunnel_start():
    subprocess.run(["systemctl", "--user", "start", "audioforge-tunnel"], capture_output=True)


def tunnel_stop():
    subprocess.run(["systemctl", "--user", "stop", "audioforge-tunnel"], capture_output=True)
