#!/usr/bin/env python3
import argparse
from bisect import bisect_left, bisect_right
from collections import Counter
import json
from pathlib import Path
import re
import sqlite3
import time
import unicodedata
from urllib.request import Request, urlopen


CASES = (
    ("reggaeton viejo para la fiesta", "reggaeton", (1900, 2012)),
    ("musica triste para llorar", "", None),
    ("algo tipo {artist} pero mas oscuro", "", None),
    ("rock en español de los 90", "rock", (1990, 1999)),
    ("kpop para entrenar", "k pop|kpop|korean", None),
    ("canciones chill para estudiar sin letra", "", None),
    ("old school salsa", "salsa", None),
    ("8 canciones de bachata para bailar", "bachata", None),
    ("cumbia para cocinar", "cumbia", None),
    ("vallenato clásico", "vallenato", None),
    ("trap latino reciente", "trap", None),
    ("corridos nuevos", "corridos", None),
    ("metal agresivo", "metal", None),
    ("indie rock from 2005 to 2012", "indie rock", (2005, 2012)),
    ("lo-fi for studying", "lo fi", None),
    ("house 120-130 bpm", "house", None),
    ("techno 30 minutes", "techno", None),
    ("r&b para la noche", "r b|rhythm blues", None),
    ("90s hip hop except trap", "hip hop|rap", (1990, 1999)),
    ("música clásica instrumental para dormir", "classical|clasica", None),
    ("video game soundtrack epic", "soundtrack|video game", None),
    ("j-rock para manejar", "j rock|jrock", None),
    ("jpop alegre", "j pop|jpop", None),
    ("pop en inglés de los 2000", "pop", (2000, 2009)),
    ("12 happy songs", "", None),
    ("música para la mañana y café", "", None),
    ("romántica para enamorados", "", None),
    ("sad music, no soundtrack", "", None),
    ("música en español para carretera", "", None),
    ("solo {artist}", "", None),
    ("like {artist} but faster", "", None),
    ("pop except {artist}", "pop", None),
    ("reggaetón sin trap", "reggaeton", None),
    ("perreo 45 minutos", "reggaeton", None),
    ("relaxing ambient without vocals", "ambient", None),
    ("rock en español antes de 2000", "rock", (1, 1999)),
    ("música japonesa para entrenar", "", None),
    ("electronic music after 2015", "electronic|electronica", (2016, 9999)),
    ("funk 10 tracks", "funk", None),
    ("jazz tranquilo para cocinar", "jazz", None),
    ("algo como soda stereo", "rock", None),
    ("pop coreano tranquilo", "k pop|kpop", None),
    ("algo tipo the weeknd pero mas oscuro", "", None),
    ("canciones de anime", "", None),
    ("musica para concentrarme programando", "", None),
    ("rock de los 70", "rock", (1970, 1979)),
    ("canciones para el despecho", "", None),
    ("fiesta en la casa", "", None),
    ("rock argentino de los 80", "rock", (1980, 1989)),
    ("pop latino para bailar", "pop", None),
    ("rock japonés para correr", "rock", None),
    ("pop japonés melancólico", "j pop|jpop", None),
    ("música coreana para la noche", "k pop|kpop", None),
    ("korean pop for working out", "k pop|kpop", None),
    ("6 canciones de anime para manejar", "", None),
    ("jazz tranquilo para leer", "jazz", None),
    ("instrumental para trabajar 30 minutos", "", None),
    ("electrónica suave para estudiar", "electronic|electronica", None),
    ("10 temas de soul romántico", "soul", None),
    ("como {artist} pero menos oscuro", "", None),
    ("8 happy punk tracks", "punk", None),
    ("ambient para dormir sin voz", "ambient", None),
    ("latin trap for running", "trap", None),
    ("algo parecido a radwimps", "rock", None),
    ("sin kpop, algo movido en español", "", None),
    ("musica triste en español", "", None),
    ("musica para una cena romantica", "", None),
    ("musica de videojuegos tranquila", "", None),
    ("musica para el gym bien pesada", "", None),
    ("canciones para cantar en el carro con amigos", "", None),
    ("lo mas bailable que tenga", "", None),
    ("20 canciones de queen y parecidos", "rock", None),
    ("rap en español", "rap|hip hop", None),
    ("algo para levantarme el ánimo", "", None),
    ("música para limpiar la casa", "", None),
    ("canciones que todo el mundo conoce", "", None),
    ("algo relajante pero no aburrido", "", None),
    ("heavy metal de los 80", "metal", (1980, 1989)),
    ("baladas en inglés", "ballad|balada", None),
    ("something mellow for reading", "", None),
    ("canciones coreables para un viaje por carretera", "", None),
    ("something really energetic for running", "", None),
    ("algo muy suave para la mañana", "", None),
)


def words(value):
    value = unicodedata.normalize("NFKD", value or "")
    return " ".join(re.findall(r"[^\W_]+", "".join(c for c in value.casefold()
                    if not unicodedata.combining(c))))


def read_features(library, analysis):
    with sqlite3.connect(Path(library).resolve().as_uri() + "?mode=ro", uri=True) as db:
        db.execute("ATTACH DATABASE ? AS audio", (Path(analysis).resolve().as_uri() + "?mode=ro",))
        return {track_id: (voice, sad, bpm, [s["style"] for s in json.loads(styles or "[]")],
                           dance, energy, aggression, approach, engagement)
                for track_id, voice, sad, bpm, styles, dance, energy, aggression, approach, engagement in db.execute(
                    "SELECT l.id, a.voice, a.mood_sad, a.bpm, a.styles, a.dance, a.energy, a.mood_aggr, "
                    "a.approach, a.engage FROM tracks l "
                    "JOIN audio.tracks a ON a.path = l.path WHERE a.ok = 1")}


