import errno
import json
import logging
import select
import threading

import music_disks
import player_state
import store


_music_disks = music_disks.MusicDisks()


_disk_lock = threading.Lock()


_disk_wake = threading.Event()


_disk_listeners = set()


_disk_manifest = player_state.CACHE / "music-disks.json"


DISK_NOTICE = 'You unplugged the disk "{label}". Plug it back in.'


DISK_IO_NOTICE = "Playback paused because the music file could not be read."


def _refresh_disks():
    with _disk_lock, player_state._settings_lock:
        st = player_state.settings()
        previous = _music_disks.labels
        saved = st.get("folder_filesystems") or {}
        records = _music_disks.refresh(st["folders"], saved)
        if records != saved:
            store.write_settings(player_state.DATA, st | {"folder_filesystems": records})
        entries = [[folder, target if target is not None else False]
                   for folder, target in sorted(_music_disks.roots.items(), key=lambda item: -len(item[0]))]
        player_state._atomic_write(_disk_manifest, json.dumps(entries, ensure_ascii=False).encode())
        if previous != _music_disks.labels:
            _disk_wake.set()
            _notify_disk_listeners()


def _notify_disk_listeners():
    for loop, changed in tuple(_disk_listeners):
        if not loop.is_closed():
            loop.call_soon_threadsafe(changed.set)


def _physical_path(path):
    return _music_disks.resolve(str(path))


def _mount_events():
    if music_disks.WINDOWS:
        try:
            music_disks.watch_windows_mounts(_refresh_disks)
        except OSError:
            logging.getLogger(__name__).exception("Could not watch Windows volume changes")
        return
    if not hasattr(select, "poll"):
        return
    try:
        mount_file = music_disks.MOUNTINFO.open()
    except OSError:
        return
    with mount_file:
        poll = select.poll()
        poll.register(mount_file, select.POLLPRI | select.POLLERR)
        while True:
            mount_file.seek(0)
            mount_file.read()
            _refresh_disks()
            poll.poll()


def _disk_loop():
    while True:
        if not _disk_wake.wait(10 if _music_disks.labels else None):
            _refresh_disks()
        _disk_wake.clear()


def _is_disk_io_error(exc):
    return exc.errno in (errno.EIO, errno.ENODEV, errno.ENXIO, errno.ESTALE)
