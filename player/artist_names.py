import re


def _nrm(s):
    import unicodedata
    s = "".join(c for c in unicodedata.normalize("NFKD", s or "") if not unicodedata.combining(c))
    return " ".join(s.casefold().replace("$", "s").split())


COMMA_ARTISTS = ["Tyler, The Creator", "Earth, Wind & Fire", "Black Country, New Road", "Crosby, Stills, Nash & Young",
                 "Crosby, Stills & Nash", "Emerson, Lake & Palmer", "Peter, Paul and Mary", "Blood, Sweat & Tears"]


_COMMA_RE = re.compile("|".join(map(re.escape, COMMA_ARTISTS)), re.I)


def split_artists(s):
    keep = []
    s = _COMMA_RE.sub(lambda m: f"\0{keep.append(m.group(0)) or len(keep) - 1}\0", s or "")
    out = []
    for x in re.split(r",\s*|;\s*|\s+&\s+", s):
        x = re.sub(r"\0(\d+)\0", lambda m: keep[int(m.group(1))], x).strip()
        if re.fullmatch(r"(?i)(jr|sr)\.?", x) and out:
            out[-1] += ", " + x
        elif x:
            out.append(x)
    return out


def _parts(text):
    return [text] + [a for a in re.split(r"\s*(?:,|;|&|/|\bfeat\.?|\bft\.?|\bx\b|\bwith\b)\s*", text or "", flags=re.I) if a.strip()]


def artist_names(s: str) -> list:
    """"supercell, 初音ミク" → ["supercell", "初音ミク"] (like the PC player's sidebar)."""
    keep = []
    def hide(m):
        keep.append(m.group(0))
        return f"\0{len(keep) - 1}\0"
    parts = re.split(r",\s*|;\s*", _COMMA_RE.sub(hide, s or ""))
    return [x for x in (re.sub(r"\0(\d+)\0", lambda m: keep[int(m.group(1))], p).strip() for p in parts) if x]
