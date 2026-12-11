import importlib
import json
import os
import shutil
import subprocess
import sys
import threading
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
APP_USER_MODEL_ID = "Juniper258.AudioForge.Player"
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
    command = [python, str(root / "player" / "runtime_logs.py"), "--owned-port", str(PORT)]
    windows_startup.log(f"Starting server: {command}")
    with open(boot, "ab") as sink:
        proc = subprocess.Popen(command, cwd=root, env=env, stdin=subprocess.PIPE, stdout=sink, stderr=sink,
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
                            pystray.Menu(pystray.MenuItem(tr("Open"), lambda *_: webbrowser.open(URL), default=True),
                                         pystray.MenuItem(tr("Quit"), lambda icon, *_: icon.stop())))
        icon.run()
    except Exception as error:
        windows_startup.log(f"Tray icon unavailable: {error!r}")
        return run_headless_wait(proc)
    stop_server(proc)
    return 0


def set_fullscreen_chrome(handle, fullscreen):
    try:
        import ctypes
        from ctypes import wintypes

        dwm = ctypes.WinDLL("dwmapi", use_last_error=True)
        dwm.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        dwm.DwmSetWindowAttribute.restype = ctypes.c_long
        corner = ctypes.c_int(1 if fullscreen else 2)  # DWMWCP_DONOTROUND / DWMWCP_DEFAULT
        dwm.DwmSetWindowAttribute(wintypes.HWND(handle), 33, ctypes.byref(corner), ctypes.sizeof(corner))
        border = ctypes.c_uint(0xFFFFFFFE if fullscreen else 0xFFFFFFFF)  # DWMWA_COLOR_NONE / DEFAULT
        dwm.DwmSetWindowAttribute(wintypes.HWND(handle), 34, ctypes.byref(border), ctypes.sizeof(border))
    except Exception as error:
        windows_startup.log(f"Could not update the fullscreen chrome: {error!r}")


def fill_screen(native, screen):
    import ctypes
    from ctypes import wintypes
    from System.Windows.Forms import FormWindowState

    bounds = screen.Bounds
    if native.WindowState != FormWindowState.Normal:
        native.WindowState = FormWindowState.Normal
    native.Bounds = bounds
    try:
        user = ctypes.WinDLL("user32", use_last_error=True)
        user.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                      ctypes.c_int, ctypes.c_int, ctypes.c_uint]
        user.SetWindowPos.restype = wintypes.BOOL
        user.SetWindowPos(wintypes.HWND(int(native.Handle.ToInt64())), wintypes.HWND(0),
                          bounds.X, bounds.Y, bounds.Width, bounds.Height, 0x0020 | 0x0040)
    except Exception as error:
        windows_startup.log(f"Could not fill the screen: {error!r}")


