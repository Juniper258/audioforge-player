import json
import math
import os
import random
import re
import subprocess
import threading
import time
import traceback
from pathlib import Path

from fastapi import APIRouter, HTTPException

import analysis
import artist_names
import blocked_artists
import disk_runtime
import library
import player_health
import platform_compat
import player_options
import player_state
import scrobbling
import sleep_inhibition
import store
import updates
from applications import app
from playback_handoff import PlaybackHandoff
from player_settings import audio_filter, validate_speed


router = APIRouter(dependency_overrides_provider=app)


class MPV:
    def __init__(self):
        self.proc = None
        self.sock = None
        self.lock = threading.RLock()
        self.rid = 0
        self.waiting: dict[int, dict] = {}
        self.props: dict = {}
        self._clear_playing()
        self.on_change = lambda name: None

    def _clear_playing(self):
        self.playing = (None, None, 0.0)
        self._loading = None
        self._loaded = False
        self._restarted = False
        self._position = 0.0
        self._gapless = False
        self.interrupted = None
        self.resume_position = 0

    def start(self):
        with self.lock:
            if self.proc and self.proc.poll() is None:
                return
            self._start()

    def _start(self):
        platform_compat.ipc_remove(player_state.SOCK)
        self._clear_playing()
        self.props.clear()
        settings = player_state.settings()
        args = [
            "mpv",
            "--demuxer-readahead-secs=30", "--prefetch-playlist=yes",
            "--demuxer-max-bytes=16MiB", "--demuxer-max-back-bytes=0",
            *os.environ.get("AF_MPV_ARGS", "").split(),
            f"--speed={playback_speed(settings)}", "--audio-pitch-correction=yes",
            "--idle=yes", "--no-video", "--audio-display=no", "--no-terminal",
            *(["--audio-file-auto=no", "--sub-auto=no", "--cover-art-auto=no"]
              if platform_compat.is_windows() else []),
            "--gapless-audio=weak", f"--input-ipc-server={player_state.SOCK}",
            f"--volume={100 if settings.get('bitperfect') else settings['volume']}",
            f"--script={player_state.HERE / 'music_disks.lua'}", "--keep-open=no", "--title=AudioForge", f"--af={audio_filter(settings)}",
        ]
        try:
            self.proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, **platform_compat.process_flags(),
                                         env=os.environ | {"AF_MUSIC_DISK_ALIASES": str(disk_runtime._disk_manifest)})
            self.sock = platform_compat.ipc_connect(player_state.SOCK, self.proc)
        except OSError:
            if self.proc and self.proc.poll() is None:
                try:
                    self.proc.terminate()
                except ProcessLookupError:
                    pass
            self.proc = None
            player_health._health_check(failure="audio")
            raise
        threading.Thread(target=self._reader, args=(self.sock,), daemon=True).start()
        self.cmd("request_log_messages", "error")
        for i, p in enumerate(("pause", "time-pos", "duration", "playlist-pos", "playlist-count", "path",
                               "volume", "loop-file", "loop-playlist", "idle-active", "playlist",
                               "audio-device-list")):
            self.cmd("observe_property", i + 1, p)

    def _reader(self, sock):
        try:
            self._read_events(sock)
        finally:
            if self.sock is sock:
                sleep_inhibition.inhibitor.set_active(False)

    def _read_events(self, sock):
        buf = b""
        while self.sock is sock:
            try:
                chunk = sock.recv(65536)
            except OSError:
                return
            if not chunk or self.sock is not sock:
                return
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if msg.get("event") == "log-message":
                    source = msg.get("prefix", "")
                    if source.split("/", 1)[0] in ("ffmpeg", "demux", "stream", "file") and "input/output error" in msg.get("text", "").lower():
                        self._file_error({"file_error": "I/O error"})
                elif msg.get("event") == "property-change":
                    self.props[msg["name"]] = msg.get("data")
                    if msg["name"] == "time-pos" and self._loading is not None:
                        self._position = msg.get("data") or 0.0
                    if msg["name"] in ("playlist", "time-pos", "pause", "idle-active"):
                        self._update_playing()
                    try:
                        self.on_change(msg["name"])
                    except Exception:
                        traceback.print_exc()
                elif msg.get("event") == "start-file":
                    self._loading = msg.get("playlist_entry_id")
                    self._loaded = self._restarted = False
                    self._position = 0.0
                elif msg.get("event") == "file-loaded":
                    self._loaded = True
                    self.fails, self.error = 0, None
                    self.loads = getattr(self, "loads", 0) + 1
                    self.interrupted = None
                    if self.resume_position:
                        self.cmd("seek", self.resume_position, "absolute")
                        self.resume_position = 0
                elif msg.get("event") == "playback-restart":
                    self._restarted = True
                    self._update_playing()
                elif msg.get("event") == "end-file":
                    entry = msg.get("playlist_entry_id")
                    item = next((item for item in (self.props.get("playlist") or [])
                                 if item.get("id") == entry), {})
                    self._loading = None
                    self._gapless = msg.get("reason") == "eof"
                    if msg.get("reason") != "error":
                        continue
                    self._file_error(msg, item.get("filename"), entry)
                elif "request_id" in msg and msg["request_id"] in self.waiting:
                    self.waiting[msg["request_id"]]["r"] = msg
                    self.waiting[msg["request_id"]]["ev"].set()

    def _file_error(self, msg, path=None, entry=None):
        path = path or self.props.get("path")
        io_error = "i/o error" in str(msg.get("file_error", "")).lower()
        if path and not io_error:
            physical = disk_runtime._physical_path(path)
            if physical is None:
                io_error = True
            else:
                try:
                    library._probe_music_file(physical)
                except OSError as exc:
                    io_error = disk_runtime._is_disk_io_error(exc)
        self.fails = getattr(self, "fails", 0) + 1
        if not io_error and path:
            disk_runtime._refresh_disks()
            io_error = disk_runtime._physical_path(path) is None
        if io_error or self.fails >= 4:
            if io_error:
                self.interrupted = (entry if entry is not None else self.playing[0], path,
                                    self.playing[2] if path == self.playing[1] else self._position)
            self.error = player_state.tr(disk_runtime.DISK_IO_NOTICE if io_error else
                            "Several songs in a row could not be opened; playback stopped.")
            self.set("pause", True)
            self.cmd("stop", "keep-playlist")
            if io_error:
                disk_runtime._refresh_disks()
                disk_runtime._disk_wake.set()

    def _update_playing(self):
        p = self.props
        entry, path, _ = self.playing
        if self._loading is None:
            if p.get("idle-active"):
                self.playing = (None, None, 0.0)
        elif entry == self._loading and self._restarted:
            self.playing = (entry, path, self._position)
        elif self._loaded and self._restarted and (
                entry is None or self._position > 0 or (p.get("pause") and not self._gapless)):
            for item in p.get("playlist") or []:
                if item.get("id") == self._loading:
                    self.playing = (self._loading, item["filename"], self._position)
                    break

    def cmd(self, *args, wait=False):
        with self.lock:
            self.start()
            self.rid += 1
            rid = self.rid
            slot = {"ev": threading.Event(), "r": None}
            if wait:
                self.waiting[rid] = slot
            message = json.dumps({"command": list(args), "request_id": rid}).encode() + b"\n"
            try:
                self.sock.sendall(message)
            except OSError:
                if self.proc and self.proc.poll() is None:
                    self.proc.terminate()
                self.proc = None
                self._start()
                self.sock.sendall(message)
        if wait:
            slot["ev"].wait(3)
            self.waiting.pop(rid, None)
            return (slot["r"] or {}).get("data")

    def set(self, prop, value):
        self.cmd("set_property", prop, value)


