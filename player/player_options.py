"""Player preferences and local imports used by the desktop and phone UIs."""
import base64
import io
import json
import re
import threading
import zipfile
from datetime import date
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree

import httpx
from fastapi import APIRouter, HTTPException, Request
from PIL import Image

import player_state

router = APIRouter()
mobile_router = APIRouter()
_web_lock = threading.Lock()
_WEB_KEYS = set("af_cardstyle af_lang af_libfav af_librev af_libsort af_libtab af_libview af_look af_nowc af_phone_speed af_qm af_qw af_romaji af_sbw af_trans af_translang af_volp".split())


@mobile_router.get("/api/l/web-settings")
def web_settings():
    try:
        return json.loads((player_state.DATA / "web-settings.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


@mobile_router.put("/api/l/web-settings")
def save_web(body: dict):
    if body.keys() - _WEB_KEYS:
        raise HTTPException(400)
    for key, value in body.items():
        if not isinstance(value, str) or len(value) > 4096:
            raise HTTPException(400)
        if key == "af_lang":
            if value not in ("en", "es"):
                raise HTTPException(400)
        else:
            try:
                parsed = json.loads(value)
                if isinstance(parsed, dict) and any(k.startswith("__") for k in parsed):
                    raise ValueError
                if key in ("af_look", "af_libsort", "af_librev") and not isinstance(parsed, dict):
                    raise ValueError
            except (ValueError, RecursionError):
                raise HTTPException(400) from None
    with _web_lock:
        data = web_settings() | body
        player_state._atomic_write(player_state.DATA / "web-settings.json", json.dumps(data).encode())
    return {"ok": True}


def cache_files(clear):
    total = count = 0
    for name, pattern in (("covers", r"[a-f0-9]+_[tml]\.jpg"), ("waveforms", r"[a-f0-9]{64}\.peaks"), ("phone", r"\d+_\d+_\d+_\d+\.m4a")):
        folder = player_state.CACHE / name
        if folder.is_symlink() or not folder.is_dir():
            continue
        for f in folder.iterdir():
            if f.is_symlink() or not re.fullmatch(pattern, f.name) or not f.is_file():
                continue
            try:
                if clear:
                    f.unlink()
                else:
                    total += f.stat().st_size
                    count += 1
            except FileNotFoundError:
                continue
            except OSError as exc:
                raise HTTPException(409, str(exc)) from exc
    return {"bytes": total, "count": count}


@router.get("/api/cache/media")
def cache_info():
    return cache_files(False)


@router.post("/api/cache/media/clear")
def clear_media():
    return cache_files(True)


def album_end(paths, index, queue):
    return bool(paths and 0 <= index < len(queue) and queue[index] in paths
                and (index + 1 == len(queue) or queue[index + 1] not in paths))


def catalog_id(url):
    match = re.fullmatch(r"https://open\.spotify\.com/(?:intl-[a-z-]+/)?(album|playlist|track)/([A-Za-z0-9]{22})/?(?:[?#].*)?", url)
    if not match:
        raise HTTPException(400)
    return match.groups()


@router.get("/api/catalog-preview")
def catalog_preview(url: str):
    kind, code = catalog_id(url)
    try:
        r = httpx.get(f"https://open.spotify.com/embed/{kind}/{code}", timeout=12)
        r.raise_for_status()
        scripts = re.findall(r'<script[^>]*type="application/json"[^>]*>(.*?)</script>', r.text, re.S)
        entity = next(json.loads(raw)["props"]["pageProps"]["state"]["data"]["entity"]
                      for raw in scripts if '"pageProps"' in raw)
        tracks = entity.get("trackList") or ([entity] if kind == "track" else [])
        art = (entity.get("coverArt") or {}).get("sources") or []
        return {"name": entity.get("title") or entity.get("name"), "cover": art[-1]["url"] if art else "",
                "tracks": [{"title": t.get("title") or t.get("name"), "artist": t.get("subtitle") or "",
                            "duration": t.get("duration") or 0} for t in tracks]}
    except (httpx.HTTPError, StopIteration, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise HTTPException(502, "Preview unavailable") from exc


def skin_preview(data):
    """Read a skin's background without extracting files or evaluating skin scripts."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            files = {f.filename.replace(chr(92), "/").lower(): f for f in archive.infolist()
                     if f.file_size <= 8_000_000 and not f.is_dir()}
            name = next(n for n in files if n.endswith(".wms"))
            raw = archive.read(files[name])
            if len(raw) > 1_000_000 or b"<!DOCTYPE" in raw.replace(b"\0", b"").upper():
                raise ValueError
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                text = raw.decode("cp1252", "replace")
            xml = ElementTree.fromstring(text)
            prefix = PurePosixPath(name).parent
            view = next(n for n in xml.iter() if n.tag.lower() == "view")
            controls = {}
            canvas = None
            pixels = 0

            def draw(node, x=0, y=0, depth=0):
                nonlocal canvas, pixels
                if depth > 48:
                    raise ValueError
                attrs = {k.lower(): v for k, v in node.attrib.items()}
                if attrs.get("visible", "").lower() == "false" or attrs.get("alphablend") == "0":
                    return
                x += int(attrs.get("left", 0))
                y += int(attrs.get("top", 0))
                if max(abs(x), abs(y)) > 10000:
                    raise ValueError
                src = attrs.get("backgroundimage") or attrs.get("image", "")
                entry = files.get(str(prefix / src.replace(chr(92), "/").lower()))
                layer = None
                if entry:
                    with Image.open(io.BytesIO(archive.read(entry)), formats=["PNG", "JPEG", "BMP", "GIF"]) as im:
                        pixels += im.width * im.height
                        if pixels > 24_000_000 or im.width * im.height > 8_000_000:
                            raise ValueError
                        layer = im.convert("RGBA")
                if canvas is None and (layer or node is view):
                    width = int(view.get("width", layer.width if layer else 0))
                    height = int(view.get("height", layer.height if layer else 0))
                    if width and height:
                        if not (0 < width <= 4096 and 0 < height <= 4096 and width * height <= 8000000):
                            raise ValueError
                        canvas = Image.new("RGBA", (width, height))
                if layer:
                    canvas.alpha_composite(layer, (x, y))
                    tag = node.tag.lower()
                    if tag in ("playbutton", "prevbutton", "nextbutton"):
                        controls[tag[:-6]] = [x, y, *layer.size]
                for child in node:
                    draw(child, x, y, depth + 1)

            draw(view)
            if not pixels:
                raise ValueError
            width, height = canvas.size
            canvas.thumbnail((720, 720))
            out = io.BytesIO()
            canvas.save(out, "PNG")
        return {"layout": "tall" if height > width else "wide", "controls": controls,
                "width": width, "height": height, "png": base64.b64encode(out.getvalue()).decode()}
    except (zipfile.BadZipFile, ValueError, StopIteration, RuntimeError, OSError,
            Image.DecompressionBombError, ElementTree.ParseError) as exc:
        raise HTTPException(400, "Unsupported skin") from exc


@router.post("/api/mini/skin")
async def import_skin(request: Request):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 12_000_000:
            raise HTTPException(413)
        data.extend(chunk)
    return skin_preview(data)


def omarchy_colors():
    path = Path.home() / ".config/omarchy/current/theme/colors.toml"
    try:
        import tomllib
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, ImportError):
        return {}
    return {k: v for k, v in data.items() if k in ("accent", "foreground", "background")
            and isinstance(v, str) and re.fullmatch("#[0-9a-fA-F]{6}", v)}


@router.get("/api/membership/{tid}")
def membership(tid: int):
    rows = player_state.q("SELECT p.pid, count(*) n FROM playlist_items p JOIN tracks t ON t.path=p.path WHERE t.id=? GROUP BY p.pid", (tid,))
    return {str(r["pid"]): r["n"] for r in rows}


@mobile_router.get("/web-settings.js")
def initial_web_settings():
    from fastapi.responses import Response
    payload = json.dumps(web_settings()).replace("<", "\\u003c")
    script = f"window.phoneDefaults = {payload};"
    return Response(script, media_type="text/javascript", headers={"Cache-Control": "no-store"})


@router.get("/api/album-date/{tid}")
@mobile_router.get("/api/l/album-date/{tid}")
def album_date(tid: int):
    """Read the selected edition's date only when its album page opens."""
    import libtools

    rows = player_state.q("SELECT path, year FROM tracks WHERE id=?", (tid,))
    if not rows:
        raise HTTPException(404)
    row = rows[0]
    raw = libtools.read_tags(row["path"])["date"] or str(row["year"] or "")
    match = re.match(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})\b", raw[:10])
    if match:
        try:
            return {"date": date(*map(int, match.groups())).isoformat()}
        except ValueError:
            pass  # Keep the year if the embedded calendar date is invalid.
    return {"date": raw[:4] if raw[:4].isdigit() and len(raw) >= 4 else str(row["year"] or "")}
