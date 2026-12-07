import logging
import os
import threading
import traceback

import analysis
import covers
import disk_runtime
import downloader_bridge
import library
import memory_manager
import playback
import platform_compat
import phone_audio
import player_health
import player_state
import playlists_api
import requirements_check
import store
import visualizer


def _preserve_online_settings():
    existing = store.read_settings(player_state.DATA, {})
    if existing.get("folders"):
        patch = {key: True for key in ("online_artist_photos", "online_recommendations") if key not in existing}
        if patch:
            player_state.save_settings(patch)


def _cache_maintenance():
    while True:
        try:
            covers.covers_cleanup()
            phone_audio._phone_evict()
        except OSError:
            logging.getLogger(__name__).exception("Cache cleanup failed")
        threading.Event().wait(3600)


def _startup():
    _preserve_online_settings()
    cleanup = threading.Timer(300, _cache_maintenance)
    cleanup.daemon = True
    cleanup.start()
    visualizer._vis_install_signals()
    disk_runtime._refresh_disks()
    result = player_health._health_check()
    if (result.get("python_missing") and requirements_check.python_preference(player_state.DATA) == "always"
            and os.getenv("AF_PLAYER_APP") != "1" and requirements_check.install_python(player_state.DATA)):
        player_health._health_check(force=True)
    threading.Thread(target=disk_runtime._disk_loop, daemon=True).start()
    threading.Thread(target=disk_runtime._mount_events, daemon=True).start()
    try:
        playback.mpv.start()
    except OSError:
        logging.getLogger(__name__).exception("mpv failed to start")
    else:
        try:
            playback._restore_session()
        except Exception:
            traceback.print_exc()
    threading.Thread(target=playback._session_loop, daemon=True).start()
    threading.Thread(target=library.scan, daemon=True).start()
    threading.Thread(target=library._rescan_loop, daemon=True).start()
    if player_state.settings().get("replaygain") != "off":
        threading.Thread(target=playback.gain_worker, daemon=True).start()
    memory_manager.start()


def _shutdown():
    if platform_compat.is_windows() and analysis._worker_pid() is not None:
        analysis.stop_worker()
    try:
        import remote_host
        remote_host.remote_stop()
    except Exception:
        traceback.print_exc()
    playback.sleep_inhibition.inhibitor.close()
    downloader_bridge.stop_downloader()
    for tm in list(playlists_api._undo_rm.values()):
        tm.cancel()
        try:
            tm.function()
        except Exception:
            traceback.print_exc()
    try:
        playback._save_session(force=True)
    except Exception:
        traceback.print_exc()
    playback.discord._close()
    try:
        visualizer._vis_shut()
    except NameError:
        pass
    if playback.mpv.proc and playback.mpv.proc.poll() is None:
        playback.mpv.proc.terminate()
