# Split the player backend by responsibility

## Context

Desktop and mobile endpoints, mpv, scanning and optional integrations shared one module. Both ASGI entry points and the downloader registration hook are consumed by existing launchers and scripts.

## Decision

Keep both ASGI entry points in `player/server.py`. Feature modules own their routers and use `player_state.py` for shared persistence. Attach feature routes directly to the app router so `app.routes` continues to expose individual routes with the pinned FastAPI version. The entry point runs the existing downloader registration hook after assembling the routes.

## Consequences

Feature modules can be imported independently. A new feature router needs one entry in the desktop or mobile list. Startup and shutdown remain in one place, and existing launch commands still apply.

## Alternatives considered

Mounting independent ASGI apps would introduce path or middleware boundaries. FastAPI's router inclusion in the pinned version exposes router containers in the route inventory.
