import importlib
import json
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
from i18n_es import ES
from player_settings import DEFAULTS


def tr(text):
    return ES.get(text, text) if store.read_settings(store.data_dir(), DEFAULTS)["lang"] == "es" else text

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
        port = int(os.environ.get("AF_PLAYER_PORT", DEFAULT_PORT))
        return port if 0 < port <= 65535 else DEFAULT_PORT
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
        expected = (root / "VERSION").read_text(encoding="ascii").strip()
        try:
            with urllib.request.urlopen(URL + "api/updates", timeout=2) as response:
                version = json.load(response).get("version")
        except (OSError, ValueError, AttributeError):
            version = None
        if version != expected:
            raise SystemExit(f"Port {PORT} is in use. Quit the other AudioForge version "
                             "from the system tray and open AudioForge again.")
        return None
    log = store.cache_dir() / "logs" / "player.log"
    boot = windows_startup.log_dir() / "server-boot.log"
    boot.parent.mkdir(parents=True, exist_ok=True)
    boot.write_text("", encoding="utf-8")
    env = os.environ | {"AF_PLAYER_APP": "1", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1"}
    runtime = Path(sys.executable).with_name("python.exe")
    python = str(runtime if runtime.exists() else sys.executable)
    command = [python, str(root / "player" / "runtime_logs.py"), "--owned-port", str(PORT)]
    windows_startup.log(f"Starting server: {command}")
    with open(boot, "ab") as sink:
        proc = subprocess.Popen(command, cwd=root, env=env, stdin=subprocess.PIPE, stdout=sink, stderr=sink,
                                **platform_compat.process_flags())
    update_launcher.mark_server(trial, proc.pid)
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            break
        if up() and (not trial or up("")):
            windows_startup.log(f"Server is up (pid {proc.pid})")
            return proc
        time.sleep(0.1)
    exited = proc.poll()
    if exited is None:
        stop_server(proc)
    windows_startup.log(f"Server did not come up (exit code {exited})")
    raise SystemExit(server_failure(boot, log))


def stop_server(proc):
    if not proc or proc.poll() is not None:
        return
    try:
        proc.stdin.close()
    except OSError:
        pass
    try:
        proc.wait(12)
    except subprocess.TimeoutExpired:
        if platform_compat.is_windows():
            try:
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], timeout=5,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               **platform_compat.process_flags())
            except (OSError, subprocess.TimeoutExpired):
                pass
        if proc.poll() is None:
            proc.kill()
        proc.wait()


def tray_image(root):
    from PIL import Image, ImageDraw
    color = store.read_settings(store.data_dir(), DEFAULTS).get("tray_color")
    if color in ("white", "black"):
        image = Image.new("RGBA", (64, 64))
        draw = ImageDraw.Draw(image)
        draw.ellipse((4, 4, 60, 60), outline=color, width=10)
        draw.ellipse((24, 24, 40, 40), fill=color)
        return image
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
    try:
        if not webbrowser.open(URL):
            raise OSError("No default browser available")
    except Exception as error:
        stop_server(proc)
        raise SystemExit(f"Cannot open AudioForge in a browser. Set a default browser or install WebView2. {error}") from error
    update_launcher.mark_started(trial)
    try:
        import pystray
        image = tray_image(Path(__file__).parent.parent)
        icon = pystray.Icon("audioforge-player", image, "AudioForge Player",
                            pystray.Menu(pystray.MenuItem(tr("Open"), lambda *_: webbrowser.open(URL), default=True),
                                         pystray.MenuItem(tr("Quit"), lambda icon, *_: icon.stop())))
        icon.run()
    except Exception as error:
        windows_startup.log(f"Tray icon unavailable: {error!r}")
        return run_headless_wait(proc)
    stop_server(proc)
    return 0


