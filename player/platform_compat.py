import os
import shutil
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

IPC_NAME = "audioforge-mpv"
PIPE_PREFIX = "\\\\.\\pipe\\"
LOW_PRIORITY = 0x00004000
NO_WINDOW = 0x08000000


def is_windows():
    return sys.platform == "win32"


def process_flags(low_priority=False):
    if not is_windows():
        return {}
    return {"creationflags": NO_WINDOW | (LOW_PRIORITY if low_priority else 0)}


def lower_priority(command, level):
    if is_windows():
        return list(command)
    return ["nice", "-n", str(level), *command]


def ipc_path(cache):
    if is_windows():
        return f"{PIPE_PREFIX}{IPC_NAME}-{os.getpid()}"
    return str(Path(cache) / "mpv.sock")


def ipc_remove(path):
    if is_windows():
        return
    try:
        os.unlink(path)
    except OSError:
        pass


class PipeConnection:
    def __init__(self, path, winapi):
        self.winapi = winapi
        self.handle = winapi.CreateFile(path, 0xC0000000, 0, winapi.NULL, 3, 0x40000000, winapi.NULL)
        self.closed = False

    def _wait(self, overlapped, pending):
        winapi = self.winapi
        try:
            if pending == winapi.ERROR_IO_PENDING:
                winapi.WaitForMultipleObjects([overlapped.event], False, winapi.INFINITE)
        except BaseException:
            overlapped.cancel()
            raise
        finally:
            count, error = overlapped.GetOverlappedResult(True)
        return count, error

    def recv(self, size):
        winapi = self.winapi
        try:
            overlapped, pending = winapi.ReadFile(self.handle, size, overlapped=True)
            count, error = self._wait(overlapped, pending)
        except OSError as exc:
            if self.closed or getattr(exc, "winerror", None) in (109, 232, 995):
                return b""
            raise
        if error in (0, 234):
            return bytes(overlapped.getbuffer()[:count])
        if error in (109, 232, 995):
            return b""
        raise OSError(error, "pipe read failed")

    def sendall(self, data):
        winapi = self.winapi
        overlapped, pending = winapi.WriteFile(self.handle, data, overlapped=True)
        count, error = self._wait(overlapped, pending)
        if error or count != len(data):
            raise OSError(error, "pipe write failed")

    def close(self):
        if not self.closed:
            self.closed = True
            self.winapi.CloseHandle(self.handle)


def ipc_connect(path, proc, attempts=100, winapi=None):
    if is_windows():
        if winapi is None:
            import _winapi as winapi
        last = None
        for _ in range(attempts):
            try:
                return PipeConnection(path, winapi)
            except OSError as exc:
                last = exc
            if proc.poll() is not None:
                break
            time.sleep(0.05)
        raise last or OSError("mpv did not create its pipe")
    for _ in range(attempts):
        if os.path.exists(path) or proc.poll() is not None:
            break
        time.sleep(0.05)
    with socket.socket(socket.AF_UNIX) as probe:
        probe.connect(path)
        return probe.dup()


def trash(path):
    if is_windows():
        try:
            from send2trash import send2trash
            send2trash(str(path))
            return True
        except Exception:
            return False
    try:
        return subprocess.run(["gio", "trash", str(path)], capture_output=True).returncode == 0
    except OSError:
        return False


def reveal(path):
    if is_windows():
        subprocess.Popen(["explorer", f"/select,{path}"], **process_flags())
        return
    subprocess.Popen(["dolphin", "--select", str(path)])


def open_url(url):
    webbrowser.open(url)


def copy_to_clipboard(text):
    if is_windows():
        return _windows_clipboard(str(text))
    subprocess.run(["qdbus6", "org.kde.klipper", "/klipper", "setClipboardContents", str(text)], timeout=5)
    return True


def _windows_clipboard(text):
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    create = user32.CreateWindowExW
    create.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                       ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                       wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
    create.restype = wintypes.HWND
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    owner = create(0, "STATIC", None, 0, 0, 0, 0, 0, None, None, None, None)
    if not owner:
        return False
    if not user32.OpenClipboard(owner):
        user32.DestroyWindow(owner)
        return False
    handle = None
    try:
        if not user32.EmptyClipboard():
            return False
        buf = ctypes.create_unicode_buffer(text)
        size = ctypes.sizeof(buf)
        handle = kernel32.GlobalAlloc(0x0002, size)
        if not handle:
            return False
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            kernel32.GlobalFree(handle)
            handle = None
            return False
        ctypes.memmove(pointer, buf, size)
        kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(13, handle):
            kernel32.GlobalFree(handle)
            handle = None
            return False
        handle = None
        return True
    finally:
        user32.CloseClipboard()
        user32.DestroyWindow(owner)
        if handle:
            kernel32.GlobalFree(handle)


FOLDER_SCRIPT = (
    "Add-Type -AssemblyName System.Windows.Forms;"
    "$d = New-Object System.Windows.Forms.FolderBrowserDialog;"
    "$d.Description = $env:AF_DIALOG_TITLE; $d.SelectedPath = $env:AF_DIALOG_START;"
    "if ($d.ShowDialog() -eq 'OK') { [Console]::OutputEncoding = [Text.Encoding]::UTF8; $d.SelectedPath }"
)


def pick_folder(start, title):
    if is_windows():
        env = os.environ | {"AF_DIALOG_TITLE": title, "AF_DIALOG_START": start}
        result = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", FOLDER_SCRIPT],
                                capture_output=True, text=True, encoding="utf-8", env=env, **process_flags())
        return result.stdout.strip() if result.returncode == 0 else ""
    result = subprocess.run(["kdialog", "--getexistingdirectory", start, "--title", title],
                            capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else ""


def accent_from_dword(value):
    red, green, blue = value & 0xFF, (value >> 8) & 0xFF, (value >> 16) & 0xFF
    return "#%02x%02x%02x" % (red, green, blue)


def windows_theme(registry=None):
    try:
        if registry is None:
            import winreg as registry
        with registry.OpenKey(registry.HKEY_CURRENT_USER,
                              r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            light = registry.QueryValueEx(key, "AppsUseLightTheme")[0]
        with registry.OpenKey(registry.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\DWM") as key:
            accent = registry.QueryValueEx(key, "AccentColor")[0]
    except OSError:
        return {}
    return {"accent": accent_from_dword(accent), "dark": not light, "window": None, "view": None,
            "text": None, "font": None}


def font_families():
    if not is_windows():
        return None
    folders = [Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
               Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Fonts"]
    names = set()
    try:
        from PIL import ImageFont
    except ImportError:
        return []
    for folder in folders:
        if not folder.is_dir():
            continue
        for item in folder.iterdir():
            if item.suffix.lower() in (".ttf", ".otf"):
                try:
                    names.add(ImageFont.truetype(str(item), 10).getname()[0])
                except OSError:
                    continue
    return sorted(names, key=str.casefold)


def system_volume_supported():
    return not is_windows()


def qr_svg(url):
    binary = shutil.which("qrencode")
    if binary:
        try:
            return subprocess.run([binary, "-t", "SVG", "-m", "4", "-o", "-", url],
                                  capture_output=True, text=True, **process_flags()).stdout
        except OSError:
            return ""
    try:
        import io
        import segno
        out = io.BytesIO()
        segno.make_qr(url).save(out, kind="svg", border=4, omitsize=True,
                                light="#fff", xmldecl=False)
        return out.getvalue().decode("utf-8")
    except (ImportError, ValueError):
        return ""


def tunnel_supported():
    return is_windows() or sys.platform == "linux"
