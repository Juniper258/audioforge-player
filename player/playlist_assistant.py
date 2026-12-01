from collections import Counter, defaultdict
from datetime import date
import difflib
from functools import lru_cache
import json
import math
import random
import re
import threading

import numpy as np

import analysis as af


FAMILIES = {
    "Reggaeton": "reggaeton|perreo|dembow|urbano latino|latin urban",
    "Rock en español": "rock en espanol|rock nacional|rock latino|latin rock|spanish rock|rock in spanish|rock alternativo latino",
    "Argentine Rock": "rock argentino|argentine rock|argentinian rock",
    "K-pop": "k pop|kpop|korean pop|pop coreano|musica coreana|korean music",
    "J-pop": "j pop|jpop|japanese pop|pop japones",
    "J-rock": "j rock|jrock|japanese rock|rock japones",
    "Latin Pop": "pop latino|pop latina|latin pop|pop en espanol",
    "Anime": "anime|anison",
    "Trap": "trap",
    "Latin Trap": "latin trap|trap latino",
    "Corridos": "corrido|corridos|corridos tumbados",
    "Salsa": "salsa",
    "Bachata": "bachata",
    "Cumbia": "cumbia",
    "Vallenato": "vallenato",
    "Metal": "heavy metal|metal",
    "Ballad": "power ballads|power ballad|pop ballad|baladas|balada|ballads|ballad",
    "Indie rock": "indie rock",
    "Indie": "indie",
    "Lo-fi": "lo fi|lofi",
    "Electronic": "electronica|electronico|electronic|edm|electronic dance music",
    "House": "house",
    "Techno": "techno",
    "R&B": "r b|rnb|rhythm blues|rhythm and blues",
    "Hip hop": "hip hop|hiphop|pop rap|rap",
    "Classical": "clasica|classical",
    "Soundtrack": "soundtrack|soundtracks|ost|banda sonora|score",
    "Video game soundtrack": "video game soundtrack|video game music|videojuegos|game soundtrack|game music",
    "Ambient": "ambient|ambiental",
    "Rock": "rock",
    "Pop": "pop",
    "Jazz": "jazz",
    "Funk": "funk",
    "Soul": "soul",
    "Punk": "punk",
}

REGIONS = {
    "Latin": r"latino(?:americana?|s)?|latin(?: american)?",
    "Spanish": r"en espanol|in spanish|spanish language",
    "Korean": r"corean[oa]s?|korean",
    "Japanese": r"japones(?:a|es|as)?|japanese",
    "English": r"en ingles|in english|english language",
}

CONTEXTS = {
    "Party": (r"fiesta(?:s)?|party|partying|fiester[oa]s?", {"mood_party": 1, "dance": 1, "energy": .8}),
    "Dancing": (r"para bailar|bail(?:ar|ando)|bailables?|danceable|dancing|dance|movid[oa]s?", {"dance": 1, "mood_party": .85}),
    "Workout": (r"entrenar|entrenamiento|ejercicio|gimnasio|gym|work(?:ing)? ?out|exercise|training|running|correr", {"energy": 1, "bpm": .8, "dance": .8}),
    "Study": (r"estudi(?:ar|ando)|study(?:ing)?|concentr(?:acion|ar(?:me|te|se|nos)?|ando(?:me|te|se|nos)?)|focus(?:ing)?|program(?:ar|ando|acion)|cod(?:e|ing)|trabaj(?:ar|ando)|work(?:ing)?|leer|leyendo|read(?:ing)?", {"mood_relax": 1, "energy": 0, "voice": 0, "mood_aggr": 0, "engage": .15}),
    "Sleep": (r"dormir|sleep(?:ing)?", {"mood_relax": 1, "energy": 0, "voice": 0, "mood_aggr": 0, "bpm": .15, "engage": 0}),
    "Relax": (r"relaj(?:ar(?:me|te|se|nos)?|ando|antes?)|wind down|unwind(?:ing)?", {"mood_relax": 1, "energy": 0}),
    "Heartbreak": (r"llorar|despecho|tusa|cry(?:ing)?|heartbreak", {"mood_sad": 1, "mood_happy": 0, "mood_aggr": 0, "mood_party": 0}),
    "Romantic": (r"romantic[oa]s?|romantic|enamorad[oa]s?|in love", {"mood_relax": .85, "energy": .3, "voice": .85, "mood_aggr": 0}),
    "Driving": (r"manej(?:ar|ando)|conduc(?:ir|iendo)|carretera|(?:en el |para el )?(?:carro|coche|auto)|driv(?:e|ing)|road ?trip|in the car", {"energy": .68, "dance": .62, "mood_happy": .7}),
    "Cooking": (r"cocin(?:ar|ando)|cook(?:ing)?", {"mood_happy": .8, "dance": .75, "mood_aggr": 0}),
    "Morning": (r"manana|cafe|morning|coffee", {"mood_happy": .85, "mood_relax": .82, "energy": .32}),
    "Night": (r"noche|night|late night", {"energy": .39, "mood_happy": .2, "mood_relax": .7}),
    "Heavy": (r"pesad[oa]s?|heavy(?! metal)|dur[oa]s?|fuertes?|brutal(?:es)?|agresiv[oa]s?|aggressive|hard hitting",
              {"energy": 1, "mood_aggr": 1}),
    "Soft": (r"suaves?|liger[oa]s?|soft|light|gentle|mellow", {"mood_relax": 1, "energy": 0, "mood_aggr": 0}),
    "Sing-along": (r"cant(?:ar(?:la|las|lo|los)?|ando)|core(?:ar|ando|ables?)|sing(?:ing)?[ -]*along|karaoke",
                   {"voice": 1, "approach": 1, "engage": 1, "mood_happy": .8, "energy": .73}),
    "Familiar": (r"(?:que )?todo el mundo conoce|conocid[oa]s?|famos[oa]s?|well[ -]known|familiar|popular(?:es)?|everyone knows",
                 {"approach": 1, "engage": .9}),
    "Cleaning": (r"limpi(?:ar|ando)(?: la casa)?|clean(?:ing)?(?: the house)?|housework",
                 {"energy": .8, "dance": .85, "mood_happy": .9}),
    "Uplifting": (r"levant(?:ar(?:me|te|se|nos)?|ando) el animo|anim(?:ar(?:me|te|se|nos)?|ad[oa]s?)|cheer(?: me)? up|uplifting|feel[ -]good",
                  {"mood_happy": 1, "mood_sad": 0, "energy": .72}),
    "Engaging": (r"no aburrid[oa]s?|not boring|entretenid[oa]s?|interesantes?|engaging|catchy|pegadiz[oa]s?", {"engage": 1}),
    "Energetic": (r"energic[oa]s?|con energia|energetic|upbeat|high energy", {"energy": 1}),
    "Epic": (r"epic[oa]s?|epic", {"energy": .95, "engage": .88, "mood_aggr": .75}),
}

MOODS = {
    "alegre": {"mood_happy": 1, "mood_sad": 0},
    "triste": {"mood_sad": 1, "mood_happy": 0, "mood_party": 0, "mood_aggr": 0},
    "agresiva": {"mood_aggr": 1, "energy": .9},
    "tranquila": {"mood_relax": 1, "energy": .1, "mood_aggr": 0},
    "fiestera": CONTEXTS["Party"][1],
    "melancolica": {"mood_sad": 1, "mood_relax": .85, "mood_happy": 0},
    "oscura": {"mood_happy": 0, "mood_sad": .85, "mood_aggr": .65},
}
MOOD_ALIAS = dict(happy="alegre", sad="triste", aggressive="agresiva", calm="tranquila",
                  party="fiestera", melancholic="melancolica", dark="oscura")
