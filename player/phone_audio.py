import asyncio
import os
import stat
import subprocess
import tempfile
import threading
import time
from collections import Counter, OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

import disk_runtime
import library
import platform_compat
import player_state
import remote_security
from applications import remote_app


mobile_router = APIRouter(dependency_overrides_provider=remote_app)


PHONE_CACHE = player_state.CACHE / "phone"


PHONE_KEEP = 300


PHONE_MAX_MB = 500


PHONE_MIN_AGE = 1800
PHONE_MAX_AGE = 7 * 86400


_phone_cache_lock = threading.Lock()


_phone_active: Counter[Path] = Counter()


_phone_encoders = ThreadPoolExecutor(max_workers=2, thread_name_prefix="phone-aac")


PHONE_ENCODE_TIMEOUT = 60


_phone_jobs: dict[Path, Future] = {}


_phone_jobs_lock = threading.Lock()


MAX_QUEUE = 20000


PHONE_KBPS = {1: 192, 2: 256, 3: 96, 4: 128}


PHONE_MIME = {".flac": "audio/flac", ".mp3": "audio/mpeg", ".m4a": "audio/mp4",
              ".opus": "audio/ogg", ".ogg": "audio/ogg", ".wav": "audio/wav", ".aac": "audio/aac"}


def _phone_path(tid: int, src: Path, kbps: int) -> Path:
    info, _ = _source_info(tid, src)
    return PHONE_CACHE / f"{tid}_{info.st_mtime_ns}_{info.st_size}_{kbps}.m4a"


def _phone_cached(path: Path) -> bool:
    with _phone_cache_lock:
        try:
            info = path.stat()
        except OSError:
            return False
        if not info.st_size:
            return False
        try:
            os.utime(path, ns=(time.time_ns(), info.st_mtime_ns))
        except OSError:
            pass
        return True


def _phone_evict(keep=None):
    entries = []
    for path in PHONE_CACHE.glob("*.m4a"):
        if path.name.endswith(".tmp.m4a"):
            continue
        try:
            entries.append((path.stat(), path))
        except OSError:
            continue
    entries.sort(key=lambda entry: entry[0].st_atime, reverse=True)
    now = time.time()
    cutoff = now - PHONE_MAX_AGE
    total = 0
    for i, (info, path) in enumerate(entries):
        total += info.st_size
        recent = info.st_atime >= now - PHONE_MIN_AGE
        within_limits = total <= PHONE_MAX_MB * 1_048_576 and (i < PHONE_KEEP or recent)
        if path == keep or (within_limits and info.st_atime >= cutoff):
            continue
        with _phone_cache_lock:
            try:
                if not _phone_active[path] and path.stat().st_atime == info.st_atime:
                    path.unlink()
            except OSError:
                pass


def _phone_copy(tid: int, src: Path, out: Path, kbps: int) -> Path:
    tmp = None
    try:
        PHONE_CACHE.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=PHONE_CACHE, prefix=f"{out.stem}.",
                                         suffix=".tmp.m4a", delete=False) as f:
            tmp = Path(f.name)
        subprocess.run(
            platform_compat.lower_priority(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(src),
             "-map", "0:a:0", "-vn", "-c:a", "aac", "-b:a", f"{kbps}k", "-ac", "2", "-ar", "44100",
             *(["-aac_coder", "fast"] if kbps == 96 else []),
             "-movflags", "+faststart", str(tmp)], 5),
            capture_output=True, check=True, timeout=PHONE_ENCODE_TIMEOUT, **platform_compat.process_flags(True),
        )
        info = tmp.stat()
        if not info.st_size:
            raise OSError("ffmpeg produced an empty audio file")
        if info.st_size > PHONE_MAX_MB * 1_048_576:
            return src
        os.utime(tmp, ns=(time.time_ns(), info.st_mtime_ns))
        os.replace(tmp, out)
    except (OSError, subprocess.SubprocessError) as exc:
        detail = getattr(exc, "stderr", None)
        error = detail.decode(errors="replace")[-300:] if detail else exc
        player_state._log(f"phone audio: AAC encode failed for track {tid}: {error}")
        return src
    finally:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
    _phone_evict(keep=out)
    return out


def _phone_job(tid: int, src: Path, out: Path, kbps: int) -> Future:
    with _phone_jobs_lock:
        job = _phone_jobs.get(out)
        if job is not None and not job.done():
            return job
        if _phone_cached(out):
            job = Future()
            job.set_result(out)
            return job
        if len(_phone_jobs) >= 24:
            raise HTTPException(429)
        job = _phone_jobs[out] = _phone_encoders.submit(_phone_copy, tid, src, out, kbps)

    def finished(done):
        with _phone_jobs_lock:
            if _phone_jobs.get(out) is done:
                del _phone_jobs[out]

    job.add_done_callback(finished)
    return job


