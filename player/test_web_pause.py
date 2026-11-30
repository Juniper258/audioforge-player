"""A pause the browser/OS causes (WhatsApp, a call: audio focus lost) must not reach the server; only the user's pause does."""
import re, pathlib
W = pathlib.Path(__file__).parent / "web"

def test_listen_system_pause_not_sent():
    s = (W / "listen.html").read_text()
    pause = s.split('au.addEventListener("pause", function () {', 1)[1].split("});", 1)[0]
    assert "clearTimeout(s2.timer)" in pause
    assert "if (s2on() && !au.ended && !S.want && !S.soft) s2pause();" in pause
    assert pause.count("s2pause()") == 1
    assert "api(" not in pause and "S.want =" not in pause


def test_listen2_system_pause_not_sent():
    s = (W / "listen2.html").read_text()
    m = re.search(r'au\.addEventListener\("pause", function \(\) \{[^\n]*', s)
    assert m and "userPause" in m.group(0)

def test_watchdog_interruption_keeps_server_state():
    s = (W / "listen.html").read_text()
    watchdog = s.split("var wd = ", 1)[1].split("function recoverVisible()", 1)[0]
    assert 'if (wd.n >= 4 && !au.paused) retryAudio("stall");' in watchdog
    assert "now < wd.grace" in watchdog and "gap > 3000" in watchdog
    assert all(code not in watchdog for code in ("S.want =", "s2pause(", "api(", "go("))


def test_system_pause_recovery_and_resume_wired():
    s = (W / "listen.html").read_text()
    recover = s.split("function recoverVisible() {", 1)[1].split("\n  }", 1)[0]
    assert "S.want && !S.soft" in recover
    assert "(au.paused || au.error || au.ended)" in recover
    assert "else recoverPause();" in recover
    pause = s.split("function recoverPause() {", 1)[1].split("\n  }", 1)[0]
    assert 'au.addEventListener("pause", recoverPause);' in s
    assert 'navigator.audioSession.state !== "interrupted"' in pause
    assert "au.src === src" in pause and "version === recovery.version" in pause
    assert "if (current()) au.play().catch" in pause
    assert "}, 500);" in pause
    assert 'navigator.audioSession.state === "active") recoverVisible();' in s
    assert 'document.addEventListener("visibilitychange"' in s
    assert "else recoverVisible();" in s
    assert 'window.addEventListener("pageshow", recoverVisible);' in s
    assert '$("#pp").onclick = toggle;' in s
    assert "if (!au.paused) { userPause(); return; }\n    resume();" in s
