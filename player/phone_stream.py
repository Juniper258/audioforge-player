import asyncio
import json
import math
import subprocess
import time
import traceback

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool

import library
import phone_audio
import playback
import player_state
import remote_pages
import remote_security
import scrobbling
from runtime_logs import write_log
from applications import remote_app


mobile_router = APIRouter(dependency_overrides_provider=remote_app)


PHONE_LOG = player_state.CACHE / "logs/phone-events.log"


SILENCE = player_state.CACHE / "silence.wav"


if not SILENCE.exists() or SILENCE.stat().st_size < 240000:
    import struct as _st
    _d = b"\x80" * 240000
    SILENCE.write_bytes(b"RIFF" + _st.pack("<I", 36 + len(_d)) + b"WAVEfmt " + _st.pack("<IHHIIHH", 16, 1, 1, 8000, 8000, 1, 8)
                        + b"data" + _st.pack("<I", len(_d)) + _d)


@mobile_router.get("/api/l/silence.wav")
def l_silence(request: Request):
    remote_security._remote_ok(request)
    return FileResponse(SILENCE, media_type="audio/wav", headers={"Cache-Control": "max-age=86400"})


@mobile_router.post("/api/l/log")
def l_log(request: Request, body: dict):
    """Event log of the phone player (play/pause/waiting/errors, lock-screen and headphone buttons) to diagnose iOS."""
    remote_security._remote_ok(request)
    try:
        for event in (body.get("ev") or [])[:300]:
            write_log(PHONE_LOG, time.strftime("%m-%d ") + json.dumps(event, ensure_ascii=False)[:400],
                      limit=2_000_000)
    except OSError:
        pass
    return {"ok": True}


class _S2Response(StreamingResponse):
    def __init__(self, content, close, **kwargs):
        super().__init__(content, **kwargs)
        self.close_stream = close

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.close_stream()
            await self.body_iterator.aclose()


S2_PCM = 44100 * 4




S2_LEAD = 8


S2_AHEAD = 1.5


_s2 = {"ids": [], "idx": 0, "at": 0.0, "fresh": True, "conn": None, "np": None}
_tasks = set()


def _spawn(coro):
    task = asyncio.create_task(coro)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task


def _s2_position(c, t=None):
    now = time.monotonic()
    if t is not None and math.isfinite(last := float(t)):
        prev = c.get("last_t")
        c.update(last_t=last, last_t_at=now, advancing=prev is None or last > prev)
    elif "last_t" in c:
        last = c["last_t"]
        if c["advancing"] and not c["pt"] and not c["dead"]:
            last += min(now - c["last_t_at"], 3)
    else:
        last = (c["pt"] or c.get("closed_at") or now) - c["t0"]
    return max(0.0, min(last, c["pcm"] / S2_PCM))


def _s2_heard(c, t=None, *, timeline=None):
    if not c or c.get("invalidated"):
        return _s2["idx"], _s2["at"]
    est = _s2_position(c, t)
    tl = c["tl"][:]
    for j in range(len(tl) - 1, -1, -1):
        start, i, at = tl[j]
        if start <= est:
            if timeline is not None:
                timeline.extend(tl[j:])
            return i, at + est - start
    return _s2["idx"], _s2["at"]


def _s2_kill(c):
    if not c:
        return
    if not c["dead"]:
        c.update(dead=True, closed_at=time.monotonic())
    for k in ("dec", "enc"):
        p = c.get(k)
        if p and p.returncode is None:
            try:
                p.kill()
            except ProcessLookupError:
                pass


