import hashlib
import importlib.metadata
import json
import os
import platform
import re
import shlex
import shutil
import stat
import subprocess
import sys
import sysconfig
import time
from functools import lru_cache
from pathlib import Path
from threading import Lock

import store


REQUIREMENTS = Path(__file__).resolve().parents[1] / "requirements.txt"
VENV = REQUIREMENTS.parent / "venv"
OS_RELEASE = Path("/etc/os-release")
MAX_AGE = 7 * 86400
OPTIONAL_PYTHON = {"pypresence", "cutlet", "fugashi", "unidic-lite"}
ITEMS = {
    "mpv": ("mpv", "Music playback", True, "https://mpv.io/installation/"),
    "ffmpeg": ("FFmpeg", "Audio conversion and analysis", True, "https://ffmpeg.org/download.html"),
    "ffprobe": ("ffprobe", "Track durations", True, "https://ffmpeg.org/download.html"),
    "qrencode": ("qrencode", "Phone connection QR code", False, "https://fukuchi.org/works/qrencode/"),
    "cava": ("Cava", "Audio visualizer", False, "https://github.com/karlstav/cava"),
    "python": ("Python", "Player runtime", True, "https://www.python.org/downloads/"),
    "gi": ("PyGObject", "Desktop window", True, "https://pygobject.gnome.org/"),
    "gtk": ("GTK3", "Desktop window", True, "https://www.gtk.org/"),
    "webkit": ("WebKit2GTK 4.1", "Desktop web view", True, "https://webkitgtk.org/"),
    "ayatana": ("AyatanaAppIndicator", "Desktop tray icon", True, "https://ayatanaindicators.github.io/"),
    "webview2": ("WebView2", "Desktop web view", True, "https://developer.microsoft.com/microsoft-edge/webview2/"),
    "audio": ("Audio output", "Check the selected audio device and try again.", True, "https://mpv.io/manual/stable/#audio"),
    "music": ("Music folder", "Connect the music drive and check folder permissions.", True, "https://man7.org/linux/man-pages/man8/mount.8.html"),
}
MANAGERS = {
    "pacman": (("arch", "archlinux", "manjaro", "cachyos"), ["-S"],
               ("ffmpeg", "qrencode", "python", "gtk3", "webkit2gtk-4.1", "libayatana-appindicator")),
    "apt": (("debian", "ubuntu", "linuxmint"), ["install"],
            ("ffmpeg", "qrencode", "python3", "gir1.2-gtk-3.0", "gir1.2-webkit2-4.1", "gir1.2-ayatanaappindicator3-0.1")),
    "dnf": (("fedora", "rhel", "centos", "rocky", "almalinux"), ["install"],
            ("ffmpeg-free", "qrencode", "python3", "gtk3", "webkit2gtk4.1", "libayatana-appindicator-gtk3")),
    "zypper": (("suse", "sles", "opensuse", "opensuse-leap", "opensuse-tumbleweed"), ["install"],
               ("ffmpeg", "qrencode", "python3", "typelib-1_0-Gtk-3_0", "typelib-1_0-WebKit2-4_1", "typelib-1_0-AyatanaAppIndicator3-0_1")),
}
WINGET = {"mpv": "shinchiro.mpv", "ffmpeg": "Gyan.FFmpeg", "ffprobe": "Gyan.FFmpeg",
          "python": "Python.Python.3.12", "webview2": "Microsoft.EdgeWebView2Runtime"}
_check_lock = Lock()
TERMINALS = {"konsole": "-e", "gnome-terminal": "--", "xfce4-terminal": "-x",
             "alacritty": "-e", "kitty": "", "xterm": "-e"}


@lru_cache(maxsize=1)
def machine():
    try:
        return Path("/etc/machine-id").read_text().strip() or platform.node()
    except OSError:
        return platform.node()


def read_os_release(path):
    try:
        with path.open(encoding="utf-8") as handle:
            return dict(pair.split("=", 1) for pair in shlex.split(handle, comments=True) if "=" in pair)
    except (OSError, ValueError):
        return {}


def os_release():
    return read_os_release(OS_RELEASE) or read_os_release(Path("/usr/lib/os-release"))


def distro_manager(distro):
    for name in [distro.get("ID", ""), *distro.get("ID_LIKE", "").split()]:
        for manager, (ids, _, _) in MANAGERS.items():
            if name.lower() in ids:
                return manager
    return None


