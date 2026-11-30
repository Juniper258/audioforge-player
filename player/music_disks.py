import ntpath
import os
import re
import stat
from pathlib import Path

MOUNTINFO = Path("/proc/self/mountinfo")
WINDOWS = os.name == "nt"


def _unescape(value):
    return re.sub(r"\\([0-7]{3})", lambda match: chr(int(match[1], 8)), value)


def path_key(path, paths=os.path):
    return paths.normcase(paths.normpath(path))


def relative(path, root, paths=os.path):
    try:
        value = paths.relpath(path, root)
    except ValueError:
        return None
    if value == paths.pardir or value.startswith(paths.pardir + paths.sep):
        return None
    return value


def device_number(path):
    device = os.stat(path).st_dev
    return os.major(device), os.minor(device)


def readable(path):
    try:
        with os.scandir(path) as entries:
            next(entries, None)
        return True
    except OSError:
        return False


def linux_ids():
    devices = {}
    for kind in ("uuid", "partuuid", "label"):
        try:
            entries = list(Path(f"/dev/disk/by-{kind}").iterdir())
        except OSError:
            continue
        for entry in entries:
            try:
                info = entry.stat()
            except OSError:
                continue
            if stat.S_ISBLK(info.st_mode):
                number = os.major(info.st_rdev), os.minor(info.st_rdev)
                raw = os.fsencode(entry.name)
                decoded = re.sub(rb"\\x([0-9a-fA-F]{2})", lambda match: bytes([int(match[1], 16)]), raw)
                devices.setdefault(number, {})[kind] = os.fsdecode(decoded)
    return devices


def configured_mounts():
    try:
        lines = Path("/etc/fstab").read_text(errors="surrogateescape").splitlines()
    except OSError:
        return []
    return [os.path.realpath(_unescape(fields[1])) for line in lines
            if len(fields := line.partition("#")[0].split()) >= 3 and fields[1].startswith("/")]


def linux_volumes():
    identifiers = linux_ids()
    try:
        lines = MOUNTINFO.read_text(errors="surrogateescape").splitlines()
    except OSError:
        return []
    volumes = []
    for line in lines:
        left, sep, right = line.partition(" - ")
        fields, fs = left.split(), right.split()
        if not sep or len(fields) < 6 or len(fs) < 2:
            continue
        number = tuple(map(int, fields[2].split(":")))
        root, mount, source = map(_unescape, (fields[3], fields[4], fs[1]))
        ids = identifiers.get(number)
        if not ids and source.startswith("/dev/"):
            try:
                dev = os.stat(source).st_rdev
                ids = identifiers.get((os.major(dev), os.minor(dev)))
            except OSError:
                pass
        volumes.append((mount, root, number, ids or {}))
    return volumes


def windows_volumes():
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    get_guid = kernel.GetVolumeNameForVolumeMountPointW
    get_guid.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
    get_info = kernel.GetVolumeInformationW
    get_info.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD,
                         ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
                         ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR, wintypes.DWORD]
    mask = kernel.GetLogicalDrives()
    volumes = {}
    for index in range(26):
        if not mask & (1 << index):
            continue
        root = f"{chr(65 + index)}:\\"
        guid, label = ctypes.create_unicode_buffer(1024), ctypes.create_unicode_buffer(261)
        serial = wintypes.DWORD()
        if get_guid(root, guid, len(guid)):
            get_info(root, label, len(label), None, None, None, None, 0)
            volumes[root] = (guid.value.lower(), label.value)
        elif get_info(root, label, len(label), ctypes.byref(serial), None, None, None, 0):
            volumes[root] = (f"serial:{serial.value:08x}", label.value)
    find_first = kernel.FindFirstVolumeW
    find_first.argtypes = [wintypes.LPWSTR, wintypes.DWORD]
    find_first.restype = wintypes.HANDLE
    find_next = kernel.FindNextVolumeW
    find_next.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD]
    find_close = kernel.FindVolumeClose
    find_close.argtypes = [wintypes.HANDLE]
    get_paths = kernel.GetVolumePathNamesForVolumeNameW
    get_paths.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    handle = find_first(guid, len(guid))
    if handle not in (None, ctypes.c_void_p(-1).value):
        try:
            while True:
                needed = wintypes.DWORD()
                get_paths(guid, None, 0, ctypes.byref(needed))
                names = ctypes.create_unicode_buffer(max(needed.value, 1))
                if get_paths(guid, names, len(names), ctypes.byref(needed)):
                    label.value = ""
                    get_info(guid, label, len(label), None, None, None, None, 0)
                    for name in names[:].split("\0"):
                        if name:
                            volumes.setdefault(name, (guid.value.lower(), label.value))
                if not find_next(handle, guid, len(guid)):
                    break
        finally:
            find_close(handle)
    return volumes


