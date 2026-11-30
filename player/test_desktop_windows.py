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
