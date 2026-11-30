import json
import ntpath
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import music_disks
import store

FORMAT = 1
MAX_TOTAL = 2 * 1024**3
MAX_MEMBER = 1024**3
MAX_FILES = 60000
DBS = ("library.db", "analysis.db")
JSON_NAME = re.compile(r"^[A-Za-z0-9_.-]+\.(json|tsv)$")
SECRET_DATA_FILES = ("shares.json",)
SKIP_DATA_FILES = ("settings.json", "secrets.json")
CONFIG_PLAIN = ("config.json", "history.json", "newreleases.json")
CONFIG_SECRET = ("spotify.json", "tidal-session.json", "tidal-pkce.json")
CONFIG_SECRET_KEYS = ("spotify_client_id",)
LYRICS = re.compile(r"^lyrics/(\d{1,3})/((?:[^/\\]+/)*[^/\\]+\.lrc)$")


class ImportRejected(Exception):
    pass


def _snapshot(db: Path, dest: Path) -> None:
    src = sqlite3.connect(f"{db.absolute().as_uri()}?mode=ro", uri=True, timeout=30)
    try:
        dst = sqlite3.connect(dest)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()


def _lyrics(folders):
    for i, folder in enumerate(folders):
        base = Path(folder)
        if not base.is_dir():
            continue
        for d in base.rglob("Letras"):
            if d.is_dir():
                for f in d.rglob("*.lrc"):
                    yield i, f, f.relative_to(base).as_posix()


def export_archive(data: Path, out_dir: Path, *, include_secrets: bool, af_config_dir: Path, now: float | None = None,
                   prefix: str = "audioforge-player-export") -> Path:
    now = now or time.time()
    out_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    stamp = time.strftime('%Y%m%d-%H%M%S', time.localtime(now))
    out = next(p for n in range(1000) if not (p := out_dir / f"{prefix}-{stamp}{f'-{n}' if n else ''}.zip").exists())
    settings = store._read(data / "settings.json")
    secrets = store._read(data / "secrets.json")
    plain = {k: v for k, v in settings.items() if k not in store.SECRET_KEYS}
    secrets = secrets | {k: v for k, v in settings.items() if k in store.SECRET_KEYS}
    folders = [f for f in plain.get("folders") or [] if isinstance(f, str)]
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    tmp = Path(tempfile.mkdtemp(prefix="afp-export-"))
    try:
        with os.fdopen(fd, "wb") as raw, zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", json.dumps({"format": FORMAT, "app": "audioforge-player", "created": now,
                                                    "include_secrets": include_secrets, "folders": folders,
                                                    "platform": sys.platform}, indent=2))
            z.writestr("settings.json", json.dumps(plain, indent=2, ensure_ascii=False))
            if include_secrets and secrets:
                z.writestr("secrets.json", json.dumps(secrets, indent=2, ensure_ascii=False))
            for name in DBS:
                if (data / name).exists():
                    _snapshot(data / name, tmp / name)
                    z.write(tmp / name, name)
            for f in sorted(data.iterdir()):
                if f.is_file() and JSON_NAME.match(f.name) and f.name not in SKIP_DATA_FILES \
                        and (include_secrets or f.name not in SECRET_DATA_FILES):
                    z.write(f, f"json/{f.name}")
            for i, f, rel in _lyrics(folders):
                z.write(f, f"lyrics/{i}/{rel}")
            for name in CONFIG_PLAIN:
                f = af_config_dir / name
                if f.is_file():
                    if name == "config.json":
                        cfg = store._read(f)
                        if not include_secrets:
                            cfg = {k: v for k, v in cfg.items() if k not in CONFIG_SECRET_KEYS}
                        z.writestr(f"config/{name}", json.dumps(cfg, indent=2, ensure_ascii=False))
                    else:
                        z.write(f, f"config/{name}")
            if include_secrets:
                for name in CONFIG_SECRET:
                    if (af_config_dir / name).is_file():
                        z.write(af_config_dir / name, f"config/{name}")
    except BaseException:
        out.unlink(missing_ok=True)
        raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def _allowed(name: str) -> bool:
    if name in ("manifest.json", "settings.json", "secrets.json", *DBS):
        return True
    if name.startswith("json/") and JSON_NAME.match(name[5:]) and name[5:] not in SKIP_DATA_FILES:
        return True
    if name.startswith("config/") and name[7:] in (*CONFIG_PLAIN, *CONFIG_SECRET):
        return True
    return bool(LYRICS.match(name)) and ".." not in name.split("/")


def _extract(zf: zipfile.ZipFile, dest: Path) -> list[str]:
    infos = zf.infolist()
    if len(infos) > MAX_FILES:
        raise ImportRejected("too many files")
    if sum(i.file_size for i in infos) > MAX_TOTAL:
        raise ImportRejected("archive too large")
    names = []
    total = 0
    for i in infos:
        if i.is_dir():
            continue
        if not _allowed(i.filename):
            raise ImportRejected(f"unexpected member: {i.filename}")
        if i.file_size > MAX_MEMBER:
            raise ImportRejected(f"member too large: {i.filename}")
        target = dest / i.filename
        target.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(i) as s, open(target, "wb") as d:
            n = 0
            while chunk := s.read(1 << 20):
                n += len(chunk)
                total += len(chunk)
                if n > i.file_size or total > MAX_TOTAL:
                    raise ImportRejected("archive larger than declared")
                d.write(chunk)
        names.append(i.filename)
    return names


