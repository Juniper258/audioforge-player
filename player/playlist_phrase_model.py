import http.client
import ipaddress
import json
import re
from urllib.parse import urlsplit

from playlist_assistant import CONTEXTS, FAMILIES, MOODS, REGIONS, RELATIVES, validate_intent


NETWORKS = tuple(ipaddress.ip_network(n) for n in (
    "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "::1/128", "fc00::/7",
))
FIELDS = {"genres", "artists", "moods", "contexts", "regions", "bpm", "years", "energy",
          "count", "minutes", "seed", "era", "relative", "exclude", "voice", "extreme"}
MAX_RESPONSE = 32 * 1024
TIMEOUT = .65


def endpoint(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 300:
        raise ValueError("Invalid local endpoint")
    url = urlsplit(value)
    if url.scheme != "http" or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError("Invalid local endpoint")
    host = "127.0.0.1" if url.hostname == "localhost" else url.hostname
    address = ipaddress.ip_address(host)
    if not any(address in network for network in NETWORKS):
        raise ValueError("Invalid local endpoint")
    path = url.path.rstrip("/")
    if not re.fullmatch(r"(?:/[a-zA-Z0-9._~-]+)*", path):
        raise ValueError("Invalid local endpoint")
    if not path:
        path = "/v1"
    if not path.endswith("/chat/completions"):
        path += "/chat/completions"
    return host, url.port or 80, path


def settings_patch(body):
    patch = {}
    for name in ("playlist_llm_enabled", "playlist_llm_url", "playlist_llm_model"):
        if name not in body:
            continue
        value = body[name]
        if name == "playlist_llm_enabled":
            if type(value) is not bool:
                raise ValueError("Invalid model setting")
        elif not isinstance(value, str) or len(value) > 300:
            raise ValueError("Invalid model setting")
        else:
            value = value.strip()
            if name == "playlist_llm_url" and value:
                endpoint(value)
        patch[name] = value
    return patch


def parse_local(text, catalog, settings):
    if not settings.get("playlist_llm_enabled") or not text or len(text) > 512:
        return None
    model = settings.get("playlist_llm_model")
    if not isinstance(model, str) or not model.strip() or len(model) > 300:
        return None
    prompt = (
        "Parse a playlist request into a JSON object. Omit all unspecified fields. "
        "Only allowed keys and types: genres (list of names), artists (only/include, list of names), "
        "seed (one similar-to artist or track name), moods, contexts, regions (lists), bpm, years, energy "
        "(two-number ranges, energy 0–1), count, minutes (integers), era ('Old school' or 'Recent'), "
        "voice ('instrumental' or 'vocal'), relative (label to 1 or -1), "
        "extreme (list of explicit superlative mood or context labels), exclude "
        "(object with genres, artists, moods, contexts, era lists or years list of number pairs). "
        "Use explicit conditions only. Return no prose. "
        f"Genres: {', '.join(FAMILIES)}. Moods: {', '.join(MOODS)}. Contexts: {', '.join(CONTEXTS)}. "
        f"Regions: {', '.join(REGIONS)}. Relative labels: {', '.join(RELATIVES)}."
    )
    payload = {"model": model, "messages": [{"role": "system", "content": prompt},
                {"role": "user", "content": text}], "temperature": 0, "max_tokens": 220,
               "response_format": {"type": "json_object"}, "stream": False}
    try:
        host, port, path = endpoint(settings.get("playlist_llm_url"))
        connection = http.client.HTTPConnection(host, port, timeout=TIMEOUT)
        try:
            connection.request("POST", path, json.dumps(payload).encode("utf-8"),
                               {"Content-Type": "application/json", "Connection": "close"})
            response = connection.getresponse()
            if response.status != 200:
                return None
            body = response.read(MAX_RESPONSE + 1)
            if len(body) > MAX_RESPONSE:
                return None
        finally:
            connection.close()
        content = json.loads(body)["choices"][0]["message"]["content"]
        spec = validate_intent(json.loads(content))
        if spec.keys() - FIELDS or not spec:
            return None
        for key in ("genres", "artists"):
            values = spec.get(key, []) + spec.get("exclude", {}).get(key, [])
            if key == "genres" and any(g not in FAMILIES for g in values):
                return None
            if key == "artists" and any(catalog.entity(a) is None for a in values):
                return None
        if "artists" in spec:
            spec["artists"] = [catalog.entity(a) for a in spec["artists"]]
        if "artists" in spec.get("exclude", {}):
            spec["exclude"]["artists"] = [catalog.entity(a) for a in spec["exclude"]["artists"]]
        if "seed" in spec:
            spec["seed"] = catalog.entity(spec["seed"], songs=True)
            if not spec["seed"]:
                return None
        return spec
    except (ValueError, TypeError, KeyError, IndexError, OSError, OverflowError, RecursionError, http.client.HTTPException):
        return None
