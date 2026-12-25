# AudioForge Player

AudioForge Player plays a local music library through mpv. The desktop interface runs in a browser or a GTK window. The optional phone server offers remote control and playback in a mobile browser.
In the desktop app, drag the top edge or double-click it to maximize or restore. On Linux, empty header areas also move the window. Clear queue sits above Close only at panel widths of 270 px or less.


AudioForge Player is an independent project. It has no affiliation with any
third-party service mentioned here. You are responsible for using music you
own or are otherwise legally authorized to use. See
[third-party notices](THIRD_PARTY_NOTICES.md) for licensing and attribution.

![Home screen with recent albums and daily mixes](docs/screenshots/01-home.png)

![Album page in the dark theme](docs/screenshots/03-album-dark.png)

![Full-screen synchronized lyrics in the dark theme](docs/screenshots/10-lyrics-dark.png)

![Listening recap for all time](docs/screenshots/06-recap-all.png)

<img src="docs/screenshots/m1-now-playing.png" alt="Phone interface showing the now playing screen" width="260">
<img src="docs/screenshots/m2-lyrics.png" alt="Phone interface showing synchronized lyrics with the current line highlighted" width="260">

The screenshots use a fictional library generated for the documentation.

## Run on Linux without installing

Download the x86-64 AppImage from [Releases](https://github.com/Juniper258/audioforge-player/releases). Allow execution in your file manager and open the file, or run the following in the download directory.

```sh
chmod +x AudioForge_Player-1.2.1-x86_64.AppImage
./AudioForge_Player-1.2.1-x86_64.AppImage
```

The AppImage bundles Python, the player dependencies, mpv, FFmpeg and ffprobe. No administrator privileges are needed. On a standard glibc desktop it uses the native GTK window when supported, otherwise it opens the local player in your browser. Without FUSE, run the same command with `--appimage-extract-and-run`. In browser mode the local server stays running until you stop it with Ctrl+C in its terminal. Replace the AppImage to update. Settings and music stay outside the image.

## Install on Linux

Download `audioforge-player-<version>-linux.tar.gz` from the Releases page, then:

```sh
tar xzf audioforge-player-<version>-linux.tar.gz
cd audioforge-player-<version>-linux
./install.sh
```

The installer:

- detects your distribution from `/etc/os-release` and, if mpv, ffmpeg, Python 3.12+, PyGObject or the venv module are missing, prints the exact package command (pacman, apt, dnf or zypper) and asks before running it with sudo;
- copies the application to `~/.local/share/audioforge-player-app/app` and creates its own virtual environment next to it in `~/.local/share/audioforge-player-app/venv` (with access to the system PyGObject), then installs `requirements.txt` there;
- adds a launcher entry, an icon and the `audioforge-player` command in `~/.local/bin`.

Your library, settings and secrets stay in `~/.local/share/audioforge-player` and the cache in `~/.cache/audioforge-player`, so reinstalling or updating never touches them.

| Option | Effect |
| --- | --- |
| `--system` | Install for all users in `/opt/audioforge-player` and `/usr/local` (uses sudo). Automatic updates then need write access to `/opt`. |
| `--prefix DIR` | Install the application into `DIR`. |
| `--autostart` | Start the player with your desktop session. |
| `--skip-deps` | Do not check or install system packages. |
| `-y`, `--yes` | Do not ask for confirmation. |

To remove it, run `~/.local/share/audioforge-player-app/uninstall.sh`. It removes the application, launcher and icon and asks separately whether to delete your library and settings; the default is to keep them. Your music files are never touched.

The desktop window needs GTK 3, WebKit2GTK 4.1 and AyatanaAppIndicator. Without them the launcher opens the player in your default browser. If the player does not start, run `~/.local/share/audioforge-player-app/venv/bin/python ~/.local/share/audioforge-player-app/app/player/requirements_check.py --desktop`.

Release packages are built with `packaging/linux/build.sh` (see `packaging/release.sh` for the full release and signing procedure).

### Manual system packages

| Distribution | Command |
| --- | --- |
| Arch and derivatives | `sudo pacman -S mpv ffmpeg qrencode python-gobject gtk3 webkit2gtk-4.1 libayatana-appindicator` |
| Debian, Ubuntu and derivatives | `sudo apt install mpv ffmpeg qrencode python3-venv python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1 gir1.2-ayatanaappindicator3-0.1` |
| Fedora | `sudo dnf install mpv ffmpeg-free qrencode python3-gobject gtk3 webkit2gtk4.1 libayatana-appindicator-gtk3` |
| openSUSE | `sudo zypper install mpv qrencode python3-gobject typelib-1_0-Gtk-3_0 typelib-1_0-WebKit2-4_1 typelib-1_0-AyatanaAppIndicator3-0_1` |

On Fedora, the full `ffmpeg` comes from RPM Fusion. On openSUSE, ffmpeg comes from the Packman repository.

## Install on Windows

Download `audioforge-player-<version>-windows.zip` from the Releases page, extract it and run `install.cmd` (or `install.ps1` in PowerShell). The package contains its own Python 3.13, mpv and FFmpeg, so nothing else needs to be installed. The installer copies the application to `%LOCALAPPDATA%\Programs\AudioForge Player`, creates Start menu and desktop shortcuts and registers an uninstall entry. Your data stays in `%APPDATA%\audioforge-player` and `%LOCALAPPDATA%\audioforge-player`.

Options of `install.ps1`: `-InstallDir`, `-Autostart`, `-NoDesktopShortcut`, `-FirewallRule` (allows the phone interface on port 47662 for private networks; asks for administrator rights).

The window uses the Microsoft Edge WebView2 runtime, included in current Windows 10 and 11. If it is missing, install it with `winget install --id Microsoft.EdgeWebView2Runtime --exact`; until then the player opens in your browser. Windows packages are not code signed, so SmartScreen warns on first launch. The audio visualizer, bit-perfect system volume, the "listen from anywhere" tunnel and audio analysis are not available on Windows yet.

To remove it, use **Apps > Installed apps** or run `uninstall.ps1` from the installation folder; it asks separately whether to delete your data (default: keep).

### Troubleshooting (Windows)

- If nothing opens, or an error box appears, read `%LOCALAPPDATA%\AudioForge Player\logs\startup.log` (paste it in a bug report). `server-boot.log` in the same folder holds the server's first output.
- Start **AudioForge Player (debug)** from the Start menu (or `AudioForge Player (debug).cmd` in the install folder) to run the player in a console and see errors live.
- `install.cmd` must be run from the extracted folder, not from inside the zip. Its log is `install.log` next to `startup.log`. If it reports a missing DLL, install the Microsoft Visual C++ Redistributable: `winget install --id Microsoft.VCRedist.2015+.x64`.
- Without the Microsoft Edge WebView2 runtime the player opens in your default browser and keeps a tray icon (Open / Quit): `winget install --id Microsoft.EdgeWebView2Runtime --exact` gives it its own window.
- SmartScreen: choose **More info > Run anyway**. The packages are not code signed. `install.cmd` unblocks the extracted files for you.

## Run locally

Install Python, mpv, and FFmpeg. The desktop launcher also requires GTK 3, WebKitGTK, and their Python GObject bindings. Use a Python version compatible with the pinned dependencies in `requirements.txt`.

```sh
python -m venv venv
venv/bin/python -m pip install -r requirements.txt
./player-app
```

To use a browser, start the server and open `http://127.0.0.1:47661/`.

```sh
venv/bin/python -m uvicorn server:app --app-dir player --port 47661
```

In **Settings → Library → Music folders**, choosing **Add folder** saves and selects the directory immediately on desktop. For typed paths, choose **Save folders**. The desktop shows one active music folder at a time. Switch folders to revisit an earlier selection. To use the phone interface, enable it in Settings and open the link shown there. The phone server uses port 47662 by default.

In **Settings → Library → Lyrics sources**, add folders of `.lrc` or `.txt` files named after the audio files. Enable and order sources, then select **Save folders**. The phone has the same controls under **Settings → Lyrics**. Add folders outside the music library on the PC.

## Optional components

- **Downloader**. Extract the separate downloader ZIP and put its `downloader/` folder next to `app/` in an installed copy on Linux or Windows. For the AppImage, put it in `${XDG_DATA_HOME:-~/.local/share}/audioforge-player/downloader`. In a source checkout, put it next to `player-app`. Restart AudioForge to enable Downloads on the desktop and paired web player. `AF_DOWNLOADER_DIR` points to an optional alternative location. The player works independently of the add-on. Settings → Updates shows the current add-on status. New installations display a New badge until Downloads is opened. The downloader's source and packaging instructions live with the add-on.
- **Audio analysis**. The optional analyzer uses a Python 3.12 environment at `analyzer-venv/` with `essentia-tensorflow` and model files in the data directory. Run `python scripts/download-analyzer-models.py` to review the model license and install the optional files. Analysis supplies filters such as mood, energy, and vocals.
- **Online services**. Scrobbling, lyrics translation, and provider downloads depend on the relevant service and may require credentials.

Playlist filters accept phrases in English and Spanish. For example, `20 sad songs from the 2000s` sets a track limit, mood, and decade. It matches artist names and genres against the library and recognizes criteria such as tempo, vocals, and track count. Manual filters take priority. Acoustic filters use previously saved analysis.

## Music videos

Open **Now playing** on desktop or on the phone. When AudioForge finds an official
YouTube music video, choose **Video** to watch it in the artwork area. Choose
**Song** to close the player, then press Play to resume your music. **Another
video** and **Choose video** are available when several official videos qualify.
The choice is saved for that track. The feature can be hidden in **Settings →
Playback**.

Set `AF_VIDEO_API_KEY` in the player process environment to a key for the
[YouTube Data API v3](https://developers.google.com/youtube/v3/getting-started).
The search sends the track artist and title and consumes the key's quota. An
installed downloader add-on can also provide a resolver. Playback uses a YouTube embed at `youtube-nocookie.com` in the browser or
WebKitGTK. Linux installations need the GStreamer codecs supported
by their WebKitGTK build, typically H.264/AAC or VP9/Opus.

## Data and access

The data directory contains the library index, playlists, history, settings, credentials, custom artwork, tag backups, analysis models, and `health.json`. The cache directory contains generated artwork, mobile audio, rotating logs, the mpv socket on Linux, and pending updates. Lyrics metadata is cached in the library index. Use **Export data** and **Import data** in Settings to move app data. Including secrets in an export is opt-in.

| Platform | Data | Cache |
| --- | --- | --- |
| Linux | `$XDG_DATA_HOME/audioforge-player` (default `~/.local/share/audioforge-player`) | `$XDG_CACHE_HOME/audioforge-player` (default `~/.cache/audioforge-player`) |
| Windows | `%APPDATA%\audioforge-player` | `%LOCALAPPDATA%\audioforge-player\cache` |

Set `AF_DATA` and `AF_CACHE` to override these paths. Player settings live alongside the library index. The player creates no separate configuration directory.

The desktop API accepts loopback hosts. The phone server accepts LAN and Tailscale IPs, the host configured by `AF_REMOTE_HOST`, and the active tunnel hostname. Browser API calls must come from the same origin. The phone link grants access and sets an HTTP-only cookie with the Secure flag on HTTPS.

If a music disk disconnects, the desktop and mobile players show its name and the library keeps its tracks. When the disk returns at a different mount point, AudioForge reads it there while keeping the original paths in settings, playlists, and the library. Playback pauses when a disk read fails.

## Playback controls

Click the speaker to mute or hold it for half a second to choose an output.
Right-clicking also opens the output list. The **…** menu groups playback
speed, the sleep timer, audio outputs and the desktop mini player.

**Settings → Appearance → MilkDrop behind full-screen lyrics** enables a
WebGL 2 background. It uses the existing spectrum feed and runs at up to
12 fps while lyrics are open and playback is active. It is off by default.

Use the speed selector in **…** or on the phone’s Now Playing
screen. The reset button returns to 1.00×. The phone saves its speed in its browser.

In **Settings → Playback**, choose the output device, enable dynamic
normalization or mono, adjust stereo balance, or turn on the waveform seek bar.
The waveform uses FFmpeg to calculate and cache peaks when a track first needs
them. Bit-perfect playback bypasses the effects and plays at 1.00×.

In **Settings → Playback**, set how soon Auto-DJ should add similar songs and how
many to add. The recommendations use the library’s existing audio analysis.
Open **Settings → Shortcuts** to rebind window controls or restore their defaults.

The Linux GTK window integrates with desktop media controls via MPRIS. On
Windows, use the player’s controls. Open the bell in the desktop or phone
header to read the release notes bundled with the installed version.

## Updates

**Settings → Updates** on the PC and phone lets you see release notes, prepare an update, enable automatic preparation, or disable update checks. The player checks the latest stable release of `Juniper258/audioforge-player` on GitHub at startup, with at most one request per 24 hours. A failed request, a private repository, or a repository without releases is ignored without any message. GitHub receives the request. AudioForge sends no telemetry or identifiers to the author.

Releases are verified with a minisign-compatible Ed25519 signature checked by the player itself (no extra tools needed); the public key is built in. Installed copies from version 1.0.1 on can update themselves: when a newer release exists the player shows a notice and, if allowed, prepares the update, and the release launcher applies it in place. Version 1.0.0 has no key and can only announce updates; install 1.0.1 by hand once. A signed ZIP is staged in the cache, applied on the next PC player launch, and confirmed when the player starts. A failed launch restores the previous application directory. Use `./player-app --headless` for a launcher-managed browser server. Development checkouts and installations with a Python environment or user library inside the application directory use manual upgrades. See [ADR 0006](docs/adr/0006-signed-release-updates.md).

## Uninstall / delete my data

Quit the PC player. Remove the dedicated application installation directory and any adjacent directory named exactly like the installation plus `.previous` left by an interrupted update. To erase your player data, delete the Linux data and cache directories listed above, or delete `%APPDATA%\audioforge-player` and `%LOCALAPPDATA%\audioforge-player` on Windows. When configured, delete the directories set by `AF_DATA` and `AF_CACHE` in place of the defaults. If you used legacy Linux builds, you can also remove the old standalone file `~/.cache/audioforge-player.log`. Music, lyric sidecars, exported ZIPs, and the optional downloader live separately.

## Development

After editing `player/web/listen-theme.css`, run `python3 scripts/embed-listen-theme.py`. `./i18n-check.sh` checks that every interface string has its Spanish translation.

See [LICENSE](LICENSE) for the player license.

## Privacy

AudioForge Player sends no data to its author. It has no telemetry or crash
reporting. The only automatic request is the daily update check described
under Updates, which you can disable. Local playback, indexing, audio analysis and
queue continuation use local files. An explicit analyzer model download
contacts Essentia's model host.

- **Last.fm and ListenBrainz** receive track, artist, album, duration and
  playback timestamps during playback after you connect Last.fm or supply a
  ListenBrainz token. Last.fm authorization also exchanges API and
  session credentials with Last.fm.
- **DeepL** receives the lyrics, target language and API key when you request
  translation. **MusicBrainz** may also receive artist names or identifiers
  for grammatical agreement.
- **LRCLIB and Tidal lyrics lookup** start disabled. When enabled, they can
  receive song metadata such as title, artist, album, duration or ISRC to find lyrics.
  Tidal uses the connected account from the optional downloader.
- **Artist photos and details** can query Deezer during library scans and
  query Deezer, MusicBrainz, Wikidata and Wikipedia for the Now Playing artist.
  Requests include artist names or identifiers (such as ISRC or MusicBrainz
  IDs). The player may also fetch artwork from the URL returned by the
  service. An installed downloader can supply Spotify artwork. This feature
  starts disabled on fresh installs and can be changed under **Settings →
  Library**.
- **Online recommendations** can query Deezer for artists, albums, and
  recordings selected from your library and recent listening. Automatic
  updates on Home start disabled on fresh installs and can be changed under
  **Settings → Accounts & services** when the downloader is available.
  Explicit online discovery, similar songs, missing tracks, full albums and
  playlist requests with new tracks can query Deezer, MusicBrainz,
  ListenBrainz Labs and, when configured, Last.fm. The queries can include
  artist and track names or recording identifiers. Preview analysis fetches
  the corresponding Deezer audio. Existing configured libraries keep their
  prior automatic photo and recommendation behavior until changed in Settings.
- **Discord** receives playback metadata, timing and artwork through the
  local Discord IPC connection after you configure an application ID and
  enable presence. Discord may publish that information. To find artwork,
  the player can send a track ID to Spotify oEmbed or artist and track names
  to the iTunes Search API. Manually configured artwork URLs can be handed
  to Discord.
- **YouTube** receives artist and track names when a configured video
  resolver searches for a video. Choosing Video opens the YouTube
  embed at `youtube-nocookie.com`, and the browser contacts YouTube directly.
- **Downloader and linked providers** are optional and separate. When used,
  their catalog searches, new releases, downloads, watchlists and remote
  playlist sync involve the relevant provider. Sync can send track names,
  artists and provider identifiers. Provider link sharing hands the link to
  the phone's share sheet or clipboard.
- **Phone access** is off by default. When enabled, a paired browser can
  receive library metadata, artwork, lyrics and audio. LAN links use HTTP
  and carry the access key in a query parameter, so the key may be exposed
  to observers on the network or in browser history. The optional Cloudflare
  tunnel, if configured and enabled, makes the phone server reachable on the
  internet through Cloudflare. The key grants access to the library and
  playback controls. Short song and playlist links require existing access.

The dependency check is local. Opening a documentation link or confirming an
installation contacts the corresponding site or package repository. If the
player cannot start, run `venv/bin/python player/requirements_check.py` from
the repo. Add `--desktop` to include native window dependencies.

**Dependency repair.** The player reuses its local check for seven days unless
the environment changes or a dependency fails. In Settings, the dependency
banner can install missing Python packages into the app's `venv` with your
approval. The first prompt offers to remember approval. System package
commands open in a terminal for review. Flatpak and AppImage omit host
installation commands. On Linux, if the native window cannot load, the
launcher opens the player in your default browser.

## Local extensions

Python modules placed in `<data folder>/extensions/` are loaded at startup (`~/.local/share/audioforge-player/extensions/` on Linux, `%APPDATA%\audioforge-player\extensions\` on Windows). Each module defines `register(player)`, where `player` is the `server` module: it can add routes to `player.app`, update `player.DEFAULTS` in place and start threads. The folder is ignored unless it is owned by the current user with mode 0700, and files writable by others are skipped. A failing extension is reported on stderr and the rest still load.


An extra extension ;)
https://drive.google.com/drive/folders/1kQFOLvi0XUtJep4fuUVIV-374Hik-Q_E?usp=sharing

### Playback and library options

Select tracks with the arrow keys. Shift+Q appends the selection to the queue and Shift+N plays it next. Open the heart to change playlist membership. The track menu includes individual metadata fields and batch editing. The album stop option applies to the current playback session.

Appearance includes light and dark palettes and a mini player gallery. Compatible WMZ files supply static image layers only. AudioForge provides the controls and never runs skin scripts. Omarchy colors are available when a local theme is installed.

The phone player shares display, sorting, playback and lyrics preferences through the paired server. Changes apply when the page reloads on another device. The sleep timer runs in the playing browser. A suspended browser can delay the timer.

Desktop settings are grouped into expandable sections. In full-screen lyrics, the controls below the cover include playback speed, sleep timer, audio output and, in the desktop app, the mini player.

### Optional Mornye download extensions

Install the matching downloader add-on. Extract trusted JavaScript providers only into separate folders under `~/.mornye/extensions` or `MORNYE_EXT_DIR`. They execute local code. A valid user extension overrides a bundled one with the same name. If Download warns that Mornye is unavailable, reinstall the add-on or run `python -m pip install -r requirements.txt` in the downloader's dedicated environment. Verify accounts in Mornye separately. Automatic downloads try YouTube last, which may return lossy audio.

### Extensiones de descarga de Mornye

Instala el complemento de descarga de la misma versión. Coloca cada extensión JavaScript de confianza en su propia carpeta en `~/.mornye/extensions` o `MORNYE_EXT_DIR`. Ejecutan código local. Si dos tienen el mismo nombre, prevalece la copia válida del usuario. Si Descargas avisa que falta Mornye, reinstala el complemento o ejecuta `python -m pip install -r requirements.txt` en el entorno exclusivo del descargador. Verifica las cuentas en Mornye por separado. YouTube es el último recurso y puede entregar audio con pérdida.
