"""Local add-on installation history. Never contact the download host at startup."""
import json
import threading
from datetime import datetime, timezone
from pathlib import Path

import player_state
from update_engine import version_tuple

VERSION = Path(__file__).with_name("DOWNLOADER_VERSION").read_text().strip()
DRIVE_URL = "https://drive.google.com/drive/folders/1kQFOLvi0XUtJep4fuUVIV-374Hik-Q_E?usp=sharing"
_lock = threading.Lock()


def _load(data):
    try:
        record = json.loads((data / "downloader-notices.json").read_text())
        if isinstance(record, dict):
            return record
    except (OSError, ValueError):
        pass
    return {}


def _write(data, record):
    player_state._atomic_write(data / "downloader-notices.json", json.dumps(record).encode())


def status(data, directory, *, first_run):
    """Compare the installed add-on with the add-on shipped for this player."""
    installed = None
    if directory:
        try:
            installed = version_tuple((directory / "VERSION").read_text().strip())
        except (OSError, ValueError):
            pass  # Older add-ons shipped without a version file.
    with _lock:
        record = _load(data)
        before = record.copy()
        if "first_seen" not in record:
            record.update(first_seen=datetime.now(timezone.utc).isoformat(), new=first_run)
        if directory and "first_install" not in record:
            record.update(first_install=datetime.now(timezone.utc).isoformat(), new=True)
        if before != record:
            _write(data, record)
        outdated = installed is None or installed < version_tuple(VERSION)
        return {"version": VERSION, "url": DRIVE_URL, "new": bool(record.get("new")),
                "notify": outdated and record.get("dismissed") != VERSION,
                "outdated": outdated}


def dismiss(data, item):
    with _lock:
        record = _load(data)
        if item == "notice":
            record["dismissed"] = VERSION
        elif item == "badge":
            record["new"] = False
        else:
            raise ValueError("Unknown notice")
        _write(data, record)
