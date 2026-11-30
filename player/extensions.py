import importlib.util
import os
import stat
import sys
import traceback
from pathlib import Path

import player_state


def _trusted(path):
    if os.name == "nt":
        return True
    info = path.stat()
    return info.st_uid == os.getuid() and not info.st_mode & stat.S_IWGRP | info.st_mode & stat.S_IWOTH


def load(player, directory=None):
    directory = Path(directory or player_state.DATA / "extensions")
    if not directory.is_dir():
        return
    if os.name != "nt" and (directory.stat().st_uid != os.getuid() or directory.stat().st_mode & 0o077):
        print(f"Extensions ignored: {directory} must be owned by you with mode 0700", file=sys.stderr)
        return
    for path in sorted(directory.glob("*.py")):
        if path.name.startswith("_") or not _trusted(path.resolve()):
            continue
        name = f"audioforge_extension_{path.stem}"
        try:
            spec = importlib.util.spec_from_file_location(name, path.resolve())
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            module.register(player)
        except Exception:
            traceback.print_exc()
