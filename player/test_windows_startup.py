import sys

import pytest

import windows_startup


def test_log_path_uses_localappdata(tmp_path):
    env = {"LOCALAPPDATA": str(tmp_path)}
    assert windows_startup.log_path(env) == tmp_path / "AudioForge Player" / "logs" / "startup.log"


def test_log_appends_timestamped_lines_in_folder_with_spaces_and_accents(tmp_path):
    env = {"LOCALAPPDATA": str(tmp_path / "María José")}
    windows_startup.log("first", env)
    windows_startup.log("second", env)
    lines = windows_startup.log_path(env).read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert lines[0].endswith("first") and lines[1].endswith("second")


def test_log_rotates_when_too_big(tmp_path):
    env = {"LOCALAPPDATA": str(tmp_path)}
    path = windows_startup.log_path(env)
    path.parent.mkdir(parents=True)
    path.write_text("x" * (windows_startup.MAX_LOG + 1))
    windows_startup.log("fresh", env)
    assert path.read_text().strip().endswith("fresh")
    assert path.with_name("startup.log.1").exists()


def test_log_never_raises(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("")
    windows_startup.log("x", {"LOCALAPPDATA": str(blocker)})


def test_tail_returns_last_lines(tmp_path):
    path = tmp_path / "a.log"
    path.write_text("\n".join(str(i) for i in range(50)))
    assert windows_startup.tail(path, 3) == "47\n48\n49"
    assert windows_startup.tail(tmp_path / "missing.log") == ""


def test_report_failure_logs_and_shows_the_log_path(tmp_path):
    env = {"LOCALAPPDATA": str(tmp_path)}
    shown = []
    windows_startup.report_failure("Server crashed", env, box=lambda title, text: shown.append((title, text)))
    assert "Server crashed" in windows_startup.log_path(env).read_text()
    assert "Server crashed" in shown[0][1]
    assert str(windows_startup.log_path(env)) in shown[0][1]


def test_run_returns_code_and_reports_exceptions(tmp_path):
    env = {"LOCALAPPDATA": str(tmp_path)}
    shown = []
    box = lambda title, text: shown.append(text)
    assert windows_startup.run(lambda: 0, env, box) == 0
    assert windows_startup.run(lambda: None, env, box) == 0
    assert not shown

    def boom():
        raise ValueError("kaboom")

    assert windows_startup.run(boom, env, box) == 1
    assert "kaboom" in shown[0]
    assert "Traceback" in windows_startup.log_path(env).read_text()


def test_run_shows_system_exit_messages_but_not_exit_codes(tmp_path):
    env = {"LOCALAPPDATA": str(tmp_path)}
    shown = []
    box = lambda title, text: shown.append(text)

    def quiet():
        sys.exit(3)

    def message():
        sys.exit("The player did not start.")

    assert windows_startup.run(quiet, env, box) == 3
    assert not shown
    assert windows_startup.run(message, env, box) == 1
    assert "did not start" in shown[0]


def test_stdio_is_redirected_when_there_is_no_console(tmp_path, monkeypatch):
    env = {"LOCALAPPDATA": str(tmp_path)}
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    seen = {}

    def main():
        seen["err"] = sys.stderr
        print("hello from pythonw", file=sys.stderr)

    windows_startup.run(main, env, lambda *_: None)
    assert seen["err"] is not None
