# Changelog

## 1.2.3

- Windows starts the server before monitoring the parent process. A locked pending update no longer blocks startup, and the installer reports optional shortcut failures separately.
- Window controls stay visible above the queue. Drag from the top edge or, on Linux, empty header areas. Clear queue moves above Close only near the minimum panel width.
- Centered the music note on the lyrics screen when no cover is available.
- Searches and downloads use public Mornye sources without opening verification windows.
- Fixed the Linux save dialog for M3U and M3U8 playlist exports.
- By default, automatic downloads try NetEase before YouTube Music and YouTube. Change the order or disable NetEase in Download options.

## 1.2.2

- New profiles try six preset sources, then the connected account. The queue shows when it uses YouTube as a last resort.
- Failed downloads now clear temporary files. Progress reaches 100% only after the track is saved.
- On the web, expand missing album tracks to download one song or complete the album. The album sleep timer now uses a shorter label.
- Desktop Settings now follows the web layout, with searchable categories and a dedicated page for each section.
- Download songs in pairs. Repeated requests share the active job, and files appear in the library after tagging.
- On slow connections, automatic web playback can switch to 96 kbps. The player keeps buffering while data is arriving.
- Use the sleep timer to stop at the end of the current album or playlist. Download options now share the same layout on desktop and mobile.
- The optional downloader supports local JavaScript download extensions, source-specific searches and quality settings on desktop and mobile.
- Choose which download sources to use and their priority on desktop and mobile. YouTube remains enabled as the final fallback.
- The desktop player announces new downloader releases even without the add-on. A New badge marks the first installation. Settings → Updates keeps the download link available after dismissal.

## 1.2.1

- The desktop music folder picker saves and selects the folder immediately. Library changes during a scan trigger a follow-up scan, and open song lists refresh when indexing finishes.
- Linux x86-64 now has a portable AppImage with Python, mpv and FFmpeg. It opens in the default browser if the desktop window is unavailable.
- Settings sections keep the style chosen under Corners when opened, and the settings list looks cleaner. The Mini player button now sits in Appearance instead of its own More section.
- Album pages on desktop no longer show the release date under the tracks. The phone web player still shows it.

## 1.2.0

- Settings now has collapsible sections. Lyrics show the playback options directly and keep shuffle and repeat in sync with the playback bar.
- Album pages show the release date below the tracks on desktop and web when available. The rounded track header aligns the clock with track lengths.

- Full-screen lyrics move playback controls beneath the artwork. Narrow windows stack the cover and controls above the lyrics.
- Manage playlists from the heart, hide recommendations, open description links and preview catalog links from search. Release dates show a countdown when available.
- Use Shift+Q to queue selected tracks or Shift+N to play them next. Copy individual fields, edit tags in batches and save EQ presets.
- Stop at the end of an album, inspect the media cache and clear generated files.
- Choose separate light and dark palettes, system or Omarchy colors, tray icon colors and horizontal or vertical mini player layouts. Import static backgrounds from compatible WMZ skins.
- The web player remembers preferences on the server and adds album stop, playlist toggles, metadata copying and a sleep timer in the current track menu.
- Hold or right-click the volume button to pick an output. A short click still mutes playback.
- The More menu groups the sleep timer, playback speed, mini player and audio outputs.
- Appearance now offers a MilkDrop background for full-screen lyrics. It starts off and stops on pause or when the view closes.

## 1.1.8

- In lyrics view, use × to remove an upcoming song from the queue without changing the playlist. Spotify and Tidal labels now line up with their icons in the copy link menu.

## 1.1.7

- Shuffle now varies the order within albums, spreads artists across the queue, and moves recently played tracks back. Duplicate entries only play once per shuffle cycle. The phone player remembers tracks played on that device.
- Align the favorite heart on album cards. Keep the queue and lyrics queue safe from accidental file deletion by removing their trash shortcuts. On Windows, use WebView2 explicitly and reduce high-DPI rendering work in fullscreen lyrics and the spectrum visualizer.

## 1.1.6

