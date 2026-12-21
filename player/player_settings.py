import re

from update_engine import version_tuple


SHORTCUT_DEFAULTS = {
    "play": "Space", "next": "Ctrl+ArrowRight", "previous": "Ctrl+ArrowLeft",
    "seek_forward": "ArrowRight", "seek_back": "ArrowLeft", "volume_up": None,
    "volume_down": None, "mute": None, "queue": "KeyQ", "lyrics": "KeyL",
    "zoom_in": "Ctrl+Equal", "zoom_out": "Ctrl+Minus", "zoom_reset": "Ctrl+Digit0",
    "fullscreen": "F11", "speed_up": None, "speed_down": None,
}
SHORTCUT_KEY = re.compile(
    r"(?:Ctrl\+)?(?:Alt\+)?(?:Shift\+)?(?:Meta\+)?"
    r"(?:Key[A-Z]|Digit[0-9]|F(?:[1-9]|1[0-2])|Arrow(?:Up|Down|Left|Right)|Space|"
    r"Home|End|PageUp|PageDown|Minus|Equal|BracketLeft|BracketRight|"
    r"Comma|Period|Slash|Semicolon|Quote|Backquote|Backslash|Numpad(?:[0-9]|Add|Subtract))"
)
RESERVED_SHORTCUTS = {"Ctrl+KeyF", "Ctrl+KeyA", "Meta+KeyA", "Ctrl+KeyZ", "Meta+KeyZ"}


DEFAULTS = {
    "shortcuts": SHORTCUT_DEFAULTS,
    "skip_seconds": 10,
    "volume_step": 5,
    "show_skip_buttons": False,
    "pause_fade": True,
    "prevent_sleep": True,
    "low_memory": True,
    "close_to_tray": True,
    "start_minimized": False,
    "update_mode": "notify",
    "folders": [],
    "current": "",
    "discord_client_id": "",
    "discord": True,
    "user_name": "",
    "user_bio": "",
    "volume": 70,
    "speed": 1.0,
    "waveform": False,
    "changelog_seen": "",
    "audio_device": "auto",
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
    "milkdrop": False,
    "tray_color": "default",
    "music_videos": True,
    "online_artist_photos": False,
    "online_recommendations": False,
    "lang": "en",
    "lyrics_dir": "",
    "lyrics_sources": None,
    "sim_strict": 0.8,
    "playlist_llm_enabled": False,
    "playlist_llm_url": "",
    "playlist_llm_model": "",
    "autodj_on": True,
    "autodj_count": 10,
    "autodj_when": 0,
    "analysis_kick": 0,
    "lastfm_key": "",
    "lastfm_secret": "",
    "lastfm_session": "",
    "lastfm_user": "",
    "lastfm_token": "",
    "dynamic_normalization": False,
    "mono": False,
    "balance": 0.0,
    "balance_on": True,
    "eq_on": True,
    "eq_preamp_db": 0.0,
    "eq_bands_db": [0.0] * 10,
    "dl_services": {"superflac": True, "tidal": False, "youtube": False},
    "sf_quality": "FLAC",
}
EQ_FREQS = [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]


def _eq_parts(s: dict) -> list[str]:
    if s.get("bitperfect") or not s.get("eq_on"):
        return []
    parts = [f"equalizer=f={f}:t=o:w=1:g={float(g):g}" for f, g in zip(EQ_FREQS, s.get("eq_bands_db") or []) if g]
    parts.append(f"volume={float(s.get('eq_preamp_db') or 0):g}dB")
    return parts


def eq_filter(s: dict) -> str:
    parts = _eq_parts(s)
    return "lavfi=[" + ",".join(parts) + "]" if parts else ""


def audio_filter(s: dict) -> str:
    if s.get("bitperfect"):
        return ""
    eq = eq_filter(s)
    parts = [eq.removeprefix("lavfi=[").removesuffix("]")] if eq else []
    if s.get("dynamic_normalization"):
        parts.append("dynaudnorm=f=100:g=5")
    if s.get("mono"):
        parts.append("aformat=channel_layouts=mono")
    if s.get("balance_on", True) and (balance := s.get("balance", 0)):
        parts.extend(("aformat=channel_layouts=stereo", f"stereotools=balance_out={balance:g}"))
    return "lavfi=[" + ",".join(parts) + "]" if parts else ""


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


def validate_speed(value):
    speed = _number(0.5, 2)(value)
    if abs(speed * 20 - round(speed * 20)) > 1e-8:
        raise ValueError
    return round(speed * 20) / 20


def validate_changelog_seen(value):
    if value != "":
        version_tuple(value)
    return value

FILTER_SETTINGS = {
    "dynamic_normalization": _bool, "mono": _bool, "balance_on": _bool, "balance": _number(-1, 1),
}


def _integer(lo, hi=None):
    def check(value):
        if type(value) is not int or value < lo or (hi is not None and value > hi):
            raise ValueError
        return value
    return check


L_SETTINGS = {
    "skip_seconds": _integer(1, 120),
    "volume_step": _integer(1, 25),
    "show_skip_buttons": _bool,
    "pause_fade": _bool,
    "prevent_sleep": _bool,
    "close_to_tray": _bool,
    "start_minimized": _bool,
    "changelog_seen": validate_changelog_seen,
    "shortcuts": lambda value: validate_shortcuts(value),
    **FILTER_SETTINGS,
    "speed": validate_speed,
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


def validate_audio_device(value):
    if not isinstance(value, str) or not value or len(value) > 1024 or any(ord(c) < 32 for c in value):
        raise ValueError
    return value


def merge_shortcuts(bindings):
    defaults = {key: None if key.startswith("zoom_") and value in bindings.values() else value
                for key, value in SHORTCUT_DEFAULTS.items()}
    return defaults | bindings


def validate_shortcuts(value):
    if not isinstance(value, dict) or value.keys() - SHORTCUT_DEFAULTS.keys():
        raise ValueError
    bindings = SHORTCUT_DEFAULTS | value
    used = set(RESERVED_SHORTCUTS)
    for key in bindings.values():
        if key is None:
            continue
        if not isinstance(key, str) or not SHORTCUT_KEY.fullmatch(key) or key in used:
            raise ValueError
        used.add(key)
    return bindings


RELEASE_SETTINGS = {
    "skip_seconds": _integer(1, 120),
    "volume_step": _integer(1, 25),
    "show_skip_buttons": _bool,
    "pause_fade": _bool,
    "prevent_sleep": _bool,
    "close_to_tray": _bool,
    "start_minimized": _bool,
    "changelog_seen": validate_changelog_seen,
    **FILTER_SETTINGS,
    "shortcuts": validate_shortcuts,
    "waveform": _bool,
    "speed": validate_speed,
    "audio_device": validate_audio_device,
    "autodj_on": _bool,
    "autodj_count": _integer(1, 25),
    "autodj_when": _integer(0),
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
