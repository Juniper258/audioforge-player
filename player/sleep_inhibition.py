import ctypes
import os
import subprocess
import sys
import threading

import platform_compat


def acquire_sleep():
    if platform_compat.is_windows():
        execution_state = ctypes.windll.kernel32.SetThreadExecutionState
        if execution_state(0x80000000 | 0x00000001):
            return lambda: execution_state(0x80000000)
    elif sys.platform.startswith("linux"):
        process = subprocess.Popen(
            ["systemd-inhibit", "--what=sleep", "--mode=block", "--who=AudioForge Player",
             "--why=Audio playback", "cat"],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )

        def release():
            process.stdin.close()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=2)

        return release
    return None


class SleepInhibitor:
    def __init__(self, acquire=acquire_sleep):
        self.acquire = acquire
        self.condition = threading.Condition()
        self.active = False
        self.closed = False
        self.worker = None

    def set_active(self, active):
        with self.condition:
            if self.closed or active == self.active:
                return
            self.active = active
            if self.worker is None:
                self.worker = threading.Thread(target=self.run, daemon=True)
                self.worker.start()
            self.condition.notify()

    def run(self):
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.active or self.closed)
                if self.closed:
                    return
            release = None
            try:
                release = self.acquire()
            except (OSError, AttributeError):
                pass
            with self.condition:
                self.condition.wait_for(lambda: not self.active or self.closed)
            if release is not None:
                try:
                    release()
                except (OSError, subprocess.SubprocessError):
                    pass

    def close(self):
        with self.condition:
            self.closed = True
            self.condition.notify()
        if self.worker:
            self.worker.join(timeout=5)


inhibitor = SleepInhibitor()


def update(props, settings):
    inhibitor.set_active(
        not os.getenv("AF_NO_SYSTEM_SERVICES") and settings.get("prevent_sleep", True)
        and bool(props.get("path")) and props.get("pause") is False and props.get("idle-active") is False
    )
