import re
from functools import lru_cache

from fastapi import APIRouter, Request

import player_state
import remote_security
from applications import app, remote_app
from update_engine import version_tuple


router = APIRouter(dependency_overrides_provider=app)
mobile_router = APIRouter(dependency_overrides_provider=remote_app)


def parse_changelog(text):
    sections = {}
    current = None
    for line in text.splitlines():
        if match := re.match(r"^##\s+(.+?)\s*$", line):
            version = match[1]
            try:
                version_tuple(version)
            except ValueError:
                current = None
            else:
                current = sections.setdefault(version, [])
        elif current is not None and line.startswith("- "):
            if change := line[2:].strip():
                current.append(change)
    return [{"version": version, "changes": sections[version]}
            for version in sorted(sections, key=version_tuple, reverse=True)]


@lru_cache(maxsize=2)
def _read(path, mtime):
    return parse_changelog(path.read_text(encoding="utf-8"))


def _load(path):
    try:
        return _read(path, path.stat().st_mtime_ns)
    except (OSError, UnicodeError):
        return []


@router.get("/api/changelog")
def get_changelog(lang: str | None = None):
    root = player_state.HERE.parent
    versions = _load(root / "CHANGELOG.md")
    settings = player_state.settings()
    if (lang if lang in ("es", "en") else settings.get("lang")) == "es":
        spanish = {v["version"]: v["changes"] for v in _load(root / "CHANGELOG.es.md")}
        versions = [{"version": v["version"], "changes": spanish.get(v["version"]) or v["changes"]} for v in versions]
    try:
        seen = version_tuple(settings.get("changelog_seen", ""))
    except ValueError:
        seen = ()
    return {"versions": versions, "unread": bool(versions and version_tuple(versions[0]["version"]) > seen)}


@mobile_router.get("/api/l/changelog")
def get_mobile_changelog(request: Request, lang: str | None = None):
    remote_security._remote_ok(request)
    return get_changelog(lang)
