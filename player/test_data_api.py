import json
import zipfile

import maintenance
import player_state
import server


def paths(app):
    return {getattr(r, "path", "") for r in app.routes}


def test_export_and_import_are_not_on_the_remote_listener():
    assert "/api/data/export" in paths(server.app) and "/api/data/import" in paths(server.app)
    assert not any(p.startswith("/api/data") for p in paths(server.remote_app))


def test_export_endpoint_writes_private_zip_without_secrets(tmp_path, monkeypatch):
    monkeypatch.setattr(maintenance, "EXPORT_DIR", tmp_path)
    player_state.save_settings({"remote_token": "SEKRET", "volume": 11})
    r = maintenance.data_export({"include_secrets": False})
    z = zipfile.ZipFile(r["path"])
    assert "secrets.json" not in z.namelist()
    assert b"SEKRET" not in b"".join(z.read(n) for n in z.namelist())
    r2 = maintenance.data_export({"include_secrets": True})
    assert b"SEKRET" in zipfile.ZipFile(r2["path"]).read("secrets.json")


def test_import_endpoint_rejects_bad_input(tmp_path):
    import pytest
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as e:
        maintenance.data_import({"path": str(tmp_path / "missing.zip")})
    assert e.value.status_code == 400
    bad = tmp_path / "bad.zip"
    bad.write_text("nope")
    with pytest.raises(HTTPException):
        maintenance.data_import({"path": str(bad)})


def test_import_endpoint_restores_settings_and_live_library(tmp_path, monkeypatch):
    monkeypatch.setattr(maintenance, "EXPORT_DIR", tmp_path)
    player_state.save_settings({"volume": 23})
    player_state.db.execute("INSERT INTO playlists(name, created) VALUES('RoundTrip', 1)")
    player_state.db.commit()
    z = maintenance.data_export({"include_secrets": False})["path"]
    player_state.save_settings({"volume": 90})
    player_state.db.execute("DELETE FROM playlists WHERE name='RoundTrip'")
    player_state.db.commit()
    r = maintenance.data_import({"path": z})
    assert r["ok"]
    assert player_state.settings()["volume"] == 23
    assert player_state.db.execute("SELECT count(*) FROM playlists WHERE name='RoundTrip'").fetchone()[0] == 1
    assert json.loads((player_state.DATA / "settings.json").read_text())["volume"] == 23
