import asyncio
import atexit
import json
import os
import select
import shutil
import signal
import subprocess
import tempfile
import threading
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

import disk_runtime
import platform_compat
import playback
import player_state
from applications import app


router = APIRouter(dependency_overrides_provider=app)


VIS_BARS = 24


CAVA_CONF = """[general]
framerate = 30
bars = {bars}
autosens = 1
[input]
method = pipewire
source = auto
[output]
method = raw
raw_target = /dev/stdout
data_format = ascii
ascii_max_range = 100
bar_delimiter = 59
frame_delimiter = 10
"""


_vis_lock = threading.Lock()


_vis = {"clients": {}, "proc": None, "cfg": None, "thread": None, "closing": False,
        "win_levels": None}


def _vis_playing() -> bool:
    """Is something actually playing? (paused or no song = no cost)."""
    p = playback.mpv.props
    return bool(p.get("path")) and not p.get("pause") and not p.get("idle-active")


def _vis_push(q, vals):
    try:
        q.put_nowait(vals)
    except asyncio.QueueFull:
        try:
            q.get_nowait()
            q.put_nowait(vals)
        except (asyncio.QueueEmpty, asyncio.QueueFull):
            pass


def _vis_broadcast(vals):
    with _vis_lock:
        clients = list(_vis["clients"].values())
    for q, loop in clients:
        try:
            loop.call_soon_threadsafe(_vis_push, q, vals)
        except RuntimeError:
            pass


def _vis_spawn():
    cava = shutil.which("cava")
    if not cava:
        raise FileNotFoundError("cava")
    cfg = tempfile.NamedTemporaryFile("w", prefix="audioforge-cava-", suffix=".conf", delete=False)
    try:
        cfg.write(CAVA_CONF.format(bars=VIS_BARS))
        cfg.close()
        proc = subprocess.Popen([cava, "-p", cfg.name], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                bufsize=0, start_new_session=True)
    except OSError:
        cfg.close()
        try:
            os.unlink(cfg.name)
        except OSError:
            pass
        raise
    with _vis_lock:
        _vis["proc"], _vis["cfg"] = proc, cfg.name


def _vis_kill():
    with _vis_lock:
        proc, cfg = _vis["proc"], _vis["cfg"]
        _vis["proc"] = _vis["cfg"] = None
    if proc is not None:
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except OSError:
                proc.terminate()
            try:
                proc.wait(2)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except OSError:
                    proc.kill()
                try:
                    proc.wait(1)
                except subprocess.TimeoutExpired:
                    pass
        if proc.stdout:
            try:
                proc.stdout.close()
            except OSError:
                pass
    if cfg:
        try:
            os.unlink(cfg)
        except OSError:
            pass


def _vis_read(proc):
    """Reads cava frames (one line = a list of integers separated by ";")."""
    buf = b""
    last = 0.0
    while True:
        now = time.monotonic()
        if now - last >= 0.3:
            last = now
            with _vis_lock:
                if _vis["proc"] is not proc:
                    return
                want = bool(_vis["clients"]) and player_state.settings().get("visualizer", True) and _vis_playing()
            if not want:
                return
        try:
            r, _, _ = select.select([proc.stdout], [], [], 0.25)
        except (OSError, ValueError):
            return
        if not r:
            continue
        try:
            chunk = os.read(proc.stdout.fileno(), 65536)
        except OSError:
            return
        if not chunk:
            return
        buf = (buf + chunk)[-65536:]
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            vals = []
            for x in line.split(b";"):
                x = x.strip()
                if x.isdigit():
                    vals.append(min(100, int(x)))
            if len(vals) >= 8:
                _vis_broadcast(vals[:VIS_BARS])


def _vis_win_bands(mono, samplerate, levels):
    """Turn a block of loopback samples into cava-like bar values (0-100)."""
    import numpy as np

    mono = mono - mono.mean()
    spec = np.abs(np.fft.rfft(mono * np.hanning(mono.size)))
    freqs = np.fft.rfftfreq(mono.size, 1.0 / samplerate)
    edges = np.geomspace(40.0, min(16000.0, samplerate / 2.0), VIS_BARS + 1)
    out = []
    for i in range(VIS_BARS):
        sel = (freqs >= edges[i]) & (freqs < edges[i + 1])
        energy = float(np.sqrt(np.mean(spec[sel] ** 2))) if sel.any() else 0.0
        db = 20.0 * np.log10(energy + 1e-9)
        val = max(0.0, min(100.0, (db + 70.0) / 70.0 * 100.0))
        levels[i] = max(val, levels[i] * 0.6)
        out.append(int(levels[i]))
    return out