- Read embedded album tags, disc and track numbers, and artwork from WAV and AIFF files. Existing entries are refreshed on the next scan.
- Speed up library scans and loading. A failed scan now releases its lock without starting background work.
- Keep scrolling, sorting and consecutive searches responsive in large libraries. Stop drawing the visualizer while paused or in the mini player.

## 1.1.5

- On Linux, minimize, maximize, restore, and close the player using the same integrated top-right controls as Windows. Drag the top edge to move the window.
- Open the Linux mini player from the playback bar and return to the previous window size.
- Serve the original embedded artwork in large web-player views and keep thumbnails in track lists.
- Make phone connection QR codes scale cleanly with a standard quiet zone.
- Add a native Windows mini player with a playback-bar shortcut and restore its previous window size when leaving mini mode.
- Add a Windows audio spectrum visualizer and idle memory mode. Fix Windows clipboard and analysis-worker compatibility.

## 1.1.4

- On Linux, minimize, maximize, restore, or close the desktop player from the integrated controls. Drag the top edge to move the window.

- Search for music by song, artist or link from one Downloads menu on the desktop and paired web player.
- The optional downloader tries the connected lossless account, then standard-quality catalog audio, then matches the recording on YouTube. Audio from YouTube keeps its original codec by default.
- Install or remove the downloader by adding or removing one folder from the Linux or Windows installation. The optional folder works with the same player build.

## 1.1.3

- Import M3U and M3U8 playlists from the + menu next to your playlists (or by dropping the file on the window) and see which entries matched your library. Save any playlist as M3U8 or M3U from its Export menu on the desktop or its share menu on the phone.
- Keep the system awake during playback on Linux and Windows. Choose whether closing the window hides it in the tray and whether the player starts minimized.
- Zoom the interface with Ctrl +, Ctrl −, and Ctrl 0. Adjust the volume with the mouse wheel and configure the step in Settings.
- Jump backward or forward by a configurable interval with keyboard shortcuts or optional playback buttons.
- Fade briefly when pausing or resuming on supported devices. Bit-perfect playback bypasses the fade.
- Clear the queue from its panel while keeping the current song.
- Keep the saved artist description when an online refresh fails instead of replacing it with an empty one, and retry artists without a description the next day.
- Identify the player to MusicBrainz with its project page so artist lookups are rate-limited less often.
- Make the Restart button of the update notice work: on Linux it was ignored whenever the page address had a section (#home), and on Windows it did not exist. The same fix lets the Linux media controls receive track updates again.
- Show the cover on the iPhone lock screen and in the system player: the artwork is now handed over as an embedded image, because the system could not load the protected cover link.
- Wait for the startup mix build instead of building the mixes twice when Home opens right after launching.

## 1.1.2

- Fix audio requests that could return a server error when a music file disappeared during loading.
- Let phone browsers check audio headers and byte ranges before downloading the track.
- Play compressed surround tracks on the phone in stereo.
- Refresh the phone’s compressed copy when the source file is replaced, even within the same second.
- Try a compatible AAC copy when the phone cannot decode the original, and show an error if recovery keeps failing.
- Advance to the next song when a compressed copy ends, even if its duration is shorter than the library’s estimate.
- Find playable audio files whose extensions do not match their contents.
- Fix seeks on VBR MP3s that showed the wrong duration, including tracks already in the library.
- Resume from the beginning if the phone’s saved position is beyond the end of a streamed song.
- Send the correct audio type to the phone when a known container has the wrong file extension.
- Keep the next song at its start when a desktop handoff track cannot be opened.
- Resume the desktop queue from the last position after restarting a crashed audio engine.
- Count a play only after you have really listened to half the song or four minutes, so restarts, device handoffs and seeks no longer inflate play counts.
- Show the artist description in the interface language, with the other language as a fallback.
- Load Home instantly: the play history is indexed and the mixes refresh in the background instead of blocking the page.
- Use the same speed button and panel on the phone page as on the desktop, next to the devices button, with a smaller panel.
- Show notices on the phone as cards below the status bar instead of strips hidden behind it, and keep a closed update notice closed.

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
