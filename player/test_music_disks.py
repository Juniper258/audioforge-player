import errno

from fastapi.responses import FileResponse

import disk_runtime
import library
import libtools
import maintenance
import music_disks as disks
import playback
import player_state
import remote_security


def test_linux_fstab_mount_moves_and_returns(tmp_path, monkeypatch):
    original = tmp_path / "mnt" / "music-usb"
    alternate = tmp_path / "run" / "media" / "user" / "Music USB"
    folder = original / "Music Collection"
    target = alternate / folder.name
    folder.mkdir(parents=True)
    target.mkdir(parents=True)
    mountinfo = tmp_path / "mountinfo"
    monkeypatch.setattr(disks, "MOUNTINFO", mountinfo)
    monkeypatch.setattr(disks, "linux_ids", lambda: {(8, 1): {
        "uuid": "ABCD-1234", "partuuid": "part1", "label": "Music USB"}})
    device = {str(folder): (8, 1), str(target): (8, 1)}
    monkeypatch.setattr(disks, "device_number", lambda path: device[str(path)])

    def mount_line(point, major_minor):
        return f"42 1 {major_minor} / {str(point).replace(' ', chr(92) + '040')} rw - exfat audioforge-fixture rw\n"

    mountinfo.write_text(mount_line(original, "8:1"))
    monitor = disks.MusicDisks()
    records = monitor.refresh([str(folder)], {})
    assert records[str(folder)]["uuid"] == "ABCD-1234"
    assert records[str(folder)]["relative"] == "/Music Collection"

    mountinfo.write_text(mount_line(original, "8:2"))
    device[str(folder)] = (8, 2)
    monitor.refresh([str(folder)], records)
    assert monitor.labels == ["Music USB"]
    assert monitor.resolve(str(folder / "song.flac")) is None

    mountinfo.write_text(mount_line(alternate, "8:1"))
    monitor.refresh([str(folder)], records)
    assert monitor.labels == []
    assert monitor.resolve(str(folder / "song.flac")) == str(target / "song.flac")

    device[str(folder)] = (8, 1)
    mountinfo.write_text(mount_line(original, "8:1"))
    monitor.refresh([str(folder)], records)
    assert monitor.resolve(str(folder / "song.flac")) == str(folder / "song.flac")


def test_windows_guid_reconnect_ignores_reused_drive_letter(monkeypatch):
    monkeypatch.setattr(disks, "WINDOWS", True)
    volumes = {"E:\\": ("guid-1", "Music")}
    monkeypatch.setattr(disks, "windows_volumes", lambda: volumes.copy())
    monkeypatch.setattr(disks, "readable", lambda path: True)
    folder = "E:\\Songs"
    monitor = disks.MusicDisks()
    records = monitor.refresh([folder], {})
    volumes.clear()
    volumes.update({"E:\\": ("guid-2", "Other"), "G:\\": ("guid-1", "Music")})
    monitor.refresh([folder], records)
    assert monitor.resolve(folder + "\\song.flac") == "G:\\Songs\\song.flac"


def test_io_error_pauses_on_first_failure(monkeypatch):
    import server

    player = playback.MPV()
    commands = []
    monkeypatch.setattr(player, "cmd", lambda *args: commands.append(args))
    monkeypatch.setattr(player, "set", lambda *args: commands.append(args))
    monkeypatch.setattr(disk_runtime, "_refresh_disks", lambda: None)
    player.props["path"] = "/music/song.flac"
    monkeypatch.setattr(disk_runtime, "_physical_path", lambda path: path)

    def fail(path):
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(library, "_probe_music_file", fail)
    player._file_error({"file_error": "loading failed"})
    assert commands == [("pause", True), ("stop", "keep-playlist")]
    assert player.error


