#!/usr/bin/env python3
"""AudioForge Player audio analyzer (separate process).

Extracts, with Essentia + the official models from essentia.upf.edu:
  - mean discogs-effnet embedding (1280 d, normalised)
  - Discogs-400 styles (top 5 with probability)
  - mood (happy/sad/aggressive/relaxed/party), danceability, voice/instrumental,
    voice gender, approachability and engagement
  - BPM, key/mode, loudness (integrated LUFS) and energy

Writes to analysis.db (separate from library.db, so it can be reverted by deleting a file).

Usage:
  analyze_worker.py                     # analyze whatever is missing from the library
  analyze_worker.py --limit 50
  analyze_worker.py --paths list.txt    # only those paths
  analyze_worker.py --preview URL       # analyze a preview and print JSON to stdout
  analyze_worker.py --pause-if-busy     # wait if a game is running or CPU is above 60 %

Low resources: nice 19, ionice -c3, affinity to 4 E cores (8-11) and TF to 4 threads.
"""
import argparse
import json
import math
import os
import signal
import sqlite3
import sys
import subprocess
import tempfile
import time
import traceback
from array import array
from pathlib import Path

import platform_compat
import store
from runtime_logs import LogStream, write_log

WAVEFORM_BUCKETS = 300


def waveform_peaks(path):
    command = ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:a:0",
               "-af", "aresample=2000", "-ar", "2000", "-ac", "2", "-f", "s16le", "-"]
    try:
        result = subprocess.run(platform_compat.lower_priority(command, 19), stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, timeout=60, **platform_compat.process_flags(True))
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode or not result.stdout or len(result.stdout) % 4:
        return None
    samples = array("h", result.stdout)
    if sys.byteorder != "little":
        samples.byteswap()
    frames = len(samples) // 2
    peaks = bytearray()
    for bucket in range(WAVEFORM_BUCKETS):
        start = bucket * frames // WAVEFORM_BUCKETS
        end = max(start + 1, (bucket + 1) * frames // WAVEFORM_BUCKETS)
        peak = max(map(abs, samples[2 * start:2 * end]))
        peaks.append(round(peak * 255 / 32768))
    return bytes(peaks)


VER = 1
DATA = store.data_dir()
DEFAULT_DB = os.path.join(DATA, "analysis.db")
DEFAULT_LIB = os.path.join(DATA, "library.db")
MODELS = store.models_dir(legacy=Path(__file__).resolve().parents[1] / "analyzer-models")
LOG = store.cache_dir() / "logs/analysis.log"

E_CORES = list(range(8, 12))
REMOVABLE_PREFIXES = ("/mnt", "/media", "/run/media/" + os.environ.get("USER", ""))

_stop = False


def log(msg, path=LOG):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    try:
        write_log(path, line)
    except OSError:
        pass


def _on_term(*_):
    global _stop
    _stop = True
    log("stop signal received; finishing the current song and exiting")



SCHEMA = """
CREATE TABLE IF NOT EXISTS tracks(
  path TEXT PRIMARY KEY, mtime REAL NOT NULL, ver INTEGER NOT NULL,
  dur REAL, emb BLOB, dim INTEGER,
  bpm REAL, bpm_conf REAL, key TEXT, scale TEXT, key_strength REAL,
  loudness REAL, energy REAL,
  dance REAL, mood_happy REAL, mood_sad REAL, mood_aggr REAL,
  mood_relax REAL, mood_party REAL, voice REAL, female REAL,
  approach REAL, engage REAL,
  styles TEXT, ok INTEGER NOT NULL DEFAULT 1, err TEXT, ts REAL
);
CREATE INDEX IF NOT EXISTS ix_an_ok ON tracks(ok);
CREATE TABLE IF NOT EXISTS cache(key TEXT PRIMARY KEY, ts REAL, data TEXT);
"""


def open_db(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.executescript(SCHEMA)
    return conn


def set_cache(conn, key, obj):
    conn.execute("INSERT OR REPLACE INTO cache(key, ts, data) VALUES(?,?,?)",
                 (key, time.time(), json.dumps(obj, ensure_ascii=False)))



def mount_ok(path):
    """The library lives on a USB drive that sometimes drops: if the mount point
    disappears, it does not mean the songs are broken."""
    for prefix in REMOVABLE_PREFIXES:
        if path.startswith(prefix + "/"):
            root = os.path.join(prefix, path[len(prefix) + 1:].split("/")[0])
            return os.path.ismount(root) and os.path.isdir(root)
    return True


def is_io_error(exc):
    return isinstance(exc, OSError) and getattr(exc, "errno", None) in (5, 6, 19, 116)


def _windows_cpu_percent(interval):
    import ctypes
    from ctypes import wintypes

    class FileTime(ctypes.Structure):
        _fields_ = [("low", wintypes.DWORD), ("high", wintypes.DWORD)]

    def value(stamp):
        return (stamp.high << 32) | stamp.low

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    def snap():
        idle, kernel, user = FileTime(), FileTime(), FileTime()
        kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
        return value(idle), value(kernel) + value(user)

    i1, t1 = snap()
    time.sleep(interval)
    i2, t2 = snap()
    if t2 == t1:
        return 0.0
    return 100.0 * (1.0 - (i2 - i1) / (t2 - t1))


def _cpu_percent(interval=2.0):
    if sys.platform == "win32":
        return _windows_cpu_percent(interval)

    def snap():
        with open("/proc/stat") as f:
            v = [int(x) for x in f.readline().split()[1:]]
        return v[3] + v[4], sum(v)
    i1, t1 = snap()
    time.sleep(interval)
    i2, t2 = snap()
    if t2 == t1:
        return 0.0
    return 100.0 * (1.0 - (i2 - i1) / (t2 - t1))


GAME_COMMS = {"steam", "steamwebhelper", "gamescope", "wine", "wine64", "wine-preloader",
              "proton", "pressure-vessel", "dota2", "cs2", "dwarfs", "ffxiv_dx11.exe"}
GAME_STEMS = {name[:-4] if name.endswith(".exe") else name for name in GAME_COMMS}


def _windows_game_running():
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True,
                             text=True, errors="replace", timeout=10,
                             creationflags=0x08000000).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for line in out.splitlines():
        name = line.split('","')[0].strip('"').lower()
        stem = name[:-4] if name.endswith(".exe") else name
        if stem in GAME_STEMS and stem not in ("steam", "steamwebhelper"):
            return name
    return None


def game_running():
    """Steam/Proton game running: SteamAppId/SteamGameId in the process environment."""
    if sys.platform == "win32":
        return _windows_game_running()
    me = os.getuid()
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            if os.stat(f"/proc/{pid}").st_uid != me:
                continue
            with open(f"/proc/{pid}/comm") as f:
                comm = f.read().strip()
            if comm in GAME_COMMS and comm not in ("steam", "steamwebhelper"):
                return comm
            with open(f"/proc/{pid}/environ", "rb") as f:
                env = f.read(65536)
            if b"SteamAppId=" in env or b"SteamGameId=" in env:
                return f"steam app ({comm})"
        except OSError:
            continue
    return None


def wait_if_busy(conn):
    while not _stop:
        game = game_running()
        cpu = _cpu_percent()
        if game:
            log(f"pause: a game is running ({game}); retrying in 2 min")
            time.sleep(120)
            continue
        if cpu > 60:
            log(f"pause: CPU at {cpu:.0f} %; retrying in 2 min")
            time.sleep(120)
            continue
        return



_models = None


def _load_models(threads):
    """Lazy load: the preview worker starts and dies many times."""
    global _models
    if _models is not None:
        return _models
    import essentia.standard as es
    import essentia
    essentia.log.warningActive = essentia.log.infoActive = False

    def head(name):
        j = json.load(open(os.path.join(MODELS, name + "-discogs-effnet-1.json")))
        inp = j["schema"]["inputs"][0]["name"]
        out = [o["name"] for o in j["schema"]["outputs"]
               if o.get("output_purpose") == "predictions"][0]
        return (es.TensorflowPredict2D(graphFilename=os.path.join(MODELS, name + "-discogs-effnet-1.pb"),
                                       input=inp, output=out),
                list(j["classes"]))

    emb = es.TensorflowPredictEffnetDiscogs(
        graphFilename=os.path.join(MODELS, "discogs-effnet-bs64-1.pb"),
        output="PartitionedCall:1")
    heads = {n: head(n) for n in ("genre_discogs400", "mood_happy", "mood_sad",
                                  "mood_aggressive", "mood_relaxed", "mood_party",
                                  "danceability", "voice_instrumental", "gender",
                                  "approachability_regression", "engagement_regression")}
    _models = (es, emb, heads)
    return _models


def _prob(x, classes, name):
    """Time average of the probability of class `name`."""
    i = classes.index(name)
    return float(x[:, i].mean())


def _decode(path):
    """Decode with ffmpeg to 44.1 kHz stereo float32.

    Essentia (AudioLoader) blows up on some OPUS/M4A files in this library
    ("Unsupported codec" and even a free(): invalid size). ffmpeg reads them all.
    Limited to 10 min: plenty for the embedding and avoids decoding endless mixes.
    """
    import numpy as np
    import subprocess
    p = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-t", "600",
                        "-f", "f32le", "-acodec", "pcm_f32le", "-ac", "2",
                        "-ar", "44100", "-"],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180)
    if p.returncode != 0 or not p.stdout:
        raise RuntimeError("ffmpeg could not decode: " +
                           (p.stderr or b"").decode("utf-8", "replace")[:200])
    audio = np.frombuffer(p.stdout, dtype="<f4")
    if audio.size < 2:
        raise RuntimeError("empty audio")
    return audio.reshape(-1, 2)


