# Changelog

## 1.1.1

- Fix the playlist assistant returning unrelated songs: it now understands Spanish and English requests, genres and their regional variants, eras ("old school", "90s"), moods, activities and exclusions ("without trap").
- "Like X" requests now find artists from the same scene instead of only X, and "the most danceable" style requests pick the extremes of your library.
- Review what the assistant understood as filters you can remove, regenerate the list, or replace a single song before saving.
- When your library has no songs of a genre, the assistant says so instead of filling the list with unrelated tracks.
- Show "What's new" in the profile menu of the phone page so the bell no longer covers the top bar.
- Align the speed button with the other player bar icons.

## 1.1.0

- Adjust playback speed from 0.50× to 2.00× with pitch correction on desktop and phone.
- Choose an audio device in Settings. If it disconnects, playback falls back to automatic output.
- Choose when Auto-DJ starts adding similar songs and how many it adds.
- Use Linux desktop media controls and see track metadata through MPRIS.
- Rebind window shortcuts for playback, volume, speed, the queue, and lyrics.
- Enable dynamic normalization, mono downmix, or stereo balance. Bit-perfect playback bypasses these effects.
- Enable a waveform on the desktop seek bar. Peaks are generated on first use and cached.
- Open the bell on desktop or phone to read bundled release notes. A dot marks a version you have yet to see.
- Isolate test instances from the Cloudflare user service, save the public listening link on Linux, keep covers loading during fast scrolling, and show a restart notice when a newer version is installed.

## 1.0.4

- Show the usual placeholder instead of a broken image when a cover fails to load.

## 1.0.3

- Update the lyrics cover immediately when the track changes on desktop and mobile.
- Fix the song information button doing nothing while the lyrics are open on desktop: it now leaves the lyrics and shows the song information.
- Fix missing artist photos (broken images in the daily mixes) and slow cover loading: the cover cache cleanup no longer deletes covers that are still in use, and missing artist photos are downloaded again.
- Show the usual placeholder instead of a broken image when a cover fails to load.

## 1.0.2

- Fix the library showing no tracks on Windows after a successful scan: folder lookups now match Windows paths regardless of separator, drive-letter case and trailing slash.
- Start the optional downloader automatically on Windows, without a window, log it to `%LOCALAPPDATA%\AudioForge Player\logs\downloader.log`, and stop it when the player closes.
- Show the log location when the downloader cannot start instead of a generic message.
- Make the Windows downloader installer work without a separate shortcut.

## 1.0.1

- Fix Windows startup: the bundled Python did not find the player modules, so the server crashed on launch without any message.
- Write a startup log to `%LOCALAPPDATA%\AudioForge Player\logs\startup.log` and show an error dialog with its path when the player cannot start.
- Open the interface in the default browser, with a tray icon, when the Edge WebView2 runtime is missing or the window fails.
- Add `AudioForge Player (debug).cmd`, which starts the player in a console.
- Make `install.cmd` unblock downloaded files, detect running from inside the zip, run a self-check and report each step.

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