def test_scan_preserves_tracks_on_offline_disk_and_uses_original_paths(tmp_path, monkeypatch):
    import sqlite3
    import server

    original = tmp_path / "mnt" / "Music"
    alternate = tmp_path / "run" / "media" / "Music"
    local = tmp_path / "local"
    for root in (original, alternate, local):
        root.mkdir(parents=True)
    with sqlite3.connect(":memory:") as db:
        db.row_factory = sqlite3.Row
        db.executescript(next(line[0] for line in player_state.db.execute(
            "SELECT sql FROM sqlite_master WHERE name='tracks'")))
        settings = {"current": str(original), "folders": [str(original), str(local)],
                    "folder_filesystems": {}, "online_artist_photos": False}
        monitor = disks.MusicDisks()
        monkeypatch.setattr(player_state, "db", db)
        monkeypatch.setattr(disk_runtime, "_music_disks", monitor)
        monkeypatch.setattr(player_state, "settings", lambda: settings)
        monkeypatch.setattr(disk_runtime, "_refresh_disks", lambda: None)
        monkeypatch.setattr(library, "_analysis_kick", lambda: None)
        monkeypatch.setattr(libtools, "refresh_duplicate_ignores", lambda db: None)
        fields = "title artist album albumartist track disc year genre duration isrc spotify cover lyrics fmt tracktotal"
        monkeypatch.setattr(library, "_read", lambda path: dict.fromkeys(fields.split(), ""))
        for index in range(3):
            (local / f"{index}.flac").touch()
        (original / "song.flac").touch()
        library.scan()
        canonical = str(original / "song.flac")
        before = dict(db.execute("SELECT path, id FROM tracks").fetchall())
        assert canonical in before

        (original / "song.flac").rename(alternate / "song.flac")
        monitor.roots = {str(original): None}
        library.scan()
        assert dict(db.execute("SELECT path, id FROM tracks").fetchall()) == before
        assert maintenance.lib_problems()["missing_file"] == []

        monitor.roots = {str(original): str(alternate)}
        library.scan()
        assert dict(db.execute("SELECT path, id FROM tracks").fetchall()) == before
        assert library._track_file(before[canonical]) == alternate / "song.flac"


def test_legacy_fstab_mount_does_not_capture_host_root(tmp_path, monkeypatch):
    mount = tmp_path / "mnt" / "Music"
    mount.mkdir(parents=True)
    monkeypatch.setattr(disks, "linux_volumes", lambda: [("/", "/", (8, 2), {"uuid": "host"})])
    monkeypatch.setattr(disks, "device_number", lambda path: (8, 2))
    monkeypatch.setattr(disks, "configured_mounts", lambda: [str(mount)])
    monitor = disks.MusicDisks()
    assert monitor.refresh([str(mount)], {}) == {}
    assert monitor.resolve(str(mount)) is None


def test_resume_reloads_interrupted_queue_entry(monkeypatch):
    import server

    player = playback.MPV()
    path = "/music/song.flac"
    player.playing = (17, path, 14.0)
    player.props.update({"playlist": [{"id": 12, "filename": "/music/other.flac"},
                                     {"id": 17, "filename": path}], "idle-active": True})
    calls = []
    monkeypatch.setattr(playback, "mpv", player)
    monkeypatch.setattr(player, "cmd", lambda *args, **kwargs: calls.append(args))
    monkeypatch.setattr(player, "set", lambda *args: calls.append(args))
    monkeypatch.setattr(disk_runtime, "_refresh_disks", lambda: None)
    monkeypatch.setattr(disk_runtime, "_physical_path", lambda path: path)
    player._file_error({"file_error": "I/O error"}, path)
    calls.clear()
    playback.control("toggle")
    assert calls[0] == ("playlist-play-index", 1)
    assert calls[-1] == ("pause", False)


def test_mobile_detects_io_error_after_response_starts(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import server

    track = tmp_path / "song.flac"
    track.write_bytes(b"fLaC")
    monkeypatch.setattr(library, "_track_file", lambda tid: track)
    monkeypatch.setattr(remote_security, "_remote_ok", lambda request: None)
    monkeypatch.setattr(disk_runtime, "_refresh_disks", lambda: None)

    async def interrupted(self, scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        raise OSError(errno.EIO, "Failed after opening the file")

    monkeypatch.setattr(FileResponse, "__call__", interrupted)
    client = TestClient(server.remote_app, base_url="http://127.0.0.1:47662", raise_server_exceptions=False)
    client.get("/api/l/audio/765")
    assert client.get("/api/l/audio-status/765").json() == {"paused": True}
