import importlib
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

import platform_compat
import store
import update_launcher
import windows_startup

DEFAULT_PORT = 47661
WEBVIEW2_KEYS = (
    r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
    r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
)
SELFCHECK_MODULES = ("uvicorn", "fastapi", "starlette", "pydantic", "numpy", "PIL", "mutagen", "fugashi", "cutlet",
                     "pystray", "webview")
SELFCHECK_TOOLS = ("mpv", "ffmpeg", "ffprobe")


def configured_port():
    try:
        return int(os.environ.get("AF_PLAYER_PORT", DEFAULT_PORT))
    except ValueError:
        return DEFAULT_PORT


PORT = configured_port()
URL = f"http://localhost:{PORT}/"


def up(path="api/state"):
    try:
        with urllib.request.urlopen(URL + path, timeout=1):
            return True
    except OSError:
        return False


def server_failure(boot_log, player_log):
    detail = windows_startup.tail(boot_log) or windows_startup.tail(player_log)
    text = f"The player server did not start. Server log: {player_log}"
    return f"{text}\n\n{detail}" if detail else text


def start_server(root, trial):
    if up():
        return None
    log = store.cache_dir() / "logs" / "player.log"
    boot = windows_startup.log_dir() / "server-boot.log"
    boot.parent.mkdir(parents=True, exist_ok=True)
    boot.write_text("", encoding="utf-8")
    env = os.environ | {"AF_PLAYER_APP": "1", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1"}
    runtime = Path(sys.executable).with_name("python.exe")
    python = str(runtime if runtime.exists() else sys.executable)
    command = [python, str(root / "player" / "runtime_logs.py"), "server:app", "--app-dir", str(root / "player"),
               "--host", "127.0.0.1", "--port", str(PORT), "--no-access-log"]
    windows_startup.log(f"Starting server: {command}")
    with open(boot, "ab") as sink:
        proc = subprocess.Popen(command, cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=sink, stderr=sink,
                                **platform_compat.process_flags())
    update_launcher.mark_server(trial, proc.pid)
    for _ in range(300):
        if proc.poll() is not None:
            break
        if up() and (not trial or up("")):
            windows_startup.log(f"Server is up (pid {proc.pid})")
            return proc
        time.sleep(0.1)
    exited = proc.poll()
    if exited is None:
        proc.terminate()
    windows_startup.log(f"Server did not come up (exit code {exited})")
    raise SystemExit(server_failure(boot, log))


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


def read_registry(key):
    import winreg
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, key) as handle:
                return winreg.QueryValueEx(handle, "pv")[0]
        except OSError:
            continue
    return None


def webview2_installed(reader=None):
    reader = reader or read_registry
    for key in WEBVIEW2_KEYS:
        value = reader(key)
        if value and value != "0.0.0.0":
            return True
    return False


def run_headless(root, trial):
    proc = start_server(root, trial)
    update_launcher.mark_started(trial)
    return run_headless_wait(proc)


def run_headless_wait(proc):
    if not proc:
        return 0
    try:
        return proc.wait()
    except KeyboardInterrupt:
        stop_server(proc)
        return 0


def run_browser(proc, trial):
    windows_startup.log(f"Opening {URL} in the default browser")
    webbrowser.open(URL)
    update_launcher.mark_started(trial)
    try:
        import pystray
        import PIL.Image
        image = PIL.Image.open(Path(__file__).parent / "web" / "apple-touch-icon.png")
        icon = pystray.Icon("audioforge-player", image, "AudioForge Player",
                            pystray.Menu(pystray.MenuItem("Open", lambda *_: webbrowser.open(URL), default=True),
                                         pystray.MenuItem("Quit", lambda icon, *_: icon.stop())))
        icon.run()
    except Exception as error:
        windows_startup.log(f"Tray icon unavailable: {error!r}")
        return run_headless_wait(proc)
    stop_server(proc)
    return 0


def run_window(root, trial):
    proc = start_server(root, trial)
    if not webview2_installed():
        windows_startup.log("The Microsoft Edge WebView2 runtime is not installed")
        return run_browser(proc, trial)
    try:
        import pystray
        import webview
    except ImportError as error:
        windows_startup.log(f"Window libraries unavailable: {error!r}")
        return run_browser(proc, trial)
    state = {"quit": False, "window": None}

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
    except Exception as error:
        import traceback
        windows_startup.log(f"The window failed, using the browser: {error!r}\n{traceback.format_exc()}")
        icon.stop()
        return run_browser(proc, trial)
    icon.stop()
    stop_server(proc)
    return 0


def selfcheck(root):
    problems = []
    for name in SELFCHECK_MODULES:
        try:
            importlib.import_module(name)
        except Exception as error:
            problems.append(f"Python module {name} failed to load: {error!r}")
    for tool in SELFCHECK_TOOLS:
        if not shutil.which(tool):
            problems.append(f"{tool} was not found in {root.parent / 'runtime' / 'bin'}")
    if sys.platform == "win32" and not webview2_installed():
        print("Note: the Microsoft Edge WebView2 runtime is missing; the player will open in your browser.")
    for problem in problems:
        print(problem)
        windows_startup.log(problem)
    print("Self-check: OK" if not problems else f"Self-check: {len(problems)} problem(s)")
    return 1 if problems else 0


def prepare_path(root):
    tools = root.parent / "runtime" / "bin"
    if tools.is_dir():
        os.environ["PATH"] = str(tools) + os.pathsep + os.environ.get("PATH", "")


def main(root, args, trial):
    prepare_path(root)
    windows_startup.log(f"Starting AudioForge Player from {root} with {sys.executable} (args: {args})")
    if "--selfcheck" in args:
        return selfcheck(root)
    if "--headless" in args:
        return run_headless(root, trial)
    windows_startup.log("Windows media integration (SMTC) is unavailable in this build.")
    return run_window(root, trial)


def launch(root, args):
    trial = os.environ.pop(update_launcher.TRIAL, "")
    if not trial:
        handed_off = update_launcher.handoff(root, args, PORT)
        if handed_off is not None:
            return handed_off
    return main(root, args, trial)