def _vis_capture_win():
    """Windows equivalent of cava: WASAPI loopback capture + FFT (needs `soundcard`)."""
    import soundcard as sc

    speaker = sc.default_speaker()
    if speaker is None:
        raise RuntimeError("no output device")
    mic = sc.get_microphone(id=str(speaker.name), include_loopback=True)
    if mic is None:
        raise RuntimeError("no loopback device")
    with _vis_lock:
        levels = _vis.get("win_levels")
        if levels is None:
            levels = _vis["win_levels"] = [0.0] * VIS_BARS
    samplerate = 48000
    last = 0.0
    with mic.recorder(samplerate=samplerate, channels=2, blocksize=2048) as recorder:
        while True:
            now = time.monotonic()
            if now - last >= 0.3:
                last = now
                with _vis_lock:
                    want = (bool(_vis["clients"]) and not _vis["closing"]
                            and player_state.settings().get("visualizer", True) and _vis_playing())
                if not want:
                    return
            data = recorder.record(numframes=4096)
            _vis_broadcast(_vis_win_bands(data.mean(axis=1), samplerate, levels))


def _vis_loop_win():
    while True:
        with _vis_lock:
            if _vis["closing"]:
                return
            has_clients = bool(_vis["clients"])
        want = has_clients and player_state.settings().get("visualizer", True) and _vis_playing()
        if not want:
            time.sleep(0.3)
            continue
        try:
            _vis_capture_win()
        except Exception:
            time.sleep(2.0)


def _vis_loop():
    """A single thread: starts cava when there are clients and something plays; stops it as soon as it's not needed."""
    while True:
        with _vis_lock:
            proc = _vis["proc"]
            has_clients = bool(_vis["clients"])
        want = has_clients and player_state.settings().get("visualizer", True) and _vis_playing()
        if want and proc is None:
            try:
                _vis_spawn()
            except OSError:
                time.sleep(1)
                continue
            with _vis_lock:
                proc = _vis["proc"]
        elif not want and proc is not None:
            _vis_kill()
            proc = None
        if proc is None:
            time.sleep(0.3)
            continue
        _vis_read(proc)
        if proc.poll() is not None:
            _vis_kill()
            time.sleep(1)


def _vis_add_client(cid, q, loop):
    with _vis_lock:
        _vis["clients"][cid] = (q, loop)
        t = _vis["thread"]
        if t is None or not t.is_alive():
            windows = platform_compat.is_windows()
            t = threading.Thread(target=_vis_loop_win if windows else _vis_loop, daemon=True,
                                 name="wasapi-vis" if windows else "cava-vis")
            _vis["thread"] = t
            t.start()


def _vis_del_client(cid):
    with _vis_lock:
        _vis["clients"].pop(cid, None)


def _vis_shut():
    with _vis_lock:
        _vis["clients"].clear()
        _vis["closing"] = True
    _vis_kill()


def _vis_install_signals():
    """On server shutdown (SIGTERM/SIGINT) the SSE is told to drop the connection:
    otherwise uvicorn waits for the client forever and shutdown hangs with cava alive."""
    try:
        if threading.current_thread() is not threading.main_thread():
            return
        old = signal.getsignal(signal.SIGTERM)
        if getattr(old, "_af_vis", False):
            return

        def handler(signum, frame, old=old):
            with _vis_lock:
                _vis["closing"] = True
            disk_runtime._notify_disk_listeners()
            if callable(old):
                old(signum, frame)

        handler._af_vis = True
        signal.signal(signal.SIGTERM, handler)
        signal.signal(signal.SIGINT, handler)
    except (OSError, ValueError):
        pass


atexit.register(_vis_kill)


@router.get("/api/vis")
async def vis_stream(request: Request):
    """Visualizer frames (SSE). cava only runs while there are clients and something is playing."""
    if not player_state.settings().get("visualizer", True):
        raise HTTPException(404, player_state.tr("Visualizer is off"))
    q: asyncio.Queue = asyncio.Queue(maxsize=4)
    cid = f"{id(request)}:{time.time()}"
    _vis_add_client(cid, q, asyncio.get_running_loop())

    async def gen():
        try:
            yield ": vis\n\n"
            while True:
                if _vis["closing"]:
                    break
                try:
                    frame = await asyncio.wait_for(q.get(), timeout=1.0)
                except asyncio.TimeoutError:
                    if await request.is_disconnected():
                        break
                    yield ": keep\n\n"
                    continue
                yield f"data: {json.dumps(frame)}\n\n"
                if _vis["closing"] or await request.is_disconnected():
                    break
        finally:
            _vis_del_client(cid)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "Connection": "keep-alive",
                                      "X-Accel-Buffering": "no"})
