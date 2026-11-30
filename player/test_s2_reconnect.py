import pathlib

W = pathlib.Path(__file__).parent / "web"


def _fn(s, name):
    start = s.index("  function " + name + "(")
    return s[start:s.index("\n  }\n", start)]


def test_ended_mid_song_reconnects():
    s = (W / "listen.html").read_text()
    assert "if (STREAM) recoverAudioError(s2ended);" in s
    assert 'function s2ended() { retryAudio("ended"); }' in s
    retry = _fn(s, "retryAudio")
    assert "Math.max(s2raw(), s2.lastRaw)" in retry
    assert "Math.max(0, raw - s2.base)" in retry
    assert "s2state(raw).then(reconnect, function () { reconnect(); })" in retry
    assert "at = state.pos;" in retry
    assert "s2connect(null, at, 0, raw)" in retry
    connect = _fn(s, "s2connect")
    assert '"&skip=" + skip' in connect and '"&t=" + t.toFixed(1)' in connect

    assert retry.count("go(1)") == 1
    assert 'if (reason === "ended" && state && state.eof === true && state.n === S.order.length && state.index === state.n - 1' in retry
    assert "String(state.tok) !== String(s2.token)" in retry
    assert "Math.abs(endedAt - state.buffered) <= 2" in retry
    assert "!S.repeat" in retry
    assert "Math.abs(state.track.duration - state.pos) <= 2" in retry
    assert 'if (au.error) recoverAudioError();' in s


def test_reconnect_is_rate_limited():
    s = (W / "listen.html").read_text()
    retry = _fn(s, "retryAudio")
    assert "!S.want || S.soft" in retry
    assert "|| recovery.timer) return;" in retry
    assert "Math.min(8000, 500 * Math.pow(2, recovery.tries++))" in s
    assert "retryDelay()" in retry
    assert "recovery.timer = setTimeout(" in retry and "}, delay);" in retry
    assert "version === recovery.version" in retry
    reset = _fn(s, "resetRecovery")
    assert "clearTimeout(recovery.timer)" in reset
    assert "recovery.tries = 0" in reset and "recovery.version++" in reset
    assert 'addEventListener("playing", function () { resetRecovery();' in s


def test_resume_after_ended_reloads_stream():
    s = (W / "listen.html").read_text()
    resume = _fn(s, "resume")
    assert resume.index("S.want = true") < resume.index("s2ended()")
    assert 'if (au.error) { retryAudio("error"); return; }' in resume
    assert "if (STREAM && !s2on()) { load(true, t0); return; }" in resume
    assert "if (au.ended && s2on()) { s2ended(); return; }" in resume


def test_queue_setup_retries_until_acknowledged():
    s = (W / "listen.html").read_text()
    load = _fn(s, "s2load")
    assert "version === recovery.version" in load
    assert "if (!current() || !autoplay) return;" in load
    assert "setTimeout(setup, retryDelay())" in load
    assert "revision !== s2.ack" in load
    assert "return post;" in _fn(s, "s2queue")


def test_queue_edits_invalidate_old_timeline_and_bound_navigation():
    s = (W / "listen.html").read_text()
    invalidate = _fn(s, "s2invalidate")
    assert "s2.tl = [];" in invalidate and "s2.request = null;" in invalidate
    assert "s2invalidate();" in _fn(s, "s2rev")
    poll = _fn(s, "s2poll")
    assert "s2.request !== request || s2.ack !== s2rev()" in poll
    assert "s2.ack !== s2rev()" in _fn(s, "s2boundary")
    assert "p >= S.order.length" in _fn(s, "go")
    removal = _fn(s, "removeQueue")
    assert "S.order[k] == null || k === S.pos" in removal
    assert "if (k < S.pos) S.pos--;" in removal