def analyze_file(path, threads=4):
    es, emb_model, heads = _load_models(threads)
    t0 = time.time()
    stereo = _decode(path)
    mono = stereo.mean(axis=1)
    dur = len(mono) / 44100.0
    mono44 = mono

    out = {"dur": dur}

    try:
        if dur >= 5:
            bpm, _beats, conf, _ests, _iv = es.RhythmExtractor2013(
                method="degara", maxTempo=200, minTempo=40)(mono44)
            out["bpm"] = float(bpm)
            out["bpm_conf"] = float(conf)
    except Exception:
        out["bpm"] = None
        out["bpm_conf"] = None
    try:
        if dur >= 8:
            key, scale, strength = es.KeyExtractor(profileType="edma")(mono44)
            out["key"], out["scale"], out["key_strength"] = key, scale, float(strength)
    except Exception:
        out["key"] = out["scale"] = None
        out["key_strength"] = None

    try:
        if len(stereo) > 4410:
            ebu = es.LoudnessEBUR128(sampleRate=44100.0)(stereo)
            lufs = float(ebu[2])
            out["loudness"] = lufs
            out["energy"] = max(0.0, min(1.0, (lufs + 30.0) / 26.0))
        else:
            raise RuntimeError("too short")
    except Exception:
        rms = float((mono44 ** 2).mean()) ** 0.5
        lufs = 20.0 * math.log10(rms + 1e-9) - 3.0
        out["loudness"] = lufs
        out["energy"] = max(0.0, min(1.0, (lufs + 30.0) / 26.0))

    a16 = es.Resample(inputSampleRate=44100, outputSampleRate=16000)(mono44)
    emb = emb_model(a16)
    if emb.ndim != 2 or emb.shape[0] == 0:
        raise RuntimeError("no embedding")
    mean = emb.mean(axis=0).astype("float32")
    norm = float((mean ** 2).sum()) ** 0.5
    if norm <= 0:
        raise RuntimeError("null embedding")
    mean = mean / norm
    out["emb"] = mean

    def pred(name):
        alg, classes = heads[name]
        return alg(emb), classes

    x, cls = pred("genre_discogs400")
    avg = x.mean(axis=0)
    idx = avg.argsort()[::-1][:5]
    out["styles"] = [{"style": cls[int(i)], "p": round(float(avg[int(i)]), 4)} for i in idx]

    for key, name, cls_name in (("mood_happy", "mood_happy", "happy"),
                                ("mood_sad", "mood_sad", "sad"),
                                ("mood_aggr", "mood_aggressive", "aggressive"),
                                ("mood_relax", "mood_relaxed", "relaxed"),
                                ("mood_party", "mood_party", "party"),
                                ("dance", "danceability", "danceable"),
                                ("voice", "voice_instrumental", "voice"),
                                ("female", "gender", "female")):
        x, cls = pred(name)
        out[key] = _prob(x, cls, cls_name)

    for key, name in (("approach", "approachability_regression"),
                      ("engage", "engagement_regression")):
        x, _cls = pred(name)
        out[key] = float(x.mean())

    out["secs"] = round(time.time() - t0, 2)
    return out


