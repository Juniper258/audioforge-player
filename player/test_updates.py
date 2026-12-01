import io
import json
import subprocess
import zipfile
from urllib.error import URLError

import update_engine as updates
import store

REAL_KEY = updates.PUBLIC_KEY


def package(version):
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w") as archive:
        archive.writestr("VERSION", version)
        archive.writestr("player-app", "launcher")
        archive.writestr("player/server.py", "server")
    return result.getvalue()


def install_root(tmp_path):
    root = tmp_path / "app"
    root.mkdir()
    (root / "VERSION").write_text("1.0.0")
    return root


def release(version):
    basename = updates.asset_name()
    url = f"https://github.com/audio/forge/releases/download/v{version}/"
    return {
        "tag_name": f"v{version}",
        "assets": [{"name": name, "browser_download_url": url + name}
                   for name in (basename, basename + ".minisig")],
    }


def configure(monkeypatch):
    monkeypatch.setattr(updates, "OWNER", "audio")
    monkeypatch.setattr(updates, "REPO", "forge")


def test_no_repo_makes_no_request(tmp_path, monkeypatch):
    monkeypatch.setattr(updates, "OWNER", "")
    monkeypatch.setattr(updates, "REPO", "")
    monkeypatch.setattr(updates, "open_url", lambda *_: (_ for _ in ()).throw(AssertionError()))
    assert updates.check(tmp_path, "1.0.0") is None
    assert not list(tmp_path.iterdir())


def test_lower_and_equal_versions_are_rejected(tmp_path, monkeypatch):
    configure(monkeypatch)
    for installed in ("1.0.0", "1.2.0"):
        monkeypatch.setattr(updates, "open_url", lambda *_: io.BytesIO(json.dumps(release("1.0.0")).encode()))
        assert updates.check(tmp_path / installed, installed) is None


def test_no_network_is_quiet_and_daily_limit_survives_failure(tmp_path, monkeypatch):
    configure(monkeypatch)
    calls = []

    def offline(url):
        calls.append(url)
        raise URLError("offline")

    monkeypatch.setattr(updates, "open_url", offline)
    assert updates.check(tmp_path, "1.0.0", now=100) is None
    assert updates.check(tmp_path, "1.0.0", now=101) is None
    assert updates.check(tmp_path, "1.0.0", now=86500) is None
    assert calls == ["https://api.github.com/repos/audio/forge/releases/latest"] * 2


def test_invalid_signature_and_placeholder_fail_closed(tmp_path, monkeypatch):
    root = install_root(tmp_path)
    cache = tmp_path / "cache"
    cache.mkdir()
    data = b"invalid"
    monkeypatch.setattr(updates, "open_url", lambda url: io.BytesIO(data if url.endswith(".minisig") else package("1.1.0")))
    configure(monkeypatch)
    published = updates.parse_release(release("1.1.0"), "1.0.0")
    monkeypatch.setattr(updates, "PUBLIC_KEY", "")
    assert not updates.stage(cache, root, published)
    monkeypatch.setattr(updates, "PUBLIC_KEY", REAL_KEY)
    assert not updates.stage(cache, root, published)
    assert not list(cache.iterdir())
    assert updates.version(root) == "1.0.0"


def stage_release(monkeypatch, cache, root, version):
    configure(monkeypatch)
    monkeypatch.setattr(updates, "PUBLIC_KEY", "test")
    monkeypatch.setattr(updates, "verify", lambda archive, signature: signature.read_bytes() == b"signed")
    monkeypatch.setattr(updates, "open_url", lambda url: io.BytesIO(b"signed" if url.endswith(".minisig") else package(version)))
    published = updates.parse_release(release(version), updates.version(root))
    assert updates.stage(cache, root, published)


