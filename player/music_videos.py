import os
import re
import unicodedata

import httpx
from isodate import parse_duration

AVAILABLE = bool(os.environ.get("AF_VIDEO_API_KEY"))
addon_resolver = None
LABELS = {
    "hybe labels", "smtown", "jyp entertainment", "1thek", "stone music entertainment",
    "yg entertainment", "starshiptv", "starship entertainment", "kq entertainment",
    "cube entertainment", "wakeone", "p nation", "starship", "jyp entertainment official", "genie music", "pledis entertainment",
    "big hit music", "source music", "belift lab", "ador", "blackpink", "the black label", "woollim entertainment",
    "fnc entertainment", "rbw", "dsp media", "jellyfish entertainment", "ist entertainment", "wm entertainment",
    "mnet k-pop", "mnet", "sm town", "smtown labs", "atlantic records", "republic records", "interscope records",
    "columbia records", "warner records", "capitol records", "rca records", "def jam recordings", "island records",
    "universal music group", "sony music", "warner music japan", "sony music japan", "sony music japan international",
    "universal music japan", "avex", "avex channel", "victor entertainment", "toy s factory", "king records",
    "pony canyon", "nippon columbia", "epic records japan", "warner music korea", "sony music korea",
}
CHANNEL_EXTRA = {"japan", "jp", "kr", "korea", "official", "youtube", "channel", "vevo", "music", "tv", "records"}
MV = re.compile(r"\b(?:official(?: music)? video|music video|m\s*v)\b")
OTHER = re.compile(
    r"\b(?:lyrics?|visuali[sz]er|audio|live|cover|reaction|"
    r"dance practice|fancam|karaoke|nightcore|slowed|sped up|8d|performance video|"
    r"teaser|behind|commentary|clip|medley|highlight|spoiler|trailer|interview|album preview|"
    r"making film|m v copy|instrumental|fan made|fanmade|reel|snippet|short|"
    r"en vivo|stage|performance|concert|tour|music bank|inkigayo|countdown|music core|show champion|the show|"
    r"choreography|choreo|relay|special|dance|festival|awards?|session|acoustic|unplugged|showcase|encore|"
    r"sbs|kbs|mbc|focus|one take|1 take|ver live)\b"
)
EDITION = re.compile(r"\s*[\[(][^\])]*(?:remaster|\bfeat\b|\bft\b|bonus track|deluxe)[^\])]*[\])]", re.I)
FEATURE = re.compile(r"\s+(?:feat(?:uring)?\.?|ft\.?)\s+.*", re.I)
SOUNDTRACK = re.compile(r"\s+-\s+[^-]*\b(?:ost|soundtrack)\b.*$|\s*[\[(][^\])]*\b(?:ost|soundtrack)\b[^\])]*[\])]", re.I)
CREDIT = re.compile(r"\s*[\[(]\s*(?:feat(?:uring)?|ft|with)\b[^\])]*[\])]", re.I)