def detect(system, release=OS_RELEASE, flatpak=Path("/.flatpak-info")):
    if system == "Windows":
        return {"system": system, "version": platform.version(), "winget": bool(shutil.which("winget"))}
    if system != "Linux":
        return {"system": system}
    distro = os_release() if release == OS_RELEASE else read_os_release(release)
    manager = distro_manager(distro)
    return {"system": system, "distro": distro.get("ID"), "version": distro.get("VERSION_ID"),
            "family": dict(zip(MANAGERS, ("arch", "debian", "fedora", "suse"))).get(manager),
            "bundle": "flatpak" if flatpak.is_file() else "appimage" if "APPIMAGE" in os.environ else None}


def requirements():
    if not REQUIREMENTS.is_file():
        return ()
    specs = (line.partition(";")[0].strip() for line in REQUIREMENTS.read_text().splitlines()
             if os.name != "nt" or not line.endswith('; sys_platform != "win32"'))
    return tuple(spec for spec in specs if re.fullmatch(r"[a-zA-Z0-9_.-]+==[a-zA-Z0-9.+!-]+", spec))


def missing_python():
    missing = []
    for spec in requirements():
        try:
            importlib.metadata.version(spec.partition("==")[0])
        except importlib.metadata.PackageNotFoundError:
            missing.append(spec)
    return missing


def own_python():
    python = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if (VENV / "pyvenv.cfg").is_file() and python.is_file() and Path(sys.prefix).resolve() == VENV.resolve():
        return python
    return None


def pip_command(specs, python=None):
    if not specs:
        return []
    target = python or VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return [str(target), "-I", "-m", "pip", "--isolated", "install", *specs]


def python_preference(data):
    return store._read(data / "dependency-settings.json").get("python_install")


def install_python(data, decision=None):
    with _check_lock:
        python = own_python()
        if not python:
            return False
        if decision in {"always", "decline"}:
            store._write(data / "dependency-settings.json", {"python_install": decision})
        if decision not in {"install", "always"} and (decision is not None or python_preference(data) != "always"):
            return False
        command = pip_command(missing_python(), python)
        if not command:
            return True
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith("PIP_")}
        env["PIP_CONFIG_FILE"] = os.devnull
        try:
            return subprocess.run(command, env=env, timeout=180, capture_output=True).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False


def install_command(item, system, distro, *, bundle=None):
    if bundle:
        return []
    if system == "Windows":
        package = WINGET.get(item)
        return ["winget", "install", "--id", package, "--exact"] if package else []
    manager = distro_manager(distro) if system == "Linux" else None
    if not manager:
        return []
    _, args, packages = MANAGERS[manager]
    names = dict(zip(("ffmpeg", "qrencode", "python", "gtk", "webkit", "ayatana"), packages))
    names.update(mpv="mpv", cava="cava", ffprobe=names["ffmpeg"])
    bindings = dict(zip(MANAGERS, ("python-gobject", "python3-gi", "python3-gobject", "python3-gobject")))
    names["gi"] = bindings[manager]
    return ["sudo", manager, *args, names[item]] if item in names else []