MOOD_LABELS = {value: key for key, value in MOOD_ALIAS.items()}
FEATURES = ("mood_happy", "mood_sad", "mood_aggr", "mood_relax", "mood_party",
            "dance", "energy", "bpm", "voice", "engage", "approach")
RELATIVES = {
    "Darker": (r"oscur[oa]s?|dark(?:er)?", {"mood_happy": -.42, "mood_sad": .38, "mood_aggr": .16}),
    "Happier": (r"alegres?|feliz|happy|happier", {"mood_happy": .32, "mood_sad": -.25}),
    "Faster": (r"rapid[oa]s?|fast(?:er)?", {"bpm": .28}),
    "Calmer": (r"tranquil[oa]s?|calm(?:er)?", {"mood_relax": .28, "energy": -.28}),
    "More upbeat": (r"movid[oa]s?|upbeat|energetic", {"energy": .28, "dance": .25}),
}
OLD = r"viej[oa]s?|old school|oldschool|vieja escuela|clasic[oa]s?|classic(?:s)?"
RECENT = r"nuev[oa]s?|recientes?|actual(?:es)?|new|recent|modern"
BOUNDARY = r"\b(?:pero|but|para|for|except|sin|without|nada de|no|mas|menos|more|less)\b"
IDENTITIES = {"Reggaeton", "K-pop", "J-pop", "J-rock", "Rock en español", "Latin Pop", "Argentine Rock", "Latin Trap"}
LATIN_DANCE = {"Salsa", "Cumbia", "Bachata", "Vallenato", "Reggaeton", "Corridos"}
ALIASES = {alias: genre for genre, group in FAMILIES.items() for alias in group.split("|")}
GENRE_RE = re.compile(r"\b(" + "|".join(sorted(ALIASES, key=len, reverse=True)) + r")\b")
EAST_ASIAN = {"K-pop", "J-pop", "J-rock"}
QUALIFIED = {alias: genre for alias, genre in ALIASES.items() if genre in IDENTITIES}
QUALIFIED_RE = "|".join(sorted(QUALIFIED, key=len, reverse=True))
SCENE_REGIONS = {"Latin", "Spanish", "Korean", "Japanese", "English"}
SCENE_STYLES = {
    "R&B": {"alternative r b", "contemporary r b", "neo soul", "rnb swing", "soul"},
    "Synth-pop": {"synth pop", "synthwave", "darkwave", "coldwave", "chillwave", "new wave"},
    "Hip hop": {"cloud rap", "trap", "trip hop", "southern hip hop"},
}
RAP_STYLE = re.compile(r"^Hip Hop---(?!Ragga|RnB|Trip Hop|Instrumental)", re.I)
RAP_TAG = re.compile(r"\b(?:rap|hip hop|hiphop|boom bap|trap|grime|crunk)\b")
HEAVY_STYLE = re.compile(r"\b(?:metal|hard rock|hardcore|grindcore|metalcore|deathcore)\b")
BALLAD_FEATURES = {"voice": .9, "mood_relax": .8, "energy": .3, "dance": .3, "mood_aggr": .13}
SPANISH_ISRC = {"AR", "BO", "CL", "CO", "CR", "CU", "DO", "EC", "ES", "GT", "HN", "MX",
                "NI", "PA", "PE", "PR", "PY", "SV", "UY", "VE"}
INTENSIFIER = r"lo mas|the most|muy|bien|really|very"
_LOCK = threading.Lock()
_CACHE = (None, None)
_words = lru_cache(maxsize=16384)(af._phrase_words)
_normalize = lru_cache(maxsize=12000)(af._nrm)


@lru_cache(maxsize=4096)
def genre_terms(value):
    return frozenset(ALIASES[m[1]] for m in GENRE_RE.finditer(_words(value)))


@lru_cache(maxsize=4096)
def credit_names(value):
    return frozenset(_words(name) for name in
                     [value, *re.split(r"[,;]|\s+(?:&|feat\.?|ft\.?)\s+", value, flags=re.I)] if name)


def names(row):
    return (credit_names(row.get("artist") or "") | credit_names(row.get("albumartist") or "")) - {
        "various", "various artists", "unknown artist", ""}


def artist_key(row):
    value = row.get("albumartist") or row.get("artist")
    key = _words(value)
    return _words(row.get("artist")) if key in {"various artists", "various"} else key


def song_key(row):
    title = _normalize(row.get("title"))
    title = re.sub(r"\s*[\[(][^\])]*(?:remaster|live|remix|movie ver|edit|version|versión|extended|feat\.)[^\])]*[\])]", "", title)
    title = re.split(r"\s+[-–—]\s+(?=[^\n]*(?:remaster|live|remix|movie ver|radio edit|extended))", title, maxsplit=1)[0]
    title = re.split(r"\s+(?:feat\.|ft\.|featuring)\s+", title, maxsplit=1)[0]
    return _words(title), _words(row.get("artist")) or artist_key(row)


def year_of(row):
    title = _normalize(row.get("title"))
    value = re.match(r"\d{4}", str(row.get("year") or ""))
    year = int(value[0]) if value else None
    remaster = re.search(r"(?:(\d{4})\s+remaster\w*|remaster\w*\s+(\d{4}))", title)
    explicit = re.search(r"\b(?:original(?:ly released)?|original de)\s+(\d{4})", title)
    if explicit:
        return int(explicit[1])
    if year and remaster and int(remaster[1] or remaster[2]) == year:
        return None
    return year


def read_styles(a):
    styles = a.get("styles") or []
    if isinstance(styles, str):
        try:
            styles = json.loads(styles)
        except ValueError:
            return []
    return [s for s in styles if isinstance(s, dict) and isinstance(s.get("style"), str)]


def style_evidence(styles):
    scores = {}
    parents = {"Electronic", "Rock", "Pop", "Jazz", "Classical", "Hip hop"}
    for i, item in enumerate(styles[:4]):
        parent, _, leaf = item["style"].partition("---")
        probability = af._f(item.get("p"), 1 if i == 0 else .06)
        if probability < .035 or (i > 0 and probability < .085):
            continue
        evidence = .82 if probability >= .2 else .67 if i < 2 else .54
        for genre in genre_terms(leaf or parent):
            if genre in LATIN_DANCE and i != 0:
                continue
            scores[genre] = max(scores.get(genre, 0), evidence)
        for genre in genre_terms(parent) & parents:
            scores[genre] = max(scores.get(genre, 0), evidence - .06)
        if parent == "Stage & Screen" and leaf in {"Soundtrack", "Score"}:
            scores["Soundtrack"] = evidence
    return scores


def title_language(row):
    original = row.get("title") or ""
    title = _words(original)
    for lang, adjective in (("English", "english"), ("Spanish", "spanish"), ("Korean", "korean"),
                            ("Japanese", "japanese")):
        if re.search(rf"\b{adjective} (?:ver|version)\b", title):
            return lang
    if re.search(r"[ぁ-ヿ]", original):
        return "Japanese"
    if re.search(r"[가-힣]", original):
        return "Korean"
    spanish = r"el|los|las|del|una|eres|tus|pero|quiero|corazon|igualmente|corazones|vida"
    english = r"the|of|you|your|with|my|our|into|from|through|don t|will|in|and|what"
    if re.search(rf"\b(?:{spanish})\b", title):
        return "Spanish"
    if re.search(rf"\b(?:{english})\b", title):
        return "English"
    return None