def _under(p: str, old: str) -> bool:
    return p == old or p.startswith(old.rstrip("/\\") + "/") or p.startswith(old.rstrip("/\\") + "\\")


def _map_path(p: str, old: str, new: str) -> str:
    if ntpath.splitdrive(old)[0] and ntpath.isabs(old):
        if not ntpath.isabs(p) or not ntpath.splitdrive(p)[0]:
            return p
        relative = music_disks.relative(p, old, ntpath)
        if relative is None:
            return p
        paths = ntpath if ntpath.splitdrive(new)[0] else os.path
        return new if relative == "." else paths.join(new, *relative.split(ntpath.sep))
    if not _under(p, old):
        return p
    rest = p[len(old.rstrip("/\\")):]
    if "\\" in new and "/" not in new:
        rest = rest.replace("/", "\\")
    elif "\\" in old and "/" not in old:
        rest = rest.replace("\\", "/")
    return new.rstrip("/\\") + rest


def _remap_obj(o, old, new):
    if isinstance(o, str):
        return _map_path(o, old, new)
    if isinstance(o, list):
        return [_remap_obj(x, old, new) for x in o]
    if isinstance(o, dict):
        return {_remap_obj(k, old, new): _remap_obj(v, old, new) for k, v in o.items()}
    return o


def _remap_db(db: Path, old: str, new: str) -> None:
    c = sqlite3.connect(db)
    try:
        c.create_function("remap_path", 1, lambda p: _map_path(p, old, new) if isinstance(p, str) else p, deterministic=True)
        for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
            for col in [r[1] for r in c.execute(f'PRAGMA table_info("{t}")') if r[1] == "path"]:
                c.execute(f'UPDATE "{t}" SET "{col}" = remap_path("{col}")')
        c.commit()
    finally:
        c.close()


def _check_db(db: Path) -> None:
    try:
        c = sqlite3.connect(f"{db.absolute().as_uri()}?mode=ro", uri=True)
        try:
            ok = c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        finally:
            c.close()
    except sqlite3.DatabaseError:
        ok = False
    if not ok:
        raise ImportRejected(f"corrupt database: {db.name}")


def _put(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(raw)
    os.replace(tmp, path)


def import_archive(archive: Path, data: Path, *, af_config_dir: Path, remap: tuple[str, str] | None = None,
                   restore_db: dict | None = None) -> dict:
    archive = Path(archive)
    try:
        zf = zipfile.ZipFile(archive)
    except (zipfile.BadZipFile, OSError) as e:
        raise ImportRejected("not a valid archive") from e
    store.ensure_data_dir(data)
    tmp = Path(tempfile.mkdtemp(prefix=".import-", dir=data))
    os.chmod(tmp, 0o700)
    try:
        with zf:
            names = _extract(zf, tmp)
        if "manifest.json" not in names:
            raise ImportRejected("manifest missing")
        man = store._read(tmp / "manifest.json")
        if man.get("format") != FORMAT or man.get("app") != "audioforge-player":
            raise ImportRejected("unsupported archive version")
        for name in DBS:
            if name in names:
                _check_db(tmp / name)
        backup = export_archive(data, data / "backups", include_secrets=True, af_config_dir=af_config_dir, prefix="before-import")
        if remap and remap[0] and remap[1]:
            for name in DBS:
                if name in names:
                    _remap_db(tmp / name, *remap)
        settings_new = store._read(tmp / "settings.json") if "settings.json" in names else {}
        secrets_new = store._read(tmp / "secrets.json") if "secrets.json" in names else {}
        if remap and remap[0] and remap[1]:
            settings_new = _remap_obj(settings_new, *remap)
        for name in DBS:
            if name in names:
                src = sqlite3.connect(tmp / name)
                dst = None
                try:
                    if restore_db and name in restore_db:
                        restore_db[name](src)
                    else:
                        dst = sqlite3.connect(data / name, timeout=30)
                        src.backup(dst)
                finally:
                    if dst:
                        dst.close()
                    src.close()
        current = store.read_settings(data, {})
        store.write_settings(data, current | settings_new | secrets_new)
        for n in names:
            if n.startswith("json/"):
                raw = (tmp / n).read_bytes()
                if remap and remap[0] and remap[1] and n.endswith(".json"):
                    try:
                        raw = json.dumps(_remap_obj(json.loads(raw), *remap), ensure_ascii=False).encode()
                    except ValueError:
                        pass
                _put(data / n[5:], raw)
            elif n.startswith("config/"):
                af_config_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
                raw = (tmp / n).read_bytes()
                if n == "config/config.json":
                    cfg = store._read(af_config_dir / "config.json") | json.loads(raw)
                    if remap and remap[0] and remap[1]:
                        cfg = _remap_obj(cfg, *remap)
                    raw = json.dumps(cfg, indent=2, ensure_ascii=False).encode()
                _put(af_config_dir / n[7:], raw)
        folders = store.read_settings(data, {}).get("folders") or []
        lyrics = 0
        for n in names:
            m = LYRICS.match(n)
            if not m or int(m.group(1)) >= len(folders):
                continue
            base = Path(folders[int(m.group(1))])
            target = (base / m.group(2)).resolve()
            if base.is_dir() and base.resolve() in target.parents and not target.exists():
                _put(target, (tmp / n).read_bytes())
                lyrics += 1
        return {"ok": True, "backup": str(backup), "files": len(names), "lyrics": lyrics, "restart": True}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
