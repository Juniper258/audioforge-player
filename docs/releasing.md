# Releasing

`packaging/release.sh` builds every package into `~/audioforge-releases` (or the directory passed as first argument), writes `SHA256SUMS` and signs the update archives when a key is available. It never creates a GitHub release or a tag.

Before building, add the new version to `CHANGELOG.md` and its Spanish translation to `CHANGELOG.es.md`. The "What's new" panel shows the Spanish notes when the interface is in Spanish and falls back to English for any version that is missing there.

## Assets

| File | Purpose |
| --- | --- |
| `audioforge-player-<version>-linux.tar.gz` | Installer package for Linux (`install.sh`, `uninstall.sh`, application payload). |
| `audioforge-player-linux.zip` and `.minisig` | Update archive for the in-app updater (payload at the archive root). |
| `audioforge-player-<version>-windows.zip` | Portable Windows package with `install.ps1`. |
| `audioforge-player-windows.zip` and `.minisig` | Update archive for the in-app updater on Windows. |
| `SHA256SUMS` | Checksums of the installer packages and update archives. |

The updater only accepts the two fixed names `audioforge-player-linux.zip` and `audioforge-player-windows.zip` with an adjacent `.minisig`, and the `VERSION` file in the archive must match the release tag (see ADR 0006).

## Signing key

The updater verifies archives with a built-in implementation of the minisign signature format (Ed25519, `player/minisign.py`), so users do not need minisign installed. Keys and signatures are minisign compatible.

1. Create the key pair once, on a trusted machine, with the `cryptography` package available: `python packaging/tools/minisign_tool.py keygen audioforge-player.pub audioforge-player.key`. The key has no passphrase; the tool creates the secret file with mode 0600.
2. Keep the private key outside the repository, in a directory only you can read (mode 0700), and keep an offline copy (for example an encrypted USB drive). Anyone holding it can publish updates that every installed player will run. If it is lost, installed copies can no longer be updated and users have to install a new release by hand with a new public key.
3. The public key (second line of the `.pub` file, starting with `RW`) is `PUBLIC_KEY` in `player/update_engine.py`.
4. Build and sign: `packaging/release.sh`. It signs `audioforge-player-linux.zip` and `audioforge-player-windows.zip` with the key at `~/.minisign/audioforge-player.key`; use `AF_SIGNING_KEY=/path/to/key` for another location.
5. Check a signature: `python -c "import sys; sys.path.insert(0, 'player'); import minisign, update_engine; print(minisign.verify_file(update_engine.PUBLIC_KEY, 'audioforge-player-linux.zip', 'audioforge-player-linux.zip.minisig'))"`, or `minisign -V -P <public key> -m audioforge-player-linux.zip` if minisign is installed.

Publish the assets, the `.minisig` files and `SHA256SUMS` on the GitHub release yourself.
