# Optional downloader integration

**Context.** The player can run from its own repository. The separate downloader
provides provider searches, recommendations that can be downloaded, and download jobs.

**Decision.** Detect the add-on's Python package at startup in `downloader/` relative
to the repository, next to the installed `app/` directory, then at
`AF_DOWNLOADER_DIR`. Expose the result as the read-only
`downloader_available` settings field on desktop and mobile. Use it to gate both
the UI and the associated API routes.

**Consequences.** A standalone player uses local playback, search and mixes
without making downloader requests. A machine with the add-on continues to use
the existing downloader API. The player reuses a running loopback
downloader or starts its own child on first use. The add-on folder is excluded
from player packages. Placing it next to `app/` keeps it outside atomic player
updates. Changes to the add-on location take effect on the next startup.

**Alternatives considered.** An HTTP health check would make the UI depend on
whether the downloader service happened to be running. Keeping the integration
in a separate player build would duplicate the installation and testing paths.

### Add-on release notices

The desktop compares the packaged DOWNLOADER_VERSION with the add-on's VERSION file. An absent add-on or an older installation without a version can still receive the notice. No online check or add-on startup is needed. The local downloader-notices.json records first use, first detection and dismissal for each profile. New add-on versions can reuse one Drive folder without changing the player updater or including provider code in player releases. The AppImage uses the user data directory because its mounted filesystem is read-only.
