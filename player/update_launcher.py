import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import store
import update_engine

TRIAL = "AF_UPDATE_TRIAL"


def mark_started(trial):
    if trial:
        (Path(trial) / "ready").touch()


def mark_server(trial, pid):
    if trial:
        (Path(trial) / "server.pid").write_text(str(pid), encoding="ascii")


def handoff(root, args, port):
    cache = store.cache_dir().resolve()
    if not any((cache / name).exists() for name in (update_engine.PENDING, update_engine.JOURNAL)):
        return None
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.25):
            return None
    except OSError:
        pass
    interpreter = Path(sys.executable).absolute()
    if interpreter.resolve().is_relative_to(root) or interpreter.is_relative_to(root):
        return None
    child = None
    os.chdir(root.parent)
    with update_engine.file_lock(cache / "update-launch.lock"):
        with tempfile.TemporaryDirectory(prefix="update-start-", dir=cache) as directory:
            trial = Path(directory)

            def start():
                nonlocal child
                ready = trial / "ready"
                pidfile = trial / "server.pid"
                ready.unlink(missing_ok=True)
                pidfile.unlink(missing_ok=True)
                child = subprocess.Popen([str(interpreter), str(root / "player-app"), *args],
                                         env=os.environ | {TRIAL: directory}, cwd=root.parent)
                deadline = time.monotonic() + 60
                while time.monotonic() < deadline:
                    if ready.exists():
                        return True
                    if child.poll() is not None:
                        break
                    time.sleep(0.1)
                if child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait()
                if pidfile.exists():
                    try:
                        os.kill(int(pidfile.read_text(encoding="ascii")), signal.SIGTERM)
                    except (OSError, ValueError):
                        pass
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline:
                        try:
                            with socket.create_connection(("127.0.0.1", port), timeout=0.25):
                                time.sleep(0.1)
                        except OSError:
                            break
                return False

            started = update_engine.apply_pending(cache, root, start)
    return child.wait() if started else 1