def launcher(command, system, prompt=""):
    if not command:
        return []
    if system == "Windows":
        if command[0] == "winget" and not getattr(sys, "frozen", False) and shutil.which("winget"):
            return [sys.executable, __file__, "--terminal", *command]
        return []
    if system != "Linux" or not (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
        return []
    bash = shutil.which("bash")
    if not bash or not all(shutil.which(name) for name in command[:2]):
        return []
    for name, arg in TERMINALS.items():
        path = shutil.which(name)
        if path:
            return [path, *([arg] if arg else []), bash, "-c",
                    'printf "%s\n" "$1"; shift; printf -v line "%q " "$@"; '
                    'IFS= read -er -i "${line% }" -p "$ " line && bash -c "$line"; exec bash -i',
                    "audioforge", prompt, *command]
    return []


def windows_terminal(command):
    import ctypes as c
    from ctypes import wintypes as w

    class Key(c.Structure):
        _fields_ = [("down", w.BOOL), ("repeat", w.WORD), ("key", w.WORD),
                    ("scan", w.WORD), ("char", w.WCHAR), ("state", w.DWORD)]

    class Input(c.Structure):
        _fields_ = [("kind", w.WORD), ("key", Key)]

    text = subprocess.list2cmdline(command)
    events = (Input * len(text))(*(Input(1, Key(True, 1, 0, 0, char, 0)) for char in text))
    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.GetStdHandle.restype = w.HANDLE
    kernel.WriteConsoleInputW.argtypes = [w.HANDLE, c.POINTER(Input), w.DWORD, c.POINTER(w.DWORD)]
    written = w.DWORD()
    if not kernel.WriteConsoleInputW(kernel.GetStdHandle(-10), events, len(events), c.byref(written)):
        print(text, flush=True)
    subprocess.call([os.environ.get("COMSPEC", "cmd.exe"), "/D"])


def install(item, data, prompt):
    if item not in ITEMS or not any(entry["id"] == item for entry in read(data).get("items", [])):
        return False
    system = platform.system()
    info = detect(system)
    command = install_command(item, system, os_release() if system == "Linux" else {}, bundle=info.get("bundle"))
    argv = launcher(command, system, prompt)
    if not argv:
        return False
    try:
        kwargs = {"creationflags": subprocess.CREATE_NEW_CONSOLE} if system == "Windows" else {"start_new_session": True}
        subprocess.Popen(argv, **kwargs)
    except OSError:
        return False
    return True


def _stat(path):
    try:
        return os.stat(path) if path else None
    except OSError:
        return None


@lru_cache(maxsize=1)
def python_paths():
    return tuple(sorted({sysconfig.get_path("purelib"), sysconfig.get_path("platlib"), *
                         (path for path in sys.path if path.endswith(("site-packages", "dist-packages")))}))


def _inventory(system, folders, desktop, info=None):
    binaries = {name: shutil.which(name) for name in ("mpv", "ffmpeg", "ffprobe", "qrencode")}
    if system == "Linux":
        binaries["cava"] = shutil.which("cava")
    if system == "Windows" and not binaries["qrencode"]:
        try:
            import segno
        except ImportError:
            pass
        else:
            binaries["qrencode"] = segno.__file__
    signatures = {}
    for name, path in binaries.items():
        info = _stat(path)
        signatures[name] = (path, info.st_size, info.st_mtime_ns) if info else None
    directories = {path: _stat(path) for path in folders}
    info = detect(system) if info is None else info
    paths = [REQUIREMENTS, *python_paths()]
    native_missing = os.getenv("AF_DESKTOP_MISSING") if desktop else None
    if desktop and system == "Linux":
        paths.extend(_typelib_paths())
    signature = [2, machine(), info, sys.executable, sys.version_info[:3], desktop, native_missing, signatures,
                 [getattr(_stat(path), "st_mtime_ns", None) for path in paths],
                 os.getenv("DISPLAY"), os.getenv("WAYLAND_DISPLAY"),
                 [(p, s.st_dev if s else None) for p, s in directories.items()]]
    if desktop and system == "Windows":
        signature.append(_webview2())
    fingerprint = hashlib.sha256(json.dumps(signature, sort_keys=True).encode()).hexdigest()
    return fingerprint, signatures, directories


def readable(path):
    info = _stat(path)
    return bool(info and stat.S_ISDIR(info.st_mode) and os.access(path, os.R_OK | os.X_OK))


def _mount_path(field):
    return Path(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), field))


def _mounts(directories, old):
    try:
        lines = Path("/proc/self/mountinfo").read_text().splitlines()
    except OSError:
        return {}, False
    mounted = {_mount_path(line.split()[4]) for line in lines}
    try:
        lines = Path("/etc/fstab").read_text().splitlines()
    except OSError:
        lines = []
    configured = {_mount_path(fields[1]) for line in lines
                  if len(fields := line.partition("#")[0].split()) >= 3 and fields[1].startswith("/")}
    expected = {}
    missing = False
    for folder in directories:
        try:
            path = Path(folder).resolve()
        except (OSError, RuntimeError):
            path = Path(folder).absolute()
        ancestors = (path, *path.parents)
        candidates = (mounted | configured).intersection(ancestors)
        if folder in old and Path(old[folder]) in ancestors:
            candidates.add(Path(old[folder]))
        target = max(candidates, key=lambda p: (len(p.parts), p in mounted), default=None)
        if target:
            expected[folder] = str(target)
            missing |= target not in mounted
    return expected, missing


def _audio(path):
    try:
        result = subprocess.run([path, "--no-config", "--audio-device=help"], capture_output=True,
                                text=True, errors="replace", timeout=2.5)
    except (OSError, subprocess.SubprocessError):
        return False
    devices = re.findall(r"^\s*'([^']+)'\s+\(", result.stdout, re.M)
    return result.returncode == 0 and any(device not in {"auto", "null"} for device in devices)


def _webview2():
    import winreg

    key = r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for access in (winreg.KEY_READ, winreg.KEY_READ | winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, key, access=access) as handle:
                    version, _ = winreg.QueryValueEx(handle, "pv")
                    if version and version != "0.0.0.0":
                        return True
            except OSError:
                continue
    return False


