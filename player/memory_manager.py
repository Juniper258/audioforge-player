"""Keeps the player's own memory footprint low.

Audio and video are decoded by mpv in a separate process, so trimming this
process (the web server) never interrupts playback. A background thread
periodically runs the garbage collector and returns unused pages to the
operating system, and drops optional in-memory caches when the process is
under real pressure. Works on Windows (psapi/heapmin) and Linux (malloc_trim).
"""
import ctypes
import gc
import os
import sys
import threading
import time
from ctypes import wintypes

import platform_compat

CHECK_SECONDS = max(5, int(os.getenv("AF_MEM_CHECK_S", "60")))
SOFT_LIMIT_MB = max(16, int(os.getenv("AF_MEM_SOFT_MB", "180")))
HARD_LIMIT_MB = max(SOFT_LIMIT_MB, int(os.getenv("AF_MEM_HARD_MB", "512")))
SOFT_INTERVAL = 300
HARD_INTERVAL = 120

_lock = threading.Lock()
_state = {"started": False, "thread": None, "last_soft": 0.0, "last_hard": 0.0, "trims": 0}


class _ProcessMemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def _memory_bytes():
    """(working set, committed) for this process, or (0, 0) if unavailable."""
    if not platform_compat.is_windows():
        try:
            with open("/proc/self/status", encoding="ascii") as file:
                values = {line.split(":", 1)[0]: int(line.split()[1]) * 1024
                          for line in file if line.startswith(("VmRSS:", "VmData:"))}
            return values.get("VmRSS", 0), values.get("VmData", 0)
        except (OSError, ValueError, IndexError):
            return 0, 0
    try:
        counters = _ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessMemoryCounters), wintypes.DWORD]
        handle = kernel32.GetCurrentProcess()
        if not psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
            return 0, 0
        return int(counters.WorkingSetSize), int(counters.PagefileUsage)
    except (OSError, AttributeError):
        return 0, 0


def _trim():
    """Return free pages to the OS. Safe to call from any thread."""
    if not platform_compat.is_windows():
        try:
            ctypes.CDLL("libc.so.6").malloc_trim(0)
        except (OSError, AttributeError):
            pass
        return
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.SetProcessWorkingSetSize.argtypes = [wintypes.HANDLE, ctypes.c_size_t, ctypes.c_size_t]
        kernel32.SetProcessWorkingSetSize.restype = wintypes.BOOL
        kernel32.SetProcessWorkingSetSize(kernel32.GetCurrentProcess(),
                                          ctypes.c_size_t(-1), ctypes.c_size_t(-1))
    except (OSError, AttributeError):
        pass
    try:
        ctypes.WinDLL("ucrtbase")._heapmin()
    except (OSError, AttributeError):
        pass


def _playing():
    try:
        import playback
        props = playback.mpv.props
        return bool(props.get("path")) and not props.get("pause") and not props.get("idle-active")
    except Exception:
        return False


def _drop_optional_caches():
    """Let recomputable indexes be rebuilt on demand instead of staying resident."""
    modules = sys.modules
    analysis = modules.get("analysis")
    if analysis is not None:
        analysis._emb_cache = {"key": None, "paths": [], "mat": None}
    assistant = modules.get("playlist_assistant")
    if assistant is not None:
        assistant._CACHE = (None, None)
    recs = modules.get("recommendations")
    if recs is not None:
        recs._mix_cache = {"key": None, "data": []}
        recs._artdisc_cache = {}


def trim_now(clear_caches=False):
    gc.collect()
    if clear_caches:
        _drop_optional_caches()
    _trim()
    with _lock:
        _state["trims"] += 1


def status():
    working, committed = _memory_bytes()
    with _lock:
        return {"working_set_mb": round(working / 1048576, 1),
                "committed_mb": round(committed / 1048576, 1),
                "trims": _state["trims"]}


def _loop():
    while True:
        time.sleep(CHECK_SECONDS)
        try:
            import player_state
            if not player_state.settings().get("low_memory", True) or _playing():
                continue
            working, committed = _memory_bytes()
            working_mb = working / 1048576
            committed_mb = committed / 1048576
            now = time.monotonic()
            heavy = working_mb >= HARD_LIMIT_MB or committed_mb >= HARD_LIMIT_MB * 2
            with _lock:
                last_hard = _state["last_hard"]
                last_soft = _state["last_soft"]
            if heavy:
                if now - last_hard < HARD_INTERVAL:
                    continue
                trim_now(clear_caches=True)
                with _lock:
                    _state["last_hard"] = _state["last_soft"] = now
            elif working_mb >= SOFT_LIMIT_MB:
                if now - last_soft < SOFT_INTERVAL:
                    continue
                trim_now()
                with _lock:
                    _state["last_soft"] = now
        except Exception:
            pass


def start():
    with _lock:
        if _state["started"]:
            return
        _state["started"] = True
        thread = threading.Thread(target=_loop, daemon=True, name="memory-manager")
        _state["thread"] = thread
    thread.start()