mpv = MPV()


ctx = {"type": None, "name": "", "original": [], "shuffle": False}


def _spread(items, key, rng):
    """Spread items with the same key as evenly as possible over [0,1), with random offset and jitter
    (shuffle "dithering", 2014). Returns [(pos, item)]."""
    groups: dict = {}
    for it in items:
        groups.setdefault(key(it), []).append(it)
    out = []
    for g in groups.values():
        n = len(g)
        step = 1.0 / n
        off = rng.random() * step
        for i, it in enumerate(g):
            jitter = rng.uniform(-0.15, 0.15) * step
            out.append((off + i * step + jitter, it))
    return out


def artist_spread_shuffle(paths, rng=random, previous=None):
    """Shuffle distinct tracks, spacing artists and moving recent listens back."""
    paths = list(dict.fromkeys(paths))
    if len(paths) < 2:
        return paths
    meta = {r["path"]: r for r in player_state.q("SELECT path, artist, albumartist, album FROM tracks")}
    recent = {r["path"] for r in player_state.q("SELECT DISTINCT path FROM plays WHERE ts > ?", (time.time() - 86400,))}

    def artist(path):
        tags = meta.get(path) or {}
        name = artist_names.split_artists(tags.get("artist") or tags.get("albumartist"))
        return name[0].casefold() if name else path

    def album(path):
        return ((meta.get(path) or {}).get("album") or path).casefold()

    result = []
    for pool in ([p for p in paths if p not in recent], [p for p in paths if p in recent]):
        rng.shuffle(pool)
        by_artist = {}
        for path in pool:
            by_artist.setdefault(artist(path), []).append(path)
        tracks = [
            path for group in by_artist.values()
            for _, path in sorted(_spread(group, album, rng), key=lambda pair: pair[0])
        ]
        ordered = [path for _, path in sorted(_spread(tracks, artist, rng), key=lambda pair: pair[0])]
        if not ordered:
            continue
        last = result[-1] if result else previous
        if last and artist(ordered[0]) == artist(last):
            for i, path in enumerate(ordered[1:], 1):
                if artist(path) != artist(last):
                    ordered[0], ordered[i] = ordered[i], ordered[0]
                    break
            else:
                if len(ordered) > 1 and ordered[0] == last:
                    ordered[0], ordered[1] = ordered[1], ordered[0]
        result.extend(ordered)
    return result