def regions_for(genres, tags):
    result = set()
    if genres & {"Reggaeton", "Rock en español", "Argentine Rock", "Latin Trap", "Latin Pop", "Corridos", "Salsa", "Bachata", "Cumbia", "Vallenato"}:
        result.add("Latin")
    if genres & {"Rock en español", "Argentine Rock", "Reggaeton", "Corridos", "Bachata", "Vallenato"}:
        result.add("Spanish")
    if "K-pop" in genres:
        result.add("Korean")
    if genres & {"J-pop", "J-rock", "Anime"}:
        result.add("Japanese")
    if tags:
        for region, regex in REGIONS.items():
            if re.search(rf"\b(?:{regex})\b", tags):
                result.add(region)
    return result


def anime_evidence(track):
    row = track["row"]
    title = _words(row.get("title"))
    album = _words(row.get("album"))
    tag = _words(row.get("genre"))
    if "Anime" in track["tag_genres"] or re.search(r"\b(?:anime|anison)\b", album):
        return 1.
    japanese = "Japanese" in track["region"]
    asian = japanese or "asian music" in tag
    soundtrack = "Soundtrack" in track["genre"] or "original soundtrack" in album
    game = ("Video game soundtrack" in track["genre"]
            or any(re.search(r"\b(?:sound team|game music|games sound)\b", name) for name in track["names"]))
    if game or re.search(r"\b(?:game version|in game|game size)\b", title):
        return 0.
    if track["genre"].get("Anime", 0) >= .67:
        return .9
    if (re.search(r"\b(?:tv size|anime (?:opening|ending))\b", title)
                     or (asian and re.search(r"\b(?:movie (?:ver(?:sion)?|edit)|opening theme|ending theme|op|ed)\b", title))
                     or (asian and soundtrack and ("original soundtrack" in album or "from" in title.split()))):
        return .94
    if asian and soundtrack:
        return .82 if "Soundtrack" in track["tag_genres"] else .69
    if track["genre"].keys() & {"J-pop", "J-rock"}:
        return .62
    return .55 if asian else 0.


def scene_profile(tracks, include_era=False):
    genres, regions = Counter(), Counter()
    for track in tracks:
        genres.update(track["scene_genres"])
        regions.update(track["region"] & SCENE_REGIONS)
    size = len(tracks) or 1
    years = [t["year"] for t in tracks if t["year"]] if include_era else []
    return ({g: v / size for g, v in genres.items()},
            {r for r, v in regions.items() if v >= .35 * size},
            np.median(years) if years else None)


