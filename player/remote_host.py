import os
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from fastapi import APIRouter

import disk_runtime
import platform_compat
import player_state
import store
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
    base = _tunnel["url"] if on else ""
    out = _listen_url(base, player_state.settings().get("remote_token")) if base else ""
    return {"on": on, "url": url, "qr": _qr(url), "tunnel": bool(player_state.settings().get("remote_tunnel")),
            "url_out": out, "qr_out": _qr(out)}


def _qr(url: str) -> str:
    if not url:
        return ""
    return platform_compat.qr_svg(url)


@router.post("/api/remote/newkey")
def remote_newkey():
    """New key: the old link (and the phones that had it) stops working."""
    player_state.save_settings({"remote_token": secrets.token_urlsafe(24)})
    _tunnel.exported = ""
    return remote_info()


def _remote_boot():
    if player_state.settings().get("remote_on"):
        remote_start()


def _listen_url(base, token):
    return f"{base}/listen?k={token}"


class _TunnelUrl(dict):
    exported = ""

    def __getitem__(self, k):
        if k != "url":
            return super().__getitem__(k)
        state = Path.home() / ".local/state"
        try:
            base = (state / "audioforge-tunnel").read_text().strip()
        except OSError:
            return ""
        if base and base != self.exported and sys.platform == "linux" and _system_services_enabled():
            token = player_state.settings().get("remote_token")
            if token:
                self._export(state, base, token)
        return base

    def _export(self, state, base, token):
        try:
            with tempfile.TemporaryDirectory(dir=state) as work:
                path = Path(work) / "url"
                with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
                    file.write(_listen_url(base, token) + "\n")
                path.replace(state / "audioforge-url")
            self.exported = base
        except OSError:
            pass


_tunnel = _TunnelUrl()


def _default_player_port():
    for index, arg in enumerate(sys.argv[1:], start=1):
        if arg == "--port":
            return sys.argv[index + 1:index + 2] == ["47661"]
        if arg.startswith("--port="):
            return arg == "--port=47661"
    return os.environ.get("AF_PLAYER_PORT", os.environ.get("UVICORN_PORT", "47661")) == "47661"


def _system_services_enabled():
    return (
        platform_compat.tunnel_supported()
        and os.environ.get("AF_NO_SYSTEM_SERVICES") != "1"
        and player_state.DATA.resolve()
        == store.default_data_dir().resolve()
        and REMOTE_PORT == 47662
        and _default_player_port()
    )


def _control_tunnel(action):
    if _system_services_enabled():
        subprocess.run(["systemctl", "--user", action, "audioforge-tunnel"], capture_output=True)


def tunnel_start():
    _control_tunnel("start")


def tunnel_stop():
    _control_tunnel("stop")
