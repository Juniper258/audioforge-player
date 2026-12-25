import json
import os
import re
import shutil
import stat
import sys
import subprocess
import tempfile
import time
from contextlib import contextmanager
import zipfile
from pathlib import Path
from urllib.request import HTTPRedirectHandler, Request, build_opener

import minisign
import store

OWNER = "Juniper258"
REPO = "audioforge-player"
PUBLIC_KEY = "RWTfY0SpM7wYNRUafctDnnY7MwHps3pMOellBc5coiokEotJ4f2tPJJ4"
DAY = 86400
PACKAGE_LIMIT = 512 * 1024 * 1024
SIGNATURE_LIMIT = 4096
PENDING = "pending-update"
JOURNAL = "update-transaction.json"
EXCLUDED = {".git", ".venv", "venv", "analyzer-venv", "downloader"}
ROOT = Path(__file__).resolve().parent.parent


def version(root):
    return (root / "VERSION").read_text(encoding="ascii").strip()


def version_tuple(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}", value):
        raise ValueError("Invalid release version")
    return tuple(map(int, value.split(".")))


def asset_name():
    platform = "windows" if os.name == "nt" else "linux"
    return f"audioforge-player-{platform}.zip"


class GitHubRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if (not req.full_url.startswith("https://api.github.com/")
                and newurl.startswith(("https://release-assets.githubusercontent.com/",
                                       "https://objects.githubusercontent.com/"))):
            return super().redirect_request(req, fp, code, msg, headers, newurl)
        return None


def open_url(url):
    return build_opener(GitHubRedirects()).open(Request(url, headers={
        "User-Agent": "AudioForge-Player",
        "Accept": "application/vnd.github+json" if url.startswith("https://api.github.com/") else "*/*",
    }), timeout=10)


def parse_release(payload, installed):
    if not isinstance(payload, dict) or payload.get("draft") or payload.get("prerelease"):
        return None
    tag = payload.get("tag_name")
    if not isinstance(tag, str):
        return None
    target = tag.removeprefix("v")
    try:
        if version_tuple(target) <= version_tuple(installed):
            return None
    except ValueError:
        return None
    base = f"https://github.com/{OWNER}/{REPO}/releases"
    downloads = {}
    assets = payload.get("assets", [])
    if not isinstance(assets, list):
        return None
    for name in (asset_name(), asset_name() + ".minisig"):
        url = f"{base}/download/{tag}/{name}"
        if not any(isinstance(asset, dict) and asset.get("name") == name
                   and asset.get("browser_download_url") == url for asset in assets):
            return None
        downloads[name] = url
    return {"version": target, "changes": f"{base}/tag/{tag}", "downloads": downloads}


@contextmanager
def file_lock(path):
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with path.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def check(cache, installed, now=None, *, allowed=lambda: True):
    if not OWNER or not REPO:
        return None
    try:
        with file_lock(cache / "update-check.lock"):
            return _check(cache, installed, now, allowed)
    except OSError:
        return None


def _check(cache, installed, now, allowed):
    now = time.time() if now is None else now
    record = cache / "update-check.json"
    source = f"{OWNER}/{REPO}"
    windows = os.name == "nt"
    channel = "windows" if windows else None
    try:
        state = store._read(record)
        last = state.get("checked")
        if (state.get("source") == source and state.get("channel") == channel
                and isinstance(last, (int, float)) and now - last < DAY):
            return parse_release(state.get("release"), installed)
        if not allowed():
            return None
        state = {"checked": now, "source": source}
        if channel:
            state["channel"] = channel
        store._write(record, state)
        endpoint = "releases?per_page=20" if windows else "releases/latest"
        with open_url(f"https://api.github.com/repos/{source}/{endpoint}") as response:
            data = response.read(2 * 1024 * 1024 + 1)
        if len(data) > 2 * 1024 * 1024:
            return None
        payload = json.loads(data)
        if windows and isinstance(payload, list):
            candidates = [(release, item) for item in payload
                          if (release := parse_release(item, installed))]
            release, payload = max(candidates, default=(None, None),
                                   key=lambda pair: version_tuple(pair[0]["version"]))
        else:
            release = parse_release(payload, installed)
        if release:
            state["release"] = {"tag_name": payload["tag_name"], "assets": [
                {"name": name, "browser_download_url": url} for name, url in release["downloads"].items()
            ]}
            store._write(record, state)
        return release
    except (OSError, ValueError):
        return None


def verify(archive, signature):
    return bool(PUBLIC_KEY) and minisign.verify_file(PUBLIC_KEY, archive, signature)


def eligible(root):
    settings = store.read_settings(store.data_dir(), {})
    folders = [*(settings.get("folders") or []), settings.get("current"), settings.get("lyrics_dir")]
    folders.extend(source.get("path") for source in settings.get("lyrics_sources") or []
                   if isinstance(source, dict))
    overrides = ("AF_ANALYSIS_DB", "AF_LIBRARY_DB", "AF_ANALYSIS_PID", "AF_ANALYSIS_LOG",
                 "AF_TAG_BACKUP", "AF_MODELS", "AF_SETTINGS_DIR", "AF_ANALYZER_PYTHON", "AF_DOWNLOADER_DIR")
    folders.extend(os.getenv(key) for key in overrides)
    protected = [store.data_dir(), store.cache_dir(), Path.home(), Path(sys.executable),
                 *(Path(path).expanduser() for path in folders if isinstance(path, str) and path)]
    return (root == root.resolve() and (root / "VERSION").is_file()
            and not any((root / name).exists() for name in EXCLUDED)
            and not any(path.absolute().is_relative_to(root) or path.resolve().is_relative_to(root)
                        for path in protected))