def row_from_result(path, mtime, r):
    emb = r.get("emb")
    return {
        "path": path, "mtime": mtime, "ver": VER, "dur": r.get("dur"),
        "emb": emb.astype("float32").tobytes() if emb is not None else None,
        "dim": int(emb.shape[0]) if emb is not None else None,
        "bpm": r.get("bpm"), "bpm_conf": r.get("bpm_conf"),
        "key": r.get("key"), "scale": r.get("scale"), "key_strength": r.get("key_strength"),
        "loudness": r.get("loudness"), "energy": r.get("energy"),
        "dance": r.get("dance"), "mood_happy": r.get("mood_happy"),
        "mood_sad": r.get("mood_sad"), "mood_aggr": r.get("mood_aggr"),
        "mood_relax": r.get("mood_relax"), "mood_party": r.get("mood_party"),
        "voice": r.get("voice"), "female": r.get("female"),
        "approach": r.get("approach"), "engage": r.get("engage"),
        "styles": json.dumps(r.get("styles") or [], ensure_ascii=False),
        "ok": 1, "err": None, "ts": time.time(),
    }


def save(conn, row):
    cols = list(row)
    conn.execute(
        f"INSERT OR REPLACE INTO tracks({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
        [row[c] for c in cols])
    conn.commit()