def _loadlist(paths, mode, *args):
    m3u = player_state.CACHE / f"queue-{time.time_ns()}.m3u"
    if any(not Path(path).is_absolute() or any(c in path for c in "\r\n\x00") for path in paths):
        raise HTTPException(400, player_state.tr("That file is outside the library"))
    player_state._atomic_write(m3u, ("\n".join(paths) + "\n").encode())
    mpv.cmd("loadlist", str(m3u), mode, *args, wait=True)
    for old in player_state.CACHE.glob("queue-*.m3u"):
        if old != m3u:
            old.unlink(missing_ok=True)


def play_paths(paths: list[str], index: int = 0, pos: float = 0, paused: bool = False):
    """pos/paused: start at that second and/or paused (coming back from the mini player), without the start playing."""
    if not paths:
        return
    if getattr(mpv, "interrupted", None):
        mpv.interrupted = None
        mpv.resume_position = 0
    if pos > 1 or paused:
        mpv.set("pause", True)
    if platform_compat.is_windows() and 0 <= index < len(paths):
        n0 = getattr(mpv, "loads", 0)
        mpv.cmd("loadfile", paths[index], "replace", wait=True)
        if index:
            _loadlist(paths[:index], "insert-at", 0)
        if index + 1 < len(paths):
            _loadlist(paths[index + 1:], "append")
    else:
        _loadlist(paths, "replace")
        n0 = getattr(mpv, "loads", 0)
        mpv.cmd("playlist-play-index", index, wait=pos > 1)
    if pos > 1:
        for _ in range(100):
            if getattr(mpv, "loads", 0) > n0 and mpv.props.get("path") == paths[index]:
                mpv.cmd("seek", pos, "absolute", wait=True)
                break
            if getattr(mpv, "interrupted", None):
                break
            time.sleep(0.05)
    mpv.set("pause", paused)


def play_context(paths, start, ctype, name, shuffle=None, pos=0, paused=False):
    """Play a folder/album/list… applying the shuffle remembered for that type."""
    if shuffle is None:
        shuffle = bool(player_state.settings()["shuffle"].get(ctype, False))
    if start is None and not shuffle and ctype in ("folder", "songs") and len(paths) > 1:
        i = random.randrange(len(paths))
        paths = paths[i:] + paths[:i]
    ctx.pop("stop_album", None)
    ctx.pop("queue_cleared", None)
    ctx.update(type=ctype, name=name, original=list(paths), shuffle=shuffle)
    if shuffle:
        first = [paths[start]] if start is not None and 0 <= start < len(paths) else []
        rest = artist_spread_shuffle([p for p in paths if not first or p != first[0]],
                                     previous=first[0] if first else mpv.props.get("path"))
        play_paths(first + rest, 0, pos, paused)
    else:
        play_paths(paths, start or 0, pos, paused)


def set_shuffle(on: bool):
    """Change the shuffle of what is playing without cutting the song and remember it for that type."""
    cur = mpv.props.get("path")
    if ctx["type"]:
        sh = player_state.settings()["shuffle"] | {ctx["type"]: on}
        player_state.save_settings({"shuffle": sh})
    ctx["shuffle"] = on
    if not cur or not ctx["original"]:
        return
    orig = ctx["original"]
    mpv.cmd("playlist-clear", wait=True)
    if on:
        rest = artist_spread_shuffle([p for p in orig if p != cur], previous=cur)
    else:
        i = orig.index(cur) if cur in orig else -1
        rest = orig[i + 1:] + (orig[:max(i, 0)] if ctx["type"] in ("folder", "songs") else [])
    if rest:
        _loadlist(rest, "append")


def playback_speed(settings):
    return 1.0 if settings.get("bitperfect") else settings.get("speed", 1.0)


def _mpv_exited():
    proc = getattr(mpv, "proc", None)
    return proc is not None and proc.poll() is not None


