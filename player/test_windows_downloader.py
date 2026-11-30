from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient

import downloader_bridge as bridge
import platform_compat
from server import app


@pytest.fixture
def windows(monkeypatch, tmp_path):
    monkeypatch.setattr(platform_compat, "is_windows", lambda: True)
    monkeypatch.setattr(bridge, "DOWNLOADER_AVAILABLE", True)
    monkeypatch.setattr(bridge, "_downloader_dir", tmp_path)
    monkeypatch.setattr(bridge, "_downloader_process", None)
    monkeypatch.setattr(bridge, "_downloader_stopping", False)
    monkeypatch.setattr(bridge, "_downloader_error", "")
    monkeypatch.setattr(bridge, "AF", "http://127.0.0.1:47690")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("AF_DOWNLOADER_AUTOSTART", raising=False)
    runtime = tmp_path / "python.exe"
    runtime.touch()
    monkeypatch.setattr(bridge._sys, "executable", str(tmp_path / "pythonw.exe"))
    return runtime


def test_concurrent_start_is_hidden_and_owned(monkeypatch, windows):
    process = Mock()
    process.poll.return_value = None
    started = []

    def spawn(command, **options):
        assert command[0] == str(windows)
        assert command[-1] == "47690"
        assert options["creationflags"] == platform_compat.NO_WINDOW
        assert options["cwd"] == windows.parent
        assert Path(options["stdout"].name) == bridge._downloader_log()
        assert options["stderr"] == bridge.subprocess.STDOUT
        options["stdout"].write(b"ready\n")
        started.append(command)
        return process

    def status(url, **kwargs):
        assert url == bridge.AF + "/api/status"
        if not started:
            raise httpx.ConnectError("not running")
        return httpx.Response(200)

    monkeypatch.setattr(bridge.subprocess, "Popen", spawn)
    monkeypatch.setattr(bridge.httpx, "get", status)
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert all(pool.map(lambda _: bridge._af_up(), range(8)))
    assert len(started) == 1
    assert bridge._downloader_log().read_text() == "ready\n"
    bridge.stop_downloader()
    process.terminate.assert_called_once()


def test_reuses_running_downloader_without_owning_it(monkeypatch, windows):
    spawn = Mock()
    monkeypatch.setattr(bridge.subprocess, "Popen", spawn)
    monkeypatch.setattr(bridge.httpx, "get", lambda *args, **kwargs: httpx.Response(200))
    assert bridge._af_up()
    bridge.stop_downloader()
    spawn.assert_not_called()


def test_status_failure_includes_log_and_exit_message(monkeypatch, windows):
    process = Mock()
    process.poll.return_value = 1

    def spawn(command, **options):
        options["stdout"].write(b"Traceback\nModuleNotFoundError: missing dependency\n\n")
        return process

    monkeypatch.setattr(bridge.subprocess, "Popen", spawn)
    monkeypatch.setattr(bridge.httpx, "get", lambda *args, **kwargs: httpx.Response(500))
    client = TestClient(app, base_url="http://127.0.0.1:47661")
    response = client.get("/api/af/status")
    assert response.status_code == 503
    assert str(bridge._downloader_log()) in response.json()["detail"]
    assert "ModuleNotFoundError: missing dependency" in response.json()["detail"]