def mark_error(conn, path, mtime, err):
    conn.execute(
        "INSERT OR REPLACE INTO tracks(path,mtime,ver,ok,err,ts) VALUES(?,?,?,0,?,?)",
        (path, mtime, VER, str(err)[:500], time.time()))
    conn.commit()



def analyze_preview(url, threads=2):
    """Analyze a 30 s preview (http/https, file:// or local path) and return
    the same JSON that is stored in the database, with the embedding as a list."""
    tmp = None
    try:
        if url.startswith("http://") or url.startswith("https://"):
            import httpx
            with httpx.Client(timeout=30, follow_redirects=True) as c:
                r = c.get(url)
                r.raise_for_status()
                if len(r.content) > 30 * 1024 * 1024:
                    raise RuntimeError("preview too large")
                fd, tmp = tempfile.mkstemp(suffix=".mp3", prefix="afprev-")
                with os.fdopen(fd, "wb") as f:
                    f.write(r.content)
                path = tmp
        else:
            path = url[7:] if url.startswith("file://") else url
        r = analyze_file(path, threads=threads)
        r["emb"] = [round(float(x), 6) for x in r["emb"]]
        r["path"] = url
        r["mtime"] = 0.0
        r["ver"] = VER
        r["ok"] = 1
        return r
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass



