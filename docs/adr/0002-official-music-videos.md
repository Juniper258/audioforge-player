# Official music videos

**Context.** A local audio file may have several matching YouTube uploads.
AudioForge needs to find official music videos for desktop and mobile playback.

**Decision.** Resolve candidates from saved track metadata when Now playing is
visible. Use the official YouTube Data API with a user-supplied key to find embeddable
uploads and check the metadata. Rank up to five candidates by artist or label,
title, duration, and availability. A separately installed add-on can supply a
resolver when no key is configured. Cache positive results for seven days and misses for four hours. Keep the selected
ID across refreshes when it remains eligible. Serve the same metadata API on
desktop and under the authenticated phone API.

**Consequences.** AudioForge pauses its audio and mounts the player from
`youtube-nocookie.com` in the artwork slot only when Video is pressed.
YouTube controls playback and may apply additional restrictions based on the
viewer or embedding origin. Browser referrers disclose the origin of the
player, with the mobile access key excluded. The embed is removed when leaving
the view or returning to Song.

**Alternatives considered.** Bundling a separate metadata client would avoid
API key setup at the cost of relying on undocumented service interfaces. A
media proxy would consume server bandwidth and require a second playback pipeline.