def state() -> dict:
    settings = player_state.settings()
    p = mpv.props
    entry, path, pos = getattr(mpv, "interrupted", None) or mpv.playing
    cur = library.track_by_path(path) if path else None
    pl = p.get("playlist") or []
    idx = next((i for i, item in enumerate(pl) if item.get("id") == entry), -1) if path else -1
    next_idx = idx + 1
    if next_idx == len(pl) and p.get("loop-playlist") in ("inf", True):
        next_idx = 0
    next_path = pl[next_idx].get("filename") if idx >= 0 and next_idx < len(pl) else None
    next_track = player_state.q("SELECT cover FROM tracks WHERE path=?", (next_path,)) if next_path else []
    return {
        "waveform": bool(settings.get("waveform")),
        "speed": playback_speed(settings),
        "next_cover": next_track[0]["cover"] if next_track else None,
        "track": cur, "pos": pos, "duration": (p.get("duration") if path == p.get("path") else None) or (cur or {}).get("duration") or 0,
        "paused": _mpv_exited() or bool(p.get("pause")) or bool(p.get("idle-active")), "volume": settings.get("sys_volume", 50) if settings.get("bitperfect") else p.get("volume", settings["volume"]),
        "bitperfect": bool(settings.get("bitperfect")),
        "index": idx, "count": p.get("playlist-count", 0),
        "repeat": "one" if p.get("loop-file") in ("inf", True) else ("all" if p.get("loop-playlist") in ("inf", True) else "off"),
        "favorite": bool(cur and player_state.q("SELECT 1 FROM favorites WHERE path=?", (cur["path"],))),
        "queue_len": len(pl), "fav_count": player_state.q("SELECT count(*) n FROM favorites")[0]["n"],
        "shuffle": ctx["shuffle"], "ctx": {"type": ctx["type"], "name": ctx["name"]},
        "current_folder": settings["current"],
        "error": getattr(mpv, "error", None),
        "sleep": {"until": fx["sleep_until"], "eot": fx["sleep_eot"], "context": bool(ctx.get("stop_album"))},
        "remote": _connect_active(),
    }


discord = scrobbling.Discord(lambda: state())


conn = PlaybackHandoff()


_connect_lock = threading.Lock()


def _connect_active():
    """The phone page playing now (for the PC bar "Playing on iPhone · Play here"), or None."""
    with _connect_lock:
        a = conn.active(time.time())
    r = a and player_state.q("SELECT title, artist, cover FROM tracks WHERE id=?", (a["id"],))
    return a | dict(r[0]) if r else None


fx = {"cf": player_state.settings().get("crossfade") or 0, "bp": bool(player_state.settings().get("bitperfect")), "base": player_state.settings()["volume"],
      "fading": 0.0, "faded": False, "sleep_until": 0, "sleep_eot": False, "sleep_gen": 0, "sleep_fade": False,
      "maxpos": 0, "prev": None, "sent": None, "heard": 0.0, "heard_at": None, "counted": False}


gain_state = {"running": False, "done": 0, "total": 0}


def _fading() -> bool:
    """While a fade is moving the volume (and 1 s after) it is not saved as the user's volume."""
    return time.time() - fx["fading"] < 1.0


def _base() -> float:
    return 100 if fx["bp"] else fx["base"]


def _vol_to(v):
    v = round(v)
    if v != fx["sent"]:
        fx["fading"], fx["sent"] = time.time(), v
        mpv.set("volume", v)


_pause_lock = threading.RLock()
_pause_ramping = False


def set_paused(paused):
    global _pause_ramping

    with _pause_lock:
        props = mpv.props
        settings = player_state.settings()
        if (props.get("pause") == paused or props.get("idle-active") or not props.get("path")
                or settings.get("bitperfect") or not settings.get("pause_fade", True) or fx["sleep_fade"]):
            mpv.set("pause", paused)
            return
        start, target = (props.get("volume") or 0, 0) if paused else (0, _base())
        _pause_ramping = True
        fx["sent"] = None
        try:
            if not paused:
                _vol_to(0)
                mpv.set("pause", False)
            for step in range(1, 11):
                time.sleep(0.025)
                if fx["bp"]:
                    break
                _vol_to(start + (target - start) * step / 10)
            if paused:
                mpv.set("pause", True)
        finally:
            if not fx["bp"]:
                _vol_to(_base())
            _pause_ramping = False


def _heard(pos, dur):
    last, fx["heard_at"] = fx["heard_at"], pos
    if last is not None and 0 < pos - last <= 3:
        fx["heard"] += pos - last
    if fx["counted"] or fx["heard"] < min(240, dur / 2):
        return False
    fx["counted"] = True
    return True


def _record_play(path):
    with player_state._db_lock, player_state.db:
        player_state.db.execute("INSERT INTO plays VALUES(?,?)", (path, time.time()))


def _on_time():
    """On every time-pos: stop when the song ends (sleep timer) and lower the volume at the end (fade)."""
    p = mpv.props
    pos, dur = p.get("time-pos"), p.get("duration")
    if pos is None or not dur:
        return
    fx["maxpos"] = max(fx["maxpos"], pos)
    if _heard(pos, dur) and p.get("path"):
        threading.Thread(target=_record_play, args=(p["path"],), daemon=True).start()
    left = dur - pos
    boundary = ctx.get("stop_album")
    if boundary and left < 0.45 and not p.get("pause"):
        queue = [row.get("filename") for row in p.get("playlist") or []]
        if (player_options.album_end(boundary, p.get("playlist-pos") or 0, queue)
                and ctx.get("stop_album") is boundary):
            ctx.pop("stop_album", None)
            mpv.set("pause", True)
            return
    if fx["sleep_eot"] and left < 0.8 and not p.get("pause"):
        fx["sleep_eot"] = False
        mpv.set("pause", True)
        threading.Thread(target=lambda: mpv.cmd("playlist-next"), daemon=True).start()
        return
    cf = fx["cf"]
    if not cf or fx["bp"] or fx["sleep_fade"] or _pause_ramping:
        return
    if left < cf and ctx["type"] != "album" and p.get("loop-file") not in ("inf", True) and dur > cf * 3:
        fx["faded"] = True
        _vol_to(_base() * max(left, 0) / cf)
    elif fx["faded"] and left >= cf:
        fx["faded"] = False
        _vol_to(_base())


