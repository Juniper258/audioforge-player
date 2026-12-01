# Player backend

Start the desktop app with `uvicorn server:app --app-dir player`. The mobile ASGI app is `server:remote_app`.

| Module | Responsibility |
| --- | --- |
| `server.py` | ASGI entry point, router assembly and downloader registration. |
| `applications.py` | ASGI apps and desktop request checks. |
| `lifecycle.py` | Desktop startup and shutdown. |
| `player_state.py` | SQLite connection, shared locks, paths and settings persistence. |
| `library.py` | Scanning, track queries and folder operations. |
| `covers.py` | Cover extraction, storage and cleanup. |
| `disk_runtime.py` | Disk identity, path resolution and mount monitoring. |
| `disk_events.py` | Disk change events for desktop and mobile. |
| `maintenance.py` | Duplicate actions, trash, tags and export/import. |
| `mpris.py` | Desktop media metadata, transport commands and Linux D-Bus registration. |
| `playback.py` | mpv, queue, effects, session restore and device handoff. |
| `lyrics_api.py` | Lyrics endpoints, online providers and translation. |
| `lyrics_files.py` | Lyrics source paths and sidecar files. |
| `playlists_api.py` | Playlists and favorite albums. |
| `blocked_artists.py` | Blocked-artist lookups and filtering. |
| `artist_metadata.py` | Artist information and artwork providers. |
| `artist_names.py` | Artist name parsing and normalization. |
| `recommendations.py` | Mixes, radio, recommendations and analysis endpoints. |
| `remote_host.py` | Mobile listener, tunnel and pairing. |
| `remote_security.py` | Mobile request checks, authorization and rate limits. |
| `remote_pages.py` | Mobile pages and session cookies. |
| `remote.py` | Mobile browsing, sharing and playback controls. |
| `phone_audio.py` | Mobile file delivery and AAC cache. |
| `phone_stream.py` | Continuous mobile MP3 stream and its queue. |
| `scrobbling.py` | Last.fm, ListenBrainz and Discord presence. |
| `video_api.py` | Music-video lookup and selection endpoints. |
| `player_health.py` | Dependency checks, repair and health endpoints. |
| `preferences.py` | Desktop and mobile settings endpoints. |
| `profile_api.py` | Profile and avatar endpoints. |
| `player_recap.py` | Listening history recap endpoints. |
| `downloader_bridge.py` | Optional downloader discovery, integration and proxy. |
| `waveform_api.py` | On-demand seek bar waveform extraction and cache delivery. |
| `visualizer.py` | Audio visualization and client event stream. |
| `updates.py` | Desktop and mobile update settings and background checks. |
| `update_engine.py` | GitHub release metadata, minisign verification and application-directory transactions. |
| `update_launcher.py` | Restart handoff and startup confirmation. |
| `changelog.py` | Bundled release notes, mtime caching and unread status. |
| `web_assets.py` | Desktop shell and shared web assets. |
| `store.py` | Atomic JSON reads and writes, data and cache directories. |
| `player_settings.py` | Playback defaults, shortcut and settings validation, and mpv filter chain. |
| `playback_handoff.py` | Parsing of device handoff state. |
| `lrc.py` | LRC lyrics parsing and formatting. |
| `lyrics_translate.py` | Lyrics translation requests. |
| `romaji.py` | Romanization of Japanese lyrics. |
| `music_disks.py` | Disk identity and path helpers. `music_disks.lua` is the mpv script that reports disk read errors. |
| `music_videos.py` | Official music-video matching. |
| `analysis.py` | Similar-song queries over the analysis database. |
| `playlist_assistant.py` | Playlist phrase rules, cached library evidence, ranking, and sequencing. |
| `playlist_phrase_model.py` | Opt-in phrase parsing with a local chat-completions HTTP endpoint such as llama.cpp or Ollama. |
| `analyze_worker.py` | Library analyzer and on-demand FFmpeg waveform peak extraction. |
| `libtools.py` | Library maintenance helpers: tags, duplicates, backups. |
| `transfer.py` | Data export and import. |
| `requirements_check.py` | Local dependency check and repair commands. |
| `runtime_logs.py` | Rotating logs and process entry wrapper. |
| `extensions.py` | Loader for local extensions in the data folder. |
| `i18n_es.py` | Spanish translations used by the server. |

Add a route to the feature's `router` for desktop or `mobile_router` for mobile. Use `remote_security._remote_ok(request)` for protected mobile endpoints. Register a new feature router in the corresponding list in `server.py`.