def main():
    ap = argparse.ArgumentParser(description="AudioForge Player audio analyzer")
    ap.add_argument("--db", default=os.environ.get("AF_ANALYSIS_DB", DEFAULT_DB))
    ap.add_argument("--library", default=os.environ.get("AF_LIBRARY_DB", DEFAULT_LIB))
    ap.add_argument("--paths", metavar="FILE", help="list of paths (one per line)")
    ap.add_argument("--path", action="append", default=[], help="single path (repeatable)")
    ap.add_argument("--preview", metavar="URL", help="analyze a preview and print JSON to stdout")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--force", action="store_true", help="re-analyze even if already up to date")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--pause-if-busy", action="store_true")
    ap.add_argument("--no-affinity", action="store_true")
    ap.add_argument("--log", default=LOG)
    args = ap.parse_args()

    threads = max(1, min(4, args.threads))
    os.environ["TF_NUM_INTRAOP_THREADS"] = str(threads)
    os.environ["TF_NUM_INTEROP_THREADS"] = "1"
    os.environ["OMP_NUM_THREADS"] = str(threads)
    os.environ["TF_CPP_MIN_LOG_LEVEL"] = "3"
    os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
    if hasattr(os, "nice"):
        try:
            os.nice(19)
        except OSError:
            pass
    if hasattr(os, "sched_setaffinity") and not args.no_affinity and (os.cpu_count() or 0) >= 24:
        try:
            os.sched_setaffinity(0, E_CORES)
        except OSError:
            pass

    signal.signal(signal.SIGTERM, _on_term)
    signal.signal(signal.SIGINT, _on_term)

    if args.preview:
        try:
            print(json.dumps(analyze_preview(args.preview, threads=threads),
                             ensure_ascii=False))
            return 0
        except Exception as e:
            print(json.dumps({"ok": 0, "err": str(e)[:500]}))
            return 1

    if not os.path.exists(args.library):
        log(f"library.db does not exist ({args.library}); exiting", args.log)
        return 2

    lib = sqlite3.connect(f"{Path(args.library).absolute().as_uri()}?mode=ro", uri=True, timeout=30)
    lib.row_factory = sqlite3.Row
    conn = open_db(args.db)

    if args.paths or args.path:
        paths = list(args.path)
        if args.paths:
            with open(args.paths) as f:
                paths += [ln.strip() for ln in f if ln.strip()]
        done = {r[0]: (r[1], r[2], r[3]) for r in conn.execute(
            "SELECT path, mtime, ver, ok FROM tracks")}
        pending = []
        for p in paths:
            try:
                st = os.stat(p)
                if not args.force and done.get(p) == (st.st_mtime, VER, 1):
                    continue
                pending.append((p, st.st_mtime))
            except OSError as e:
                log(f"cannot read {p}: {e}", args.log)
        total = len(pending)
    else:
        rows = lib.execute("SELECT path, mtime FROM tracks ORDER BY path").fetchall()
        done = {r[0]: (r[1], r[2], r[3]) for r in conn.execute(
            "SELECT path, mtime, ver, ok FROM tracks")}
        pending = [(r["path"], r["mtime"]) for r in rows
                if done.get(r["path"]) != (r["mtime"], VER, 1)]
        total = len(pending)

    if args.limit:
        pending = pending[:args.limit]
    if not pending:
        log("nothing to analyze: everything is up to date", args.log)
        return 0

    log(f"starting: {len(pending)} songs to analyze (of {total} pending)", args.log)
    t0 = time.time()
    done = errors = 0
    for i, (path, mtime) in enumerate(pending, 1):
        if _stop:
            break
        if args.pause_if_busy:
            wait_if_busy(conn)
            if _stop:
                break
        if not mount_ok(path):
            log("the library is not mounted; stopping without marking errors", args.log)
            return 0
        try:
            r = analyze_file(path, threads=threads)
            save(conn, row_from_result(path, mtime, r))
            done += 1
            secs = r.get("secs", 0)
            if i % 10 == 0 or i == 1:
                el = time.time() - t0
                rate = done / el if el else 0
                eta = (len(pending) - i) / rate if rate else 0
                log(f"{i}/{len(pending)} · {secs:.1f} s/song · {rate:.2f}/s · "
                    f"{eta / 3600:.1f} h left · {os.path.basename(path)}", args.log)
                set_cache(conn, "meta:rate", {"rate": rate, "secs": secs,
                                              "done": done, "total": len(pending), "ts": time.time()})
        except Exception as e:
            msg = str(e).lower()
            io_like = any(x in msg for x in ("input/output error", "i/o error",
                                             "stale file handle", "transport endpoint"))
            if is_io_error(e) or io_like or not mount_ok(path):
                log(f"I/O error with {path}: {e}; stopping without marking the song", args.log)
                return 0
            if isinstance(e, FileNotFoundError) and not os.path.isdir(os.path.dirname(path)):
                log("the library folder disappeared; stopping", args.log)
                return 0
            errors += 1
            mark_error(conn, path, mtime, e)
            log(f"error in {os.path.basename(path)}: {e}", args.log)
            traceback.print_exc()

    el = time.time() - t0
    rate = done / el if el else 0
    log(f"done: {done} analyzed, {errors} errors, {el / 60:.1f} min "
        f"({rate:.2f} songs/s)", args.log)
    set_cache(conn, "meta:rate", {"rate": rate, "done": done, "total": len(pending),
                                  "ts": time.time(), "finished": True})
    return 0


if __name__ == "__main__":
    if os.environ.get("AF_ANALYSIS_LOG"):
        sys.stderr = LogStream(Path(os.environ["AF_ANALYSIS_LOG"]))
    sys.exit(main())