def _ramp_in():
    steps = 12
    for i in range(1, steps + 1):
        time.sleep(min(fx["cf"], 4) / steps)
        if _pause_ramping or fx["bp"]:
            return
        _vol_to(_base() * i / steps)


def _track_gain(t) -> float:
    mode = player_state.settings().get("replaygain")
    if mode == "off" or fx["bp"] or not t:
        return 0
    r = player_state.q("SELECT gain, album, albumartist FROM tracks WHERE path=?", (t["path"],))
    if not r or r[0]["gain"] is None:
        return 0
    if mode == "album" and r[0]["album"]:
        a = player_state.q("SELECT avg(gain) g FROM tracks WHERE album=? AND albumartist IS ? AND gain IS NOT NULL",
              (r[0]["album"], r[0]["albumartist"]))
        return round(a[0]["g"], 2)
    return r[0]["gain"]


def _on_track(t):
    if fx["sleep_eot"]:
        fx["sleep_eot"] = False
        mpv.set("pause", True)
        mpv.cmd("seek", 0, "absolute")
    mpv.set("volume-gain", _track_gain(t))
    if fx["faded"]:
        fx["faded"] = False
        threading.Thread(target=_ramp_in, daemon=True).start()
    prev, fx["prev"] = fx["prev"], (t, time.time())
    if prev and prev[0] and fx["maxpos"] >= min(240, (prev[0]["duration"] or 0) / 2):
        threading.Thread(target=scrobbling._scrobble, args=prev, daemon=True).start()
    threading.Thread(target=scrobbling._scrobble, args=(t, 0, True), daemon=True).start()
    fx["maxpos"] = 0
    fx.update(heard=0.0, heard_at=None, counted=False)


def _sleep_run(gen):
    while fx["sleep_gen"] == gen and time.time() < fx["sleep_until"]:
        time.sleep(min(5, max(0.2, fx["sleep_until"] - time.time())))
    if fx["sleep_gen"] != gen:
        return
    fx["sleep_fade"] = True
    try:
        for i in range(20, -1, -1):
            if fx["sleep_gen"] != gen:
                break
            _vol_to(_base() * i / 20)
            time.sleep(0.5)
        else:
            if fx["sleep_gen"] == gen:
                mpv.set("pause", True)
    finally:
        time.sleep(0.3)
        _vol_to(_base())
        fx["sleep_fade"] = False
        if fx["sleep_gen"] == gen:
            fx["sleep_until"] = 0


def _measure(path) -> float:
    """Loudness with ffmpeg's ebur128 filter → gain for -18 LUFS without going over the 0 dB peak."""
    try:
        out = subprocess.run(platform_compat.lower_priority(["ffmpeg", "-nostats", "-hide_banner", "-i", path, "-map", "0:a:0",
                              "-af", "ebur128=peak=true:framelog=quiet", "-f", "null", "-"], 19),
                             capture_output=True, text=True, timeout=600, **platform_compat.process_flags(True)).stderr
    except Exception:
        return 0.0
    i = re.findall(r"I:\s+(-?[\d.]+) LUFS", out)
    pk = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", out)
    if not i:
        return 0.0
    g = -18 - float(i[-1])
    if pk:
        g = min(g, -float(pk[-1]) - 0.5)
    return round(g, 2)


def gain_worker():
    """Measures one song at a time (niced, with a pause in between) while volume leveling is on."""
    if gain_state["running"]:
        return
    gain_state["running"] = True
    try:
        while player_state.settings().get("replaygain") != "off":
            rows = player_state.q("SELECT id, path FROM tracks WHERE gain IS NULL LIMIT 50")
            gain_state["total"] = player_state.q("SELECT count(*) n FROM tracks")[0]["n"]
            gain_state["done"] = gain_state["total"] - player_state.q("SELECT count(*) n FROM tracks WHERE gain IS NULL")[0]["n"]
            if not rows:
                break
            for r in rows:
                if player_state.settings().get("replaygain") == "off":
                    break
                physical = disk_runtime._physical_path(r["path"])
                if physical is None:
                    return
                g = _measure(physical) if os.path.exists(physical) else 0.0
                with player_state._db_lock, player_state.db:
                    player_state.db.execute("UPDATE tracks SET gain=? WHERE id=?", (g, r["id"]))
                gain_state["done"] += 1
                time.sleep(0.3)
    except Exception:
        traceback.print_exc()
    finally:
        gain_state["running"] = False


_device_lock = threading.Lock()


def audio_devices():
    return mpv.props.get("audio-device-list")


