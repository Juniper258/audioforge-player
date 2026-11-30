import os
import shutil
import subprocess
import time
from threading import Event
from types import SimpleNamespace

import pytest
import uvloop
from fastapi.testclient import TestClient

import library
import phone_audio
import remote_security
import server


@pytest.fixture
def audio_client(monkeypatch, tmp_path):
    source = tmp_path / "track.wav"
    monkeypatch.setattr(library, "_track_file", lambda tid: source)
    monkeypatch.setattr(remote_security, "_remote_ok", lambda request: None)
    monkeypatch.setattr(phone_audio, "PHONE_CACHE", tmp_path / "phone")
    return TestClient(server.remote_app, base_url="http://127.0.0.1:47662", backend_options={"use_uvloop": True}), source


@pytest.mark.parametrize("small", [0, 1])
def test_audio_ranges(audio_client, small):
    client, source = audio_client
    if small:
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            pytest.skip("ffmpeg is required for AAC encoding")
        subprocess.run([ffmpeg, "-loglevel", "error", "-f", "lavfi",
                        "-i", "sine=frequency=440:duration=0.1", str(source)], check=True)
    else:
        source.write_bytes(bytes(range(256)))

    url = f"/api/l/audio/1?small={small}"
    full = client.get(url)
    assert full.status_code == 200
    assert full.headers["content-type"] == ("audio/mp4" if small else "audio/wav")
    assert full.headers["accept-ranges"] == "bytes"
    assert full.headers["cache-control"] == "private, max-age=3600"
    size = len(full.content)
    assert full.headers["content-length"] == str(size)
    if small:
        assert full.content[4:8] == b"ftyp"

    for header, start, end in [("bytes=0-1", 0, 2), ("bytes=3-", 3, size),
                               ("bytes=-7", size - 7, size), ("bytes=-999999", 0, size)]:
        part = client.get(url, headers={"Range": header, "If-Range": full.headers["etag"]})
        assert part.status_code == 206
        assert part.headers["content-range"] == f"bytes {start}-{end - 1}/{size}"
        assert part.headers["content-length"] == str(end - start)
        assert part.headers["etag"] == full.headers["etag"]
        assert part.headers["last-modified"] == full.headers["last-modified"]
        assert part.content == full.content[start:end]

    if small:
        cached = phone_audio._phone_path(1, source, phone_audio.PHONE_KBPS[small])
        old = time.time() - 3600
        os.utime(cached, ns=(int(old * 1e9), cached.stat().st_mtime_ns))
    unsatisfiable = client.get(url, headers={"Range": f"bytes={size}-"})
    assert unsatisfiable.status_code == 416
    assert unsatisfiable.headers["content-range"] == f"bytes */{size}"
    if small:
        assert cached.stat().st_atime > old


def test_phone_eviction_preserves_temporary_and_recent_files(audio_client, monkeypatch):
    cache = phone_audio.PHONE_CACHE
    cache.mkdir()
    old = time.time() - 3600
    stale, temporary, recent = [cache / name for name in ("stale.m4a", "writing.tmp.m4a", "recent.m4a")]
    for path in (stale, temporary, recent):
        path.write_bytes(b"audio")
    for path in (stale, temporary):
        os.utime(path, (old, old))
    monkeypatch.setattr(phone_audio, "PHONE_KEEP", 0)

    phone_audio._phone_evict()

    assert not stale.exists()
    assert temporary.exists()
    assert recent.exists()


def test_phone_eviction_preserves_active_response(audio_client, monkeypatch):
    cache = phone_audio.PHONE_CACHE
    cache.mkdir()
    path = cache / "active.m4a"
    path.write_bytes(b"audio")
    old = time.time() - 3600
    os.utime(path, (old, old))
    monkeypatch.setattr(phone_audio, "PHONE_KEEP", 0)
    response = phone_audio._PhoneFileResponse(path, media_type="audio/mp4")
    body = []

    async def send(message):
        if message["type"] == "http.response.start":
            phone_audio._phone_evict()
            assert path.exists()
        else:
            body.append(message["body"])

    uvloop.run(response({"type": "http", "method": "GET", "headers": []}, None, send))
    assert b"".join(body) == b"audio"
    os.utime(path, (old, old))
    phone_audio._phone_evict()
    assert not path.exists()


@pytest.mark.parametrize("missing_ffmpeg", [True, False])
def test_failed_transcode_serves_original(audio_client, monkeypatch, missing_ffmpeg):
    client, source = audio_client
    source.write_bytes(b"original audio")

    def failed_encode(*args, **kwargs):
        if missing_ffmpeg:
            raise FileNotFoundError("ffmpeg")
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(subprocess, "run", failed_encode)
    response = client.get("/api/l/audio/1?small=1", headers={"Range": "bytes=0-7"})
    assert response.status_code == 206
    assert response.headers["cache-control"] == "private, no-store"
    assert response.content == b"original"
    assert not list(phone_audio.PHONE_CACHE.iterdir())


def test_iphone_uses_cached_aac_without_requesting_an_encode(audio_client, monkeypatch):
    client, source = audio_client
    source = source.with_suffix(".ogg")
    source.write_bytes(b"original audio")
    monkeypatch.setattr(library, "_track_file", lambda tid: source)
    cached = phone_audio._phone_path(1, source, phone_audio.PHONE_KBPS[2])
    cached.parent.mkdir()
    cached.write_bytes(b"cached audio")

    def unexpected_encode(*args):
        pytest.fail("a cached range should bypass the encoder")

    monkeypatch.setattr(phone_audio, "_phone_copy", unexpected_encode)
    url = "/api/l/audio/1"
    headers = {"Range": "bytes=0-5"}
    original = client.get(url, headers=headers)
    iphone = client.get(url, headers={**headers, "User-Agent": "Mozilla/5.0 (iPhone)"})
    assert original.status_code == iphone.status_code == 206
    assert original.headers["content-type"] == "audio/ogg"
    assert iphone.headers["content-type"] == "audio/mp4"
    assert original.headers["vary"] == iphone.headers["vary"] == "User-Agent"
    assert original.content == b"origin"
    assert iphone.content == b"cached"


def test_prepare_and_playback_share_timeout_and_retry(audio_client, monkeypatch):
    client, source = audio_client
    source.write_bytes(b"original audio")
    started, release = Event(), Event()
    calls = []

    def timed_out(args, *, timeout, **kwargs):
        calls.append(timeout)
        started.set()
        assert release.wait(3)
        raise subprocess.TimeoutExpired(args, timeout)

    monkeypatch.setattr(subprocess, "run", timed_out)
    request = SimpleNamespace(headers={})
    assert phone_audio.l_prepare(request, 1) == {"ok": True}
    assert started.wait(3)
    out = phone_audio._phone_path(1, source, phone_audio.PHONE_KBPS[1])
    job = phone_audio._phone_jobs[out]

    original_job = phone_audio._phone_job

    def shared_job(*args):
        current = original_job(*args)
        assert current is job
        release.set()
        return current

    assert phone_audio.l_prepare(request, 1) == {"ok": True}
    with monkeypatch.context() as m:
        m.setattr(phone_audio, "_phone_job", shared_job)
        response = uvloop.run(phone_audio.l_audio(request, 1, 1))
    assert response.path == source
    assert response.headers["cache-control"] == "private, no-store"
    assert calls == [phone_audio.PHONE_ENCODE_TIMEOUT]
    assert not list(phone_audio.PHONE_CACHE.iterdir())
    assert client.get("/api/l/audio/1?small=1").content == b"original audio"
    assert len(calls) == 2
