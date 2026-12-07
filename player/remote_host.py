import atexit
import os
import platform as _platform
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path

from fastapi import APIRouter

import disk_runtime
import platform_compat
import player_state
import store
from applications import app, remote_app


router = APIRouter(dependency_overrides_provider=app)


REMOTE_PORT = int(os.environ.get("AF_REMOTE_PORT", 47662))
_CLOUDFLARED_DOWNLOAD = "https://github.com/cloudflare/cloudflared/releases/latest/download"
_TUNNEL_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


_remote = {"srv": None}
_tunnel_state = {"proc": None, "thread": None, "starting": False, "stop": False,
                 "generation": 0, "url": "", "error": ""}
_tunnel_lock = threading.Lock()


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
    token = player_state.settings().get("remote_token")
    url = f"http://{_lan_ip()}:{REMOTE_PORT}/?k={token}" if on else ""
    base = _tunnel["url"] if on else ""
    out = _listen_url(base, token) if base else ""
    return {"on": on, "url": url, "qr": _qr(url),
            "tunnel": bool(player_state.settings().get("remote_tunnel")),
            "tunnel_error": _tunnel_state["error"] if on else "",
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

    def __getitem__(self, key):
        if key != "url":
            return super().__getitem__(key)
        with _tunnel_lock:
            return _tunnel_state["url"]


_tunnel = _TunnelUrl()


def _arch():
    machine = _platform.machine().lower()
    if machine in {"x86_64", "amd64"}:
        return "amd64"
    if machine in {"aarch64", "arm64"}:
        return "arm64"
    if machine in {"i386", "i686", "x86"}:
        return "386"
    return ""


def _cloudflared_asset():
    arch = _arch()
    if not arch:
        raise OSError("This processor is not supported by the tunnel")
    if platform_compat.is_windows():
        return f"cloudflared-windows-{arch}.exe"
    return f"cloudflared-linux-{arch}"


def _cloudflared_name():
    return "cloudflared.exe" if platform_compat.is_windows() else "cloudflared"


def _find_cloudflared():
    override = os.environ.get("AF_CLOUDFLARED")
    if override:
        path = Path(override)
        if path.is_file():
            return path
    runtime = Path(sys.executable).resolve().parent.parent / "bin" / _cloudflared_name()
    if runtime.is_file():
        return runtime
    found = shutil.which("cloudflared")
    return Path(found) if found else None


def _download_cloudflared(target):
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    request = urllib.request.Request(f"{_CLOUDFLARED_DOWNLOAD}/{_cloudflared_asset()}",
                                     headers={"User-Agent": "AudioForge-Player"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response, open(part, "wb") as output:
            shutil.copyfileobj(response, output)
        if part.stat().st_size < 1 << 20:
            raise OSError("The tunnel download looks incomplete")
        part.replace(target)
    finally:
        if part.exists():
            part.unlink()
    if not platform_compat.is_windows():
        target.chmod(0o755)


def _ensure_cloudflared():
    found = _find_cloudflared()
    if found:
        return found
    target = store.cache_dir() / "cloudflared" / _cloudflared_name()
    if not target.is_file() or target.stat().st_size < 1 << 20:
        _download_cloudflared(target)
    return target


def _tunnel_run(generation):
    proc = None
    error = ""
    try:
        exe = _ensure_cloudflared()
        if _tunnel_state["generation"] != generation:
            return
        proc = subprocess.Popen(
            [str(exe), "tunnel", "--url", f"http://127.0.0.1:{REMOTE_PORT}", "--no-autoupdate"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding="utf-8", errors="replace", bufsize=1, **platform_compat.process_flags())
        with _tunnel_lock:
            if _tunnel_state["generation"] != generation or not _tunnel_state["starting"]:
                proc.terminate()
                return
            _tunnel_state["proc"] = proc
        last = ""
        for line in proc.stdout:
            line = line.strip()
            if line:
                last = line
            match = _TUNNEL_URL.search(line)
            if match:
                with _tunnel_lock:
                    if _tunnel_state["generation"] == generation:
                        _tunnel_state["url"] = match.group(0)
                        _tunnel_state["error"] = ""
        proc.wait()
        if _tunnel_state["generation"] == generation and not _tunnel_state["stop"]:
            error = last or f"cloudflared stopped (code {proc.returncode})"
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        if _tunnel_state["generation"] == generation and not _tunnel_state["stop"]:
            error = str(exc)
    finally:
        with _tunnel_lock:
            if _tunnel_state["generation"] == generation:
                _tunnel_state["proc"] = None
                _tunnel_state["starting"] = False
                _tunnel_state["url"] = ""
                _tunnel_state["error"] = "" if _tunnel_state["stop"] else (error or "")[:300]


def tunnel_start():
    if not platform_compat.tunnel_supported():
        return
    with _tunnel_lock:
        if _tunnel_state["proc"] or _tunnel_state["starting"]:
            return
        _tunnel_state["generation"] += 1
        generation = _tunnel_state["generation"]
        _tunnel_state.update(starting=True, stop=False, url="", error="")
        thread = threading.Thread(target=_tunnel_run, args=(generation,), daemon=True,
                                  name="audioforge-tunnel")
        _tunnel_state["thread"] = thread
    thread.start()


def tunnel_stop():
    with _tunnel_lock:
        _tunnel_state["generation"] += 1
        proc = _tunnel_state["proc"]
        thread = _tunnel_state["thread"]
        _tunnel_state.update(proc=None, thread=None, starting=False, stop=True, url="", error="")
    if proc:
        try:
            proc.terminate()
        except OSError:
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except OSError:
                pass
    if thread and thread is not threading.current_thread():
        thread.join(timeout=5)


atexit.register(tunnel_stop)
