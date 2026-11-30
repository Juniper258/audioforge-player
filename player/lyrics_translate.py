import html
import re

CHUNK_LINES = 30
KEEP_TAG = "x"
_TAGS = re.compile(r"^((?:\[[^\]]*\])*)(.*)$")
_CAPS = re.compile(r"(?<![\w'])[A-Z][A-Z0-9]*(?:['&.-]?[A-Z0-9])+(?![\w'])")
_ARTIST_SPLIT = re.compile(r"\s*(?:,|&|;|\bfeat\.?|\bft\.?)\s*", re.I)
_KEPT = re.compile(rf"</?{KEEP_TAG}>")
_FEMALE_ARTISTS = {
    "k/da", "kda", "aespa", "twice", "blackpink", "le sserafim", "newjeans",
    "madison beer", "jaira burns", "i-dle", "(g)i-dle",
}
FEMININE_HINT = (
    "Use feminine agreement in Spanish when the singer refers to herself or to her group "
    "in the first person, including articles, nouns and adjectives. "
    "Preserve the gender of other people in the lyrics."
)
IDIOMS = {
    "es": [
        (re.compile(r"\bgo(?:es|ing)?\s+(?:another|one more)\s+round\b", re.I),
         "'go another round' means facing a rival again in another bout, as in boxing: translate it as "
         "'pelear otro asalto', never 'dar otra vuelta', and translate 'round' as 'asalto' in lines that echo it."),
    ],
}


def majority_gender(genders):
    known = [g for g in genders if g in ("female", "male")]
    for gender in ("female", "male"):
        if known.count(gender) * 2 > len(known):
            return gender
    return None


def track_gender(row, lookup, split_artists=_ARTIST_SPLIT.split):
    if not row:
        return None
    credit = row.get("artist") or row.get("albumartist") or ""
    names = {}
    for part in re.split(r"\s+\b(?:feat|ft)\.?\s+", credit, flags=re.I):
        for name in split_artists(part):
            if name := name.strip():
                names.setdefault(name.casefold(), name)
    return majority_gender([
        "female" if key in _FEMALE_ARTISTS else lookup(name)
        for key, name in names.items()
    ])


def idiom_hints(text, lang):
    return [hint for rx, hint in IDIOMS.get(lang, ()) if rx.search(text)][:10]


def _name_like(title):
    words = title.split()
    return title.isupper() or (len(words) > 1 and all(w[0].isupper() or not w[0].isalpha() for w in words))


def track_names(row):
    if not row:
        return ()
    names = _ARTIST_SPLIT.split(row.get("artist") or "") + _ARTIST_SPLIT.split(row.get("albumartist") or "")
    names += [t for t in (re.sub(r"\s*[(\[].*", "", row.get("title") or ""), row.get("album") or "") if _name_like(t)]
    return tuple(sorted(dict.fromkeys(n.strip() for n in names if len(n.strip()) > 1), key=len, reverse=True))


def protect(line, names):
    spans = []
    for name in names:
        spans += [m.span() for m in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", line)]
    if re.search(r"[a-z]", line):
        caps = list(_CAPS.finditer(line))
        for i, m in enumerate(caps):
            near = [c for c in caps[max(i - 1, 0):i + 2] if c is not m]
            if not any(line[min(c.end(), m.end()):max(c.start(), m.start())].isspace() for c in near):
                spans.append(m.span())
    out, pos = [], 0
    for start, end in sorted(spans, key=lambda s: (s[0], -s[1])):
        if start >= pos:
            out += [html.escape(line[pos:start]), f"<{KEEP_TAG}>{html.escape(line[start:end])}</{KEEP_TAG}>"]
            pos = end
    return "".join(out) + html.escape(line[pos:])


def unprotect(line):
    return html.unescape(_KEPT.sub("", line))


def translate_lines(text, translate, names=()):
    parts = [(m.group(1), m.group(2)) for m in (_TAGS.match(line) for line in text.split("\n"))]
    idx = [i for i, (_, body) in enumerate(parts) if body.strip()]
    bodies = [parts[i][1].strip() for i in idx]
    uniq = list(dict.fromkeys(bodies))
    context = "\n".join(bodies)
    done = {}
    for start in range(0, len(uniq), CHUNK_LINES):
        chunk = uniq[start:start + CHUNK_LINES]
        sent = [protect(b, names) for b in chunk]
        got = translate(sent, context)
        if len(got) != len(chunk):
            got = [translate([s], context)[0] for s in sent]
        done.update(zip(chunk, map(unprotect, got)))
    for i, body in zip(idx, bodies):
        parts[i] = (parts[i][0], done[body])
    return "\n".join(tags + body for tags, body in parts)
