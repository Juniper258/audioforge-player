import ntpath
import posixpath
import re
from collections import defaultdict
from urllib.parse import quote, unquote, urlsplit


def path_key(path):
    path = path.replace("\\", "/")
    if ntpath.splitdrive(path)[0]:
        return ntpath.normpath(path).replace("\\", "/").casefold()
    return posixpath.normpath(path)


def file_path(value):
    if value.lower().startswith("file://"):
        url = urlsplit(value)
        host = "" if url.netloc.lower() in ("", "localhost") else "//" + url.netloc
        path = re.sub(r"^/(?=[a-zA-Z]:/)", "", url.path)
        return unquote(host + path)
    return unquote(value)


def metadata_key(artist, title):
    return f"{artist.strip()} - {title.strip()}".casefold()


def match(source, tracks, playlist_path=""):
    exact, metadata = {}, defaultdict(list)
    for track in tracks:
        exact[path_key(track["path"])] = track["path"]
        metadata[metadata_key(track["artist"], track["title"])].append(track["path"])
    base = posixpath.dirname(playlist_path.replace("\\", "/"))
    drive = ntpath.splitdrive(base)[0]
    relative = {}
    matched, missing = [], []
    info = ""
    for line in source.lstrip("\ufeff").splitlines():
        line = line.strip()
        if line.upper().startswith("#EXTINF:"):
            info = line.partition(",")[2]
        if not line or line.startswith("#"):
            continue
        found = None
        try:
            candidates = dict.fromkeys((line, file_path(line)))
        except ValueError:
            candidates = (line,)
        for candidate in candidates:
            key = path_key(candidate)
            if not key.startswith("/") and not ntpath.splitdrive(key)[0]:
                if base:
                    found = exact.get(path_key(posixpath.join(base, key)))
                elif not key.startswith("../"):
                    if key not in relative:
                        options = [path for stored, path in exact.items()
                                   if stored.endswith("/" + (key.casefold() if ntpath.splitdrive(stored)[0] else key))]
                        relative[key] = options[0] if len(options) == 1 else None
                    found = relative[key]
            else:
                found = exact.get(key)
                if not found and drive and key.startswith("/") and not ntpath.splitdrive(key)[0]:
                    found = exact.get(path_key(drive + key))
            if found:
                break
        if not found:
            options = metadata.get(info.strip().casefold(), [])
            found = options[0] if len(options) == 1 else None
        if found:
            matched.append(found)
        else:
            missing.append(line)
        info = ""
    return matched, missing


def export_format(base, uri):
    """Recognize only local playlist downloads, including legacy links."""
    match = re.fullmatch(re.escape(base) + r"api/playlists/[0-9]+/m3u8(?:\?fmt=(m3u8?))?", uri)
    if match:
        return match.group(1) or "m3u8"


def export_filename(name, fmt):
    """WebKit may suggest .m3u8 for both formats based on the MIME type."""
    stem = name.removesuffix(".m3u8")
    if fmt == "m3u":
        stem = stem.removesuffix(".m3u")
    return f"{stem}.{fmt}"


def render(tracks):
    lines = ["#EXTM3U"]
    for track in tracks:
        artist = " ".join(track["artist"].splitlines())
        title = " ".join(track["title"].splitlines())
        path = track["path"]
        if "\r" in path or "\n" in path:
            path = quote(path, safe="/:\\")
        lines.extend((f'#EXTINF:{int(track["duration"] or 0)},{artist} - {title}', path))
    return "\n".join(lines) + "\n"


def read_file(path):
    with path.open("rb") as stream:
        data = stream.read(4_000_001)
    if len(data) > 4_000_000:
        raise ValueError
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        if path.suffix.lower() != ".m3u":
            raise
        text = data.decode("cp1252", errors="replace")
    return {"name": path.name, "path": str(path), "text": text}