def download(url, target, limit, allowed):
    if not allowed():
        raise ValueError("Update download cancelled")
    deadline = time.monotonic() + 300
    with open_url(url) as source, target.open("xb") as output:
        while chunk := source.read(1024 * 1024):
            limit -= len(chunk)
            if limit < 0 or time.monotonic() > deadline:
                raise ValueError("Release asset exceeds download limits")
            output.write(chunk)


def archive_version(archive):
    with zipfile.ZipFile(archive) as bundle:
        info = bundle.getinfo("VERSION")
        if info.file_size > 64:
            raise ValueError("Invalid package version")
        return bundle.read(info).decode("ascii").strip()


def stage(cache, root, release, *, allowed=lambda: True):
    if not release or not PUBLIC_KEY or not eligible(root) or not allowed():
        return False
    pending = cache / PENDING
    try:
        cache.mkdir(parents=True, exist_ok=True)
        if version_tuple(release["version"]) <= version_tuple(version(root)):
            return False
        if pending.is_dir():
            if verify(pending / "package.zip", pending / "package.minisig"):
                return archive_version(pending / "package.zip") == release["version"]
            shutil.rmtree(pending)
        with tempfile.TemporaryDirectory(prefix="update-download-", dir=cache) as temp:
            staging = Path(temp) / PENDING
            staging.mkdir(mode=0o700)
            archive = staging / "package.zip"
            signature = staging / "package.minisig"
            urls = release["downloads"]
            download(urls[asset_name() + ".minisig"], signature, SIGNATURE_LIMIT, allowed)
            download(urls[asset_name()], archive, PACKAGE_LIMIT, allowed)
            if (not allowed() or not verify(archive, signature)
                    or archive_version(archive) != release["version"]):
                return False
            staging.rename(pending)
        return True
    except (OSError, ValueError, KeyError, zipfile.BadZipFile):
        return False


def windows_reserved(part):
    name = part.split(".", 1)[0].rstrip().upper()
    return name in {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} or bool(re.fullmatch(r"(COM|LPT)[1-9¹²³]", name))


def extract(archive, destination):
    with zipfile.ZipFile(archive) as bundle:
        entries = bundle.infolist()
        if (len(entries) > 20000 or sum(entry.file_size for entry in entries) > 2 * PACKAGE_LIMIT
                or not {"VERSION", "player-app", "player/server.py"} <= set(bundle.namelist())):
            raise ValueError("Invalid update package")
        seen = set()
        for entry in entries:
            name = entry.filename.rstrip("/")
            parts = name.split("/")
            if any(part in {"", ".", ".."} or part.endswith((" ", ".")) or windows_reserved(part)
                   or re.search(r'[\\:<>|?*"\x00-\x1f]', part) for part in parts):
                raise ValueError("Unsafe update path")
            mode = entry.external_attr >> 16
            if stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR) or name.casefold() in seen:
                raise ValueError("Unsafe update entry")
            if parts[0].casefold() in EXCLUDED:
                raise ValueError("Unexpected update entry")
            seen.add(name.casefold())
            path = destination.joinpath(*parts)
            if entry.is_dir():
                path.mkdir(parents=True, exist_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(entry) as source, path.open("xb") as output:
                    shutil.copyfileobj(source, output)
                path.chmod(0o755 if mode & 0o111 or name == "player-app" else 0o644)


def previous(root):
    return root.with_name(root.name + ".previous")


def apply_pending(cache, root, start):
    pending = cache / PENDING
    journal = cache / JOURNAL
    backup = previous(root)
    state = store._read(journal)
    if state.get("root") == str(root):
        if backup.is_dir():
            if state.get("confirmed"):
                shutil.rmtree(backup)
            else:
                if root.exists():
                    shutil.rmtree(root)
                backup.rename(root)
        journal.unlink(missing_ok=True)
    if backup.exists():
        return start()
    try:
        if pending.is_dir() and eligible(root):
            archive = pending / "package.zip"
            if (verify(archive, pending / "package.minisig")
                    and version_tuple(archive_version(archive)) > version_tuple(version(root))):
                with tempfile.TemporaryDirectory(prefix=f".{root.name}-update-", dir=root.parent) as temp:
                    candidate = Path(temp) / "app"
                    extract(archive, candidate)
                    store._write(journal, {"root": str(root), "confirmed": False})
                    root.rename(backup)
                    try:
                        candidate.rename(root)
                    except OSError:
                        backup.rename(root)
                        raise
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, RuntimeError) as error:
        print(f"Update preparation failed: {error}", flush=True)
    finally:
        try:
            if pending.is_dir():
                shutil.rmtree(pending)
        except OSError as error:
            print(f"Pending update cleanup deferred: {error}", flush=True)
    if backup.exists():
        try:
            started = start()
        except (OSError, subprocess.SubprocessError) as error:
            print(f"Updated player did not start: {error}", flush=True)
            started = False
        if started:
            store._write(journal, {"root": str(root), "confirmed": True})
            shutil.rmtree(backup)
            journal.unlink()
            return True
        shutil.rmtree(root)
        backup.rename(root)
    journal.unlink(missing_ok=True)
    return start()
