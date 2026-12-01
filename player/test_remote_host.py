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


def test_tunnel_opt_out(monkeypatch):
    monkeypatch.setenv("AF_NO_SYSTEM_SERVICES", "1")
    monkeypatch.setattr(remote_host.platform_compat, "tunnel_supported", lambda: True)
    remote_host.tunnel_start()
    remote_host.tunnel_stop()


def test_tunnel_skips_custom_instance(monkeypatch, tmp_path):
    monkeypatch.delenv("AF_NO_SYSTEM_SERVICES")
    monkeypatch.setattr(remote_host.platform_compat, "tunnel_supported", lambda: True)
    monkeypatch.setattr(player_state, "DATA", tmp_path)
    remote_host.tunnel_start()
    remote_host.tunnel_stop()


def test_tunnel_skips_custom_ports(monkeypatch, tmp_path):
    monkeypatch.delenv("AF_NO_SYSTEM_SERVICES")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setattr(player_state, "DATA", tmp_path / ".local/share/audioforge-player")
    monkeypatch.setattr(remote_host.platform_compat, "tunnel_supported", lambda: True)
    monkeypatch.setenv("AF_PLAYER_PORT", "47671")
    remote_host.tunnel_start()
    remote_host.tunnel_stop()
    monkeypatch.delenv("AF_PLAYER_PORT")
    monkeypatch.setattr(remote_host, "REMOTE_PORT", 47672)
    remote_host.tunnel_start()
    remote_host.tunnel_stop()


def test_detected_tunnel_url_is_exported_with_key(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setattr(remote_host, "_system_services_enabled", lambda: True)
    monkeypatch.setattr(remote_host.sys, "platform", "linux")
    monkeypatch.setattr(player_state, "settings", lambda: {"remote_token": "secret"})
    state = tmp_path / ".local/state"
    state.mkdir(parents=True)
    tunnel = remote_host._TunnelUrl()
    for name in ("first", "second"):
        url = f"https://{name}.example.com"
        (state / "audioforge-tunnel").write_text(url + "\n")
        assert tunnel["url"] == url
        exported = state / "audioforge-url"
        assert exported.read_text().strip() == url + "/listen?k=secret"
        if remote_host.os.name != "nt":
            assert exported.stat().st_mode & 0o777 == 0o600
