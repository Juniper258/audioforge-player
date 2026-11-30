import os
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

import platform_compat
import store
import update_launcher

URL = "http://localhost:47661/"
PORT = 47661


def up(path="api/state"):
    try:
        with urllib.request.urlopen(URL + path, timeout=1):
            return True
    except OSError:
        return False


def start_server(root, trial):
    if up():
        return None
    log = store.cache_dir() / "logs" / "player.log"
    env = os.environ | {"AF_PLAYER_APP": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    runtime = Path(sys.executable).with_name("python.exe")
    python = str(runtime if runtime.exists() else sys.executable)
    proc = subprocess.Popen([python, str(root / "player" / "runtime_logs.py"), "server:app", "--app-dir", "player",
                             "--host", "127.0.0.1", "--port", str(PORT), "--no-access-log"],
                            cwd=root, env=env, **platform_compat.process_flags())
    update_launcher.mark_server(trial, proc.pid)
    for _ in range(300):
        if proc.poll() is not None:
            break
        if up() and (not trial or up("")):
            return proc
        time.sleep(0.1)
    if proc.poll() is None:
        proc.terminate()
    raise SystemExit(f"The player did not start. See {log}")


def stop_server(proc):
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()


def tray_image(root):
    from PIL import Image
    return Image.open(root / "player" / "web" / "apple-touch-icon.png")


def run_headless(root, trial):
    proc = start_server(root, trial)
    update_launcher.mark_started(trial)
    if not proc:
        return 0
    try:
        return proc.wait()
    except KeyboardInterrupt:
        stop_server(proc)
        return 0


def run_window(root, trial):
    proc = start_server(root, trial)
    state = {"quit": False, "window": None}
    try:
        import pystray
        import webview
    except ImportError:
        webbrowser.open(URL)
        update_launcher.mark_started(trial)
        return run_headless_wait(proc)

    def show(*_):
        window = state["window"]
        if window is not None:
            window.show()
            window.restore()

    def quit_app(*_):
        state["quit"] = True
        icon.stop()
        if state["window"] is not None:
            state["window"].destroy()

    icon = pystray.Icon("audioforge-player", tray_image(root), "AudioForge Player",
                        pystray.Menu(pystray.MenuItem("Show", show, default=True),
                                     pystray.MenuItem("Quit", quit_app)))
    icon.run_detached()
    window = webview.create_window("AudioForge Player", URL, width=1400, height=880)
    state["window"] = window

    def closing():
        if state["quit"]:
            return True
        window.hide()
        return False

    window.events.closing += closing
    window.events.shown += lambda: update_launcher.mark_started(trial)
    try:
        webview.start(storage_path=str(store.cache_dir() / "webview"))
    except Exception:
        webbrowser.open(URL)
        update_launcher.mark_started(trial)
        icon.stop()
        return run_headless_wait(proc)
    icon.stop()
    stop_server(proc)
    return 0


def run_headless_wait(proc):
    if not proc:
        return 0
    try:
        return proc.wait()
    except KeyboardInterrupt:
        stop_server(proc)
        return 0


def main(root, args, trial):
    tools = root.parent / "runtime" / "bin"
    if tools.is_dir():
        os.environ["PATH"] = str(tools) + os.pathsep + os.environ.get("PATH", "")
    if "--headless" in args:
        return run_headless(root, trial)
    return run_window(root, trial)
