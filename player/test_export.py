import json
import os
import sqlite3
import stat
import zipfile

import pytest

import transfer

DEFAULTS = {"folders": [], "current": "", "volume": 70, "remote_token": "", "lastfm_key": ""}


def make_data(root, music, token="TOKEN123"):
    import store
    root.mkdir(parents=True, exist_ok=True)
    store.ensure_data_dir(root)
    store.write_settings(root, DEFAULTS | {"folders": [str(music)], "current": str(music), "volume": 42,
                                            "remote_token": token, "lastfm_key": "LFMKEY"})
    c = sqlite3.connect(root / "library.db")
    c.executescript("CREATE TABLE tracks(id INTEGER PRIMARY KEY, path TEXT, title TEXT);"
                    "CREATE TABLE favorites(path TEXT PRIMARY KEY, ts REAL);"
                    "CREATE TABLE playlists(id INTEGER PRIMARY KEY, name TEXT);"
                    "CREATE TABLE playlist_items(pid INTEGER, path TEXT, pos REAL);")
    c.execute("INSERT INTO tracks VALUES(1, ?, 'Song')", (str(music / "a/Song.flac"),))
    c.execute("INSERT INTO favorites VALUES(?, 1)", (str(music / "a/Song.flac"),))
    c.execute("INSERT INTO playlists VALUES(1, 'Sample Playlist')")
    c.execute("INSERT INTO playlist_items VALUES(1, ?, 1)", (str(music / "a/Song.flac"),))
    c.commit()
    c.close()
    a = sqlite3.connect(root / "analysis.db")
    a.execute("CREATE TABLE feat(path TEXT, bpm REAL)")
    a.execute("INSERT INTO feat VALUES(?, 120)", (str(music / "a/Song.flac"),))
    a.commit()
    a.close()
    (root / "session.json").write_text(json.dumps({"queue": [1]}))
    (music / "a" / "Letras").mkdir(parents=True, exist_ok=True)
    (music / "a" / "Letras" / "Song.lrc").write_text("[00:01.00] hi")


def mode(p):
    return stat.S_IMODE(os.stat(p).st_mode)


def names(z):
    return set(zipfile.ZipFile(z).namelist())


@pytest.fixture
def src(tmp_path):
    music = tmp_path / "music"
    music.mkdir()
    data = tmp_path / "src-data"
    make_data(data, music)
    return tmp_path, music, data


def test_default_export_has_no_secrets_and_is_private(src, tmp_path):
    t, music, data = src
    cfg = t / "cfg"
    cfg.mkdir()
    (cfg / "config.json").write_text(json.dumps({"download_dir": "/x", "spotify_client_id": "CID"}))
    (cfg / "spotify.json").write_text('{"access_token": "SECRETTOKEN"}')
    z = transfer.export_archive(data, t / "out", include_secrets=False, af_config_dir=cfg)
    assert mode(z) == 0o600
    n = names(z)
    assert {"manifest.json", "settings.json", "library.db", "analysis.db", "json/session.json"} <= n
    assert "secrets.json" not in n and "config/spotify.json" not in n
    blob = b"".join(zipfile.ZipFile(z).read(x) for x in n)
    for secret in (b"TOKEN123", b"LFMKEY", b"SECRETTOKEN", b"CID"):
        assert secret not in blob
    assert any(x.startswith("lyrics/0/") for x in n)


def test_export_with_secrets_includes_them(src, tmp_path):
    t, music, data = src
    cfg = t / "cfg"
    cfg.mkdir()
    (cfg / "spotify.json").write_text('{"access_token": "SECRETTOKEN"}')
    z = transfer.export_archive(data, t / "out", include_secrets=True, af_config_dir=cfg)
    assert {"secrets.json", "config/spotify.json"} <= names(z)
    assert b"TOKEN123" in zipfile.ZipFile(z).read("secrets.json")


def test_export_never_overwrites(src):
    t, music, data = src
    z = transfer.export_archive(data, t / "out", include_secrets=False, af_config_dir=t / "none", now=1000)
    first = z.read_bytes()
    z2 = transfer.export_archive(data, t / "out", include_secrets=False, af_config_dir=t / "none", now=1000)
    assert z2 != z and z.read_bytes() == first


def test_round_trip_into_another_home(src):
    t, music, data = src
    z = transfer.export_archive(data, t / "out", include_secrets=True, af_config_dir=t / "none")
    dst = t / "dst-data"
    music2 = t / "music2"
    (music2 / "a").mkdir(parents=True)
    r = transfer.import_archive(z, dst, af_config_dir=t / "cfg2")
    assert r["ok"] and mode(dst) == 0o700
    c = sqlite3.connect(dst / "library.db")
    assert c.execute("SELECT title FROM tracks").fetchone()[0] == "Song"
    assert c.execute("SELECT name FROM playlists").fetchone()[0] == "Sample Playlist"
    assert c.execute("SELECT count(*) FROM favorites").fetchone()[0] == 1
    import store
    s = store.read_settings(dst, DEFAULTS)
    assert s["volume"] == 42 and s["remote_token"] == "TOKEN123"
    assert json.loads((dst / "session.json").read_text()) == {"queue": [1]}
    assert (music2 / "a" / "Letras" / "Song.lrc").exists() is False
    assert (music / "a" / "Letras" / "Song.lrc").exists()