class Catalog:
    def __init__(self, rows, amap):
        self.rows = rows
        self.tracks = {}
        self.artists = defaultdict(list)
        self.titles = defaultdict(list)
        self.catalog = {}
        self.groups = defaultdict(list)
        vectors = []
        distributions = defaultdict(list)
        profiles = defaultdict(Counter)
        populations = Counter()
        languages = defaultdict(Counter)
        registrations = defaultdict(Counter)
        years = {}
        for row in rows:
            path = row["path"]
            a = amap.get(path) or {}
            if not a.get("ok", True):
                a = {}
            group = artist_key(row)
            credits = names(row)
            isrc = (row.get("isrc") or "").upper().replace("-", "")
            if re.fullmatch(r"[A-Z]{2}[A-Z0-9]{3}\d{7}", isrc):
                registrations[group][isrc[:2]] += 1
            tag = _words(row.get("genre"))
            tags = set(genre_terms(tag))
            styles = read_styles(a)
            genres = style_evidence(styles)
            latin_tag = bool(re.search(r"\b(?:latin|latino|latina|espanol|mexicana|colombiana)\b", tag))
            if "Reggaeton" in genres and "Reggaeton" not in tags:
                related = any(re.search(r"---(?:Dancehall|Ragga|Ragga HipHop)$", item["style"])
                              for item in styles[1:4])
                top = af._f(styles[0].get("p"), 1.)
                if not ((not tag and top >= .55) or (latin_tag and related and top >= .12)):
                    genres.pop("Reggaeton")
            if "Rock" in tags:
                tags.discard("Cumbia")
                if styles and styles[0]["style"].startswith("Rock---"):
                    tags.discard("Salsa")
            if "Cumbia" not in tags and (tag or not styles or af._f(styles[0].get("p"), 0) < .5):
                genres.pop("Cumbia", None)
            for identity in ("K-pop", "J-pop", "J-rock"):
                if identity not in tags:
                    genres.pop(identity, None)
            for g in tags:
                genres[g] = 1.
            if "Argentine Rock" in tags:
                genres.update({"Rock": 1., "Rock en español": 1.})
            if "Latin Trap" in tags:
                genres["Trap"] = 1.
            if "Video game soundtrack" in tags or (
                "Soundtrack" in genres and re.search(r"\b(?:video game|original game|game ost|game soundtrack|chiptune)\b",
                    _words(f"{row.get('album') or ''} {row.get('title') or ''} {tag}"))) or (
                "Soundtrack" in tags and any(s["style"] == "Electronic---Chiptune" for s in styles[:3])):
                genres.update({"Soundtrack": 1., "Video game soundtrack": 1.})
            if "Rock" in genres and re.search(r"\b(?:latino|latin|espanol|argentino|mexicano|colombiano)\b", tag):
                genres["Rock en español"] = 1.
            title, performer = song_key(row)
            year = year_of(row)
            if year and title:
                years[title, performer] = min(year, years.get((title, performer), year))
            region = regions_for(set(genres), tag)
            language = title_language(row)
            if language:
                languages[group][language] += 1
            style_names = {_words(s["style"].partition("---")[2]) for s in styles[:3]
                           if af._f(s.get("p"), 1.) >= .085}
            tag_labels = re.split(r"[,;]", row.get("genre") or "")
            tag_names = {_words(label) for label in tag_labels}
            scene_genres = {g: (.58 if g in {"Pop", "Electronic", "Indie"} else 1.) for g in tags}
            for g, terms in SCENE_STYLES.items():
                if terms & tag_names:
                    scene_genres[g] = 1.
                elif terms & style_names:
                    scene_genres.setdefault(g, .44)
            rap_style = sum(bool(RAP_STYLE.match(item["style"])) and af._f(item.get("p"), 1.) >= .085
                            for item in styles[:3])
            rap_tag = "Hip hop" in tags or (rap_style > 0 and bool(RAP_TAG.search(tag)))
            rap_conflict = bool(tags & {"Rock", "Rock en español", "Argentine Rock", "Indie rock",
                                        "Pop", "Latin Pop", "Reggaeton", "J-pop", "K-pop"})
            explicit_rap = bool(re.search(r"\brap(?: hip hop)?\b|\b(?:boom bap|trap|grime|crunk)\b", tag))
            dancehall = styles and styles[0]["style"] in {"Latin---Reggaeton", "Reggae---Dancehall"}
            non_rap_styles = len(styles) >= 3 and all(
                item["style"].startswith(("Rock---", "Pop---")) for item in styles[:3])
            rap = (rap_tag and not rap_conflict and not dancehall and not non_rap_styles) or (
                rap_style >= 2 and explicit_rap)
            heavy = bool(HEAVY_STYLE.search(tag) or any(
                item["style"].startswith("Rock---") and HEAVY_STYLE.search(_words(item["style"]))
                and af._f(item.get("p"), 1.) >= .085 for item in styles[:2]))
            track = dict(rap=rap, rap_style=rap_style, rap_conflict=rap_conflict, heavy=heavy,
                         spanish_isrc=isrc[:2] in SPANISH_ISRC and len(isrc) == 12,
                         scene_genres=scene_genres, row=row, a=a, group=group, names=credits, genre=genres, language=language,
                         region=region, title=(title, performer),
                         year=year, styles=[s["style"] for s in styles], tag_genres=tags, index=None)
            self.tracks[path] = track
            self.groups[group].append(track)
            for credit in credits:
                self.artists[credit].append(track)
            if title:
                self.titles[title].append(track)
            populations[group] += 1
            profiles[group].update({g: v for g, v in genres.items() if v >= .65})
            track_features = track["features"] = {}
            for key in FEATURES:
                value = af._f(a.get(key))
                if value is not None and math.isfinite(value):
                    distributions[key].append(value)
                    track_features[key] = value
            if a.get("emb"):
                vector = np.frombuffer(a["emb"], dtype=np.float32)
                norm = np.linalg.norm(vector)
                if norm > 0 and (not vectors or vector.shape == vectors[0].shape):
                    track["index"] = len(vectors)
                    vectors.append(vector / norm)
            for genre in tag_labels:
                if name := _words(genre):
                    self.catalog[name] = ("genres", genre.strip())
        rap_profiles = Counter(t["group"] for t in self.tracks.values() if t["rap"])
        editions = Counter(t["title"] for t in self.tracks.values() if t["title"][0])
        self.matrix = np.array(vectors) if vectors else None
        for credit, tracks in self.artists.items():
            if credit not in af._PHRASE_FILLER:
                display = next((t["row"].get(field) for t in tracks for field in ("artist", "albumartist")
                                if _words(t["row"].get(field)) == credit), credit)
                self.catalog.setdefault(credit, ("artists", display))
        self.catalog.update({alias: ("genres", g) for alias, g in ALIASES.items()})
        for track in self.tracks.values():
            group = track["group"]
            if group and populations[group] >= 3:
                for genre, weight in profiles[group].items():
                    if weight / populations[group] < .59 or weight < 2:
                        continue
                    identities = track["tag_genres"] & IDENTITIES
                    conflicts = (identities - {genre} if genre in IDENTITIES else set())
                    if genre in LATIN_DANCE:
                        conflicts |= (track["tag_genres"] & (LATIN_DANCE | {"K-pop", "J-pop", "J-rock"})) - {genre}
                    if conflicts and genre not in track["tag_genres"]:
                        continue
                    track["genre"].setdefault(genre, .65)
            for genre in ("K-pop", "J-pop", "J-rock"):
                if not (track["tag_genres"] & (IDENTITIES - {genre})) and profiles[group][genre] >= max(2, .2 * populations[group]):
                    track["genre"].setdefault(genre, .77)
            track["rap"] |= (not track["rap_conflict"] and track["rap_style"] >= 2 and
                             (not track["row"].get("genre") or
                              rap_profiles[group] >= max(2, .55 * populations[group])))
            track["region"].update(regions_for(set(track["genre"]), ""))
            language = track["language"]
            if not language and languages[group]:
                label, support = languages[group].most_common(1)[0]
                if support >= 3 and support >= .75 * languages[group].total():
                    language = label
            if language:
                track["region"].add(language)
            if track["genre"].get("Rock", 0) >= .65 and track["region"] & {"Spanish", "Latin"}:
                track["genre"].setdefault("Rock en español", .76)
            countries = registrations[group]
            if countries["AR"] >= max(2, .7 * countries.total()) and (
                "Rock" in track["tag_genres"] or track["genre"].get("Rock en español", 0) >= .85
            ):
                track["genre"].setdefault("Argentine Rock", .84)
                track["genre"].setdefault("Rock en español", .84)
            if "Latin" in track["region"] and "Trap" in track["tag_genres"] and track["tag_genres"] & {"Hip hop", "Reggaeton"}:
                track["genre"].setdefault("Latin Trap", .87)
            if track["genre"].get("Pop", 0) >= .65 and track["region"] & {"Spanish", "Latin"}:
                track["genre"].setdefault("Latin Pop", .76)
            track["year"] = years.get(track["title"], track["year"])
        percentiles = {}
        for key, values in distributions.items():
            ordered = np.sort(values)
            unique, first, counts = np.unique(ordered, return_index=True, return_counts=True)
            percentiles[key] = dict(zip(unique, (first + .5 * counts) / len(ordered)))
        dance_ranks = percentiles.get("dance", {})
        self.dance_cutoff = min(.9, max(dance_ranks.values(), default=1.))
        for track in self.tracks.values():
            row = track["row"]
            hits = bool(re.search(r"\b(?:greatest hits|best of|the essential|exitos|anthology)\b", _words(row.get("album"))))
            track["familiarity"] = min(1., .25 * max(0, editions[track["title"]] - 1) + .6 * hits +
                                       .18 * math.log1p(row.get("plays") or 0))
            track["rank"] = {key: percentiles[key][value] for key, value in track.pop("features").items()}

    def entity(self, value, songs=False):
        value = _words(value)
        entities = self.artists.keys() | (self.titles.keys() if songs else set())
        for candidate in (value, re.sub(r"^(?:a|de|by|to|the song|la cancion) ", "", value)):
            if candidate in entities:
                return candidate
        close = difflib.get_close_matches(value, (x for x in entities if abs(len(x)-len(value)) <= 3),
                                         n=2, cutoff=.86) if len(value) >= 5 else []
        return close[0] if len(close) == 1 else None


def database_key(path):
    files = []
    for p in (path, path.with_name(path.name + "-wal")):
        try:
            stat = p.stat()
            files.append((stat.st_ino, stat.st_mtime_ns, stat.st_size))
        except OSError:
            files.append(None)
    return path, tuple(files)


def catalog():
    global _CACHE
    key = (database_key(af.LIBRARY_DB), database_key(af.ANALYSIS_DB))
    if key[0][1][0] is None or af._library_rows.__module__ != af.__name__:
        return Catalog(af._library_rows(), af._analysis_map())
    with _LOCK:
        if key != _CACHE[0]:
            _CACHE = (key, Catalog(af._library_rows(), af._analysis_map()))
        return _CACHE[1]