def apply_audio_device(requested=None):
    with _device_lock:
        device = requested if requested is not None else player_state.settings().get("audio_device", "auto")
        devices = audio_devices()
        if devices is not None and device not in {"auto", *(row["name"] for row in devices)}:
            device = "auto"
        if requested is not None or device != player_state.settings().get("audio_device", "auto"):
            player_state.save_settings({"audio_device": device})
        if devices is not None or requested is not None:
            mpv.set("audio-device", device)
        return device


@router.get("/api/audio-devices")
def get_audio_devices():
    devices = audio_devices()
    if devices is None:
        devices = mpv.cmd("get_property", "audio-device-list", wait=True) or []
    return {"devices": devices, "selected": player_state.settings().get("audio_device", "auto")}


def _changed(name):
    if name == "audio-device-list" and player_state.settings().get("audio_device", "auto") != "auto":
        threading.Thread(target=apply_audio_device, daemon=True).start()
    if name == "time-pos":
        _on_time()
        return
    if name == "path" and mpv.props.get("path"):
        t = library.track_by_path(mpv.props["path"])
        if t and blocked_artists.is_blocked(t):
            threading.Thread(target=lambda: mpv.cmd("playlist-next", "force"), daemon=True).start()
            return
        _on_track(t)
        threading.Thread(target=_maybe_continue, daemon=True).start()
    if name in ("path", "pause", "idle-active"):
        sleep_inhibition.update(mpv.props, player_state.settings())
        discord.poke()
    if name == "volume" and mpv.props.get("volume") is not None and not fx["bp"] and not _fading():
        fx["base"], fx["sent"] = mpv.props["volume"], None
        threading.Thread(target=player_state.save_settings, args=({"volume": round(mpv.props["volume"])},), daemon=True).start()


mpv.on_change = _changed


_seek_poke = {"t": 0}


SESSION = player_state.DATA / "session.json"


def _session_snapshot():
    pl = mpv.props.get("playlist") or []
    paths = [e.get("filename") for e in pl if e.get("filename")]
    if not paths:
        return None
    p = mpv.props
    index, pos = max(0, p.get("playlist-pos") or 0), p.get("time-pos") or 0
    if interrupted := getattr(mpv, "interrupted", None):
        entry, path, pos = interrupted
        index = next((i for i, item in enumerate(pl) if item.get("id") == entry and item.get("filename") == path), index)
    rep = "one" if p.get("loop-file") in ("inf", True) else ("all" if p.get("loop-playlist") in ("inf", True) else "off")
    return {"paths": paths, "index": index, "pos": round(pos, 1),
            "repeat": rep, "ctx": {"type": ctx["type"], "name": ctx["name"], "shuffle": ctx["shuffle"]},
            "stop_context": bool(ctx.get("stop_album")), "original": ctx["original"], "saved": time.time()}


