import hashlib
import re
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient


ROOT = Path(__file__).resolve().parents[1]
REVIEWED_ASSETS = {
    "player/web/icon.svg": "8533ffa58b7a667e28b0850049287735e8f12182573f7ef2de2cfcf69ad775ff",
    "docs/screenshots/01-home.png": "40f8991bff280a911ccedf68fa5ed6d07beb64c755b34513b5efd8fe3dfa86e8",
    "docs/screenshots/03-album-dark.png": "39364aad67ce69a7b598efa4a056de0cfe3f1a10aeff2d2dff246f724e717ac8",
    "docs/screenshots/06-recap-all.png": "1650e599205e96dc55cff0a646a719481e4c7c92b64e0819a1205e57ee9a8ed0",
    "docs/screenshots/10-lyrics-dark.png": "c251e36bf3b53cccd4bcfc1e3cfe3ec2bfe6316910f79bbd00166598e5d60ad6",
    "docs/screenshots/m1-now-playing.png": "b6e25d478bf382f7fcf8f906ca0ec4f5221381eecd3abcf73e94aaa223d21a5d",
    "docs/screenshots/m2-lyrics.png": "a42e64e005cb1398764e24afd41e329edd500521ed99f145383915c42340992b",
    "player/web/apple-touch-icon.png": "bdd82fcc0cdbf8d17c71c8d2aeb0b83bdbb30098bded69f85a930c0321986d7a",
}
REVIEWED_DATA_URLS = {
    "c0b589413a8fa7d454dbe022aab106ac521cf214b562681497d3a2555266b569",
}
PATTERN_TESTS = {"test_no_spotify_brand.py", "test_own_design.py", "test_publication.py"}
TEXT_FILES = {".css", ".html", ".js", ".cjs", ".lua", ".md", ".py", ".sh", ".txt", ".ps1", ".cmd", ".lock", ".ini", ""}


def test_recap_route_and_legacy_alias():
    import server

    client = TestClient(server.app, base_url="http://127.0.0.1:47661")
    current = client.get("/api/recap", params={"year": 2026, "month": 11})
    legacy = client.get("/api/wrapped", params={"year": 2026, "month": 11})
    assert current.status_code == legacy.status_code == 200
    assert current.json() == legacy.json()


def test_publication_files():
    files = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
    ).decode().split("\0")
    blocked = re.compile(
        r"inspired\s+by|inspirad[oa]\s+en|(?:like|estilo)\s+(?:spotify|tidal|webamp|winamp)\b"
        r"|\b(?:wrapped|daylist|discover weekly|release radar)\b"
        r"|#1ed760\b|#1db954\b|M6 9l3-3 3 3-3 3z|M6\.5 9\.3c3\.6-1"
        r"|(?:spotify|tidal|discord|youtube)\s*:\s*[`\"']<svg"
        r"|@font-face"
        r"|It.s KDA, uh!|You could go another round|You know who it is, coming .round again"
        r"|__NEXT_DATA__|_extract_player_responses|\b(?:totp|yt_dlp|tidalapi)\b",
        re.IGNORECASE,
    )
    errors = []
    for name in sorted(set(files) - {""}):
        path = ROOT / name
        if path.is_symlink() or name.startswith(("downloader/", "analyzer-models/")):
            errors.append(name)
            continue
        if not path.exists():
            continue
        if name in REVIEWED_ASSETS:
            if hashlib.sha256(path.read_bytes()).hexdigest() != REVIEWED_ASSETS[name]:
                errors.append(name)
            continue
        if blocked.search(name):
            errors.append(name)
        if path.suffix not in TEXT_FILES:
            errors.append(name)
            continue
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if path.name in PATTERN_TESTS:
                continue
            if name == "player/player_recap.py" and line.strip() == '@router.get("/api/wrapped", include_in_schema=False)':
                continue
            embedded_assets = re.findall(r'data:(?:image|font)/[^"\s]+', line)
            embedded_assets = [asset for asset in embedded_assets if "…" not in asset]
            if any(hashlib.sha256(asset.encode()).hexdigest() not in REVIEWED_DATA_URLS for asset in embedded_assets):
                errors.append(f"{name}:{number}")
            if blocked.search(line):
                errors.append(f"{name}:{number}")
    assert not errors, errors
