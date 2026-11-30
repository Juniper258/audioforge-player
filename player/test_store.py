import json
import os
import stat

import store

DEFAULTS = {"folders": [], "volume": 70, "remote_token": "", "lastfm_key": "", "lang": "en"}


def mode(p):
    return stat.S_IMODE(os.stat(p).st_mode)


def test_first_run_creates_private_data_dir(tmp_path):
    d = tmp_path / "share" / "audioforge-player"
    store.ensure_data_dir(d)
    assert d.is_dir() and mode(d) == 0o700


def test_existing_open_dir_is_tightened(tmp_path):
    d = tmp_path / "d"
    d.mkdir(mode=0o755)
    os.chmod(d, 0o755)
    (d / "secrets.json").write_text("{}")
    os.chmod(d / "secrets.json", 0o644)
    store.ensure_data_dir(d)
    assert mode(d) == 0o700 and mode(d / "secrets.json") == 0o600


def test_secrets_are_split_from_settings(tmp_path):
    store.ensure_data_dir(tmp_path)
    store.write_settings(tmp_path, {**DEFAULTS, "remote_token": "TOK", "lastfm_key": "KEY", "volume": 40})
    plain = json.loads((tmp_path / "settings.json").read_text())
    secret = json.loads((tmp_path / "secrets.json").read_text())
    assert "remote_token" not in plain and "lastfm_key" not in plain and plain["volume"] == 40
    assert secret == {"remote_token": "TOK", "lastfm_key": "KEY"}
    assert mode(tmp_path / "secrets.json") == 0o600 and mode(tmp_path / "settings.json") == 0o600
    got = store.read_settings(tmp_path, DEFAULTS)
    assert got["remote_token"] == "TOK" and got["volume"] == 40


def test_legacy_settings_with_secrets_are_migrated(tmp_path):
    store.ensure_data_dir(tmp_path)
    (tmp_path / "settings.json").write_text(json.dumps({"volume": 10, "remote_token": "OLD", "lastfm_key": "K"}))
    assert store.migrate_secrets(tmp_path) is True
    assert "remote_token" not in json.loads((tmp_path / "settings.json").read_text())
    assert store.read_settings(tmp_path, DEFAULTS)["remote_token"] == "OLD"
    assert store.migrate_secrets(tmp_path) is False


def test_read_without_files_gives_defaults(tmp_path):
    assert store.read_settings(tmp_path, DEFAULTS) == DEFAULTS


def test_test_environment_never_touches_the_real_home():
    assert str(store.data_dir()).startswith(os.environ["HOME"])


def test_json_state_is_utf8_and_not_reported_corrupt(tmp_path):
    path = tmp_path / "state.json"
    store._write(path, {"root": "C:\\Users\\María José"})
    store._write(path, {"root": "C:\\Users\\María José", "again": True})
    assert "María José" in path.read_bytes().decode("utf-8")
    assert store._read(path)["again"] is True
    assert [p.name for p in tmp_path.iterdir()] == ["state.json"]