def report(url, phrase, genre, years, artist, features, distributions):
    request = Request(url.rstrip("/") + "/api/playlist/build",
                      json.dumps({"text": phrase}).encode(), {"Content-Type": "application/json"})
    started = time.monotonic()
    with urlopen(request, timeout=20) as response:
        result = json.load(response)
    elapsed = time.monotonic() - started
    items = result.get("items", [])
    audio = [features.get(t["id"]) for t in items]
    for track, values in zip(items, audio):
        if values and "styles" not in track:
            track["styles"] = values[3]
    artists = Counter(t.get("artist") or "" for t in items)
    duration = sum(t.get("duration") or 0 for t in items)
    duplicates = len(items) - len({(words(t.get("artist")), words(re.split(
        r"\s*[([]|\s+-\s+(?:.*remaster|live|remix|movie ver)", t.get("title") or "", maxsplit=1, flags=re.I)[0]))
        for t in items})
    metrics = {"duplicates": duplicates}
    spec = result.get("spec") or {}
    seed = spec.get("seed") or (artist if artist in phrase else "")
    if seed:
        metrics["seed"] = f"{sum(n for a, n in artists.items() if words(seed) in words(a))}/{len(items)}"
    if genre:
        tags = sum(any(f" {tag} " in f" {words(t.get('genre'))} " for tag in genre.split("|"))
                   for t in items)
        metrics["genre tags"] = f"{tags}/{len(items)}"
        matches = sum(any(f" {tag} " in f" {words(' '.join([t.get('genre') or '', *t.get('styles', [])]))} "
                          for tag in genre.split("|")) for t in items)
        metrics["genre evidence"] = f"{matches}/{len(items)}"
    if years:
        values = [str(t.get("original_year") or t.get("year") or "")[:4] for t in items]
        metrics["era"] = f"{sum(y.isdigit() and years[0] <= int(y) <= years[1] for y in values)}/{len(items)}"
    if re.search(r"sin (?:letra|voz)|without vocals|instrumental", phrase, re.I):
        if features:
            metrics["voice ≤ .16"] = f"{sum(a is not None and a[0] is not None and a[0] <= .16 for a in audio)}/{len(items)}"
        else:
            measured = [t["instrumental"] for t in items if t.get("instrumental") is not None]
            if measured:
                metrics["voice ≤ .16"] = f"{sum(v >= .84 for v in measured)}/{len(items)}"
    def percentile(index, value):
        ordered = distributions[index]
        if value is None or not ordered:
            return 0.
        return (bisect_left(ordered, value) + bisect_right(ordered, value)) / (2 * len(ordered))

    def record(label, thresholds):
        if features:
            matches = sum(a is not None and all(percentile(i, a[i]) >= limit for i, limit in thresholds)
                          for a in audio)
            metrics[label] = f"{matches}/{len(items)}"

    if re.search(r"\b(?:tristes?|sad|llorar)\b", phrase, re.I):
        record("top sadness quintile", [(1, .8)])
    if "Heavy" in spec.get("contexts", []):
        record("energy and aggression ≥ p62", [(5, .62), (6, .62)])
    if "Dancing" in spec.get("extreme", []):
        record("top danceability decile", [(4, .9)])
    if "Sing-along" in spec.get("contexts", []):
        record("voice ≥ p65", [(0, .65)])
        record("approachability and engagement ≥ p65", [(7, .65), (8, .65)])
    if features and (tempo := re.search(r"(\d{2,3})-(\d{2,3}) bpm", phrase)):
        low, high = map(int, tempo.groups())
        metrics["tempo in range"] = f"{sum(a is not None and a[2] is not None and low <= a[2] <= high for a in audio)}/{len(items)}"
    mood = [t["mood_fit"] for t in items if t.get("mood_fit") is not None]
    if mood:
        metrics["mood fit ≥ .8"] = f"{sum(v >= .8 for v in mood)}/{len(items)}"
    print(f"{phrase} | {len(items)} tracks | {duration / 60:.1f} min | {len(artists)} artists | "
          f"{elapsed:.3f}s | {metrics}", flush=True)
    print(" ", (result.get("interpretation") or {}).get("summary", ""),
          result.get("relaxed", []), result.get("message", result.get("error", "")))
    for notice in result.get("notices", []):
        print(" ", notice["text"])
    print(" ", artists.most_common(5))
    for item in items:
        print(f"    {item.get('artist')} — {item.get('title')} [{item.get('year')}; "
              f"{item.get('genre')}; {', '.join(item.get('styles', []))}]")
    print(flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("phrases", nargs="*")
    parser.add_argument("--artist", default="Example Artist", help="Artist in the library for seed cases")
    parser.add_argument("--feature-snapshot", nargs=2, metavar=("LIBRARY_DB", "ANALYSIS_DB"),
                        help="Read-only snapshot for comparable feature metrics on older versions")
    args = parser.parse_args()
    features = read_features(*args.feature_snapshot) if args.feature_snapshot else {}
    distributions = {i: sorted(v[i] for v in features.values() if v[i] is not None)
                     for i in (0, 1, 4, 5, 6, 7, 8)}
    for phrase, genre, years in ([(p, "", None) for p in args.phrases] or CASES):
        phrase = phrase.format(artist=args.artist)
        try:
            report(args.url, phrase, genre, years, args.artist, features, distributions)
        except (OSError, ValueError) as error:
            print(f"{phrase} | {error}", flush=True)


if __name__ == "__main__":
    main()