def run_window(root, trial, args=()):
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
    state = {"quit": False, "window": None, "restart": False, "browser_fallback": False, "normal_bounds": None,
             "fullscreen": False, "fullscreen_bounds": None, "fullscreen_topmost": False}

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
                return True
            if action not in ("enter", "leave"):
                return False
            from System import Action
            from System.Drawing import Rectangle, Size
            from System.Windows.Forms import Screen

            def apply():
                native = window.native
                saved = state.get("mini_bounds")
                if action == "enter" and saved is None and not state["fullscreen"]:
                    state["mini_bounds"] = (native.Bounds, native.MinimumSize)
                    work = Screen.FromHandle(native.Handle).WorkingArea
                    scale = native.DeviceDpi / 96
                    width, height = round(380 * scale), round(132 * scale)
                    x = max(work.Left, min(native.Left, work.Right - width))
                    y = max(work.Top, min(native.Top, work.Bottom - height))
                    native.MinimumSize = Size(width, height)
                    native.Bounds = Rectangle(x, y, width, height)
                elif action == "leave" and saved is not None:
                    bounds, minimum = saved
                    native.MinimumSize = minimum
                    native.Bounds = bounds
                    state.pop("mini_bounds")

            window.native.Invoke(Action(apply))
            return bool(state.get("mini_bounds")) if action == "enter" else True

        def window_action(self, action, width=None, height=None):
            window = state["window"]
            if (window.get_current_url() or "").split("#", 1)[0] != URL:
                return
            if action == "minimize":
                window.minimize()
            elif action in ("maximize", "fullscreen"):
                from System import Action
                from System.Windows.Forms import Screen

                def leave_fullscreen(native):
                    if not state["fullscreen"]:
                        return False
                    set_fullscreen_chrome(int(native.Handle.ToInt64()), False)
                    native.TopMost = state["fullscreen_topmost"]
                    if state["fullscreen_bounds"] is not None:
                        native.Bounds = state["fullscreen_bounds"]
                    state["fullscreen"] = False
                    state["fullscreen_bounds"] = None
                    return True

                def apply():
                    native = window.native
                    handle = int(native.Handle.ToInt64())
                    was_full = leave_fullscreen(native)
                    if action == "fullscreen":
                        if width is True and not was_full:
                            state["fullscreen_bounds"] = native.Bounds
                            state["fullscreen_topmost"] = bool(native.TopMost)
                            native.TopMost = True
                            fill_screen(native, Screen.FromHandle(native.Handle))
                            set_fullscreen_chrome(handle, True)
                            state["fullscreen"] = True
                        return
                    if was_full:
                        return
                    bounds = state["normal_bounds"]
                    if bounds is None:
                        state["normal_bounds"] = native.Bounds
                        native.Bounds = Screen.FromHandle(native.Handle).WorkingArea
                    else:
                        native.Bounds = bounds
                        state["normal_bounds"] = None

                window.native.Invoke(Action(apply))
            elif action == "close":
                if store.read_settings(store.data_dir(), DEFAULTS)["close_to_tray"]:
                    window.hide()
                else:
                    quit_app()
            elif action == "resize" and type(width) is int and type(height) is int:
                if state["normal_bounds"] is None:
                    window.resize(max(560, min(width, 12000)), max(420, min(height, 12000)))

        def pick_folder(self, previous=""):
            window = state["window"]
            if (window.get_current_url() or "").split("#", 1)[0] != URL:
                return None
            directory = previous if isinstance(previous, str) and os.path.isdir(previous) else str(Path.home())
            paths = window.create_file_dialog(webview.FileDialog.FOLDER, directory=directory, allow_multiple=False)
            return paths[0] if paths else None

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

    if hasattr(webview, "settings"):
        webview.settings["ALLOW_DOWNLOADS"] = True
    icon.run_detached()
    options = {"minimized": True} if store.read_settings(store.data_dir(), DEFAULTS)["start_minimized"] else {}
    window = webview.create_window("AudioForge Player", URL, width=1400, height=880, js_api=Bridge(), frameless=True, easy_drag=False, **options)
    state["window"] = window

    def closing():
        if state["quit"] or not store.read_settings(store.data_dir(), DEFAULTS)["close_to_tray"]:
            return True
        window.hide()
        return False

    window.events.closing += closing
    def fallback_if_unloaded():
        if state["quit"] or window.events.loaded.is_set():
            return
        windows_startup.log("WebView2 did not load the player, using the browser")
        state["browser_fallback"] = True
        quit_app()

    timeout = threading.Timer(30, fallback_if_unloaded)
    timeout.daemon = True

    def on_loaded():
        timeout.cancel()
        register_window(window)
        update_launcher.mark_started(trial)
        setup_drop()

    window.events.loaded += on_loaded
    try:
        icon_path = root.parent / "app-icon.ico"
        timeout.start()
        webview.start(gui="edgechromium", icon=str(icon_path) if icon_path.is_file() else None,
                      storage_path=str(store.cache_dir() / "webview-windows"), private_mode=False)
    except Exception as error:
        import traceback
        windows_startup.log(f"The window failed, using the browser: {error!r}\n{traceback.format_exc()}")
        state["browser_fallback"] = True
    finally:
        timeout.cancel()
        icon.stop()
    if state["browser_fallback"]:
        return run_browser(proc, trial)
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


def set_app_user_model_id():
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception as error:
        windows_startup.log(f"Could not set the AppUserModelID: {error!r}")


def main(root, args, trial):
    prepare_path(root)
    set_app_user_model_id()
    windows_startup.log(f"Starting AudioForge Player from {root} with {sys.executable} (args: {args})")
    if "--selfcheck" in args:
        return selfcheck(root)
    if "--headless" in args:
        return run_headless(root, trial)
    windows_startup.log("Windows media integration (SMTC) is unavailable in this build.")
    return run_window(root, trial, args)


def window_property():
    return f"AudioForgePlayer-{PORT}"


def register_window(window):
    import ctypes
    from ctypes import wintypes

    user = ctypes.WinDLL("user32", use_last_error=True)
    user.SetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.HANDLE]
    handle = int(window.native.Handle.ToInt64())
    if not user.SetPropW(handle, window_property(), 1):
        windows_startup.log(f"Could not register the player window: {ctypes.get_last_error()}")


def reopen_window():
    import ctypes
    from ctypes import wintypes

    user = ctypes.WinDLL("user32")
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user.GetPropW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
    user.GetPropW.restype = wintypes.HANDLE
    user.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user.SetForegroundWindow.argtypes = [wintypes.HWND]
    marker = window_property()

    @callback_type
    def visit(handle, _):
        if not user.GetPropW(handle, marker):
            return True
        user.ShowWindow(handle, 9)  # SW_RESTORE
        user.SetForegroundWindow(handle)
        return False

    user.EnumWindows(visit, 0)


def launch(root, args):
    trial = os.environ.pop(update_launcher.TRIAL, "")
    if not trial:
        handed_off = update_launcher.handoff(root, args, PORT)
        if handed_off is not None:
            return handed_off
    if "--selfcheck" in args or "--headless" in args:
        return main(root, args, trial)

    # Multiple WebView2 processes must not open the same player profile.
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create_mutex = kernel.CreateMutexW
    create_mutex.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    create_mutex.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    mutex = create_mutex(None, False, f"Local\\AudioForgePlayer-{PORT}")
    error = ctypes.get_last_error()
    if not mutex:
        raise ctypes.WinError(error)
    try:
        if error == 183:  # ERROR_ALREADY_EXISTS
            reopen_window()
            return 0
        return main(root, args, trial)
    finally:
        kernel.CloseHandle(mutex)