def parse(text, data):
    if len(text) > 512:
        return None
    text = af._nrm(text)
    extra = {}

    def take(pattern):
        nonlocal text
        match = re.search(rf"\b(?:{pattern})\b", text)
        if match:
            text = text[:match.start()] + " " + text[match.end():]
        return match

    if take(r"brighter|more bright|mas luminos[oa]s?|mas brillant[es]+"):
        extra["relative"] = {"Darker": -1}
    for label, (pattern, _) in RELATIVES.items():
        if match := take(rf"((?<!lo )mas|menos|more|less)\s+(?:{pattern})|(?:{pattern})(?<=er)"):
            extra.setdefault("relative", {})[label] = -1 if match[1] in {"menos", "less"} else 1
    if take(r"sin (?:voz|voces|letra)|(?:without|no) (?:vocals?|singing|lyrics)|instrumental(?:es|s)?"):
        extra["voice"] = "instrumental"
    if match := take(r"([^,;]+?)\s+(?:y (?:parecid[oa]s?|similares?|cosas asi)|and similar|and the like)"):
        lead = re.match(r"\s*(?:.*?\b(?:de|by)\s+|(?:(?:\d+|canciones|temas|songs|tracks)\s+)+)", match[1])
        full_seed = _words(match[1])
        if full_seed in data.artists or full_seed in data.titles:
            lead = None
        value = match[1][lead.end():] if lead else match[1]
        if key := data.entity(value, songs=True):
            extra["seed"] = key
            if lead:
                text += " " + lead[0]
        else:
            text += " " + match[0]
    if "seed" not in extra and (match := take(rf"(?:tipo|como|parecid[oa]s?\s+a|(?:en el )?estilo(?: de)?|like|similar to)\s+(.+?)(?={BOUNDARY}|[,;]|$)")):
        if key := data.entity(match[1].strip(), songs=True):
            extra["seed"] = key
        else:
            text = f"{text} {match[1]}"

    if take(r"no aburrid[oa]s?|not boring"):
        extra["contexts"] = ["Engaging"]
    excluded = defaultdict(list)
    while match := take(rf"(?:sin|nada de|except(?: for)?|without|no)\s+(.+?)(?={BOUNDARY}|[,;]|$)"):
        value = match[1].strip()
        if value in {"slow", "lento", "lenta"}:
            extra["bpm"] = [91, 300]
            continue
        key = data.entity(value)
        if key:
            excluded["artists"].append(key)
        else:
            sub = af._phrase_spec(value, (), {}, catalog=data.catalog) or {}
            if not sub:
                excluded["contexts"].extend(label for label, (pattern, _) in CONTEXTS.items()
                                            if re.search(rf"\b(?:{pattern})\b", value))
            for field in ("genres", "moods", "years"):
                if sub.get(field):
                    excluded[field].extend([sub[field]] if field == "years" else sub[field])
            if re.fullmatch(OLD, value) or re.fullmatch(RECENT, value):
                excluded["era"].append("Old school" if re.fullmatch(OLD, value) else "Recent")
    if excluded:
        extra["exclude"] = dict(excluded)
    for label, (pattern, _) in CONTEXTS.items():
        if match := take(rf"(?:({INTENSIFIER})\s+)?(?:{pattern})"):
            contexts = extra.setdefault("contexts", [])
            if label not in contexts:
                contexts.append(label)
            if match[1]:
                extra.setdefault("extreme", []).append(label)
    if take(r"old[ -]school|oldschool|vieja escuela|viej[oa]s?|classic(?:s)?|clasico[s]?"):
        extra["era"] = "Old school"
    elif take(RECENT):
        extra["era"] = "Recent"
    if take(r"\b(?:video[ -]?game|game)\s+(?:soundtrack|music)|(?:banda sonora de )?videojuegos\b"):
        extra["genres"] = ["Video game soundtrack"]
    while match := take(QUALIFIED_RE):
        extra.setdefault("genres", []).append(QUALIFIED[match[0]])
    for region, pattern in REGIONS.items():
        if take(pattern):
            extra.setdefault("regions", []).append(region)
    if take(r"solo|solamente|only|just"):
        value = re.sub(r"^(?:\s*(?:de|by|songs?|canciones|tracks?)\b)+", "", text).strip()
        if key := data.entity(value):
            extra["artists"] = [key]
    for mood, pattern in af._PHRASE_MOODS.items():
        if take(rf"(?:{INTENSIFIER})\s+(?:{pattern})"):
            extra.setdefault("extreme", []).append(mood)
            text += " " + mood
    parsed = af._phrase_spec(text, (), {}, catalog=data.catalog) or {}
    if extra.get("seed"):
        parsed.pop("artists", None)
    if "Reggaeton" in parsed.get("genres", []) and re.search(r"\bperreo\b", text):
        extra.setdefault("contexts", []).append("Dancing")
    for field, value in extra.items():
        if field == "genres":
            parsed[field] = list(dict.fromkeys(parsed.get(field, []) + value))
        else:
            parsed[field] = value
    return parsed or None


