import uvicorn

import player_state
import remote_host


class FakeServer:
    seen = []

    def __init__(self, config):
        FakeServer.seen.append(config.host)
        self.should_exit = False

    def run(self):
        pass


def start(monkeypatch):
    FakeServer.seen.clear()
    monkeypatch.setattr(uvicorn, "Server", FakeServer)
    monkeypatch.setattr(remote_host, "_remote", {"srv": None})
    monkeypatch.setattr(player_state, "settings", lambda: {"remote_token": "t"})
    remote_host.remote_start()
    return FakeServer.seen[0]


def test_remote_binds_to_af_remote_host(monkeypatch):
    monkeypatch.setenv("AF_REMOTE_HOST", "100.64.1.2")
    assert start(monkeypatch) == "100.64.1.2"


def test_remote_defaults_to_all_interfaces(monkeypatch):
    monkeypatch.delenv("AF_REMOTE_HOST", raising=False)
    assert start(monkeypatch) == "0.0.0.0"
