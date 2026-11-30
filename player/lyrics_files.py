import os
from pathlib import Path

import downloader_bridge
import libtools
import player_state
from player_settings import LYRICS_SOURCE_DEFAULTS


LYRICS_DIR = "Letras"


NO_LYRICS_RULES = []


def no_lyrics(album, path) -> bool:
    return any(rule(album or "", path or "") for rule in NO_LYRICS_RULES)


def _lyrics_sources(s):
    sources = _configured_lyrics_sources(s)
    if downloader_bridge.DOWNLOADER_AVAILABLE:
        return sources
    return [source for source in sources if source["kind"] != "tidal"]


def _configured_lyrics_sources(s):
    if s.get("lyrics_sources") is not None:
        return s["lyrics_sources"]
    legacy = (s.get("lyrics_dir") or downloader_bridge._af_config().get("lyrics_dir") or "").strip()
    sources = [{"kind": "folder", "path": legacy, "enabled": True}] if legacy else []
    return sources + [{"kind": kind, "enabled": enabled} for kind, enabled in LYRICS_SOURCE_DEFAULTS.items()]


def _source_lyrics_paths(source, audio):
    if source["kind"] == "folder":
        roots = (Path(os.path.expanduser(source["path"])),)
    else:
        roots = (audio.parent / LYRICS_DIR, audio.parent)
    return (root / (audio.stem + ext) for root in roots for ext in (".lrc", ".txt"))


def lrc_path(audio: Path) -> Path:
    audio = Path(audio)
    for source in _lyrics_sources(player_state.settings()):
        if source["enabled"] and source["kind"] in ("folder", "sidecar"):
            for path in _source_lyrics_paths(source, audio):
                if path.suffix == ".lrc" and path.is_file():
                    return path
    return audio.parent / LYRICS_DIR / (audio.stem + ".lrc")


def sweep_lyrics(root: Path) -> int:
    """Move the loose .lrc files sitting next to their song into ``Letras/`` (the ones AudioForge leaves)."""
    n = 0
    for lrc in list(root.rglob("*.lrc")):
        rel = lrc.relative_to(root).parts
        if LYRICS_DIR in rel[:-1] or any(x.startswith(".") for x in rel):
            continue
        dst = lrc.parent / LYRICS_DIR / lrc.name
        if dst.exists() or not libtools.inside(lrc, [root]) or not libtools.inside(dst, [root]):
            continue
        try:
            dst.parent.mkdir(exist_ok=True)
            os.replace(lrc, dst)
            n += 1
        except OSError:
            pass
    return n
