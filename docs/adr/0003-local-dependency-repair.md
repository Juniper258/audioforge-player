# Local dependency repair

## Context

The player needs to report missing Python packages, playback tools and desktop
libraries on unpackaged and bundled systems.

## Decision

Cache the existing health check using a fingerprint of the runtime, binaries,
music devices and dependency directories. Keep Python repair inside the app's
virtual environment and persist the user's consent locally. Pre-fill system
commands in a terminal. Keep desktop startup available through the browser
when native imports fail.

## Consequences

Package downloads happen after consent. On Flatpak and AppImage, missing host
components are reported without a host package-manager command.

## Alternatives considered

Polling would add work while music is playing. System-wide Python installation
would make dependency repair affect other applications.
