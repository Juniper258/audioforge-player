import stat
import subprocess
import threading

import pytest

import requirements_check as health


@pytest.mark.parametrize(("distro", "command"), [
    ({"ID": "cachyos", "ID_LIKE": "arch"}, ["sudo", "pacman", "-S", "mpv"]),
    ({"ID": "linuxmint", "ID_LIKE": "ubuntu debian"}, ["sudo", "apt", "install", "mpv"]),
    ({"ID": "fedora"}, ["sudo", "dnf", "install", "mpv"]),
    ({"ID": "opensuse-tumbleweed", "ID_LIKE": "suse"}, ["sudo", "zypper", "install", "mpv"]),
])
def test_package_manager(distro, command):
    assert health.install_command("mpv", "Linux", distro) == command


def test_cached_check(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    music = tmp_path / "music"
    music.mkdir()
    binary = tmp_path / "mpv"
    binary.touch()
    monkeypatch.setattr(health.shutil, "which", lambda name: str(binary) if name == "mpv" else None)
    monkeypatch.setattr(threading.Thread, "start", lambda self: pytest.fail("started a thread"))
    calls = []

    def probe(args, **kwargs):
        assert kwargs["timeout"] <= 3
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "List of detected audio devices:\n  'auto' (Autoselect)\n  'alsa/default' (Default)")

    monkeypatch.setattr(health.subprocess, "run", probe)
    monkeypatch.setattr(health.time, "time", lambda: 1000000)
    first = health.check(data, [str(music)])
    assert first["critical"]
    assert "mpv" not in {item["id"] for item in first["items"]}
    assert health.check(data, [str(music)]) == first
    assert len(calls) == 1
    assert stat.S_IMODE((data / "health.json").stat().st_mode) == 0o600
    binary.write_text("changed")
    assert health.check(data, [str(music)])["fingerprint"] != first["fingerprint"]
    assert len(calls) == 2
    monkeypatch.setattr(health.time, "time", lambda: 1000000 + 7 * 86400 + 1)
    health.check(data, [str(music)])
    assert len(calls) == 3
    result = health.check(data, [str(music)], failure="audio")
    assert "audio" in {item["id"] for item in result["items"]}
    assert len(calls) == 4


def test_windows_commands():
    assert health.install_command("mpv", "Windows", {}) == ["winget", "install", "--id", "shinchiro.mpv", "--exact"]
    assert health.install_command("webview2", "Windows", {})[-2] == "Microsoft.EdgeWebView2Runtime"
    assert health.install_command("unknown", "Windows", {}) == []


def test_install_requires_known_missing_item_and_passes_fixed_argv(tmp_path, monkeypatch):
    health.store._write(tmp_path / "health.json", {"items": [{"id": "qrencode"}]})
    monkeypatch.setattr(health.platform, "system", lambda: "Linux")
    monkeypatch.setattr(health, "os_release", lambda: {"ID_LIKE": "arch"})
    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.setattr(health.shutil, "which", lambda name: "/bin/" + name if name in {"sudo", "pacman", "kitty", "bash"} else None)
    starts = []
    monkeypatch.setattr(health.subprocess, "Popen", lambda argv, **kwargs: starts.append((argv, kwargs)))
    assert not health.install("unknown", tmp_path, "Confirm?")
    assert not health.install("mpv", tmp_path, "Confirm?")
    assert health.install("qrencode", tmp_path, "Confirm?")
    argv, kwargs = starts[0]
    assert argv[0] == "/bin/kitty"
    assert argv[-5:] == ["Confirm?", "sudo", "pacman", "-S", "qrencode"]
    assert kwargs == {"start_new_session": True}


def test_music_device_changes_fingerprint(tmp_path, monkeypatch):
    music = str(tmp_path)
    info = tmp_path.stat()
    monkeypatch.setattr(health.shutil, "which", lambda name: None)
    before, _, _ = health._inventory("Linux", [music], False)
    monkeypatch.setattr(health, "_stat", lambda path: type("Stat", (), {"st_dev": info.st_dev + 1})() if path == music else None)
    after, _, _ = health._inventory("Linux", [music], False)
    assert before != after


def test_unmounted_music_even_with_readable_mountpoint(tmp_path, monkeypatch):
    folder = tmp_path / "disk" / "songs"
    folder.mkdir(parents=True)
    mount = folder.parent
    files = {"/proc/self/mountinfo": "1 0 0:1 / / rw - tmpfs tmpfs rw",
             "/etc/fstab": f"UUID=test {mount} ext4 defaults 0 0"}
    monkeypatch.setattr(health.Path, "read_text", lambda path: files[str(path)])
    expected, missing = health._mounts([str(folder)], {})
    assert expected == {str(folder): str(mount)}
    assert missing
    files["/proc/self/mountinfo"] += f"\n2 1 8:1 / {mount} rw - ext4 test rw"
    assert health._mounts([str(folder)], expected) == (expected, False)


@pytest.mark.parametrize(("like", "family"), [
    ("arch", "arch"), ("ubuntu debian", "debian"), ("rhel fedora", "fedora"), ("suse", "suse"),
])
def test_detect_fake_release(tmp_path, like, family):
    release = tmp_path / "os-release"
    release.write_text(f'ID=derivative\nID_LIKE="{like}"\nVERSION_ID="42"\n')
    assert health.detect("Linux", release, tmp_path / "absent")["family"] == family