def range_for(era, genres, tracks):
    if era == "Old school" and "Reggaeton" in genres:
        return [1900, 2012]
    years = sorted(t["year"] for t in tracks if t["year"])
    if era == "Recent":
        return [min(date.today().year - 5, years[-1] - 3) if years else date.today().year - 5, 9999]
    return [1900, years[len(years) // 3] if years else 2000]


def genre_fit(track, genre):
    if genre == "Hip hop":
        return 1. if track["rap"] else 0.
    if genre == "Anime":
        return anime_evidence(track)
    if genre in track["genre"]:
        identities = track["tag_genres"] & EAST_ASIAN
        if genre in EAST_ASIAN and identities and genre not in identities:
            return 0
        if genre in LATIN_DANCE and genre not in track["tag_genres"]:
            if (track["tag_genres"] & LATIN_DANCE) - {genre}:
                return 0
            if genre == "Reggaeton" and track["tag_genres"] & {"Metal", "Soundtrack", "Classical"}:
                return 0
        return track["genre"][genre]
    tag = f" {_words(track['row'].get('genre'))} "
    term = _words(genre)
    if term and genre not in FAMILIES and f" {term} " in tag:
        return 1.
    if term and any(f" {term} " in f" {_words(s)} " for s in track["styles"][:2]):
        return .55 if genre not in FAMILIES else 0
    return 0


def targets_for(spec, references):
    values = defaultdict(list)
    for name in spec.get("contexts", []):
        for key, value in CONTEXTS[name][1].items():
            values[key].append(value)
    for mood in spec["moods"]:
        for key, value in MOODS.get(MOOD_ALIAS.get(mood, mood), {}).items():
            values[key].extend((value, value))
    if "Ballad" in spec["genres"]:
        for key, value in BALLAD_FEATURES.items():
            values[key].append(value)
    if spec["energy"]:
        values["energy"].extend([sum(spec["energy"]) / 2] * 2)
    targets = {k: sum(v) / len(v) for k, v in values.items()}
    for label, direction in spec.get("relative", {}).items():
        for key, change in RELATIVES[label][1].items():
            ranks = [t["rank"][key] for t in references if key in t["rank"]]
            baseline = float(np.median(ranks)) if ranks else .5
            targets[key] = min(1., max(0., baseline + direction * change))
    for label in spec.get("extreme", []):
        features = CONTEXTS[label][1] if label in CONTEXTS else MOODS[label]
        targets.update({key: float(value >= .5) for key, value in features.items()})
    if "Dancing" in spec.get("extreme", []) and "Party" not in spec.get("contexts", []):
        targets.pop("mood_party", None)
    return targets


def sequence(items, spec, start=None, end=None):
    if not items:
        return []
    contexts = spec.get("contexts", [])
    descending = any(c in contexts for c in ("Sleep", "Relax"))
    arc = descending or any(c in contexts for c in ("Party", "Workout")) or "fiestera" in spec["moods"]
    counts = Counter(t["group"] for t in items)
    result = []
    previous = start
    while items:
        target = len(result) / max(1, len(result) + len(items) - 1)
        if descending:
            target = 1 - target

        def cost(t):
            subsequent = len(items) - 1
            remaining = counts[t["group"]] - 1
            impossible = max(0, remaining - subsequent // 2)
            if subsequent:
                impossible += sum(max(0, n - (subsequent + 1) // 2)
                                  for g, n in counts.items() if g != t["group"])
            same = previous is not None and previous["group"] == t["group"]
            if len(items) == 1 and end:
                same += end["group"] == t["group"]
            energy = t["rank"].get("energy", .5)
            transition = .30 * abs(energy - previous["rank"].get("energy", .5)) if previous else 0
            if previous:
                bpm, prev_bpm = t["a"].get("bpm"), previous["a"].get("bpm")
                if bpm and prev_bpm and min(bpm, prev_bpm) > 0:
                    ratio = abs(math.log2(bpm / prev_bpm))
                    transition += .32 * min(ratio, abs(1 - ratio))
                if t["a"].get("key") and t["a"].get("key") == previous["a"].get("key"):
                    transition -= .025
            evidence = -t["confidence"] if spec["genres"] == ["Anime"] else 0
            return (evidence, same + impossible, transition + (.43 * abs(energy - target) if arc else 0)
                    - .10 * t["score"])

        current = min(items, key=cost)
        items.remove(current)
        counts[current["group"]] -= 1
        result.append(current)
        previous = current
    return result


def interpretation(spec):
    chips = []

    def add(key, label, value=None):
        chips.append({"key": key, "label": label, **({"value": value} if value is not None else {})})

    for genre in spec["genres"]:
        add("genres", genre, genre)
    for artist in spec["artists"]:
        add("artists", "Only {name}", artist)
    if spec.get("seed"):
        add("seed", "Similar to {name}", spec["seed"])
    if spec.get("years"):
        add("years", "{name}", "–".join(str(int(y)) for y in spec["years"]))
    elif spec.get("era"):
        add("era", spec["era"])
    for mood in spec["moods"]:
        add("moods", MOOD_LABELS.get(mood, mood), mood)
    for context in spec.get("contexts", []):
        add("contexts", context, context)
    for region in spec.get("regions", []):
        add("regions", region, region)
    for label, direction in spec.get("relative", {}).items():
        add("relative", label if direction > 0 else {"Darker": "Brighter", "Happier": "Less happy",
            "Faster": "Slower", "Calmer": "Less calm", "More upbeat": "Less upbeat"}[label], label)
    if spec["voice"] != "any":
        add("voice", "Instrumental" if spec["voice"] == "instrumental" else "With vocals")
    if spec["bpm"]:
        add("bpm", "{name} BPM", "–".join(str(int(x)) for x in sorted(set(spec["bpm"]))))
    if spec["energy"]:
        low, high = spec["energy"]
        add("energy", "Low energy" if high <= .5 else "High energy" if low >= .5 else "Medium energy")
    for field, terms in spec.get("exclude", {}).items():
        for value in terms:
            label = ("–".join(str(y) for y in value) if field == "years" else
                     MOOD_LABELS.get(value, value) if field == "moods" else value)
            chips.append({"key": "exclude", "field": field, "label": "Without {name}", "value": value,
                          "name": label})
    if spec.get("count"):
        add("count", "{name} songs", spec["count"])
    if spec.get("count") is None or spec.get("has_duration"):
        add("minutes", "{name} min", spec["minutes"])
    summary = " · ".join(c["label"].format(name=c.get("name") or c.get("value")) for c in chips)
    return {"chips": chips, "summary": summary}


def build(manual, is_blocked, llm=None):
    data = catalog()
    text = str(manual.get("text") or "").strip()
    planned = manual.get("intent")
    parsed = (planned if isinstance(planned, dict) else
              (llm(text, data) if llm and text else None) or (parse(text, data) if text else {}))
    overrides = {k: v for k, v in af._norm_spec(manual).items()
                 if k in manual and k != "text" and manual[k] is not None and v not in (None, [], "", "any")}
    if parsed is None and not overrides.keys() & {"genres", "artists", "moods", "bpm", "years", "energy", "voice"}:
        return {"paths": [], "remote": [], "spec": af._norm_spec(manual), "error": "phrase_not_understood"}
    raw = {**(parsed or {}), **overrides}
    spec = {**af._norm_spec(raw), **{k: raw[k] for k in ("seed", "era", "contexts",
                                                       "relative", "regions", "exclude", "extreme") if k in raw}}
    for field in ("artists", "seed"):
        if field in spec and not isinstance(spec[field], (list if field == "artists" else str)):
            spec.pop(field)
    spec["has_duration"] = raw.get("has_duration", "minutes" in raw and bool(raw["minutes"]))
    spec["artists"] = [data.catalog.get(_words(name), ("artists", name))[1]
                       if data.catalog.get(_words(name), ("artists", name))[0] == "artists"
                       else name for name in spec["artists"]]
    if spec.get("seed") and spec["seed"] in data.artists:
        spec["seed"] = data.catalog.get(spec["seed"], ("artists", spec["seed"]))[1]
    intent = interpretation(spec)
    result = dict(paths=[], remote=[], spec=spec, interpretation=intent, relaxed=[], details=[])
    artist_names = {_words(a) for a in spec["artists"]}
    seed = _words(spec.get("seed"))
    exclude = spec.get("exclude") or {}
    exclude_artists = {_words(a) for a in exclude.get("artists", [])}
    seeds = data.artists.get(seed) or data.titles.get(seed) or []
    seed_indices = [t["index"] for t in seeds if t["index"] is not None]
    similarities = None
    seed_genres, seed_regions, seed_year = {}, set(), None
    if seed:
        if not seed_indices:
            return result | {"relaxed": ["No audio analysis for the seed"]}
        reference_groups = {t["group"] for t in seeds}
        reference_tracks = [t for group in reference_groups for t in data.groups[group]] if seed in data.artists else seeds
        seed_genres, seed_regions, seed_year = scene_profile(reference_tracks, include_era=True)
        centroid = data.matrix[seed_indices].mean(axis=0)
        norm = np.linalg.norm(centroid)
        if norm > 0:
            similarities = np.einsum("ij,j->i", data.matrix, centroid / norm)
    family = spec["genres"]
    shortlist = []
    available = set()
    for t in data.tracks.values():
        matches = {g: genre_fit(t, g) for g in family}
        for g, confidence in matches.items():
            if confidence >= .54:
                available.add(g)
        if artist_names and not artist_names.intersection(t["names"]):
            continue
        if exclude_artists.intersection(t["names"]):
            continue
        if spec["years"] and (t["year"] is None or not spec["years"][0] <= t["year"] <= spec["years"][1]):
            continue
        if t["year"] and any(lo <= t["year"] <= hi for lo, hi in exclude.get("years", [])):
            continue
        if any(genre_fit(t, g) >= .54 for g in exclude.get("genres", [])):
            continue
        if any(t["rank"].get(key, .5) >= .72
               for mood in exclude.get("moods", []) for key in af.MOOD_KEYS.get(mood, [])):
            continue
        genre = max(matches.values(), default=1.)
        if genre < .54:
            continue
        voice = af._f(t["a"].get("voice"))
        if spec["voice"] == "instrumental" and (
            voice is None or voice > .16 or t["row"].get("lyrics") or re.search(r"(?:\b(?:feat|ft)\.\s*|\b(?:vocal version|with vocals)\b)",
                                                     af._nrm(t["row"].get("title")))):
            continue
        if spec["voice"] == "vocal" and (voice is None or voice < .65):
            continue
        if not t["a"] and not (artist_names or family or spec.get("regions")):
            if not spec["years"]:
                continue
        similarity = 0.
        if seed:
            if similarities is None or t["index"] is None:
                continue
            similarity = float(similarities[t["index"]])
            if similarity < .54:
                continue
        shortlist.append(t | {"confidence": genre, "similarity": similarity})
    missing = [g for g in family if g not in available]
    if missing:
        result["missing_genres"] = missing
    if is_blocked:
        shortlist = [t for t in shortlist if not af._blocked(t["row"], is_blocked)]
    era = range_for(spec["era"], family, shortlist) if spec.get("era") else None
    if era and not spec["years"]:
        for c in intent["chips"]:
            if c["key"] == "era":
                c["range"] = era
        intent["summary"] += f" · {era[0]}–{era[1]}" if era[1] != 9999 else f" · ≥{era[0]}"
    excluded_eras = [range_for(e, family, shortlist) for e in exclude.get("era", [])]
    targets = targets_for(spec, seeds or shortlist)
    contexts = set(spec.get("contexts", []))
    heavy = "Heavy" in contexts
    sing_along = "Sing-along" in contexts
    familiar = sing_along or "Familiar" in contexts
    dance_extreme = "Dancing" in spec.get("extreme", [])
    ballad = "Ballad" in family
    spanish_rap = "Hip hop" in family and "Spanish" in spec.get("regions", [])
    darkness_direction = spec.get("relative", {}).get("Darker", 0)
    regions = set(spec.get("regions", []))
    bpm = spec["bpm"]
    variation = manual.get("variation")
    rng = random.Random(str(variation)[:80]) if variation is not None else None
    replace = manual.get("_replace_index")
    existing = manual.get("_existing_paths", [])
    replaced = data.tracks.get(existing[replace]) if replace is not None else None
    retained = [data.tracks[p] for i, p in enumerate(existing) if i != replace and p in data.tracks]
    avoided = set(existing)
    if replaced and replaced["title"][0]:
        avoided.update(t["row"]["path"] for t in data.titles[replaced["title"][0]]
                       if t["title"] == replaced["title"])
    scored = []
    nearby = {}
    for t in shortlist:
        year = t["year"]
        if year and any(lo <= year <= hi for lo, hi in excluded_eras):
            continue
        if t["row"]["path"] in avoided:
            continue
        rank = t["rank"]
        if not t["a"] and not any([artist_names, family, regions & t["region"], spec["years"]]):
            continue
        if heavy and (min(rank.get("energy", 0), rank.get("mood_aggr", 0)) < .62 or
                      not (t["heavy"] or (t["rap"] and t["rap_style"]))):
            continue
        if any(all(abs(rank.get(key, .5) - target) <= .25 for key, target in CONTEXTS[label][1].items())
               for label in exclude.get("contexts", [])):
            continue
        if ballad and (rank.get("energy", .5) > .72 or rank.get("dance", .5) > .72 or rank.get("mood_aggr", .5) > .62
                       or rank.get("voice", 0) < .55):
            continue
        if sing_along and rank.get("voice", 0) < .65:
            continue
        if dance_extreme and rank.get("dance", 0) < data.dance_cutoff:
            continue
        fit = (sum(1 - abs(rank.get(key, .5) - wanted) if key in rank else .4
                   for key, wanted in targets.items()) / len(targets)) if targets else .75
        if familiar:
            fit = .58 * fit + .20 * rank.get("approach", .4) + .10 * rank.get("engage", .4) + .12 * t["familiarity"]
        if dance_extreme:
            fit = .25 * fit + .75 * rank["dance"]
        if not family and not seed and ({"triste", "sad"}.intersection(spec["moods"]) or
                                        "Heartbreak" in spec.get("contexts", [])):
            fit = .56 * fit + .44 * rank.get("mood_sad", .1)
            if "Soundtrack" in t["tag_genres"]:
                fit -= .18
        era_match = not era or (year is not None and era[0] <= year <= era[1])
        region_match = not regions or bool(regions & t["region"])
        tempo = af._f(t["a"].get("bpm"))
        tempo_delta = min(abs(tempo - bpm[0]), abs(tempo - bpm[1])) if tempo and bpm else 0
        bpm_match = not bpm or (tempo is not None and bpm[0] <= tempo <= bpm[1])
        if bpm and not bpm_match and (tempo is None or tempo_delta > max(12, .12*bpm[0])):
            continue
        if "Heartbreak" in spec.get("contexts", []) and not family and not artist_names and not seed:
            if rank.get("mood_sad", 0) < .68 or rank.get("mood_party", 0) > .7:
                continue
            if rank.get("voice", .5) < .45:
                fit -= .15
        if era and spec["era"] == "Old school" and "Reggaeton" in family:
            if year is None or year > era[1] + 3:
                continue
        if "Latin" in regions and "Trap" in family:
            if genre_fit(t, "Latin Trap") < .54:
                continue
        if spanish_rap:
            if af._f(t["a"].get("voice"), 1.) < .45:
                continue
            region_match = region_match or ("English" not in t["region"] and
                                           ("Latin" in t["region"] or t["spanish_isrc"]))
            if not region_match:
                continue
        if regions & {"English", "Spanish"} and not region_match:
            conflicting = {"Korean", "Japanese", "Spanish", "English"} - regions
            if t["region"] & conflicting:
                continue
        if targets and not family and not artist_names and not seed and fit < .52:
            continue
        if regions and not (family or artist_names or seed) and not region_match:
            continue
        scene, scene_tier = 0., 0
        if seed:
            if t["group"] not in nearby:
                nearby[t["group"]] = scene_profile(data.groups[t["group"]])
            artist_genres, artist_regions, _ = nearby[t["group"]]
            genre_match = max((weight * max(t["scene_genres"].get(g, 0), .84 * artist_genres.get(g, 0))
                               for g, weight in seed_genres.items()), default=0.)
            region_fit = bool(seed_regions & (t["region"] | artist_regions))
            specific_region = bool(seed_regions - {"English"})
            era_fit = max(0., 1 - abs(year - seed_year) / 26) if year and seed_year else .3
            scene = 1.35 * genre_match + .30 * era_fit + (.48 * region_fit if seed_regions else 0.)
            scene_tier = int(genre_match < .23) + int(specific_region and not region_fit)
        if darkness_direction:
            darkness = .48 * (1 - rank.get("mood_happy", .5)) + .40 * rank.get("mood_sad", .5) + .12 * rank.get("mood_aggr", .5)
            fit = .38 * fit + .62 * (darkness if darkness_direction > 0 else 1 - darkness)
        score = (.68 * t["confidence"] + fit * (1.45 if darkness_direction else .72 if targets else .2)
                 + (1.15 * t["similarity"] + scene if seed else 0) + .19 * bool(t["a"])
                 + (.14 * region_match if regions else 0))
        if rng:
            score += rng.uniform(-.095, .095)
        if seed and (seed in t["names"] or seed == t["title"][0]):
            score -= .13
        tier = max(0 if fit >= .67 or not targets else 1 if fit >= .54 else 2,
                   0 if bpm_match else 2, 0 if region_match else 2, 0 if era_match else 3)
        if seed:
            tier = 3 * scene_tier + int(fit < .45 if targets else False) + 3 * int(not bpm_match or not era_match or not region_match)
        if "Anime" in family:
            tier += 3 * int(t["confidence"] < .8) + 3 * int(t["confidence"] < .9)
        if "tranquila" in spec["moods"] and family:
            tier += int(fit < .74) + int(rank.get("energy", .5) > .78)
        scored.append(t | dict(score=score, fit=fit, tier=tier, era_match=era_match,
                               region_match=region_match, bpm_match=bpm_match))

    duration = spec["minutes"] * 60 if not spec.get("count") or spec["has_duration"] else None
    count = spec.get("count") or 200
    estimate = spec.get("count") or max(1, round((duration or 3600) / 225))
    artist_cap = max(2, math.ceil(estimate * .12))
    seed_cap = min(2, max(0, (estimate - 1) // 4))
    picked = []
    deferred = None

    def album_key(t):
        return t["group"], _words(t["row"].get("album"))

    def is_seed(t):
        return bool(seed and (seed in t["names"] or seed == t["title"][0]))

    songs = {t["title"] for t in retained}
    artists = Counter(t["group"] for t in retained)
    albums = Counter(album_key(t) for t in retained)
    total, seed_used = 0., sum(is_seed(t) for t in retained)
    neighbors = [data.tracks[p] for i, p in enumerate(existing)
                 if replace is not None and abs(replace-i) == 1 and p in data.tracks]
    if replaced:
        count, duration = 1, None

    def priority(t):
        transition = sum(abs(t["rank"].get("energy", .5) - n["rank"].get("energy", .5))
                         + .5 * abs(t["rank"].get("bpm", .5) - n["rank"].get("bpm", .5))
                         for n in neighbors)
        return t["tier"], -t["score"] + .22 * transition

    ordered = sorted(scored, key=priority)
    if seed_cap and not seed_used and not replaced:
        first_seed = next((i for i, t in enumerate(ordered) if is_seed(t)), None)
        if first_seed is not None and ordered[first_seed]["tier"] <= ordered[0]["tier"]:
            ordered.insert(0, ordered.pop(first_seed))
    for t in ordered:
        row = t["row"]
        album = album_key(t)
        seed_track = is_seed(t)
        if (any(n["group"] == t["group"] for n in neighbors) and not artist_names
            or (seed_track and seed_used >= seed_cap)
            or (not artist_names and artists[t["group"]] >= artist_cap)
            or (album[1] and albums[album] >= 2)
            or (t["title"][0] and t["title"] in songs)):
            continue
        length = af._f(row.get("duration"), 0) or 0
        if duration and total >= .85 * duration and total + length > duration + 170:
            if deferred is None:
                deferred = t
            continue
        picked.append(t)
        seed_used += seed_track
        artists[t["group"]] += 1
        albums[album] += 1
        songs.add(t["title"])
        total += length
        if len(picked) >= count or (duration and total >= duration):
            break

    if deferred and duration and total < duration and len(picked) < count:
        row = deferred["row"]
        album = album_key(deferred)
        if (deferred["title"] not in songs and
                (artist_names or artists[deferred["group"]] < artist_cap) and
                (not album[1] or albums[album] < 2) and
                (not is_seed(deferred) or seed_used < seed_cap)):
            picked.append(deferred)
            total += af._f(row.get("duration"), 0) or 0

    relaxed = result["relaxed"]
    if any(t["tier"] and targets and t["fit"] < .67 for t in picked):
        relaxed.append("Broader mood or activity match")
    if any(not t["bpm_match"] for t in picked):
        relaxed.append("Wider tempo range")
    if any(not t["region_match"] for t in picked):
        relaxed.append("Broader language or region match")
    if any(not t["era_match"] for t in picked):
        relaxed.append("Broader release era")
    if (duration and total < duration and len(picked) < count) or (not duration and len(picked) < count):
        relaxed.append("The library has fewer matching songs than requested")
    if not picked:
        return result
    for t in sequence(picked, spec):
        track = {"path": t["row"]["path"], "score": round(t["score"], 3), "styles": t["styles"],
                 "original_year": t["year"], "why": []}
        if family == ["Anime"] and t["confidence"] < .9:
            track["why"].append("Related Japanese music or soundtrack")
        elif family:
            track["why"].append("Matches the requested genre")
        if seed:
            track["why"].append("Similar sound to the seed")
        if spec["voice"] == "instrumental":
            track["why"].append("Instrumental")
        if targets and t["fit"] >= .62:
            track["why"].append("Matches the requested mood or activity")
        if not track["why"]:
            track["why"].append("Matches the requested filters")
        if "voice" in t["a"] and t["a"]["voice"] is not None:
            track["instrumental"] = round(1 - t["a"]["voice"], 3)
        if targets and t["a"]:
            track["mood_fit"] = round(max(0., t["fit"]), 3)
        result["paths"].append(track["path"])
        result["details"].append(track)
    return result


def validate_intent(raw):
    lists = {"genres", "artists", "moods", "contexts", "regions", "extreme"}
    ranges = {"bpm": (0, 9999), "years": (0, 9999), "energy": (0, 1)}
    limits = {"count": 200, "minutes": 600}
    allowed = lists | ranges.keys() | limits.keys() | {
        "seed", "era", "relative", "exclude", "voice", "new_ratio", "strict", "has_duration", "text"}
    if not isinstance(raw, dict) or raw.keys() - allowed:
        raise ValueError("Invalid playlist intent")

    def strings(value, choices=None):
        return (isinstance(value, list) and len(value) <= 20 and
                all(isinstance(v, str) and 0 < len(v) <= 200 and
                    (choices is None or v in choices) for v in value))

    def numeric_range(value, low, high):
        return (isinstance(value, list) and len(value) == 2 and
                all(type(n) in (int, float) and low <= n <= high for n in value))

    for key, value in raw.items():
        if key in lists:
            choices = {"contexts": CONTEXTS, "regions": REGIONS, "extreme": CONTEXTS.keys() | MOODS.keys(), "moods": MOODS.keys() | MOOD_ALIAS.keys()}
            valid = strings(value, choices.get(key))
        elif key in ranges:
            valid = value is None or numeric_range(value, *ranges[key])
        elif key in limits:
            valid = type(value) is int and 1 <= value <= limits[key]
        elif key == "relative":
            valid = (isinstance(value, dict) and value.keys() <= RELATIVES.keys() and
                     all(type(v) is int and v in (-1, 1) for v in value.values()))
        elif key == "exclude":
            valid = (isinstance(value, dict) and value.keys() <= {"artists", "genres", "moods", "era", "years", "contexts"}
                     and all((isinstance(v, list) and len(v) <= 20 and all(numeric_range(r, 0, 9999) for r in v))
                             if k == "years" else strings(v, {"era": {"Recent", "Old school"},
                             "contexts": CONTEXTS, "moods": MOODS.keys() | MOOD_ALIAS.keys()}.get(k))
                             for k, v in value.items()))
        elif key == "era":
            valid = value in ("Old school", "Recent")
        elif key == "voice":
            valid = value in ("any", "instrumental", "vocal")
        elif key in {"seed", "text"}:
            valid = isinstance(value, str) and len(value) <= 200
        elif key == "has_duration":
            valid = type(value) is bool
        else:
            valid = type(value) in (float, int) and 0 <= value <= 1
        if not valid:
            raise ValueError("Invalid playlist intent")
    return dict(raw)
