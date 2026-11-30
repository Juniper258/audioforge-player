import threading
import time

import disk_runtime
import library
import player_state


def test_concurrent_scans_run_once(monkeypatch):
    calls = []
    monkeypatch.setattr(library, "_analysis_kick", lambda: None)
    monkeypatch.setattr(disk_runtime, "_refresh_disks", lambda: (calls.append(1), time.sleep(0.2)))

    def stop():
        raise RuntimeError

    monkeypatch.setattr(player_state, "settings", stop)
    monkeypatch.setattr(library.traceback, "print_exc", lambda: None)

    class SlowState(dict):
        def __getitem__(self, key):
            value = super().__getitem__(key)
            if key == "running":
                time.sleep(0.05)
            return value

    monkeypatch.setattr(library, "scan_state", SlowState(library.scan_state, running=False))
    threads = [threading.Thread(target=library.scan) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(calls) == 1
    assert library.scan_state["running"] is False