async def _s2_feed(c):
    enc, i, off = c["enc"], c["start"], c["at"]
    skipped = 0
    try:
        while not c["dead"]:
            if c["goto"] is not None:
                i, off, c["goto"] = c["goto"], 0, None
            ids = _s2["ids"]
            if i >= len(ids) and ids and _s2.get("rep"):
                i = 0
            if not 0 <= i < len(ids):
                c["feed_end"] = "queue exhausted"
                break
            c["i"], tid = i, ids[i]
            dec, n0, rest = None, c["pcm"], b""
            c["decode_start"] = n0
            try:
                p = await run_in_threadpool(library._track_file, tid)
                dec = c["dec"] = await asyncio.create_subprocess_exec(
                    "ffmpeg", "-nostdin", "-v", "error", "-ss", f"{off:.2f}", "-i", str(p), "-map", "0:a:0", "-vn",
                    "-f", "s16le", "-ac", "2", "-ar", "44100", "-", stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                while c["goto"] is None and not c["dead"]:
                    while c["pcm"] / S2_PCM > c["sent"] / c["bytes_per_second"] + S2_AHEAD and c["goto"] is None and not c["dead"]:
                        await asyncio.sleep(0.05)
                    if c["goto"] is not None or c["dead"]:
                        break
                    b = await dec.stdout.read(32768)
                    if not b or c["goto"] is not None or c["dead"]:
                        break
                    b = rest + b
                    cut = len(b) - len(b) % 4
                    b, rest = b[:cut], b[cut:]
                    if b:
                        enc.stdin.write(b)
                        if c["pcm"] == n0:
                            c["tl"].append((n0 / S2_PCM, c["i"], off))
                        c["pcm"] += len(b)
                        await enc.stdin.drain()
            except (BrokenPipeError, ConnectionResetError):
                raise
            except HTTPException as exc:
                if exc.status_code == 503:
                    c["feed_end"] = "music disk unavailable"
                    break
                player_state._log(f"phone stream: song {tid} failed ({type(exc).__name__}), skipped")
            except Exception as exc:
                player_state._log(f"phone stream: song {tid} failed ({type(exc).__name__}), skipped")
            else:
                if c["goto"] is None and not c["dead"]:
                    status = await dec.wait()
                    if status and await run_in_threadpool(phone_audio._audio_failed, tid):
                        c["feed_end"] = "music disk unavailable"
                        break
                    if c["pcm"] == n0 and not off:
                        player_state._log(f"phone stream: song {tid} could not be decoded, skipped")
            finally:
                if dec:
                    if dec.returncode is None:
                        try:
                            dec.kill()
                        except ProcessLookupError:
                            pass
                    await dec.communicate()
                    c["dec"] = None
            if c["goto"] is None:
                if off > 0 and dec is not None and c["pcm"] == n0 and not c["dead"]:
                    off = 0
                    continue
                skipped = skipped + 1 if c["pcm"] == n0 else 0
                if skipped >= len(_s2["ids"]):
                    c["feed_end"] = "no playable songs"
                    break
                i, off = c["i"] + 1, 0
            else:
                skipped = 0
    except (BrokenPipeError, ConnectionResetError):
        c["feed_end"] = "encoder input closed"
    except Exception as exc:
        c["feed_end"] = f"feeder {type(exc).__name__}"
        traceback.print_exc()
    finally:
        enc.stdin.close()


@mobile_router.get("/listen2")
def r_listen2(request: Request):
    """Test phone player: one endless stream, the server changes the songs."""
    return remote_pages._remote_page(request, "listen2.html")


@mobile_router.post("/api/l/s2/queue")
async def _l_s2_queue(request: Request, body: dict):
    return l_s2_queue(request, body)


def l_s2_queue(request: Request, body: dict):
    remote_security._remote_ok(request)
    raw_ids = body.get("ids", [])
    if not isinstance(raw_ids, list):
        raise HTTPException(400)
    try:
        ids = [int(x) for x in raw_ids[:phone_audio.MAX_QUEUE]]
        index = int(body.get("index") or 0)
        at = float(body.get("at") or 0)
        t = float(body["t"]) if body.get("t") is not None else None
        if not math.isfinite(at) or (t is not None and not math.isfinite(t)):
            raise ValueError
        if any(not 0 < tid <= 2**63 - 1 for tid in ids):
            raise ValueError
    except (ValueError, TypeError, OverflowError):
        raise HTTPException(400) from None
    rep = bool(body.get("rep"))
    c, idx = _s2["conn"], max(0, min(index, max(0, len(ids) - 1)))
    if body.get("keep") and c:
        old = _s2["ids"]
        if ids == old and rep == bool(_s2.get("rep")) and not c.get("invalidated"):
            return {"ok": True, "n": len(ids)}
        future = []
        heard, at = _s2_heard(c, t, timeline=future)
        by_id = {tid: i for i, tid in reversed(list(enumerate(ids)))}

        def new_i(k):
            if not 0 <= k < len(old):
                return -1
            g = idx + k - heard
            if 0 <= g < len(ids) and ids[g] == old[k]:
                return g
            return by_id.get(old[k], -1)

        start = new_i(heard)
        active = heard if c.get("invalidated") else c.get("i", c.get("start", heard))
        buffered = [k for _, k, _ in future] or [heard]
        if buffered[-1] != active or (future and c.get("decode_start") == c["pcm"] and not c["dead"]):
            buffered.append(active)
        mapped = []
        j = start
        for k in buffered:
            if j < 0 or j >= len(ids) or not 0 <= k < len(old) or ids[j] != old[k]:
                break
            mapped.append(j)
            j = 0 if rep and j + 1 == len(ids) else j + 1
        goto = c.get("goto")
        invalid = (c.get("invalidated") or len(mapped) != len(buffered) or (goto is not None and new_i(goto) < 0)
                   or (c.get("feed_end") == "queue exhausted" and j < len(ids)))
        _s2.update(ids=ids, rep=rep, idx=start if start >= 0 else idx, at=at if start >= 0 else 0.0)
        if invalid:
            _s2["fresh"] = True
            c.update(invalidated=True, reason="queue edited", tl=[], goto=None, want=None)
            _s2_kill(c)
            return {"ok": True, "n": len(ids), "reconnect": True, "index": _s2["idx"], "pos": _s2["at"]}

        past = c["tl"][:len(c["tl"]) - len(future)]
        c["tl"] = [(s, new_i(k), off) for s, k, off in past] + [
            (s, k, off) for (s, _, off), k in zip(future, mapped)]
        if "i" in c:
            c["i"] = mapped[-1]
        elif "start" in c:
            c["start"] = mapped[-1]
        if goto is not None:
            c["goto"] = new_i(goto)
        if c.get("want"):
            k, ts = c["want"]
            k = new_i(k)
            c["want"] = (k, ts) if k >= 0 else None
        return {"ok": True, "n": len(ids)}
    _s2.update(ids=ids, rep=rep, idx=idx, at=at, fresh=True)
    return {"ok": True, "n": len(ids)}


@mobile_router.get("/api/l/s2/queue")
def l_s2_queue_get(request: Request):
    """The queue the server has (when the page opens again): song rows in order."""
    remote_security._remote_ok(request)
    ids = _s2["ids"]
    i, _ = _s2_heard(_s2["conn"])
    rows = {r["id"]: r for r in player_state.q(f"SELECT {library.L_COLS} FROM tracks WHERE id IN ({','.join('?' * len(ids))})", ids)} if ids else {}
    return {"queue": [rows.get(x) or {"id": x, "title": "?", "artist": "", "duration": 0} for x in ids], "index": i}


@mobile_router.get("/api/l/stream2")
async def l_stream2(request: Request, i: int | None = None, at: float = 0.0, skip: int | None = None, t: float | None = None,
                    kbps: int = 192):
    """The queue as one MP3 stream (no Content-Length, no seeking). A new connection replaces the old one.
    i/at (/listen): start at that song and second of the queue already sent. skip (/listen, phone locked):
    relative to the song the phone hears NOW: 1 = next, -1 = previous (or its start), 0 = this song at `at`."""
    remote_security._remote_ok(request)
    if kbps not in (96, 192):
        raise HTTPException(400)
    if not math.isfinite(at) or (t is not None and not math.isfinite(t)):
        raise HTTPException(400)
    if _s2.get("starting", 0) >= 2:
        raise HTTPException(429)
    tok = request.query_params.get("c")
    if tok is not None and len(tok) > 128:
        raise HTTPException(400)
    player_state._log(f"phone stream: stream open i={i} skip={skip} at={at}")
    n = len(_s2["ids"])
    old = _s2["conn"]
    same_token = tok is not None and tok == _s2.get("tok")
    if not n:
        player_state._log("phone stream: stream end reason=empty queue")
        raise HTTPException(404, "empty queue")
    if not same_token and skip is not None:
        h, hp = _s2_heard(old, t)
        j = h + 1 if skip > 0 else (h if hp > 5 else h - 1) if skip < 0 else h
        if j >= n and _s2.get("rep"):
            j = 0
        resume_at = hp if old and old.get("invalidated") else max(0.0, at)
        _s2.update(idx=max(0, min(j, n - 1)), at=resume_at if skip == 0 else 0.0, fresh=True)
    elif not same_token and i is not None:
        _s2.update(idx=max(0, min(i, n - 1)), at=max(0.0, at), fresh=True)
    if old and not _s2["fresh"] and not old["dead"]:
        _s2["idx"], _s2["at"] = _s2_heard(old)
    if old and not old["dead"]:
        old["reason"] = "replaced"
        _s2_kill(old)
    opening = _s2.get("serial", 0) + 1
    c = {"bytes_per_second": kbps * 125, "enc": None, "dec": None, "start": _s2["idx"], "at": _s2["at"], "goto": None, "dead": False,
         "tl": [], "pcm": 0, "sent": 0, "t0": time.monotonic(), "pt": None, "id": opening, "tok": tok}
    _s2.update(conn=c, fresh=False, tok=tok, opening=opening, serial=opening,
               starting=_s2.get("starting", 0) + 1)
    try:
        enc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-nostdin", "-v", "error", "-f", "s16le", "-ar", "44100", "-ac", "2", "-i", "-",
            "-c:a", "libmp3lame", "-b:a", f"{kbps}k", "-f", "mp3", "-write_xing", "0", "-id3v2_version", "0", "-",
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except (Exception, asyncio.CancelledError) as exc:
        _s2_kill(c)
        if _s2["opening"] == opening:
            _s2["opening"] = None
        player_state._log(f"phone stream: stream end reason=encoder startup {type(exc).__name__}")
        raise
    finally:
        _s2["starting"] -= 1
    c.update(enc=enc, t0=time.monotonic())
    if _s2["opening"] != opening:
        _s2_kill(c)
        await enc.communicate()
        player_state._log("phone stream: stream end reason=superseded while opening")
        raise HTTPException(409)
    _s2.update(conn=c, opening=None)

    reason = "client disconnected"
    closed = False

    async def reap():
        await enc.stdout.read()
        await enc.wait()

    def close():
        nonlocal closed
        if closed:
            return
        closed = True
        if _s2["conn"] is c and not _s2["fresh"]:
            _s2["idx"], _s2["at"] = _s2_heard(c)
        _s2_kill(c)
        _spawn(reap())
        player_state._log(f"phone stream: stream end reason={c.get('reason', reason)}")

    async def body():
        nonlocal reason
        if not c["dead"]:
            _spawn(_s2_feed(c))
        try:
            while not c["dead"]:
                b = await enc.stdout.read(16384)
                if not b:
                    rc = await enc.wait()
                    reason = f"encoder exit {rc}" if rc else c.get("feed_end", "encoder EOF")
                    c["eof"] = not c["dead"] and not rc and reason == "queue exhausted"
                    break
                c["sent"] += len(b)
                yield b
                while not c["dead"]:
                    ahead = c["sent"] / c["bytes_per_second"] - (time.monotonic() - c["t0"]) - S2_LEAD
                    if ahead <= 0:
                        break
                    await asyncio.sleep(min(ahead, 1.0))
        except Exception as exc:
            reason = type(exc).__name__
            raise
        finally:
            close()

    return _S2Response(body(), close, media_type="audio/mpeg",
                       headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no", "icy-name": "AudioForge"})


@mobile_router.get("/api/l/s2/state")
async def _l_s2_state(request: Request, t: float | None = None):
    return l_s2_state(request, t)


def l_s2_state(request: Request, t: float | None = None):
    """What sounds now: index, second, pause, track. t = the page's audio.currentTime (more exact than the clock)."""
    remote_security._remote_ok(request)
    c = _s2["conn"]
    tl = []
    i, pos = _s2_heard(c, t, timeline=tl)
    ids = _s2["ids"]
    tr_ = None
    if 0 <= i < len(ids):
        r = player_state.q("SELECT * FROM tracks WHERE id=?", (ids[i],))
        tr_ = r[0] if r else None
    live = bool(c and not c["dead"])
    if tr_ and live:
        playing = not c["pt"]
        if _s2["np"] != (tr_["id"], playing):
            _s2["np"] = (tr_["id"], playing)
            scrobbling.webplay.update(id=tr_["id"], track=tr_, playing=playing, pos=pos, duration=tr_.get("duration") or 0, ts=time.time())
            playback.discord.poke()
    return {"index": i, "pos": round(pos, 1), "n": len(ids), "live": live, "tl": tl, "conn": c["id"] if c else None,
            "track": {k: tr_.get(k) for k in library.L_COLS.split(",")} if tr_ else None,
            "tok": c.get("tok") if c else None, "eof": bool(c and c.get("eof") and not c.get("invalidated")),
            "paused": bool(c and c["pt"]), "buffered": round(c["pcm"] / S2_PCM, 1) if c else 0}


@mobile_router.post("/api/l/s2/cmd")
async def _l_s2_cmd(request: Request, body: dict):
    return l_s2_cmd(request, body)


def l_s2_cmd(request: Request, body: dict):
    """{cmd: next|prev|jump|pause|play, index?, t?, reload?}. reload=1: the page reconnects at once (foreground);
    reload=0 (lock screen): the running stream jumps to the song, heard after the ~8-10 s buffer."""
    remote_security._remote_ok(request)
    c, cmd, t = _s2["conn"], body.get("cmd"), body.get("t")
    i, pos = _s2_heard(c, t)
    if cmd not in ("play", "pause"):
        player_state._log(f"phone stream: cmd {cmd} reload={body.get('reload')} heard={i} live={bool(c and not c['dead'])}")
    if cmd == "pause":
        if c and not c["pt"]:
            last = float(t) if t is not None and math.isfinite(float(t)) else _s2_position(c)
            c["pt"] = time.monotonic()
            c.update(last_t=last, last_t_at=c["pt"], advancing=False)
        return {"ok": True, "index": i, "pos": round(pos, 1)}
    if cmd == "play":
        if c and c["pt"]:
            c.update(pt=None, advancing=False)
        return {"ok": True}
    n = len(_s2["ids"])
    w = c.get("want") if c else None
    if w and w[0] != i and time.monotonic() - w[1] < 20:
        i, pos = w[0], 0.0
    if cmd == "next":
        j = i + 1
    elif cmd == "prev":
        j = i if pos > 5 else i - 1
    elif cmd == "jump":
        j = int(body.get("index") or 0)
    else:
        raise HTTPException(400)
    j = max(0, min(j, n - 1)) if n else 0
    _s2.update(idx=j, at=0.0, fresh=True)
    if c and not c["dead"] and not body.get("reload"):
        _s2["fresh"] = False
        c["goto"], c["want"] = j, (j, time.monotonic())
        d = c.get("dec")
        if d and d.returncode is None:
            try:
                d.kill()
            except ProcessLookupError:
                pass
    return {"ok": True, "index": j}
