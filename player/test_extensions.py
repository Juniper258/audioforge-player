import os
import sys

import pytest

import extensions

pytestmark = pytest.mark.skipif(os.name == "nt", reason="POSIX ownership checks")

SOURCE = "def register(player):\n    player.loaded.append(__name__)\n"


class Host:
    def __init__(self):
        self.loaded = []


def make(tmp_path, mode=0o700):
    directory = tmp_path / "extensions"
    directory.mkdir()
    directory.chmod(mode)
    (directory / "sample.py").write_text(SOURCE)
    return directory


def test_missing_directory_loads_nothing(tmp_path):
    host = Host()
    extensions.load(host, tmp_path / "extensions")
    assert host.loaded == []


def test_loads_every_module_and_calls_register(tmp_path):
    directory = make(tmp_path)
    (directory / "_skipped.py").write_text(SOURCE)
    (directory / "notes.txt").write_text("x")
    host = Host()
    extensions.load(host, directory)
    assert host.loaded == ["audioforge_extension_sample"]


@pytest.mark.parametrize("mode", [0o770, 0o755, 0o777])
def test_directory_accessible_to_others_is_refused(tmp_path, mode):
    host = Host()
    extensions.load(host, make(tmp_path, mode))
    assert host.loaded == []


def test_file_writable_by_others_is_refused(tmp_path):
    directory = make(tmp_path)
    (directory / "sample.py").chmod(0o666)
    host = Host()
    extensions.load(host, directory)
    assert host.loaded == []


def test_symlinked_module_is_followed(tmp_path):
    directory = make(tmp_path)
    (directory / "sample.py").unlink()
    target = tmp_path / "private.py"
    target.write_text(SOURCE)
    target.chmod(0o600)
    (directory / "linked.py").symlink_to(target)
    host = Host()
    extensions.load(host, directory)
    assert host.loaded == ["audioforge_extension_linked"]


def test_broken_extension_does_not_stop_the_others(tmp_path):
    directory = make(tmp_path)
    (directory / "a_broken.py").write_text("raise RuntimeError\n")
    host = Host()
    extensions.load(host, directory)
    assert host.loaded == ["audioforge_extension_sample"]


def test_no_lyrics_rules_are_opt_in(monkeypatch):
    import lyrics_files
    monkeypatch.setattr(lyrics_files, "NO_LYRICS_RULES", [])
    assert not lyrics_files.no_lyrics("Splatoon", "/m/a.flac")
    lyrics_files.NO_LYRICS_RULES.append(lambda album, path: "instrumental" in album.lower())
    assert lyrics_files.no_lyrics("Instrumental Hits", "/m/a.flac")
    assert not lyrics_files.no_lyrics(None, None)