def test_import_remaps_library_root_and_restores_lyrics(src):
    t, music, data = src
    z = transfer.export_archive(data, t / "out", include_secrets=False, af_config_dir=t / "none")
    dst = t / "dst-data"
    new_root = t / "Moved"
    (new_root / "a").mkdir(parents=True)
    r = transfer.import_archive(z, dst, af_config_dir=t / "cfg2", remap=(str(music), str(new_root)))
    assert r["ok"]
    c = sqlite3.connect(dst / "library.db")
    assert c.execute("SELECT path FROM tracks").fetchone()[0] == str(new_root / "a/Song.flac")
    assert c.execute("SELECT path FROM playlist_items").fetchone()[0] == str(new_root / "a/Song.flac")
    a = sqlite3.connect(dst / "analysis.db")
    assert a.execute("SELECT path FROM feat").fetchone()[0] == str(new_root / "a/Song.flac")
    import store
    assert store.read_settings(dst, DEFAULTS)["folders"] == [str(new_root)]
    assert (new_root / "a" / "Letras" / "Song.lrc").read_text() == "[00:01.00] hi"


def test_import_without_secrets_keeps_current_secrets_and_backs_up(src):
    t, music, data = src
    z = transfer.export_archive(data, t / "out", include_secrets=False, af_config_dir=t / "none")
    dst = t / "dst-data"
    make_data(dst, music, token="KEEPME")
    r = transfer.import_archive(z, dst, af_config_dir=t / "cfg2")
    import store
    assert store.read_settings(dst, DEFAULTS)["remote_token"] == "KEEPME"
    assert zipfile.is_zipfile(r["backup"]) and mode(r["backup"]) == 0o600
    assert "secrets.json" in names(r["backup"])


@pytest.mark.parametrize("bad", ["../evil.json", "/abs.json", "json/../../x.json", "unknown/file.txt", "lyrics/0/../../x.lrc",
                                 "config/other.json"])
def test_import_rejects_unexpected_members(src, bad):
    t, music, data = src
    z = transfer.export_archive(data, t / "out", include_secrets=False, af_config_dir=t / "none")
    evil = t / "evil.zip"
    with zipfile.ZipFile(z) as zin, zipfile.ZipFile(evil, "w") as zout:
        for n in zin.namelist():
            zout.writestr(n, zin.read(n))
        zout.writestr(bad, "x")
    dst = t / "dst-data"
    with pytest.raises(transfer.ImportRejected):
        transfer.import_archive(evil, dst, af_config_dir=t / "cfg2")
    assert not (t / "evil.json").exists() and not (dst / "library.db").exists()


def test_import_rejects_wrong_version_not_zip_and_oversize(src, monkeypatch):
    t, music, data = src
    z = transfer.export_archive(data, t / "out", include_secrets=False, af_config_dir=t / "none")
    bad = t / "v2.zip"
    with zipfile.ZipFile(z) as zin, zipfile.ZipFile(bad, "w") as zout:
        for n in zin.namelist():
            zout.writestr(n, json.dumps({**json.loads(zin.read(n)), "format": 99}) if n == "manifest.json" else zin.read(n))
    with pytest.raises(transfer.ImportRejected):
        transfer.import_archive(bad, t / "d1", af_config_dir=t / "c")
    (t / "x.zip").write_text("not a zip")
    with pytest.raises(transfer.ImportRejected):
        transfer.import_archive(t / "x.zip", t / "d2", af_config_dir=t / "c")
    monkeypatch.setattr(transfer, "MAX_TOTAL", 100)
    with pytest.raises(transfer.ImportRejected):
        transfer.import_archive(z, t / "d3", af_config_dir=t / "c")


def test_import_rejects_corrupt_database(src):
    t, music, data = src
    z = transfer.export_archive(data, t / "out", include_secrets=False, af_config_dir=t / "none")
    bad = t / "corrupt.zip"
    with zipfile.ZipFile(z) as zin, zipfile.ZipFile(bad, "w") as zout:
        for n in zin.namelist():
            zout.writestr(n, b"this is not sqlite" * 50 if n == "library.db" else zin.read(n))
    dst = t / "dst-data"
    make_data(dst, music, token="KEEPME")
    before = (dst / "library.db").read_bytes()
    with pytest.raises(transfer.ImportRejected):
        transfer.import_archive(bad, dst, af_config_dir=t / "cfg2")
    assert (dst / "library.db").read_bytes() == before
