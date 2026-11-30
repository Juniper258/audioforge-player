import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

import playback
import store


@pytest.mark.parametrize("name", ["settings.json", "secrets.json"])
def test_save_preserves_corrupted_settings(tmp_path, name):
    broken = b'{"volume":'
    (tmp_path / name).write_bytes(broken)
    store.write_settings(tmp_path, {"volume": 25})
    assert store.read_settings(tmp_path, {})["volume"] == 25
    assert any(p.read_bytes() == broken for p in tmp_path.glob(f"{name}.corrupt-*"))


def test_corrupt_library_does_not_prevent_startup(tmp_path):
    broken = b"damaged database contents"
    library = tmp_path / "library.db"
    library.write_bytes(broken)
    env = os.environ | {"AF_DATA": str(tmp_path), "AF_CACHE": str(tmp_path / "cache")}
    subprocess.run([sys.executable, "-c", "import server"], env=env,
                   cwd=Path(__file__).parent, check=True, timeout=30)
    with sqlite3.connect(library) as db:
        assert db.execute("SELECT count(*) FROM tracks").fetchone() == (0,)
    assert any(p.read_bytes() == broken for p in tmp_path.glob("library.corrupt-*/library.db"))


@pytest.mark.parametrize("data", ['[', '[]', '{"paths":[4],"index":0}', '{"paths":["/missing"],"index":""}'])
def test_invalid_session_is_ignored_and_preserved(tmp_path, monkeypatch, data):
    session = tmp_path / "session.json"
    session.write_text(data)
    monkeypatch.setattr(playback, "SESSION", session)
    playback._restore_session()
    assert session.read_text() == data
    monkeypatch.setattr(playback, "_session_snapshot", lambda: {
        "paths": ["/new.flac"], "index": 0, "pos": 0, "repeat": "off", "ctx": {"shuffle": False},
    })
    playback._save_session(force=True)
    assert any(p.read_text() == data for p in tmp_path.glob("session.json.corrupt-*"))
