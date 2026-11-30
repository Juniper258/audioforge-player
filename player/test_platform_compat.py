import subprocess
import sys

import pytest

import platform_compat


class FakeOverlapped:
    def __init__(self, data):
        self.data = data
        self.event = 1

    def GetOverlappedResult(self, wait):
        return len(self.data), 0

    def getbuffer(self):
        return memoryview(self.data)

    def cancel(self):
        pass


class FakeWinApi:
    NULL = 0
    INFINITE = -1
    ERROR_IO_PENDING = 997

    def __init__(self, fail=0):
        self.fail = fail
        self.written = []
        self.closed = []

    def CreateFile(self, *args):
        if self.fail:
            self.fail -= 1
            raise FileNotFoundError("no pipe yet")
        return 7

    def ReadFile(self, handle, size, overlapped):
        return FakeOverlapped(b'{"event":"idle"}\n'), self.ERROR_IO_PENDING

    def WriteFile(self, handle, data, overlapped):
        self.written.append(bytes(data))
        return FakeOverlapped(bytes(data)), 0

    def WaitForMultipleObjects(self, handles, wait_all, timeout):
        return 0

    def CloseHandle(self, handle):
        self.closed.append(handle)


class Proc:
    def poll(self):
        return None


@pytest.fixture
def windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")


def test_linux_defaults(tmp_path):
    assert not platform_compat.is_windows()
    assert platform_compat.ipc_path(tmp_path) == str(tmp_path / "mpv.sock")
    assert platform_compat.process_flags() == {}
    assert platform_compat.lower_priority(["ffmpeg", "-i", "x"], 5) == ["nice", "-n", "5", "ffmpeg", "-i", "x"]
    assert platform_compat.system_volume_supported()
    assert platform_compat.tunnel_supported()


def test_windows_paths_and_flags(windows, tmp_path):
    assert platform_compat.ipc_path(tmp_path).startswith("\\\\.\\pipe\\audioforge-mpv-")
    assert platform_compat.process_flags() == {"creationflags": platform_compat.NO_WINDOW}
    assert platform_compat.process_flags(True)["creationflags"] & platform_compat.LOW_PRIORITY
    assert platform_compat.lower_priority(["ffmpeg"], 5) == ["ffmpeg"]
    assert not platform_compat.system_volume_supported()
    assert not platform_compat.tunnel_supported()
    assert platform_compat.copy_to_clipboard("x") is False


def test_pipe_connection_round_trip(windows):
    api = FakeWinApi(fail=2)
    connection = platform_compat.ipc_connect("\\\\.\\pipe\\x", Proc(), attempts=5, winapi=api)
    assert connection.recv(65536) == b'{"event":"idle"}\n'
    connection.sendall(b"{}\n")
    assert api.written == [b"{}\n"]
    connection.close()
    connection.close()
    assert api.closed == [7]


def test_pipe_connect_gives_up(windows):
    with pytest.raises(OSError):
        platform_compat.ipc_connect("\\\\.\\pipe\\x", Proc(), attempts=2, winapi=FakeWinApi(fail=9))


def test_windows_trash_uses_send2trash(windows, monkeypatch, tmp_path):
    calls = []
    module = type(sys)("send2trash")
    module.send2trash = calls.append
    monkeypatch.setitem(sys.modules, "send2trash", module)
    assert platform_compat.trash(tmp_path / "a.flac")
    assert calls == [str(tmp_path / "a.flac")]


def test_windows_trash_failure_is_false(windows, monkeypatch):
    module = type(sys)("send2trash")

    def boom(path):
        raise OSError("locked")

    module.send2trash = boom
    monkeypatch.setitem(sys.modules, "send2trash", module)
    assert platform_compat.trash("x") is False


def test_windows_reveal_selects_file(windows, monkeypatch):
    seen = []
    monkeypatch.setattr(subprocess, "Popen", lambda command, **kw: seen.append((command, kw)))
    platform_compat.reveal("C:\\Music\\a.flac")
    assert seen[0][0] == ["explorer", "/select,C:\\Music\\a.flac"]
    assert seen[0][1]["creationflags"] == platform_compat.NO_WINDOW


def test_linux_trash_and_reveal_commands(monkeypatch):
    seen = []
    monkeypatch.setattr(subprocess, "run", lambda command, **kw: seen.append(command) or subprocess.CompletedProcess(command, 0))
    monkeypatch.setattr(subprocess, "Popen", lambda command, **kw: seen.append(command))
    assert platform_compat.trash("/m/a.flac")
    platform_compat.reveal("/m/a.flac")
    assert seen == [["gio", "trash", "/m/a.flac"], ["dolphin", "--select", "/m/a.flac"]]


def test_windows_folder_dialog_returns_selection(windows, monkeypatch):
    def run(command, **kw):
        assert command[0] == "powershell" and kw["env"]["AF_DIALOG_START"] == "C:\\Users"
        return subprocess.CompletedProcess(command, 0, stdout="D:\\Music\r\n")

    monkeypatch.setattr(subprocess, "run", run)
    assert platform_compat.pick_folder("C:\\Users", "Choose") == "D:\\Music"


def test_windows_theme_reads_registry():
    class Key:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class Registry:
        HKEY_CURRENT_USER = 1

        def OpenKey(self, root, path):
            return Key()

        def QueryValueEx(self, key, name):
            return ({"AppsUseLightTheme": 0, "AccentColor": 0xFFB16300}[name], 4)

    theme = platform_compat.windows_theme(Registry())
    assert theme["dark"] is True
    assert theme["accent"] == "#00" + "63" + "b1"


def test_windows_theme_without_registry_is_empty():
    class Broken:
        HKEY_CURRENT_USER = 1

        def OpenKey(self, *args):
            raise OSError

    assert platform_compat.windows_theme(Broken()) == {}


def test_qr_falls_back_to_segno(monkeypatch):
    monkeypatch.setattr(platform_compat.shutil, "which", lambda name: None)
    segno = pytest.importorskip("segno")
    assert "<svg" in platform_compat.qr_svg("http://192.168.1.2:47662/listen")
    assert segno
