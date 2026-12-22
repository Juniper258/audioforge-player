import ctypes
import os
import sys
import threading
import time
from ctypes import wintypes


def watch_windows_parent(pid):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    parent = kernel.OpenProcess(0x00100000, False, pid)
    if not parent:
        raise ctypes.WinError(ctypes.get_last_error())

    def wait():
        kernel.WaitForSingleObject(parent, 0xFFFFFFFF)
        kernel.CloseHandle(parent)
        os._exit(0)

    threading.Thread(target=wait, daemon=True).start()


def watch_parent(pid):
    if sys.platform == "win32":
        watch_windows_parent(pid)
        return

    def wait():
        while os.getppid() == pid:
            time.sleep(1)
        os._exit(0)

    threading.Thread(target=wait, daemon=True).start()


def main():
    pid, directory, port = sys.argv[1:]
    watch_parent(int(pid))
    sys.path.insert(0, directory)
    sys.path.insert(1, os.path.join(directory, "vendor"))
    import uvicorn

    uvicorn.run("audioforge.app:app", host="127.0.0.1", port=int(port), access_log=False)


if __name__ == "__main__":
    main()