def _typelib_paths():
    paths = [Path(path) for path in os.getenv("GI_TYPELIB_PATH", "").split(os.pathsep) if path]
    triplet = sysconfig.get_config_var("MULTIARCH")
    for base in (Path("/usr/lib"), Path("/usr/lib64"), Path("/usr/local/lib"), Path("/app/lib")):
        paths.append(base / "girepository-1.0")
        if triplet:
            paths.append(base / triplet / "girepository-1.0")
    return paths


def _typelibs():
    paths = _typelib_paths()
    return {item for item, typelib in {"gtk": "Gtk-3.0", "webkit": "WebKit2-4.1",
                                       "ayatana": "AyatanaAppIndicator3-0.1"}.items()
            if not any((path / (typelib + ".typelib")).is_file() for path in paths)}


def read(data):
    return store._read(data / "health.json")


def check(data, folders, *, force=False, failure=None, desktop=False):
    with _check_lock:
        return _check(data, folders, force, failure, desktop)


def _check(data, folders, force, failure, desktop):
    system = platform.system()
    info = detect(system)
    fingerprint, binaries, directories = _inventory(system, folders, desktop, info)
    old = read(data)
    now = time.time()
    checked_at = old.get("checked_at")
    if (not (force or failure) and old.get("fingerprint") == fingerprint
            and isinstance(checked_at, (int, float)) and 0 <= now - checked_at < MAX_AGE):
        return old
    missing = {name for name, signature in binaries.items() if not signature}
    python_missing = missing_python()
    definitions = ITEMS | {
        name: (name, "Python dependency", name not in OPTIONAL_PYTHON, f"https://pypi.org/project/{name}/")
        for spec in python_missing if (name := spec.partition("==")[0])
    }
    missing.update(definitions.keys() - ITEMS.keys())
    if system == "Windows" and sys.version_info < (3, 12):
        missing.add("python")
    if desktop and system == "Linux":
        missing.update(_typelibs())
        native_missing = os.getenv("AF_DESKTOP_MISSING")
        if native_missing in {"gi", "gtk", "webkit", "ayatana"}:
            missing.add(native_missing)
    if desktop and system == "Windows" and not _webview2():
        missing.add("webview2")
    mounts, unmounted = _mounts(directories, old.get("mounts", {})) if system == "Linux" else ({}, False)
    if unmounted or any(not readable(path) for path in directories):
        missing.add("music")
    if binaries["mpv"] and not _audio(binaries["mpv"][0]):
        missing.add("audio")
    if failure in {"audio", "music"} and (failure != "audio" or binaries["mpv"]):
        missing.add(failure)
    distro = os_release() if system == "Linux" else {}
    items = []
    for item in definitions:
        if item not in missing:
            continue
        name, purpose, critical, link = definitions[item]
        if item == "music" and system == "Windows":
            link = "https://learn.microsoft.com/en-us/troubleshoot/windows-server/backup-and-storage/troubleshoot-disk-management"
        command = install_command(item, system, distro, bundle=info.get("bundle"))
        if info.get("bundle") and item in ITEMS and item not in {"audio", "music"}:
            link = ""
        items.append({"id": item, "name": name, "purpose": purpose, "severity": "critical" if critical else "optional",
                      "command": subprocess.list2cmdline(command) if system == "Windows" else shlex.join(command),
                      "link": link, "installable": bool(launcher(command, system))})
    result = {"fingerprint": fingerprint, "checked_at": now, "mounts": mounts,
              "platform": info, "python_missing": python_missing,
              "critical": any(item["severity"] == "critical" for item in items), "items": items}
    store._write(data / "health.json", result)
    return result


def python_status(data, result):
    specs = result.get("python_missing", [])
    python = own_python()
    command = pip_command(specs, python)
    return {"count": len(specs), "can_install": bool(python), "preference": python_preference(data),
            "command": subprocess.list2cmdline(command) if os.name == "nt" else shlex.join(command)}


if __name__ == "__main__" and sys.argv[1:2] == ["--terminal"]:
    windows_terminal(sys.argv[2:])
elif __name__ == "__main__":
    data = store.data_dir()
    store.ensure_data_dir(data)
    settings = store.read_settings(data, {})
    folders = dict.fromkeys(p for p in [settings.get("current"), *(settings.get("folders") or [])] if p)
    desktop = "--desktop" in sys.argv[1:]
    decision = next((arg for arg in ("install", "always", "decline") if "--" + arg in sys.argv[1:]), None)
    result = check(data, folders, force="--bootstrap" not in sys.argv[1:] and decision is None, desktop=desktop)
    if decision or ("--bootstrap" in sys.argv[1:] and result.get("python_missing")
                    and python_preference(data) == "always"):
        if install_python(data, decision):
            result = check(data, folders, force=True, desktop=desktop)
    print(json.dumps(result | {"python": python_status(data, result)}, indent=2))
