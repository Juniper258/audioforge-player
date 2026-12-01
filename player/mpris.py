import logging
import sys
from urllib.parse import quote, urljoin


ROOT = "org.mpris.MediaPlayer2"
PLAYER = ROOT + ".Player"
NAME = ROOT + ".audioforge"
PATH = "/org/mpris/MediaPlayer2"

ROOT_PROPERTIES = {
    "CanQuit": ("b", False), "CanRaise": ("b", True), "HasTrackList": ("b", False),
    "Identity": ("s", "AudioForge Player"), "SupportedUriSchemes": ("as", []),
    "SupportedMimeTypes": ("as", []),
}
PLAYER_TYPES = {
    "PlaybackStatus": "s", "Metadata": "a{sv}", "Volume": "d", "Position": "x",
    "Rate": "d", "MinimumRate": "d", "MaximumRate": "d", "CanGoNext": "b",
    "CanGoPrevious": "b", "CanPlay": "b", "CanPause": "b", "CanSeek": "b", "CanControl": "b",
}
METHODS = {"Next": "next", "Previous": "prev", "Pause": "pause", "Play": "play",
           "PlayPause": "toggle", "Stop": "stop"}


def playback_status(state):
    if not state.get("track"):
        return "Stopped"
    return "Paused" if state.get("paused") else "Playing"


def track_id(track):
    return f"{PATH}/track/{int(track['id'])}"


def metadata(state, url):
    track = state.get("track")
    if not track:
        return {"mpris:trackid": ("o", "/org/mpris/MediaPlayer2/TrackList/NoTrack")}
    result = {
        "mpris:trackid": ("o", track_id(track)),
        "mpris:length": ("x", round((state.get("duration") or 0) * 1_000_000)),
        "xesam:title": ("s", track.get("title") or ""),
        "xesam:artist": ("as", [track["artist"]] if track.get("artist") else []),
        "xesam:album": ("s", track.get("album") or ""),
    }
    if track.get("cover"):
        result["mpris:artUrl"] = ("s", urljoin(url, "cover/" + quote(track["cover"], safe="")))
    return result


def command(name, args, state):
    track = state.get("track")
    if name in METHODS:
        return METHODS[name], {}
    if not track:
        return None
    if name == "Seek":
        target = (state.get("pos") or 0) + args[0] / 1_000_000
        if target > (state.get("duration") or 0):
            return "next", {}
        return "seek", {"pos": max(0, target)}
    if name == "SetPosition" and args[0] == track_id(track):
        target = args[1] / 1_000_000
        if 0 <= target <= (state.get("duration") or 0):
            return "seek", {"pos": target}
    return None


def _properties_xml(properties, writable=()):
    return "".join(f'<property name="{name}" type="{kind}" access="{"readwrite" if name in writable else "read"}"/>'
                   for name, kind in properties.items())


def create_service(gio, glib, url, control, show=None):
    if sys.platform != "linux":
        return None
    try:
        return MediaPlayer(gio, glib, url, control, show)
    except glib.Error as error:
        logging.warning("MPRIS unavailable: %s", error)
        return None


class MediaPlayer:
    def __init__(self, gio, glib, url, control, show):
        self.gio, self.glib = gio, glib
        self.url, self.control, self.show = url, control, show
        self.state, self.values = {}, {}
        self.connection = None
        self.registrations = []
        root = _properties_xml({key: kind for key, (kind, _) in ROOT_PROPERTIES.items()})
        player = _properties_xml(PLAYER_TYPES, ("Volume", "Rate"))
        methods = "".join(f'<method name="{name}"/>' for name in METHODS)
        self.node = gio.DBusNodeInfo.new_for_xml(f'''
          <node><interface name="{ROOT}"><method name="Raise"/><method name="Quit"/>{root}</interface>
          <interface name="{PLAYER}">{methods}
          <method name="Seek"><arg type="x" direction="in"/></method>
          <method name="SetPosition"><arg type="o" direction="in"/><arg type="x" direction="in"/></method>
          <method name="OpenUri"><arg type="s" direction="in"/></method>
          <signal name="Seeked"><arg type="x"/></signal>{player}</interface></node>
        ''')
        self.owner = gio.bus_own_name(gio.BusType.SESSION, NAME, gio.BusNameOwnerFlags.DO_NOT_QUEUE,
                                      self._register, None, self._name_lost)
        self.update({})

    def _register(self, connection, name):
        self.connection = connection
        self.registrations = [connection.register_object(PATH, interface, self._method, self._get, self._set)
                              for interface in self.node.interfaces]

    def _name_lost(self, connection, name):
        logging.warning("MPRIS bus name unavailable: %s", name)
        self._unregister()

    def _unregister(self):
        if self.connection is not None:
            for registration in self.registrations:
                self.connection.unregister_object(registration)
        self.connection = None
        self.registrations.clear()

    def close(self):
        self._unregister()
        self.gio.bus_unown_name(self.owner)

    def _method(self, connection, sender, path, interface, name, parameters, invocation):
        if interface == ROOT and name == "Raise":
            self.show()
        elif name in ("Quit", "OpenUri"):
            invocation.return_dbus_error("org.freedesktop.DBus.Error.NotSupported", name)
            return
        elif action := command(name, parameters.unpack(), self.state):
            self.control(*action)
            if action[0] == "seek" and self.connection is not None:
                self.connection.emit_signal(None, PATH, PLAYER, "Seeked",
                                            self.glib.Variant("(x)", (round(action[1]["pos"] * 1_000_000),)))
        invocation.return_value(None)

    def _get(self, connection, sender, path, interface, name):
        if interface == ROOT:
            return self.glib.Variant(*ROOT_PROPERTIES[name])
        if name == "Position":
            return self.glib.Variant("x", round((self.state.get("pos") or 0) * 1_000_000))
        return self.values[name]

    def _set(self, connection, sender, path, interface, name, value):
        number = value.unpack()
        if interface == PLAYER and name == "Volume" and 0 <= number <= 1.3:
            return self.control("volume", {"value": number * 100})
        if interface == PLAYER and name == "Rate" and 0.5 <= number <= 2:
            return self.control("speed", {"value": round(number * 20) / 20})
        return False

    def update(self, state):
        self.state = state
        active = bool(state.get("track"))
        values = {
            "PlaybackStatus": playback_status(state),
            "Metadata": {key: self.glib.Variant(*value) for key, value in metadata(state, self.url).items()},
            "Volume": (state.get("volume") if state.get("volume") is not None else 100) / 100,
            "Rate": state.get("speed", 1.0), "MinimumRate": 0.5, "MaximumRate": 2.0,
            "CanGoNext": active, "CanGoPrevious": active, "CanPlay": bool(state.get("queue_len")) or active,
            "CanPause": active, "CanSeek": active, "CanControl": True,
        }
        updated = {key: self.glib.Variant(PLAYER_TYPES[key], value) for key, value in values.items()}
        changed = {key: value for key, value in updated.items() if value != self.values.get(key)}
        self.values = updated
        if changed and self.connection is not None:
            self.connection.emit_signal(None, PATH, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                                        self.glib.Variant("(sa{sv}as)", (PLAYER, changed, [])))