def test_failed_start_restores_previous_and_preserves_user_data(tmp_path, monkeypatch):
    root = install_root(tmp_path)
    cache = tmp_path / "cache"
    data = tmp_path / "data"
    data.mkdir()
    (data / "library.db").write_bytes(b"music library")
    stage_release(monkeypatch, cache, root, "1.1.0")
    attempts = []

    def start():
        attempts.append(updates.version(root))
        assert updates.previous(root).is_dir() == (len(attempts) == 1)
        return len(attempts) == 2

    assert updates.apply_pending(cache, root, start)
    assert attempts == ["1.1.0", "1.0.0"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["app", "cache", "data"]
    assert not list(cache.iterdir())
    assert (data / "library.db").read_bytes() == b"music library"


def test_three_updates_keep_one_previous_only_until_ready(tmp_path, monkeypatch):
    root = install_root(tmp_path)
    cache = tmp_path / "cache"
    for current, target in (("1.0.0", "1.1.0"), ("1.1.0", "1.2.0"), ("1.2.0", "2.0.0")):
        stage_release(monkeypatch, cache, root, target)

        def start():
            assert updates.version(root) == target
            assert updates.version(updates.previous(root)) == current
            assert sorted(p.name for p in tmp_path.iterdir()) == ["app", "app.previous", "cache"]
            assert [p.name for p in cache.iterdir()] == [updates.JOURNAL]
            return True

        assert updates.apply_pending(cache, root, start)
        assert sorted(p.name for p in tmp_path.iterdir()) == ["app", "cache"]
        assert not list(cache.iterdir())


def test_cache_dirs_and_cleanup(tmp_path, monkeypatch):
    monkeypatch.delenv("AF_DATA", raising=False)
    monkeypatch.delenv("AF_CACHE", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    assert store.data_dir() == tmp_path / "data/audioforge-player"
    cache = store.cache_dir()
    assert cache == tmp_path / "cache/audioforge-player"
    cache.mkdir(parents=True)
    for name in ("old.jpg", "new.jpg", "newer.jpg"):
        (cache / name).write_bytes(b"123")
    for name, timestamp in (("old.jpg", 100), ("new.jpg", 199), ("newer.jpg", 200)):
        updates.os.utime(cache / name, (timestamp, timestamp))
    store.trim_cache(cache, "*.jpg", limit=5, max_age=50, now=200)
    assert [p.name for p in cache.iterdir()] == ["newer.jpg"]


def test_interrupted_swap_rolls_back_before_starting(tmp_path, monkeypatch):
    root = install_root(tmp_path)
    cache = tmp_path / "cache"
    cache.mkdir()
    journal = cache / "update-transaction.json"
    store._write(journal, {"root": str(root), "confirmed": False})
    root.rename(updates.previous(root))
    install_root(tmp_path)
    (root / "VERSION").write_text("1.1.0")
    assert updates.apply_pending(cache, root, lambda: updates.version(root) == "1.0.0")
    assert not updates.previous(root).exists()
    assert not list(cache.iterdir())


def test_archive_cannot_escape_destination(tmp_path):
    import pytest
    archive = tmp_path / "release.zip"
    archive.write_bytes(package("1.1.0"))
    with zipfile.ZipFile(archive, "a") as bundle:
        bundle.writestr("../escaped", "data")
    with pytest.raises(ValueError, match="Unsafe update path"):
        updates.extract(archive, tmp_path / "candidate")
    assert not (tmp_path / "escaped").exists()


def test_pending_signature_is_rechecked_before_swap(tmp_path, monkeypatch):
    root = install_root(tmp_path)
    cache = tmp_path / "cache"
    stage_release(monkeypatch, cache, root, "1.1.0")
    (cache / updates.PENDING / "package.minisig").write_bytes(b"invalid")
    assert updates.apply_pending(cache, root, lambda: updates.version(root) == "1.0.0")
    assert not updates.previous(root).exists()
    assert not list(cache.iterdir())


def test_custom_cover_survives_cover_cache_eviction(tmp_path, monkeypatch):
    import covers
    from PIL import Image

    images = tmp_path / "cache"
    images.mkdir()
    monkeypatch.setattr(covers.player_state, "COVERS", images)
    monkeypatch.setattr(covers.player_state, "DATA", tmp_path / "data")
    buffer = io.BytesIO()
    Image.new("RGB", (16, 16)).save(buffer, "PNG")
    key = covers._save_cover(buffer.getvalue(), custom=True)
    store.trim_cache(images, "*.jpg", limit=0, max_age=0)
    assert (tmp_path / "data/custom-covers" / f"{key}.jpg").is_file()


def test_opt_out_cancels_remaining_asset_requests(tmp_path, monkeypatch):
    root = install_root(tmp_path)
    cache = tmp_path / "cache"
    configure(monkeypatch)
    monkeypatch.setattr(updates, "PUBLIC_KEY", "test")
    calls = []

    def open_asset(url):
        calls.append(url)
        return io.BytesIO(b"signed")

    monkeypatch.setattr(updates, "open_url", open_asset)
    published = updates.parse_release(release("1.1.0"), "1.0.0")
    assert not updates.stage(cache, root, published, allowed=lambda: not calls)
    assert calls == [published["downloads"][updates.asset_name() + ".minisig"]]
    assert not list(cache.iterdir())


def test_installation_excludes_nested_music_and_app_data(tmp_path, monkeypatch):
    root = install_root(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("AF_DATA", str(data))
    store._write(data / "settings.json", {"folders": [str(root / "music")]})
    assert not updates.eligible(root)
    store._write(data / "settings.json", {})
    assert updates.eligible(root)
    monkeypatch.setenv("AF_CACHE", str(root / "cache"))
    assert not updates.eligible(root)


def test_log_rotation_keeps_one_backup(tmp_path):
    from runtime_logs import log_handler, write_log

    path = tmp_path / "logs/player.log"
    for count in range(10):
        write_log(path, f"example entry {count}", limit=48)
    log_handler(path, 48).close()
    assert "example entry 9" in path.read_text()
    assert sorted(file.name for file in path.parent.iterdir()) == ["player.log", "player.log.1"]


def test_launcher_restarts_previous_process_after_candidate_exits(tmp_path, monkeypatch):
    import os
    import sys
    from pathlib import Path

    root = install_root(tmp_path)
    cache = tmp_path / "cache"
    (root / "player-app").write_text(
        'import os\nfrom pathlib import Path\n(Path(os.environ["AF_UPDATE_TRIAL"]) / "ready").touch()\n'
    )
    stage_release(monkeypatch, cache, root, "1.1.0")
    result = subprocess.run(
        [sys.executable, "-B", "-c",
         "import sys; from pathlib import Path; import update_engine, update_launcher; "
         "update_engine.verify = lambda archive, signature: signature.read_bytes() == b'signed'; "
         "sys.exit(update_launcher.handoff(Path(sys.argv[1]), [], 0))", str(root)],
        cwd=Path(__file__).resolve().parent, env=os.environ | {"AF_CACHE": str(cache)},
        capture_output=True, text=True, timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert updates.version(root) == "1.0.0"
    assert not updates.previous(root).exists()
    assert sorted(file.name for file in cache.iterdir()) == ["update-launch.lock"]


def test_placeholder_key_only_announces_and_never_flags_error(tmp_path, monkeypatch):
    import updates as service
    root = install_root(tmp_path)
    configure(monkeypatch)
    monkeypatch.setattr(updates, "PUBLIC_KEY", "")
    monkeypatch.setattr(updates, "ROOT", root)
    monkeypatch.setattr(service.player_state, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(service, "_mode", lambda: "auto")
    monkeypatch.setattr(updates, "open_url", lambda *_: io.BytesIO(json.dumps(release("1.1.0")).encode()))
    monkeypatch.setattr(updates, "eligible", lambda _: True)
    service._release = None
    service._error = False
    service._work(True)
    status = service._status()
    assert status["available"]["version"] == "1.1.0"
    assert not status["error"] and not status["installable"]


def test_installed_update_compares_running_version_numerically(tmp_path, monkeypatch):
    import updates as service

    monkeypatch.setattr(service, "RUNNING_VERSION", "1.9.0")
    monkeypatch.setattr(updates, "ROOT", tmp_path)
    version_file = tmp_path / "VERSION"
    assert service.installed_update() is None
    for version, expected in (("1.9.0", None), ("1.8.9", None), ("1.10.0", "1.10.0"), ("broken", None)):
        version_file.write_text(version, encoding="ascii")
        assert service.installed_update() == expected
