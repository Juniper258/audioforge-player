"""Check the actual desktop entry, embedded update channel and delta manifest."""
import configparser
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile


def check(image):
    version = (Path(__file__).resolve().parents[2] / "VERSION").read_text().strip()
    assert image.name == f"AudioForge_Player-{version}-x86_64.AppImage"
    channel = "gh-releases-zsync|Juniper258|audioforge-player|latest|AudioForge_Player-*-x86_64.AppImage.zsync"
    assert subprocess.check_output([image, "--appimage-updateinformation"], text=True).strip() == channel
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([image, "--appimage-extract", "audioforge-player.desktop"],
                       cwd=tmp, check=True, stdout=subprocess.DEVNULL)
        desktop = configparser.ConfigParser(interpolation=None)
        desktop.optionxform = str
        desktop.read(Path(tmp) / "squashfs-root/audioforge-player.desktop")
        entry = desktop["Desktop Entry"]
        for key in ("Homepage", "UpdateURL"):
            assert entry["X-AppImage-" + key] == "https://github.com/Juniper258/audioforge-player"
        assert entry["X-AppImage-Name"] == entry["Name"] == "AudioForge Player"
        assert entry["X-AppImage-Version"] == version
        assert entry["X-AppImage-Arch"] == "x86_64"
    with Path(str(image) + ".zsync").open("rb") as stream:
        header = dict(line.decode().strip().split(": ", 1) for line in iter(stream.readline, b"\n"))
        assert stream.read(1)
    assert header["Filename"] == header["URL"] == image.name
    assert int(header["Length"]) == image.stat().st_size
    with image.open("rb") as stream:
        assert header["SHA-1"] == hashlib.file_digest(stream, "sha1").hexdigest()
    print("Desktop metadata, update channel and zsync target verified")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