def watch_windows_mounts(on_change):
    import ctypes
    from ctypes import wintypes

    user = ctypes.WinDLL("user32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    result = ctypes.c_ssize_t
    proc_type = ctypes.WINFUNCTYPE(result, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    default = user.DefWindowProcW
    default.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    default.restype = result

    @proc_type
    def dispatch(window, message, wparam, lparam):
        if message == 0x0219 and wparam in (0x0007, 0x8000, 0x8004):
            on_change()
        return default(window, message, wparam, lparam)

    class WindowClass(ctypes.Structure):
        _fields_ = [("style", wintypes.UINT), ("proc", proc_type), ("class_extra", ctypes.c_int),
                    ("window_extra", ctypes.c_int), ("instance", wintypes.HINSTANCE), ("icon", wintypes.HANDLE),
                    ("cursor", wintypes.HANDLE), ("background", wintypes.HANDLE), ("menu", wintypes.LPCWSTR),
                    ("name", wintypes.LPCWSTR)]

    module = kernel.GetModuleHandleW
    module.argtypes = [wintypes.LPCWSTR]
    module.restype = wintypes.HINSTANCE
    register = user.RegisterClassW
    register.argtypes = [ctypes.POINTER(WindowClass)]
    create = user.CreateWindowExW
    create.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                       ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
                       wintypes.HINSTANCE, wintypes.LPVOID]
    create.restype = wintypes.HWND
    get_message = user.GetMessageW
    get_message.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    send_message = user.DispatchMessageW
    send_message.argtypes = [ctypes.POINTER(wintypes.MSG)]
    name = "AudioForgeMusicDisks"
    instance = module(None)
    window_class = WindowClass(proc=dispatch, instance=instance, name=name)
    if not register(ctypes.byref(window_class)):
        raise ctypes.WinError(ctypes.get_last_error())
    if not create(0, name, name, 0, 0, 0, 0, 0, None, None, instance, None):
        raise ctypes.WinError(ctypes.get_last_error())
    message = wintypes.MSG()
    while get_message(ctypes.byref(message), None, 0, 0) > 0:
        send_message(ctypes.byref(message))


class MusicDisks:
    def __init__(self):
        self.roots = {}
        self.labels = []

    def resolve(self, path):
        paths = ntpath if WINDOWS else os.path
        for folder, target in sorted(self.roots.items(), key=lambda pair: len(pair[0]), reverse=True):
            suffix = relative(path, folder, paths)
            if suffix is not None:
                return None if target is None else target if suffix == "." else paths.join(target, suffix)
        return path

    def refresh(self, folders, records):
        paths = ntpath if WINDOWS else os.path
        volumes = ([(root, "\\", None, {"volume": guid, "label": label})
                    for root, (guid, label) in windows_volumes().items()] if WINDOWS else linux_volumes())
        expected = [] if WINDOWS else configured_mounts()
        roots, labels = {}, []
        records = {folder: records[folder] for folder in folders if folder in records}
        for folder in folders:
            real = folder if WINDOWS else os.path.realpath(folder)
            candidates = sorted((v for v in volumes if relative(real, v[0], paths) is not None),
                                key=lambda v: len(v[0]), reverse=True)
            try:
                number = None if WINDOWS else device_number(real)
                original = next((v for v in candidates if v[2] == number), None)
            except OSError:
                original = None
            record = records.get(folder)
            keys = ("volume", "uuid", "partuuid")
            key = next((k for k in keys if record and record.get(k)), None)
            target = None
            if original:
                mount, root, _, ids = original
                location = paths.normpath(paths.join(root, relative(real, mount, paths)))
            else:
                mount, ids, location = "", {}, None
            shadowed = any(len(point) > len(mount) and relative(real, point, paths) is not None
                           for point in expected)
            matches = key and ids.get(key) == record[key] and paths.normcase(location) == paths.normcase(record["relative"])
            if (matches or (not key and not shadowed)) and readable(folder):
                target = folder
                if not key and any(ids.get(k) for k in keys):
                    records[folder] = ids | {"relative": location}
            elif key:
                for mount, root, number, ids in volumes:
                    if ids.get(key) != record[key]:
                        continue
                    suffix = relative(record["relative"], root, paths)
                    if suffix is None:
                        continue
                    candidate = paths.normpath(paths.join(mount, suffix))
                    try:
                        if (WINDOWS or device_number(candidate) == number) and readable(candidate):
                            target = candidate
                            break
                    except OSError:
                        continue
            roots[folder] = target
            if target is None:
                labels.append((record or {}).get("label") or paths.basename(folder) or folder)
        self.roots = roots
        self.labels = sorted(set(labels))
        return records
