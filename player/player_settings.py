DEFAULTS = {
    "update_mode": "notify",
    "folders": [],
    "current": "",
    "discord_client_id": "",
    "discord": True,
    "user_name": "",
    "user_bio": "",
    "volume": 70,
    "shuffle": {"folder": False, "album": False, "playlist": True, "artist": True, "genre": True,
        "favorites": True, "songs": False, "search": False},
    "folder_covers": {},
    "folder_filesystems": {},
    "fav_albums": None,
    "bitperfect": False,
    "sys_volume": 50,
    "crossfade": 0,
    "replaygain": "off",
    "remote_sync": True,
    "listenbrainz_token": "",
    "remote_on": False,
    "remote_token": "",
    "remote_tunnel": False,
    "pl_sort": "custom",
    "pl_order": [],
    "visualizer": True,
    "music_videos": True,
    "online_artist_photos": False,
    "online_recommendations": False,
    "lang": "en",
    "lyrics_dir": "",
    "lyrics_sources": None,
    "sim_strict": 0.8,
    "autocontinue": True,
    "analysis_kick": 0,
    "lastfm_key": "",
    "lastfm_secret": "",
    "lastfm_session": "",
    "lastfm_user": "",
    "lastfm_token": "",
    "eq_on": True,
    "eq_preamp_db": 0.0,
    "eq_bands_db": [0.0] * 10,
    "dl_services": {"superflac": True, "tidal": False, "youtube": False},
    "sf_quality": "FLAC",
}
EQ_FREQS = [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]


def eq_filter(s: dict) -> str:
    if s.get("bitperfect") or not s.get("eq_on"):
        return ""
    parts = [f"equalizer=f={f}:t=o:w=1:g={float(g):g}" for f, g in zip(EQ_FREQS, s.get("eq_bands_db") or []) if g]
    parts.append(f"volume={float(s.get('eq_preamp_db') or 0):g}dB")
    return "lavfi=[" + ",".join(parts) + "]"


def _bool(v):
    if not isinstance(v, bool):
        raise ValueError
    return v


def _choice(*options):
    def check(v):
        if v not in options:
            raise ValueError
        return v
    return check


def _number(lo, hi):
    def check(v):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
            raise ValueError
        return float(v)
    return check


_check_eq_gain = _number(-12, 12)


def _bands(v):
    if not isinstance(v, list) or len(v) != len(EQ_FREQS):
        raise ValueError
    return [_check_eq_gain(x) for x in v]


L_SETTINGS = {
    "music_videos": _bool,
    "lang": _choice("es", "en"),
    "crossfade": _number(0, 12),
    "replaygain": _choice("off", "track", "album"),
    "bitperfect": _bool,
    "eq_on": _bool,
    "eq_preamp_db": _check_eq_gain,
    "eq_bands_db": _bands,
    "remote_sync": _bool,
    "discord": _bool,
}


LYRICS_SOURCE_DEFAULTS = {"sidecar": True, "embedded": True, "lrclib": False, "tidal": False}


def validate_lyrics_sources(value):
    if not isinstance(value, list):
        raise ValueError
    sources = []
    seen = set()
    for row in value:
        if not isinstance(row, dict) or not isinstance(row.get("enabled"), bool):
            raise ValueError
        kind = row.get("kind")
        if not isinstance(kind, str) or kind not in ("folder", *LYRICS_SOURCE_DEFAULTS):
            raise ValueError
        source = {"kind": kind, "enabled": row["enabled"]}
        key = kind
        if kind == "folder":
            path = row.get("path")
            if not isinstance(path, str) or any(mark in path for mark in ("\0", "\n", "\r")) or not path.strip():
                raise ValueError
            source["path"] = path.strip()
            key = ("folder", source["path"])
        if key in seen:
            raise ValueError
        seen.add(key)
        sources.append(source)
    sources.extend({"kind": kind, "enabled": False} for kind in LYRICS_SOURCE_DEFAULTS if kind not in seen)
    return sources
