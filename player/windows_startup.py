import os
import sys
import time
import traceback
from pathlib import Path

MAX_LOG = 1_000_000
TITLE = "AudioForge Player"


def log_dir(environ=None):
    environ = os.environ if environ is None else environ
    base = environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / TITLE / "logs"


def log_path(environ=None):
    return log_dir(environ) / "startup.log"


def log(message, environ=None):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}"
    try:
        path = log_path(environ)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > MAX_LOG:
            path.replace(path.with_name(path.name + ".1"))
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        pass
    if sys.stderr is not None:
        try:
            print(line, file=sys.stderr)
        except (OSError, ValueError):
            pass


def tail(path, lines=15):
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(text.splitlines()[-lines:])


def message_box(title, text):
    import ctypes
    ctypes.windll.user32.MessageBoxW(None, text, title, 0x10)


def report_failure(summary, environ=None, box=message_box):
    log(summary, environ)
    if "--selfcheck" in sys.argv:
        print(summary, file=sys.stderr)
        return
    try:
        box(TITLE, f"{summary}\n\nDetails: {log_path(environ)}")
    except Exception:
        pass


def attach_stdio(environ=None):
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        log_dir(environ).mkdir(parents=True, exist_ok=True)
        stream = open(log_dir(environ) / "console.log", "a", encoding="utf-8", buffering=1)
    except OSError:
        stream = open(os.devnull, "w")
    sys.stdout = sys.stdout or stream
    sys.stderr = sys.stderr or stream


def run(main, environ=None, box=message_box):
    attach_stdio(environ)
    try:
        code = main()
    except SystemExit as stop:
        if isinstance(stop.code, str):
            report_failure(stop.code, environ, box)
            return 1
        return stop.code or 0
    except BaseException:
        detail = traceback.format_exc()
        log(detail, environ)
        report_failure(f"AudioForge Player could not start.\n\n{detail.strip().splitlines()[-1]}", environ, box)
        return 1
    return code or 0
