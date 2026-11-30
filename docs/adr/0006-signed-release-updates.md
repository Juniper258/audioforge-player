# Signed release updates

## Context

A GitHub account compromise must not be sufficient to publish executable updates. Updates also need to preserve music, app data, and normal startup on an offline PC.

## Decision

The player queries the latest stable release at startup, rate-limits attempts on disk, and accepts stable numeric versions newer than the installed VERSION. The release tag is `vMAJOR.MINOR.PATCH` or `MAJOR.MINOR.PATCH`. Publish `audioforge-player-linux.zip` or `audioforge-player-windows.zip` and the adjacent `.minisig` asset. The archive contains VERSION, player-app, player/server.py, and the complete application payload at its root. VERSION must match the tag. Sign the exact ZIP with minisign and keep the private key offline. Embed the public key and repository coordinates in update_engine.py before shipping configured releases.

The updater verifies the archive with its built-in minisign-format Ed25519 check (`player/minisign.py`, no external executable) before staging and again at restart. Staging keeps one signed package in the platform cache. The launcher uses an interpreter outside the application directory to supervise the swap and wait for startup confirmation. A short-lived journal records the swap. One adjacent previous application directory exists during the trial and is deleted after confirmation. A startup failure restores it. Release packaging keeps external runtimes, app data, music, and any optional downloader outside the replaceable directory. Data schemas must stay compatible with the immediately previous release so the restored app can start.

## Consequences

The installed application directory and its parent must permit rename operations. The launcher needs the Python runtime available independently of the replaceable directory. For developer checkouts and direct uvicorn launches, use manual upgrades or the installed launcher as appropriate. Checks are disabled until the repository constants are set.

## Alternatives considered

Overwriting individual files makes rollback incomplete after a partial write. Trusting the GitHub release alone also trusts the GitHub account for code execution.
