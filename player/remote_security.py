import asyncio
import hmac
import ipaddress
import math
import os
import secrets
import threading
import time
import urllib.parse
import urllib.request
from collections import OrderedDict

from fastapi import HTTPException, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect
from starlette.routing import Match

import player_state
import remote_host


REMOTE_BODY_LIMIT = 1024 * 1024


def _remote_authority(host: str) -> bool:
    if host == urllib.parse.urlsplit(remote_host._tunnel["url"]).netloc.lower() and host:
        return True
    try:
        authority = urllib.parse.urlsplit(f"//{host}")
        name, port = authority.hostname, authority.port
        if not name or authority.path or authority.query or authority.fragment or authority.username is not None:
            return False
    except ValueError:
        return False
    if port != remote_host.REMOTE_PORT:
        return False
    if name in {"localhost", os.environ.get("AF_REMOTE_HOST", "").lower()}:
        return True
    if "." not in name or name.endswith((".local", ".ts.net")):
        return True
    try:
        ip = ipaddress.ip_address(name)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private or (
        ip.version == 4 and ip in ipaddress.ip_network("100.64.0.0/10")
    )


async def protect_remote_requests(request: Request, call_next):
    hosts = request.headers.getlist("host")
    origins = request.headers.getlist("origin")
    if len(hosts) != 1 or not _remote_authority(hosts[0].lower()):
        return Response(status_code=403)
    if origins and origins != [f"{request.url.scheme}://{hosts[0].lower()}"]:
        return Response(status_code=403)
    if request.url.path.startswith("/api/") and request.headers.get("sec-fetch-site") in {"cross-site", "same-site"}:
        return Response(status_code=403)
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        limit = AVATAR_MAX if request.url.path == "/api/l/profile/avatar" else REMOTE_BODY_LIMIT
        try:
            body = bytearray()
            async with asyncio.timeout(10):
                async for chunk in request.stream():
                    if len(body) + len(chunk) > limit:
                        return Response(status_code=413)
                    body.extend(chunk)
            request._body = bytes(body)
        except asyncio.TimeoutError:
            return Response(status_code=408)
        except ClientDisconnect:
            return Response(status_code=400)
    if request.url.path not in _REMOTE_PUBLIC and _remote_has_route(request):
        try:
            await run_in_threadpool(_remote_ok, request)
        except HTTPException as exc:
            return Response(status_code=exc.status_code, headers=exc.headers)
    return await call_next(request)


_REMOTE_PUBLIC = {"/icon.svg", "/apple-touch-icon.png", "/i18n.js", "/searchcmd.js",
                  "/music-video.js", "/music-video.css"}


def _remote_has_route(request):
    return any(route.matches(request.scope)[0] is Match.FULL for route in request.app.routes)


_remote_limits = OrderedDict()


_remote_limits_lock = threading.Lock()


def _client_key(request: Request) -> str:
    host = request.client.host if request.client else ""
    if host in ("127.0.0.1", "::1"):
        return request.headers.get("cf-connecting-ip", host)
    return host


def _remote_limit(request: Request, group: str, limit: int):
    key = (_client_key(request), group)
    now = time.monotonic()
    with _remote_limits_lock:
        start, count = _remote_limits.get(key, (now, 0))
        if now - start >= 30:
            start, count = now, 0
        if count >= limit:
            raise HTTPException(429, headers={"Retry-After": str(math.ceil(start + 30 - now))})
        _remote_limits[key] = start, count + 1
        _remote_limits.move_to_end(key)
        if len(_remote_limits) > 4096:
            _remote_limits.popitem(last=False)


def _remote_cookie(token: str) -> str:
    return hmac.new(token.encode(), b"audioforge-remote-cookie", "sha256").hexdigest()


def _remote_ok(request: Request):
    if getattr(request.state, "remote_cookie", None):
        return
    query = request.query_params.get("k")
    k = query or request.cookies.get("afk") or ""
    token = player_state.settings().get("remote_token")
    valid = isinstance(token, str) and token and (
        secrets.compare_digest(k.encode(), token.encode()) or
        (not query and secrets.compare_digest(k.encode(), _remote_cookie(token).encode()))
    )
    if not valid:
        _remote_limit(request, "auth", 12)
        raise HTTPException(403)
    path = request.url.path
    if path == "/api/l/stream2":
        _remote_limit(request, "stream", 30)
    elif (path == "/api/l/tracks" and request.query_params.get("type") == "search"
          or path in {"/api/l/browse", "/api/l/dl/find"}):
        _remote_limit(request, "search", 60)
    request.state.remote_cookie = _remote_cookie(token)


AVATAR_MAX = 5 * 1024 * 1024