def valid_id(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{11}", value) is not None


def normalize(value):
    value = unicodedata.normalize("NFKD", value or "").casefold()
    return " ".join(re.findall(r"[^\W_]+", "".join(c for c in value if not unicodedata.combining(c))))


def track_names(track):
    artist = FEATURE.sub("", EDITION.sub("", track["artist"] or ""))
    artist = re.split(r"\s*;\s*|\s+with\s+|\s+×\s+", artist, maxsplit=1, flags=re.I)[0]
    return artist.strip(), FEATURE.sub("", CREDIT.sub("", SOUNDTRACK.sub("", EDITION.sub("", track["title"] or "")))).strip()


def track_artists(track):
    full, _ = track_names(track)
    names = [full, *(part.strip() for part in re.split(r"\s*(?:,|&|\band\b)\s*", full, flags=re.I))]
    return [n for n in dict.fromkeys(normalize(name) for name in names) if n]


def search_queries(track):
    artist, title = track_names(track)
    artist = re.split(r"\s*(?:,|&)\s*", artist, maxsplit=1)[0].strip()
    if not (artist and title):
        return []
    return [f"{artist} {title} {suffix}" for suffix in ("official music video", "M/V", "MV")]


def contains(text, phrase):
    return bool(phrase) and f" {phrase} " in f" {text} "


def candidate_score(track, item, *, detailed=False, require_verified=True):
    if (not valid_id(item.get("id")) or item.get("playable_in_embed") is False
            or item.get("age_limit", 0) not in (0, None)
            or item.get("live_status") in {"is_live", "is_upcoming", "was_live", "post_live"}):
        return 0
    artists = track_artists(track)
    song = normalize(track_names(track)[1])
    title = normalize(CREDIT.sub("", item.get("title") or ""))
    channel = normalize(item.get("channel") or item.get("uploader"))
    compact_channel = channel.replace(" ", "")
    words, artist_words = channel.split(), [a.split() for a in artists]
    artist_channel = any(words[:len(a)] == a and set(words[len(a):]) <= CHANNEL_EXTRA
                         or words[:1] == ["official"] and words[1:] == a for a in artist_words)
    artist_channel = artist_channel or any(compact_channel in {
        compact, compact + "official", compact + "vevo", compact + "officialchannel", "official" + compact,
    } for compact in (a.replace(" ", "") for a in artists))
    artist = next((a for a in artists if contains(title, a)), artists[0] if artists else "")
    label_channel = channel in LABELS or channel.startswith("1thek ")
    official = artist_channel or label_channel
    qualifier = re.sub(r"(?<!\w)" + re.escape(song) + r"(?!\w)", " ", title, count=1) if song else title
    if artist:
        qualifier = re.sub(r"(?<!\w)" + re.escape(artist) + r"(?!\w)", " ", qualifier, count=1)
    if (not contains(title, song) or channel.endswith(" topic") or OTHER.search(qualifier)
            or (contains(title, "remix") and not contains(song, "remix"))
            or (not artist_channel and not contains(title, artist))):
        return 0
    if detailed and (not official or (require_verified and item.get("channel_is_verified") is not True
                                         and not (item.get("channel_is_verified") is None and (artist_channel or label_channel)))
                     or item.get("playable_in_embed") is not True):
        return 0
    duration = item.get("duration") or 0
    length = track["duration"] or 0
    if duration < 30 or (length and not max(30, length * .65) <= duration <= length + max(100, length * .65)):
        return 0
    marker = MV.search(qualifier)
    if not marker and not label_channel and (
            not artist_channel or detailed and not MV.search(normalize(item.get("description"))[:350])):
        return 0
    return (40 if official else 0) + (30 if marker else 0) + (15 if "official" in title else 0) + (
        8 if item.get("channel_is_verified") else 0
    ) + (10 if length and abs(duration - length) < 30 else 0) + 1


def _video_api(resource, key, **params):
    response = httpx.get(
        f"https://www.googleapis.com/youtube/v3/{resource}",
        params=params,
        headers={"X-Goog-Api-Key": key},
        timeout=8,
    )
    if response.status_code != 200:
        raise RuntimeError(f"Video metadata service returned HTTP {response.status_code}")
    return response.json()["items"]


def _rank_details(track, details):
    ranked = []
    for video in details:
        snippet, status, content = video["snippet"], video["status"], video["contentDetails"]
        if status["privacyStatus"] != "public" or not status["embeddable"]:
            continue
        if content.get("contentRating", {}).get("ytRating") == "ytAgeRestricted":
            continue
        item = {
            "id": video["id"],
            "title": snippet["title"],
            "channel": snippet["channelTitle"],
        }
        score = candidate_score(track, item | {
            "description": snippet.get("description"),
            "duration": parse_duration(content["duration"]).total_seconds(),
            "live_status": snippet.get("liveBroadcastContent"),
            "playable_in_embed": True,
        }, detailed=True, require_verified=False)
        if score and snippet.get("liveBroadcastContent") in (None, "none"):
            ranked.append((score, item))
    return ranked


def resolve(track):
    if not (key := os.environ.get("AF_VIDEO_API_KEY")):
        return addon_resolver(track) if addon_resolver else []
    ranked = []
    for query in search_queries(track):
        matches = _video_api(
            "search", key, part="id", type="video", maxResults=15, q=query,
            videoEmbeddable="true", safeSearch="strict",
        )
        ids = list(dict.fromkeys(match["id"]["videoId"] for match in matches
                                 if valid_id(match.get("id", {}).get("videoId"))))
        if ids:
            ranked = _rank_details(track, _video_api("videos", key, part="snippet,status,contentDetails", id=",".join(ids)))
        if ranked:
            break
    ranked.sort(key=lambda result: result[0], reverse=True)
    return [item for _, item in ranked[:5]]
