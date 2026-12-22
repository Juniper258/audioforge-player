import sys

import artist_metadata
import blocked_artists
import disk_events
import downloader_bridge
import extensions
import library
import lifecycle
import lyrics_api
import maintenance
import memory_manager
import phone_audio
import phone_stream
import changelog
import playback
import player_options
import waveform_api
import player_health
import player_recap
import playlists_api
import preferences
import profile_api
import recommendations
import remote
import remote_host
import remote_pages
import remote_security
import scrobbling
import updates
import video_api
import visualizer
import web_assets
from applications import app as app, remote_app as remote_app
from artist_names import _nrm as _nrm, artist_names as artist_names
from downloader_bridge import AF as AF
from library import scan as scan
from player_state import DATA as DATA, DEFAULTS as DEFAULTS, q as q, settings as settings
from playlists_api import add_to_playlists as add_to_playlists


for router in (
    artist_metadata.router,
    blocked_artists.router,
    disk_events.router,
    downloader_bridge.router,
    library.router,
    lyrics_api.router,
    maintenance.router,
    playback.router,
    player_options.router,
    changelog.router,
    waveform_api.router,
    player_health.router,
    player_recap.router,
    playlists_api.router,
    preferences.router,
    profile_api.router,
    recommendations.router,
    remote_host.router,
    scrobbling.router,
    updates.router,
    video_api.router,
    visualizer.router,
    web_assets.router,
):
    app.router.routes.extend(router.routes)

for router in (
    disk_events.mobile_router,
    phone_audio.mobile_router,
    phone_stream.mobile_router,
    player_health.mobile_router,
    playlists_api.mobile_router,
    preferences.mobile_router,
    changelog.mobile_router,
    profile_api.mobile_router,
    remote.mobile_router,
    player_options.mobile_router,
    remote_pages.mobile_router,
    updates.mobile_router,
    video_api.mobile_router,
    web_assets.mobile_router,
):
    remote_app.router.routes.extend(router.routes)

app.router.add_event_handler("startup", lifecycle._startup)
app.router.add_event_handler("startup", memory_manager.start)
app.router.add_event_handler("startup", remote_host._remote_boot)
app.router.add_event_handler("startup", updates._schedule)
app.router.add_event_handler("startup", recommendations.warm_mixes)
app.router.add_event_handler("shutdown", lifecycle._shutdown)
remote_app.middleware("http")(remote_security.protect_remote_requests)

extensions.load(sys.modules[__name__])