@pytest.mark.parametrize("bundle", ["flatpak", "appimage"])
def test_bundle_disables_system_commands(tmp_path, monkeypatch, bundle):
    marker = tmp_path / ".flatpak-info"
    monkeypatch.delenv("APPIMAGE", raising=False)
    if bundle == "flatpak":
        marker.touch()
    else:
        monkeypatch.setenv("APPIMAGE", "/app/player.AppImage")
    info = health.detect("Linux", tmp_path / "absent", marker)
    assert info["bundle"] == bundle
    assert health.install_command("mpv", "Linux", {"ID": "arch"}, bundle=info["bundle"]) == []


def test_python_install_decisions(tmp_path, monkeypatch):
    req = tmp_path / "requirements.txt"
    req.write_text("mutagen==1.48.1\n")
    monkeypatch.setattr(health, "REQUIREMENTS", req)
    monkeypatch.setattr(health, "missing_python", lambda: ["mutagen==1.48.1"])
    python = tmp_path / "venv/bin/python"
    calls = []
    monkeypatch.setattr(health, "own_python", lambda: None)
    monkeypatch.setattr(health.subprocess, "run", lambda argv, **kwargs: calls.append(argv) or subprocess.CompletedProcess(argv, 0))
    assert not health.install_python(tmp_path, "always")
    monkeypatch.setattr(health, "own_python", lambda: python)
    assert not health.install_python(tmp_path, None)
    assert not health.install_python(tmp_path, "decline")
    assert calls == []
    assert health.install_python(tmp_path, "always")
    assert health.install_python(tmp_path)
    assert calls == [[str(python), "-I", "-m", "pip", "--isolated", "install", "mutagen==1.48.1"]] * 2
    assert health.python_preference(tmp_path) == "always"


def test_desktop_opens_browser_if_native_import_fails(monkeypatch):
    import runpy
    from pathlib import Path

    desktop = runpy.run_path(str(Path(health.__file__).parents[1] / "player-app"))
    scope = desktop["main"].__globals__
    def unavailable():
        raise ImportError("WebKit2")
    monkeypatch.setitem(scope, "load_desktop", unavailable)
    monkeypatch.setitem(scope, "start_server", lambda: None)
    opened = []
    monkeypatch.setattr(health.subprocess, "Popen", lambda argv: opened.append(argv))
    monkeypatch.delenv("AF_BROWSER_MODE", raising=False)
    desktop["main"]()
    assert opened == [["xdg-open", "http://localhost:47661/"]]


def test_no_venv_command_targets_app(tmp_path, monkeypatch):
    monkeypatch.setattr(health, "VENV", tmp_path / "venv")
    monkeypatch.setattr(health, "own_python", lambda: None)
    status = health.python_status(tmp_path, {"python_missing": ["mutagen==1.48.1"]})
    assert status["count"] == 1
    assert not status["can_install"]
    assert status["command"].endswith(" -I -m pip --isolated install mutagen==1.48.1")
    assert str(tmp_path / "venv") in status["command"]
    assert "sudo" not in status["command"]


def test_winget_detection_and_terminal(tmp_path, monkeypatch):
    monkeypatch.setattr(health.platform, "version", lambda: "10.0.26100")
    monkeypatch.setattr(health.shutil, "which", lambda name: None)
    assert health.detect("Windows") == {"system": "Windows", "version": "10.0.26100", "winget": False}
    command = health.install_command("webview2", "Windows", {})
    assert health.launcher(command, "Windows") == []
    monkeypatch.setattr(health.shutil, "which", lambda name: "winget.exe")
    assert health.detect("Windows")["winget"]
    assert health.launcher(command, "Windows") == [health.sys.executable, health.__file__, "--terminal", *command]


def test_system_command_waits_for_enter(tmp_path, monkeypatch):
    import os
    import select

    if os.name != "posix" or not (bash := health.shutil.which("bash")):
        pytest.skip("requires a Linux terminal")
    import pty
    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.setattr(health.shutil, "which", lambda name: {"bash": bash, "-c": bash, "kitty": "kitty"}.get(name))
    marker = tmp_path / "executed"
    argv = health.launcher(["bash", "-c", f"touch {marker}"], "Linux", "Review")
    master, slave = pty.openpty()
    process = subprocess.Popen(argv[1:], stdin=slave, stdout=slave, stderr=slave)
    os.close(slave)
    try:
        output = b""
        while str(marker).encode() not in output:
            ready, _, _ = select.select([master], [], [], 2)
            assert ready
            output += os.read(master, 4096)
        assert not marker.exists()
        os.write(master, b"\x03")
    finally:
        process.terminate()
        process.wait(timeout=5)
        os.close(master)
    assert not marker.exists()


def test_desktop_existing_server_returns_without_starting(monkeypatch):
    import runpy
    from pathlib import Path

    desktop = runpy.run_path(str(Path(health.__file__).parents[1] / "player-app"))
    monkeypatch.setitem(desktop["start_server"].__globals__, "up", lambda: True)
    assert desktop["start_server"]() is None


@pytest.mark.parametrize(("distro", "manager", "webkit", "ayatana"), [
    ("arch", "pacman", "webkit2gtk-4.1", "libayatana-appindicator"),
    ("ubuntu", "apt", "gir1.2-webkit2-4.1", "gir1.2-ayatanaappindicator3-0.1"),
    ("rhel", "dnf", "webkit2gtk4.1", "libayatana-appindicator-gtk3"),
    ("suse", "zypper", "typelib-1_0-WebKit2-4_1", "typelib-1_0-AyatanaAppIndicator3-0_1"),
])
def test_linux_desktop_packages(distro, manager, webkit, ayatana):
    for item, package in (("webkit", webkit), ("ayatana", ayatana), ("cava", "cava")):
        command = health.install_command(item, "Linux", {"ID": distro})
        assert command[1] == manager
        assert command[-1] == package