def run_window(root, trial, args=()):
    proc = start_server(root, trial)
    if not webview2_installed():
        windows_startup.log("The Microsoft Edge WebView2 runtime is not installed")
        return run_browser(proc, trial)
    try:
        import pystray
        import webview
    except Exception as error:
        windows_startup.log(f"Window libraries unavailable: {error!r}")
        return run_browser(proc, trial)
    state = {"quit": False, "window": None, "restart": False}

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

    def make_icon():
        return pystray.Icon("audioforge-player", tray_image(root), "AudioForge Player",
                        pystray.Menu(pystray.MenuItem(tr("Show AudioForge Player"), show, default=True),
                                     pystray.MenuItem(tr("Quit"), quit_app)))

    def setup_drop():
        try:
            from webview.dom import DOMEventHandler

            def receive(event):
                from m3u import read_file

                if (window.get_current_url() or "").split("#", 1)[0] != URL:
                    return
                for item in event.get("dataTransfer", {}).get("files", []):
                    path = item.get("pywebviewFullPath")
                    if not path or Path(path).suffix.lower() not in (".m3u", ".m3u8"):
                        continue
                    try:
                        payload = read_file(Path(path))
                    except (OSError, ValueError):
                        payload = {}
                    window.evaluate_js(f"window.onM3uPicked?.({json.dumps(payload)})")

            window.dom.document.events.drop += DOMEventHandler(receive)
            window.evaluate_js("window.m3uNativeDrop = true")
        except (ImportError, AttributeError, RuntimeError):
            pass

    class Bridge:
        def mini_action(self, action):
            window = state["window"]
            if (window.get_current_url() or "").split("#", 1)[0] != URL:
                return False
            if action == "minimize":
                window.minimize()
            elif action in ("enter", "tall"):
                state.setdefault("size", (window.width, window.height))
                window.resize(*( (244, 344) if action == "tall" else (380, 132) ))
            elif action == "leave" and "size" in state:
                window.resize(*state.pop("size"))
            return True

        def pick_m3u(self):
            from m3u import read_file

            window = state["window"]
            if (window.get_current_url() or "").split("#", 1)[0] != URL:
                return None
            paths = window.create_file_dialog(webview.FileDialog.OPEN, file_types=(tr("M3U playlists") + " (*.m3u;*.m3u8)",))
            if paths:
                return read_file(Path(paths[0]))
            return None

        def restart(self):
            state["restart"] = True
            quit_app()

    import threading
    icon = None
    timer = None
    ready = threading.Event()

    def loaded():
        ready.set()
        update_launcher.mark_started(trial)
        setup_drop()

    def slow_window():
        if ready.is_set() or state["quit"]:
            return
        windows_startup.log(f"WebView2 did not load in time. Trying {URL} in the browser.")
        try:
            if webbrowser.open(URL):
                update_launcher.mark_started(trial)
            else:
                windows_startup.log("No default browser available")
        except Exception as error:
            windows_startup.log(f"Browser unavailable: {error!r}")

    try:
        icon = make_icon()
        if hasattr(webview, "settings"):
            webview.settings["ALLOW_DOWNLOADS"] = True
        icon.run_detached()
        options = {"minimized": True} if store.read_settings(store.data_dir(), DEFAULTS)["start_minimized"] else {}
        window = webview.create_window("AudioForge Player", URL, width=1400, height=880, js_api=Bridge(), **options)
        state["window"] = window

        def closing():
            if state["quit"] or not store.read_settings(store.data_dir(), DEFAULTS)["close_to_tray"]:
                return True
            window.hide()
            return False

        window.events.closing += closing
        window.events.loaded += loaded
        timer = threading.Timer(25, slow_window)
        timer.daemon = True
        timer.start()
        webview.start(gui="edgechromium", storage_path=str(store.cache_dir() / "webview"), private_mode=False)
    except Exception as error:
        if timer:
            timer.cancel()
        import traceback
        windows_startup.log(f"The window failed, using the browser: {error!r}\n{traceback.format_exc()}")
        if icon is not None:
            try:
                icon.stop()
            except Exception as stop_error:
                windows_startup.log(str(stop_error))
        return run_browser(proc, trial)
    timer.cancel()
    icon.stop()
    stop_server(proc)
    if state["restart"]:
        subprocess.Popen([sys.executable, str(root / "player-app"), *args], cwd=root,
                         stdin=subprocess.DEVNULL, **platform_compat.process_flags())
    return 0


def selfcheck(root):
    problems = []
    for name in SELFCHECK_MODULES:
        try:
            importlib.import_module(name)
        except Exception as error:
            if name in ("pystray", "webview"):
                print(f"Browser fallback required for {name}: {error!r}")
                continue
            problems.append(f"Python module {name} failed to load: {error!r}")
    for tool in SELFCHECK_TOOLS:
        if not (root.parent / "runtime" / "bin" / (tool + ".exe")).is_file():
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
    if "--browser" in args:
        return run_browser(start_server(root, trial), trial)
    return run_window(root, trial, args)


def launch(root, args):
    trial = os.environ.pop(update_launcher.TRIAL, "")
    if not trial and "--selfcheck" not in args:
        handed_off = update_launcher.handoff(root, args, PORT)
        if handed_off is not None:
            return handed_off
    return main(root, args, trial)
