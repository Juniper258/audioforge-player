import json
import os
import tempfile
import threading
import time
from contextlib import nullcontext
from pathlib import Path

SECRET_KEYS = ("deepl_key", "remote_token", "lastfm_key", "lastfm_secret", "lastfm_session", "lastfm_user", "lastfm_token",
               "listenbrainz_token", "discord_client_id")
SECRET_FILES = ("secrets.json", "settings.json")
_lock = threading.Lock()


def _standard_dir(override, xdg, linux_default, windows, windows_default):
    if override and os.environ.get(override):
        return Path(os.environ[override])
    name, default = (windows, windows_default) if os.name == "nt" else (xdg, linux_default)
    base = Path(os.environ.get(name) or "")
    if not base.is_absolute():
        base = Path.home() / default
    return base / "audioforge-player"


def default_data_dir() -> Path:
    return _standard_dir(None, "XDG_DATA_HOME", ".local/share", "APPDATA", "AppData/Roaming")


def data_dir() -> Path:
    return _standard_dir("AF_DATA", "XDG_DATA_HOME", ".local/share", "APPDATA", "AppData/Roaming")


def cache_dir() -> Path:
    path = _standard_dir("AF_CACHE", "XDG_CACHE_HOME", ".cache", "LOCALAPPDATA", "AppData/Local")
    return path / "cache" if os.name == "nt" and not os.environ.get("AF_CACHE") else path


def models_dir(legacy=None):
    override = os.environ.get("AF_MODELS")
    if override:
        return Path(override).expanduser()
    target = data_dir() / "analyzer-models"
    return legacy if legacy and legacy.is_dir() and not target.exists() else target


def trim_cache(directory, pattern, *, limit, max_age, now=None):
    cutoff = (time.time() if now is None else now) - max_age
    entries = []
    for path in directory.glob(pattern):
        try:
            if path.is_file() and not path.is_symlink():
                entries.append((path.stat(), path))
        except OSError:
            continue
    remaining = limit
    for info, path in sorted(entries, key=lambda entry: entry[0].st_mtime, reverse=True):
        try:
            if info.st_mtime < cutoff or info.st_size > remaining:
                path.unlink(missing_ok=True)
            else:
                remaining -= info.st_size
        except OSError:
            continue


def ensure_data_dir(d: Path) -> None:
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name == "nt":
        return  # Windows uses the profile directory's inherited ACL.
    os.chmod(d, 0o700)
    for name in SECRET_FILES:
        if (d / name).exists():
            os.chmod(d / name, 0o600)


def _read(p: Path) -> dict:
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except (OSError, ValueError):
        return {}


def preserve_invalid_json(path, valid):
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return
    try:
        if valid(json.loads(data)):
            return
    except ValueError:
        pass
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f"{path.name}.corrupt-", delete=False) as backup:
        backup.write(data)


def _write(p: Path, obj: dict) -> None:
    preserve_invalid_json(p, lambda value: isinstance(value, dict))
    tmp = p.with_name(f".{p.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=2, ensure_ascii=False)
        os.replace(tmp, p)
    finally:
        tmp.unlink(missing_ok=True)


def read_settings(d: Path, defaults: dict) -> dict:
    with _lock if os.name == "nt" else nullcontext():
        saved = _read(d / "settings.json") | _read(d / "secrets.json")
        if "autodj_on" in defaults and "autocontinue" in saved:
            saved.setdefault("autodj_on", saved.pop("autocontinue"))
        return defaults | saved


def write_settings(d: Path, s: dict) -> None:
    with _lock:
        _write(d / "secrets.json", {k: v for k, v in s.items() if k in SECRET_KEYS})
        _write(d / "settings.json", {k: v for k, v in s.items() if k not in SECRET_KEYS})


def migrate_secrets(d: Path) -> bool:
    plain = _read(d / "settings.json")
    moved = {k: plain.pop(k) for k in SECRET_KEYS if k in plain}
    if not moved:
        return False
    with _lock:
        _write(d / "secrets.json", _read(d / "secrets.json") | moved)
        _write(d / "settings.json", plain)
    return True