def _save_session(force=False):
    snap = _session_snapshot()
    if not snap:
        return
    sig = (len(snap["paths"]), snap["index"], snap["paths"][snap["index"]] if snap["index"] < len(snap["paths"]) else "",
           int(snap["pos"] // 5), snap["repeat"], snap["ctx"]["shuffle"], snap.get("stop_context", False))
    with _session_lock:
        if not force and sig == _save_session.last:
            return
        store.preserve_invalid_json(SESSION, _valid_session)
        player_state._atomic_write(SESSION, json.dumps(snap, ensure_ascii=False).encode())
        _save_session.last = sig


_session_lock = threading.Lock()


_save_session.last = None


def _session_loop():
    while True:
        time.sleep(5)
        try:
            _save_session()
        except Exception:
            traceback.print_exc()


def _valid_session(snap):
    if not isinstance(snap, dict):
        return False
    paths, original = snap.get("paths"), snap.get("original")
    pos = snap.get("pos", 0)
    return (
        isinstance(paths, list) and all(isinstance(path, str) for path in paths)
        and (original is None or isinstance(original, list) and all(isinstance(path, str) for path in original))
        and type(snap.get("index", 0)) is int
        and (snap.get("ctx") is None or isinstance(snap["ctx"], dict))
        and type(pos) in (int, float) and 0 <= pos < math.inf
    )


def _restore_session():
    try:
        snap = json.loads(SESSION.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not _valid_session(snap):
        return
    index = snap.get("index", 0)
    cur = snap["paths"][index] if 0 <= index < len(snap["paths"]) else None
    paths = [x for x in snap["paths"] if (physical := disk_runtime._physical_path(x)) and os.path.exists(physical)]
    if not paths:
        return
    idx = paths.index(cur) if cur in paths else 0
    c = snap.get("ctx") or {}
    ctx.update(type=c.get("type"), name=c.get("name") or "", shuffle=bool(c.get("shuffle")),
               original=[x for x in snap.get("original") or paths if (physical := disk_runtime._physical_path(x)) and os.path.exists(physical)])
    if snap.get("stop_context") and ctx["type"] in ("album", "playlist"):
        ctx["stop_album"] = list(ctx["original"])
    mpv.set("pause", True)
    _loadlist(paths, "replace")
    mpv.cmd("playlist-play-index", idx, wait=True)
    if snap.get("repeat") in ("one", "all"):
        mpv.set("loop-file", "inf" if snap["repeat"] == "one" else "no")
        mpv.set("loop-playlist", "inf" if snap["repeat"] == "all" else "no")
    pos = float(snap.get("pos") or 0)
    if pos > 1 and (cur is None or paths[idx] == cur):
        for _ in range(100):
            if mpv.props.get("path") == paths[idx] and mpv.props.get("duration"):
                break
            time.sleep(0.05)
        mpv.cmd("seek", pos, "absolute")
    _save_session.last = None


@router.get("/api/state")
def get_state():
    return state() | {"installed_update": updates.installed_update()}


@router.get("/api/queue")
def queue():
    pl = mpv.props.get("playlist") or []
    paths = [e.get("filename") for e in pl]
    ids = {r["path"]: r["id"] for r in player_state.q("SELECT id, path FROM tracks")}
    return {"index": mpv.props.get("playlist-pos", -1), "ids": [ids.get(p) for p in paths]}


@router.post("/api/play")
def play(body: dict):
    """{ids, start?, ctx: {type, name}, shuffle?, pos?, paused?}: without "shuffle" it uses the type's remembered shuffle.
    pos/paused: start at that second and/or paused."""
    ids = body.get("ids") or []
    c = body.get("ctx") or {}
    play_context(library._paths(ids), body.get("start"), c.get("type") or "songs", c.get("name", ""), body.get("shuffle"),
                 float(body.get("pos") or 0), bool(body.get("paused")))
    discord.poke()
    return {"ok": True, "shuffle": ctx["shuffle"]}


@router.post("/api/shuffle")
def shuffle_toggle(body: dict | None = None):
    on = (body or {}).get("on", not ctx["shuffle"])
    set_shuffle(bool(on))
    return {"shuffle": ctx["shuffle"]}


@router.post("/api/queue/add")
def queue_add(body: dict):
    paths = library._paths(body.get("ids") or [])
    if paths:
        ctx.pop("queue_cleared", None)
    if mpv.props.get("idle-active") or not mpv.props.get("playlist"):
        ctx.update(type="queue", name=player_state.tr("Your queue"), original=list(paths), shuffle=False)
        play_paths(paths, 0)
        return {"ok": True}
    for p in (reversed(paths) if body.get("next") else paths):
        mpv.cmd("loadfile", p, "insert-next" if body.get("next") else "append")
    return {"ok": True}


@router.post("/api/queue/clear")
def queue_clear():
    with _cont_lock:
        if mpv.props.get("playlist"):
            mpv.cmd("playlist-clear", wait=True)
        current = mpv.props.get("path")
        ctx["original"] = [current] if current else []
        ctx["queue_cleared"] = True
    return {"ok": True}


@router.post("/api/queue/remove")
def queue_remove(body: dict):
    try:
        index = int(body["index"])
    except (KeyError, TypeError, ValueError, OverflowError):
        raise HTTPException(400)
    mpv.cmd("playlist-remove", index)
    return {"ok": True}


@router.post("/api/queue/move")
def queue_move(body: dict):
    """{from, to}: mpv queue indices (to = final position)."""
    try:
        a, b = int(body["from"]), int(body["to"])
    except (KeyError, TypeError, ValueError, OverflowError):
        raise HTTPException(400)
    mpv.cmd("playlist-move", a, b + 1 if b > a else b, wait=True)
    return {"ok": True}


@router.post("/api/queue/jump")
def queue_jump(body: dict):
    try:
        index = int(body["index"])
    except (KeyError, TypeError, ValueError, OverflowError):
        raise HTTPException(400)
    mpv.cmd("playlist-play-index", index)
    mpv.set("pause", False)
    return {"ok": True}


@router.post("/api/control/{action}")
def control(action: str, body: dict | None = None):
    body = body or {}
    if action in ("toggle", "play") and _mpv_exited():
        snap = _session_snapshot()
        if snap:
            index = min(snap["index"], len(snap["paths"]) - 1)
            play_paths(snap["paths"], index, snap["pos"])
            return control("repeat", {"mode": snap["repeat"]})
    if action == "toggle":
        interrupted = getattr(mpv, "interrupted", None)
        if interrupted:
            entry, path, pos = interrupted
            playlist = mpv.props.get("playlist") or []
            index = next((index for index, item in enumerate(playlist)
                          if item.get("id") == entry and item.get("filename") == path), None)
            if index is not None:
                if disk_runtime._physical_path(path) is not None:
                    mpv.resume_position = pos
                    mpv.cmd("playlist-play-index", index)
                    mpv.set("pause", False)
                return {"ok": True}
            mpv.interrupted = None
        if mpv.props.get("idle-active"):
            raise HTTPException(409, player_state.tr("Nothing in the queue"))
        with _pause_lock:
            set_paused(not bool(mpv.cmd("get_property", "pause", wait=True)))
    elif action == "play":
        if mpv.props.get("idle-active"):
            if mpv.props.get("playlist-count"):
                mpv.cmd("playlist-play-index", 0)
        set_paused(False)
    elif action == "pause":
        set_paused(True)
    elif action == "pause-for-video":
        track = library.track_by_path(mpv.props.get("path"))
        if not track or type(body.get("id")) is not int or track["id"] != body["id"]:
            raise HTTPException(409)
        mpv.cmd("set_property", "pause", True, wait=True)
    elif action == "next":
        mpv.cmd("playlist-next", "force")
    elif action == "prev":
        if (mpv.props.get("time-pos") or 0) > 4:
            mpv.cmd("seek", 0, "absolute")
        else:
            mpv.cmd("playlist-prev", "weak")
    elif action == "seek":
        mpv.cmd("seek", float(body["pos"]), "absolute")
        discord.poke()
    elif action == "volume":
        v = max(0, min(130, float(body["value"])))
        if player_state.settings().get("bitperfect") and platform_compat.system_volume_supported():
            subprocess.run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{min(v, 100) / 100:.2f}"], check=False)
            player_state.save_settings({"sys_volume": round(min(v, 100))})
        else:
            with _pause_lock:
                fx["base"], fx["sent"] = v, None
                player_state.save_settings({"volume": round(v)})
                mpv.set("volume", v)
    elif action == "speed":
        try:
            speed = validate_speed(body.get("value"))
        except ValueError:
            raise HTTPException(400)
        settings = player_state.save_settings({"speed": speed})
        speed = playback_speed(settings)
        mpv.set("speed", speed)
        return {"ok": True, "speed": speed}
    elif action == "repeat":
        mode = body.get("mode", "off")
        mpv.set("loop-file", "inf" if mode == "one" else "no")
        mpv.set("loop-playlist", "inf" if mode == "all" else "no")
    elif action == "stop":
        mpv.cmd("stop")
    else:
        raise HTTPException(404)
    return {"ok": True}


@router.get("/api/gain")
def gain_status():
    return gain_state


@router.post("/api/sleep")
def set_sleep(body: dict):
    """Replace the timer, rejecting stale menu choices after a context switch."""
    target = body.get("end_of_context")
    if target is not None:
        if (ctx["type"] not in ("album", "playlist") or not ctx.get("original")
                or target != {"type": ctx["type"], "name": ctx["name"]}
                or mpv.props.get("path") not in ctx["original"]):
            raise HTTPException(409, "Playback context changed")
        ctx["stop_album"] = list(ctx["original"])
    else:
        ctx.pop("stop_album", None)
    fx["sleep_gen"] += 1
    fx.update(sleep_eot=bool(body.get("end_of_track")), sleep_until=0)
    m = float(body.get("minutes") or 0)
    if m > 0:
        fx["sleep_until"] = time.time() + m * 60
        threading.Thread(target=_sleep_run, args=(fx["sleep_gen"],), daemon=True).start()
    return {"until": fx["sleep_until"], "eot": fx["sleep_eot"], "context": bool(ctx.get("stop_album"))}


@router.post("/api/remote/take")
def remote_take(body: dict):
    """{dev}: the PC plays that phone's queue from its song and second; the phone stops at its next report (~4 s)."""
    with _connect_lock:
        got = conn.take(str(body.get("dev") or ""), time.time())
    if not got:
        raise HTTPException(404, player_state.tr("Nothing playing"))
    paths = library._paths(got[0])
    if not paths:
        raise HTTPException(404)
    play_context(paths, 0, "phone", player_state.tr("From the phone"), shuffle=False, pos=got[1])
    discord.poke()
    return {"ok": True}


_cont_lock = threading.Lock()


def _maybe_continue():
    time.sleep(1.5)
    s = player_state.settings()
    if ctx.get("stop_album") or not s.get("autodj_on") or fx["sleep_until"] or fx["sleep_eot"]:
        return
    p = mpv.props
    pl = p.get("playlist") or []
    pos = p.get("playlist-pos")
    if pos is None or not 0 <= pos < len(pl) or len(pl) - pos - 1 > s["autodj_when"] or p.get("loop-playlist") in ("inf", True) or p.get("loop-file") in ("inf", True):
        return
    if not _cont_lock.acquire(blocking=False):
        return
    try:
        if ctx.get("queue_cleared"):
            return
        recent = [e.get("filename") for e in pl[max(0, pos - 4):pos + 1] if e.get("filename")]
        new = analysis.continue_queue(recent, n=s["autodj_count"], strict=min(float(s.get("sim_strict", .8)), .75),
                                      exclude={e.get("filename") for e in pl}, is_blocked=blocked_artists._isb)
        if new and mpv.props.get("playlist") == pl and mpv.props.get("playlist-pos") == pos:
            for x in new:
                mpv.cmd("loadfile", x, "append")
            ctx["original"] = list(ctx.get("original") or []) + list(new)
    except Exception:
        traceback.print_exc()
    finally:
        _cont_lock.release()
