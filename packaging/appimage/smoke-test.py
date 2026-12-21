"""Launch an AppImage with a disposable library and check both playback and browser handoff."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import wave


def main(image):
    if os.getuid() == 0:
        raise SystemExit("Run this test as an unprivileged user")
    with tempfile.TemporaryDirectory(prefix="af-", dir="/tmp") as tmp:
        home = Path(tmp)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        if port in (47661, 47662):
            raise RuntimeError("Reserved port")
        music = home / "music"
        music.mkdir()
        with wave.open(str(music / "test.wav"), "wb") as f:
            f.setparams((1, 2, 16000, 0, "NONE", ""))
            f.writeframes(bytes(320000))
        data = home / "data"
        data.mkdir()
        (data / "settings.json").write_text(json.dumps(dict(folders=[str(music)], current=str(music),
            remote_on=False, discord=False, online_artist_photos=False, online_recommendations=False)))
        opener = home / "xdg-open"
        opener.write_text('#!/bin/sh\necho "$1" > "$HOME/opened"\n')
        opener.chmod(0o755)
        env = dict(HOME=tmp, PATH=tmp + ":/usr/bin:/bin", AF_PLAYER_PORT=str(port),
                   AF_DATA=str(data), AF_CACHE=tmp + "/cache", AF_NO_DOWNLOADER="1",
                   AF_BROWSER_MODE="1", AF_MPV_ARGS="--ao=null", AF_NO_SYSTEM_SERVICES="1")
        if os.getenv("APPIMAGE_EXTRACT_AND_RUN"):
            env["APPIMAGE_EXTRACT_AND_RUN"] = "1"
        url = f"http://127.0.0.1:{port}/"

        def api(path, body=None):
            request = urllib.request.Request(url + "api/" + path,
                None if body is None else json.dumps(body).encode(), {"Content-Type":"application/json"})
            with urllib.request.urlopen(request, timeout=3) as response:
                return json.load(response)

        proc = subprocess.Popen([str(image.resolve())], cwd=tmp, env=env)
        try:
            for _ in range(350):
                if proc.poll() is not None:
                    raise RuntimeError(f"AppImage exited with {proc.returncode}")
                if (home / "opened").exists() and (rows := api("tracks")):
                    break
                time.sleep(.1)
            else:
                raise TimeoutError("Browser or library did not start")
            assert (home / "opened").read_text().strip() == url
            assert len(rows) == 1
            api("play", {"ids":[rows[0]["id"]]})
            time.sleep(1)
            state = api("state")
            assert state["track"]["id"] == rows[0]["id"] and state["pos"] > 0
            print("Browser handoff and playback passed", port)
        except Exception:
            log = home / "cache/logs/player.log"
            if log.exists():
                print(log.read_text()[-1200:], file=sys.stderr)
            raise
        finally:
            proc.terminate()
            proc.wait(timeout=15)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
