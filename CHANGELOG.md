# Changelog

## 1.0.0

- Add signed GitHub release updates with notification, automatic preparation, and an opt-out. Without a configured public key the player only announces new releases.
- Apply updates on restart and restore the previous version if startup fails.
- Split the backend into focused modules (see `player/README.md`).
- Add a local dependency check with guided repair and a browser fallback when the native window cannot start.
- Add local extensions loaded from the data folder.
- Add music-disk identity so a library survives a disk reconnecting at another mount point.
- Add official music videos, lyrics sources, translation and romanization, listening recap and the Discover mixes.
- Use platform data and cache directories, bound disposable caches, and rotate logs.
- Fix hidden elements that remained visible, the default lyrics translation language, small-library Discover groups, and the partial-album label.