class _PhoneFileResponse(FileResponse):
    async def __call__(self, scope, receive, send):
        with _phone_cache_lock:
            _phone_active[self.path] += 1
        try:
            await super().__call__(scope, receive, send)
        finally:
            with _phone_cache_lock:
                _phone_active[self.path] -= 1
                if not _phone_active[self.path]:
                    del _phone_active[self.path]


_audio_io_errors = OrderedDict()


_audio_io_lock = threading.Lock()


def _record_audio_io_error(tid):
    with _audio_io_lock:
        _audio_io_errors.pop(tid, None)
        _audio_io_errors[tid] = time.monotonic()
        if len(_audio_io_errors) > 128:
            _audio_io_errors.popitem(last=False)
    disk_runtime._refresh_disks()


class _MusicFileResponse(FileResponse):
    def __init__(self, path, tid, **kwargs):
        super().__init__(path, **kwargs)
        self.tid = tid

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        except OSError as exc:
            if disk_runtime._is_disk_io_error(exc):
                await run_in_threadpool(_record_audio_io_error, self.tid)
            raise


def _audio_failed(tid):
    with _audio_io_lock:
        last = _audio_io_errors.get(tid)
    if last is not None and time.monotonic() - last < 15:
        return True
    try:
        library._probe_music_file(library._track_file(tid))
    except HTTPException as exc:
        return exc.status_code == 503
    except OSError as exc:
        disk_runtime._refresh_disks()
        return disk_runtime._is_disk_io_error(exc)
    return False


def _source_info(tid: int, src: Path, sniff=False) -> tuple[os.stat_result, bytes]:
    try:
        info = src.stat()
        if not stat.S_ISREG(info.st_mode):
            raise HTTPException(404)
        header = b""
        if sniff:
            with src.open("rb") as stream:
                header = stream.read(128)
        return info, header
    except OSError as exc:
        if disk_runtime._is_disk_io_error(exc):
            _record_audio_io_error(tid)
            raise HTTPException(503, player_state.tr(disk_runtime.DISK_IO_NOTICE)) from exc
        if isinstance(exc, FileNotFoundError):
            library._track_file(tid)
            raise HTTPException(404) from exc
        raise



def _audio_mime(header: bytes, suffix: str) -> str:
    if header.startswith(b"fLaC"):
        return "audio/flac"
    if header.startswith(b"OggS"):
        return "audio/ogg"
    if header[:4] in (b"RIFF", b"RF64", b"RIFX") and header[8:12] == b"WAVE":
        return "audio/wav"
    if header[4:8] == b"ftyp":
        return "audio/mp4"
    if header.startswith(b"\x1a\x45\xdf\xa3") and b"\x42\x82\x84webm" in header:
        return "audio/webm"
    return PHONE_MIME.get(suffix, "application/octet-stream")


@mobile_router.get("/api/l/audio-status/{tid}")
def l_audio_status(request: Request, tid: int):
    remote_security._remote_ok(request)
    return {"paused": _audio_failed(tid)}


@mobile_router.api_route("/api/l/audio/{tid}", methods=["GET", "HEAD"])
async def l_audio(request: Request, tid: int, small: int = 0):
    remote_security._remote_ok(request)
    if small and small not in PHONE_KBPS:
        raise HTTPException(400)
    src = await run_in_threadpool(library._track_file, tid)
    suffix = src.suffix.lower()
    headers = {"Cache-Control": "private, max-age=3600"}
    if not small and suffix in {".flac", ".opus", ".ogg"}:
        headers["Vary"] = "User-Agent"
        agent = request.headers.get("user-agent", "")
        if any(device in agent for device in ("iPhone", "iPad", "iPod")):
            small = 2
    if small:
        kbps = PHONE_KBPS[small]
        out = await run_in_threadpool(_phone_path, tid, src, kbps)
        if not _phone_cached(out):
            out = await asyncio.shield(asyncio.wrap_future(_phone_job(tid, src, out, kbps)))
        if out != src:
            return _PhoneFileResponse(out, media_type="audio/mp4", headers=headers)
        headers["Cache-Control"] = "private, no-store"
    info, header = await run_in_threadpool(_source_info, tid, src, sniff=True)
    return _MusicFileResponse(src, tid, stat_result=info, media_type=_audio_mime(header, suffix), headers=headers)


@mobile_router.post("/api/l/prepare/{tid}")
def l_prepare(request: Request, tid: int, small: int = 1):
    """Make the AAC copy of the next song in the background, so it starts at once."""
    remote_security._remote_ok(request)
    if small not in PHONE_KBPS:
        raise HTTPException(400)
    src = library._track_file(tid)
    kbps = PHONE_KBPS[small]
    out = _phone_path(tid, src, kbps)
    if not _phone_cached(out):
        _phone_job(tid, src, out, kbps)
    return {"ok": True}
