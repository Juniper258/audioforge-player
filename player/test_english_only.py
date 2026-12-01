import pathlib, re
ROOT = pathlib.Path(__file__).resolve().parent.parent
FILES = [p for p in [*(ROOT / "player").glob("*.py"), *(ROOT / "player" / "web").glob("*.html"), ROOT / "player-app", *(ROOT / "scripts").glob("*")]
         if p.name not in ("i18n_es.py",) and not p.name.startswith("test_") and p.is_file()]
WORDS = r"""cargar cargando reproducir reproduciendo lista listas cancion canci[oó]n canciones borrar borrado borraste guardar pausa pausar
siguiente archivo archivos carpeta ajustes desconectar bloqueado desbloqueado seleccionada seleccionadas versiones promesa visualizador apagado
arranca responde mando sistema portada oscuro claro oscura rosa azul verde naranja rojo cian dorado falta puestas sobra mitad doble tonalidad
misma suena parecida enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre nueva todo energ[ií]a""".split()
RX = re.compile(r"\b(?:" + "|".join(WORDS) + r")\b|[áéíóúñ¿¡Ñ]", re.I)
ALLOW = [
    r"ST_EN\b|\"la borraste\"|\"ya estaba\"|\"en cola\"|\"listo|DL_BUSY|DL_FAILED|DL_OK|\"rechazada\"|\"cancelada\"|n\(\"|SHOWN",
    r"LYRICS_DIR|\"Letras\"|rglob\(\"Letras\"\)|Letras/",
    r"remaster\(\?:ed\|izado\)",
    r"\"(agresiv|agresivo|alegre|triste|tranquila|relajada|calmada|fiestera|melanc|oscura|ca[ñn]era)",
    r"canci[oó]n mel[oó]dica|rock en espa[ñn]ol|pok\[e",
    r"exactly these values|Aa Bb Cc|value=\"es\"|Espa[ñn]ol",
]
ALLOW_RX = re.compile("|".join(ALLOW), re.I)

PHRASE_VOCABULARY = re.compile(r'^\s*(?:"a al algo |count = take\(r"[^"]+\|canciones\|cancion\||\(\[[0-9., ]+\], r"[^"]*\benergia\b)')

ASSISTANT_INPUT_PATTERNS = re.compile(
    r're.sub\(r".*(?:versión|la cancion|canciones\|tracks)|'
    r'^\s*"(?:Familiar|Energetic)": \(r"[^"]+",|'
    r'^\s*lead = re.match\(r"[^"]*canciones\|temas\|songs\|tracks[^"]*"')
EVALUATION_INPUT = re.compile(r'^\s*\("[^"]+", "[^"]*", (?:None|\(\d+, \d+\))\),$')

def test_no_spanish_outside_i18n():
    bad = []
    for p in FILES:
        for n, line in enumerate(p.read_text(errors="ignore").splitlines(), 1):
            if RX.search(line) and not ALLOW_RX.search(line):
                if p.name == "analysis.py" and PHRASE_VOCABULARY.search(line):
                    continue
                if p.name == "playlist_assistant.py" and ASSISTANT_INPUT_PATTERNS.search(line):
                    continue
                if p.name == "eval-playlist.py" and EVALUATION_INPUT.match(line):
                    continue
                bad.append(f"{p.name}:{n}: {line.strip()[:110]}")
    assert not bad, "\n".join(bad)
