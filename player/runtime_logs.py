import logging
import runpy
import sys
from functools import lru_cache
from logging.handlers import RotatingFileHandler
from pathlib import Path

if sys.platform == "win32":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import store


@lru_cache(maxsize=8)
def log_handler(path, limit=5_000_000):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return RotatingFileHandler(path, maxBytes=limit, backupCount=1, encoding="utf-8")


def write_log(path, line, limit=5_000_000):
    handler = log_handler(Path(path), limit)
    handler.handle(logging.LogRecord("audioforge", logging.INFO, "", 0, line.rstrip(), (), None))


class LogStream:
    encoding = "utf-8"

    def __init__(self, path):
        self.path = path

    def write(self, text):
        if text.strip():
            write_log(self.path, text)
        return len(text)

    def flush(self):
        pass

    def isatty(self):
        return False


if __name__ == "__main__":
    log = LogStream(store.cache_dir() / "logs/player.log")
    sys.stdout = sys.stderr = log
    sys.argv[0] = "uvicorn"
    runpy.run_module("uvicorn", run_name="__main__")
