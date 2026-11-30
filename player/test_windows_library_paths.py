import sqlite3

import pytest

import library
import platform_compat
import player_state


@pytest.mark.parametrize("folder", [
    r"C:\Users\María José\Music\Mi Música",
    "c:/users/maría josé/music/mi música/",
    "C:\\",
])
def test_windows_folder_filter_matches_existing_track_paths(monkeypatch, folder):
    monkeypatch.setattr(platform_compat, "is_windows", lambda: True)
    with sqlite3.connect(":memory:") as db:
        player_state._init_library(db)
        db.executemany("INSERT INTO tracks(path) VALUES (?)", [
            (r"C:\Users\María José\Music\Mi Música\Canción.FLAC",),
            ("C:/Users/María José/Music/Mi Música/Another.mp3",),
            (r"D:\Users\María José\Music\Mi Música\Another.flac",),
        ])
        where, args = library._in_folder(folder)
        assert db.execute(f"SELECT count(*) FROM tracks {where}", args).fetchone() == (2,)


def test_remap_windows_path_preserves_filename_case():
    import transfer

    assert transfer._map_path(
        r"C:\Users\María José\Music\Album\Canción.FLAC",
        "c:/users/maría josé/music/",
        r"D:\Música",
    ) == r"D:\Música\Album\Canción.FLAC"
