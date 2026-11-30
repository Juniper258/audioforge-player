# Releasing

`packaging/release.sh` builds every package into `~/Escritorio/audioforge-releases` (or the directory passed as first argument), writes `SHA256SUMS` and signs the update archives with minisign when a key is available. It never creates a GitHub release or a tag.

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

1. Install minisign (`pacman -S minisign`, `apt install minisign`).
2. Create the key pair once, on a trusted machine: `mkdir -p ~/.minisign && minisign -G -p ~/.minisign/audioforge-player.pub -s ~/.minisign/audioforge-player.key`.
3. Keep the private key outside the repository and keep an offline copy (encrypted USB drive or printed passphrase backup). Anyone holding it can publish updates that every installed player will run. Losing it means shipping a new public key in a manual release.
4. Copy the public key (second line of the `.pub` file, starting with `RW`) into `PUBLIC_KEY` in `player/update_engine.py`, and set the repository coordinates there. Until then the player never downloads updates.
5. Build and sign: `packaging/release.sh`. Use `MINISIGN_KEY=/path/to/key` for another location.
6. Check a signature: `minisign -V -P <public key> -m audioforge-player-linux.zip`.

Publish the assets, the `.minisig` files and `SHA256SUMS` on the GitHub release yourself.
