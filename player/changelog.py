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


@lru_cache(maxsize=1)
def _read(path, mtime):
    return parse_changelog(path.read_text(encoding="utf-8"))


@router.get("/api/changelog")
def get_changelog():
    path = player_state.HERE.parent / "CHANGELOG.md"
    try:
        versions = _read(path, path.stat().st_mtime_ns)
    except (OSError, UnicodeError):
        versions = []
    try:
        seen = version_tuple(player_state.settings().get("changelog_seen", ""))
    except ValueError:
        seen = ()
    return {"versions": versions, "unread": bool(versions and version_tuple(versions[0]["version"]) > seen)}


@mobile_router.get("/api/l/changelog")
def get_mobile_changelog(request: Request):
    remote_security._remote_ok(request)
    return get_changelog()
