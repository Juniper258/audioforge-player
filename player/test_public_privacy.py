import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIPPED_DIRS = {"__pycache__", "node_modules", ".pytest_cache", "analyzer-models"}
TEXT_SUFFIXES = {".py", ".md", ".txt", ".json", ".js", ".html", ".css", ".sh", ".toml", ".cfg", ".yml", ".yaml", ".service"}


def _publishable():
    out = subprocess.check_output(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT)
    return {ROOT / name.decode(errors="surrogateescape") for name in out.split(b"\0") if name}


def _downloader_files():
    base = ROOT / "downloader"
    if not base.is_dir():
        return set()
    return {path for path in base.rglob("*")
            if path.is_file() and path.suffix in TEXT_SUFFIXES
            and not any(part in SKIPPED_DIRS or part.endswith("venv") for part in path.relative_to(base).parts)}


def test_repository_and_downloader_contain_no_personal_terms():
    pattern = re.compile(b"|".join((b"vir" + b"gin", b"mier" + b"da", b"disco." + b"sexo", b"autor" + b"izo")), re.I)
    hits = []
    for path in sorted(_publishable() | _downloader_files()):
        rel = path.relative_to(ROOT)
        if pattern.search(str(rel).encode()):
            hits.append(str(rel))
        if path.is_file():
            hits.extend(f"{rel}:{number}" for number, line in enumerate(path.read_bytes().splitlines(), 1)
                        if pattern.search(line))
    assert not hits, hits
