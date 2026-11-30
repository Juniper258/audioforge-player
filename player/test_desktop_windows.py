import importlib.util
import os
from pathlib import Path

import pytest

import desktop_windows

SHIM = Path(__file__).resolve().parent.parent / "packaging" / "windows" / "shims" / "mojimoji.py"


def test_headless_with_running_server_does_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(desktop_windows, "up", lambda path="api/state": True)
    assert desktop_windows.main(tmp_path / "app", ["--headless"], "") == 0


def test_runtime_tools_are_added_to_path(monkeypatch, tmp_path):
    tools = tmp_path / "runtime" / "bin"
    tools.mkdir(parents=True)
    monkeypatch.setattr(desktop_windows, "up", lambda path="api/state": True)
    monkeypatch.setenv("PATH", "/usr/bin")
    desktop_windows.main(tmp_path / "app", ["--headless"], "")
    assert os.environ["PATH"].startswith(str(tools))


def test_mojimoji_shim_matches_the_native_module():
    real = pytest.importorskip("mojimoji")
    spec = importlib.util.spec_from_file_location("mojimoji_shim", SHIM)
    shim = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(shim)
    for text in ("ｱｲｳｴｵ ﾊﾟﾋﾟﾌﾟ ＡＢＣ１２３ ｶﾞ", "ABC 123 カタカナ ひらがな", "ＡＢＣ　１２３、。！？～"):
        for name in ("zen_to_han", "han_to_zen"):
            for options in ({}, {"kana": False}, {"digit": False, "ascii": False}):
                assert getattr(shim, name)(text, **options) == getattr(real, name)(text, **options)


def test_port_follows_environment(monkeypatch):
    monkeypatch.setenv("AF_PLAYER_PORT", "47999")
    assert desktop_windows.configured_port() == 47999
    monkeypatch.setenv("AF_PLAYER_PORT", "nope")
    assert desktop_windows.configured_port() == 47661
    monkeypatch.delenv("AF_PLAYER_PORT")
    assert desktop_windows.configured_port() == 47661


def test_webview2_detection_reads_the_version():
    assert desktop_windows.webview2_installed(lambda key: "126.0.1")
    assert not desktop_windows.webview2_installed(lambda key: "0.0.0.0")
    assert not desktop_windows.webview2_installed(lambda key: None)


def test_window_falls_back_to_the_browser_without_webview2(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(desktop_windows, "start_server", lambda root, trial: "proc")
    monkeypatch.setattr(desktop_windows, "webview2_installed", lambda reader=None: False)
    monkeypatch.setattr(desktop_windows, "run_browser", lambda proc, trial: calls.append(proc) or 0)
    assert desktop_windows.run_window(tmp_path, "") == 0
    assert calls == ["proc"]


def test_selfcheck_reports_missing_tools(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(desktop_windows.shutil, "which", lambda name: None)
    assert desktop_windows.selfcheck(tmp_path / "app") == 1
    out = capsys.readouterr().out
    assert "mpv" in out and "ffmpeg" in out


def test_server_failure_message_includes_logs(tmp_path):
    boot = tmp_path / "boot.log"
    boot.write_text("Traceback\nModuleNotFoundError: No module named 'store'\n")
    text = desktop_windows.server_failure(boot, tmp_path / "player.log")
    assert "No module named 'store'" in text
    assert "player.log" in text
