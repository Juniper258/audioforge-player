from collections import Counter

import numpy as np
import pytest

import analysis


@pytest.fixture
def music(monkeypatch):
    rows, features = [], {}

    def add(artist, genre, year, vector, *, count=5, voice=.96, sad=.02, energy=.75, label=None):
        for i in range(count):
            path = str(len(rows))
            rows.append(dict(path=path, artist=artist, albumartist=artist, genre=genre,
                             year=str(year), title=f"{artist} Song {i}", album=f"Record {i // 2}",
                             duration=240))
            features[path] = dict(ok=1, voice=voice, mood_sad=sad, energy=energy,
                                  mood_happy=1-sad, mood_party=energy, mood_relax=1-energy,
                                  bpm=75+60*energy, emb=np.array(vector, dtype=np.float32).tobytes(),
                                  styles=[dict(style=label)] if label else [])
    for i in range(8):
        add(f"Solar Ensemble {i}", "Reggaeton" if i != 7 else "", 2008, [1, 0, 0],
            label="Latin---Reggaeton")
    add("New Orbit", "Reggaeton", 2024, [1, 0, 0])
    add("Quartz Palace", "K-Pop", 2020, [0, 1, 0])
    add("Ivory Harbor", "J-Pop", 2021, [0, 1, 0])
    add("Velvet Meridian", "Synth-pop", 2016, [0, 0, 1], sad=.25)
    for i in range(9):
        add(f"Glass Beacon {i}", "Synth-pop", 2018, [.05, 0, 1], sad=.85, energy=.3)
        add(f"Quiet Comet {i}", "Ambient", 2010, [0, 1, 0], sad=.3, energy=.07, voice=.01)
    for i in range(6):
        add(f"Prisma Azul {i}", "Rock latino", 1995, [.1, 1, 1])
    rows[-1].update(year="2018", title=rows[-1]["title"] + " (2018 Remaster)")
    rows.append(dict(rows[0], path="duplicate", title=rows[0]["title"] + " - Remix"))
    features["duplicate"] = features["0"]
    monkeypatch.setattr(analysis, "_library_rows", lambda: rows)
    monkeypatch.setattr(analysis, "_analysis_map", lambda: features)
    return {r["path"]: r for r in rows}, features


def build(phrase, music):
    result = analysis.build_playlist({"text": phrase})
    assert not result.get("error"), result
    return result, [music[0][path] for path in result["paths"]]


def test_old_reggaeton_has_era_diversity_and_length(music):
    result, rows = build("reggaetón viejo para la fiesta", music)
    assert sum(r["duration"] for r in rows) >= 3600
    assert all(r["artist"].startswith("Solar Ensemble") for r in rows)
    assert len({r["artist"] for r in rows}) >= 6
    assert max(Counter((r["artist"], r["album"]) for r in rows).values()) <= 2
    assert all(a["artist"] != b["artist"] for a, b in zip(rows, rows[1:]))
    assert len({(r["artist"], r["title"].split(" - Remix")[0]) for r in rows}) == len(rows)
    assert result["interpretation"]["summary"]


@pytest.mark.parametrize(("phrase", "prefix"), [
    ("música triste para llorar", "Glass Beacon"),
    ("canciones chill para estudiar sin letra", "Quiet Comet"),
    ("kpop para entrenar", "Quartz Palace"),
    ("rock en español de los 90", "Prisma Azul"),
    ("solo Velvet Meridian", "Velvet Meridian"),
])
def test_phrase_precision(music, phrase, prefix):
    _, rows = build(phrase, music)
    assert rows and all(r["artist"].startswith(prefix) for r in rows)


def test_seed_is_a_minority_and_relative_target_changes(music):
    result, rows = build("algo tipo Velvet Meridian pero más oscuro", music)
    assert sum(r["duration"] for r in rows) >= 3600
    assert sum(r["artist"] == "Velvet Meridian" for r in rows) <= 2
    assert sum(music[1][r["path"]]["mood_sad"] for r in rows) / len(rows) > .65
    assert not result["remote"]


def test_editable_intent_and_replacement(music):
    from playlist_assistant import validate_intent

    result, rows = build("10 canciones de reggaetón viejo", music)
    intent = validate_intent(result["spec"])
    original = result["paths"]
    replacement = analysis.build_playlist({"intent": intent, "_existing_paths": original, "_replace_index": 2})
    assert len(replacement["paths"]) == 1
    assert replacement["paths"][0] not in original
    new = music[0][replacement["paths"][0]]
    assert new["artist"] not in {rows[1]["artist"], rows[3]["artist"]}
    assert new["artist"].startswith("Solar Ensemble")
    assert analysis.build_playlist({"intent": intent, "variation": 513})["paths"] != original
    intent.pop("era")
    assert not any(c["key"] == "era" for c in analysis.build_playlist({"intent": intent})["interpretation"]["chips"])


@pytest.mark.parametrize("malformed", [{"contexts": ["unknown"]}, {"years": [1, "2000"]},
                                       {"exclude": {"years": [2000]}}, {"relative": {"Faster": True}}])
def test_invalid_structured_intent(malformed):
    from playlist_assistant import validate_intent

    with pytest.raises(ValueError):
        validate_intent(malformed)


def test_subgenre_predictions_cannot_override_conflicting_tags(music):
    rows, features = music
    outsider = next(r for r in rows.values() if r["artist"] == "Ivory Harbor")
    features[outsider["path"]]["styles"] = [{"style": "Latin---Reggaeton", "p": .7}]
    _, selected = build("200 canciones de reggaeton", music)
    assert outsider not in selected


def test_excluded_mood_is_not_an_activity_request(music):
    from playlist_assistant import parse, Catalog

    rows, features = music
    parsed = parse("pop no party", Catalog(rows.values(), features))
    assert parsed["exclude"] == {"moods": ["fiestera"]}
    assert "contexts" not in parsed


@pytest.fixture
def fake_model():
    import json
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    sent, answer = [], {"genres": ["K-pop"], "count": 2}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            sent.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            body = json.dumps({"choices": [{"message": {"content": json.dumps(answer)}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield {"playlist_llm_enabled": True, "playlist_llm_model": "test-model",
                   "playlist_llm_url": f"http://127.0.0.1:{server.server_port}"}, sent, answer
        finally:
            server.shutdown()
            thread.join()


def test_optional_local_parser(music, fake_model):
    from playlist_phrase_model import parse_local

    settings, sent, answer = fake_model
    body = {"text": "2 canciones de reggaeton"}
    llm = lambda text, catalog: parse_local(text, catalog, settings)
    settings["playlist_llm_enabled"] = False
    assert analysis.build_playlist(body, llm=llm)["spec"]["genres"] == ["Reggaeton"]
    assert not sent
    settings["playlist_llm_enabled"] = True
    assert analysis.build_playlist(body, llm=llm)["spec"]["genres"] == ["K-pop"]
    assert sent[0][0] == "/v1/chat/completions"
    assert sent[0][1]["messages"][-1] == {"role": "user", "content": body["text"]}
    answer["contexts"] = ["invented"]
    assert analysis.build_playlist(body, llm=llm)["spec"]["genres"] == ["Reggaeton"]
    settings["playlist_llm_url"] = "http://example.invalid/v1"
    assert analysis.build_playlist(body, llm=llm)["spec"]["genres"] == ["Reggaeton"]
    assert len(sent) == 2


def test_vocal_metadata_vetoes_audio_instrumental_label(music):
    rows, _ = music
    candidates = [r for r in rows.values() if r["artist"].startswith("Quiet Comet")]
    for row in candidates[:-1]:
        row["lyrics"] = 1
    _, selected = build("canciones chill para estudiar sin letra", music)
    assert selected == candidates[-1:]


def test_song_seed_and_explicit_exclusions(music):
    rows, _ = music
    seed = next(t for t in rows.values() if t["artist"] == "Velvet Meridian")
    result, selected = build(f"like {seed['title']} but darker except Glass Beacon 0", music)
    assert result["spec"]["seed"]
    assert len(selected) >= 15
    assert not any(t["artist"] == "Glass Beacon 0" for t in selected)


def test_duration_only_and_combined_count(music):
    _, selected = build("2 minutes", music)
    assert len(selected) == 1
    _, selected = build("7 tracks in 20 minutes", music)
    assert len(selected) == 5


@pytest.mark.parametrize(("phrase", "family", "artist"), [
    ("pop coreano tranquilo", "K-pop", "Quartz Palace"),
    ("korean pop", "K-pop", "Quartz Palace"),
    ("música coreana", "K-pop", "Quartz Palace"),
    ("pop japonés", "J-pop", "Ivory Harbor"),
])
def test_qualified_family_is_a_constraint(music, phrase, family, artist):
    result, rows = build(phrase, music)
    assert result["spec"]["genres"] == [family]
    assert rows and all(r["artist"].startswith(artist) for r in rows)


@pytest.mark.parametrize("phrase", [
    "música para concentrarme programando", "concentración", "para trabajar",
    "estudiando", "para leer", "coding music", "algo como an unknown performer para estudiar",
])
def test_focus_word_forms(music, phrase):
    result, _ = build(phrase, music)
    assert "Study" in result["spec"]["contexts"]


def test_seed_scene_outranks_identical_embeddings_from_other_regions(music):
    rows, audio = music
    for path, row in rows.items():
        if row["artist"].startswith("Prisma Azul"):
            audio[path]["emb"] = np.array([.83, .55, 0], dtype=np.float32).tobytes()
        if row["artist"] == "Prisma Azul 0" or row["artist"].startswith("Glass Beacon"):
            audio[path]["emb"] = np.array([1, 0, 0], dtype=np.float32).tobytes()
        if row["artist"].startswith("Glass Beacon"):
            row["genre"] = "Alternative Rock, English Language"
    _, selected = build("8 canciones como Prisma Azul 0", music)
    assert len(selected) == 8
    assert all(row["artist"].startswith("Prisma Azul") for row in selected)


def test_brighter_moves_in_opposite_direction_to_darker(music):
    for row in music[0].values():
        if row["artist"] == "Quiet Comet 0":
            row["genre"] = "Synth-pop"
            music[1][row["path"]].update(emb=np.array([0, 0, 1], dtype=np.float32).tobytes(),
                                         mood_sad=.01, mood_happy=.99)
    dark, _ = build("1 song like Velvet Meridian but darker", music)
    bright, _ = build("1 song like Velvet Meridian but brighter", music)
    assert bright["spec"]["relative"] == {"Darker": -1}
    assert music[1][dark["paths"][0]]["mood_sad"] > music[1][bright["paths"][0]]["mood_sad"]


def test_anime_prefers_direct_evidence_to_japanese_pop(music):
    rows, _ = music
    direct = next(row for row in rows.values() if row["artist"] == "Ivory Harbor")
    direct.update(album="Original Soundtrack", title="Cloud Spiral (TV Size)")
    loose = next(row for row in rows.values() if row["artist"] == "Quartz Palace")
    loose.update(album="Concert", title="Open Sky")
    result, selected = build("1 canción de anime", music)
    assert result["spec"]["genres"] == ["Anime"]
    assert selected == [direct]


def test_absent_genre_exposes_localizable_notice_and_removable_chip(music):
    result, rows = build("bachata para bailar", music)
    assert not rows
    assert result["missing_genres"] == ["Bachata"]
    assert any(c["key"] == "genres" and c["value"] == "Bachata" for c in result["interpretation"]["chips"])


def test_weak_cumbia_evidence_does_not_establish_membership(music):
    row = next(row for row in music[0].values() if row["artist"] == "Prisma Azul 0")
    row["genre"] = "Rock, Cumbia"
    music[1][row["path"]]["styles"] = [{"style": "Latin---Cumbia", "p": .16}]
    result, rows = build("cumbia para cocinar", music)
    assert not rows
    assert result["missing_genres"] == ["Cumbia"]


def test_build_api_localizes_absence_and_preserves_chip_action(music, monkeypatch):
    import i18n_es
    import recommendations

    monkeypatch.setattr(recommendations.player_state, "settings", lambda: {"lang": "es"})
    monkeypatch.setattr(recommendations.blocked_artists, "blocked_names", lambda: set())
    monkeypatch.setattr(recommendations, "_rows_with", lambda details: [])
    result = recommendations.playlist_build({"text": "bachata para bailar"})
    notice = result["notices"][0]
    assert "bachata" in notice["text"].lower()
    assert notice["text"] != notice["label"]
    chip = result["interpretation"]["chips"][notice["chip"]]
    assert chip["value"] == "Bachata"
    assert result["relaxed"][0] in i18n_es.ES.values()
    intent = result["spec"] | {"genres": []}
    assert recommendations.playlist_build({"intent": intent})["notices"] == []


def test_argentine_rock_uses_regional_evidence(music):
    rows, _ = music
    for row in rows.values():
        if row["artist"].startswith("Prisma Azul"):
            row["isrc"] = "ARAAA9500123" if row["artist"] == "Prisma Azul 0" else "ESAAA9500123"
    result, selected = build("rock argentino", music)
    assert result["spec"]["genres"] == ["Argentine Rock"]
    assert selected and {r["artist"] for r in selected} == {"Prisma Azul 0"}


def test_working_out_is_not_study(music):
    result, _ = build("korean pop for working out", music)
    assert result["spec"]["contexts"] == ["Workout"]


def test_latin_trap_does_not_use_unqualified_style_hits(music):
    rows, audio = music
    row = next(r for r in rows.values() if r["artist"] == "Prisma Azul 0")
    audio[row["path"]]["styles"] = [{"style": "Hip Hop---Trap", "p": .12}]
    result, selected = build("latin trap reciente", music)
    assert not selected
    assert result["missing_genres"] == ["Latin Trap"]


@pytest.mark.parametrize(("phrase", "contexts", "extreme"), [
    ("musica para el gym bien pesada", {"Workout", "Heavy"}, {"Heavy"}),
    ("canciones para cantar en el carro con amigos", {"Driving", "Sing-along"}, set()),
    ("lo mas bailable que tenga", {"Dancing"}, {"Dancing"}),
    ("the most danceable songs", {"Dancing"}, {"Dancing"}),
    ("muy ligeras", {"Soft"}, {"Soft"}),
    ("limpiando la casa", {"Cleaning"}, set()),
    ("canciones que todo el mundo conoce", {"Familiar"}, set()),
    ("algo relajante pero no aburrido", {"Relax", "Engaging"}, set()),
])
def test_everyday_feature_intent(music, phrase, contexts, extreme):
    import playlist_assistant as assistant

    spec = assistant.parse(phrase, assistant.catalog())
    assert set(spec["contexts"]) == contexts
    assert set(spec.get("extreme", [])) == extreme
    assert assistant.validate_intent(spec) == spec


@pytest.mark.parametrize("suffix", ["y parecidos", "y similares", "y cosas así", "and similar", "and the like"])
def test_artist_suffix_preserves_count_and_uses_similarity(music, suffix):
    result, rows = build(f"20 canciones de Velvet Meridian {suffix}", music)
    assert result["spec"]["seed"] == "Velvet Meridian"
    assert not result["spec"]["artists"]
    assert len(rows) == 20
    assert 0 < sum(r["artist"] == "Velvet Meridian" for r in rows) < 10


def test_rap_requires_specific_evidence(music):
    rows, features = music
    for index, (genre, style) in enumerate([
        ("Latin; Hip Hop", "Latin---Reggaeton"),
        ("Latin; Hip Hop; Rock", "Rock---Alternative Rock"),
        ("Latin; Hip Hop; Pop", "Pop---Vocal"),
        ("Latin; Rap", "Hip Hop---Conscious"),
        ("Latin; Hip Hop", "Hip Hop---Hardcore Hip-Hop"),
    ]):
        key = f"rap-{index}"
        rows[key] = dict(rows["0"], path=key, genre=genre, title=key, artist=key, albumartist=key)
        features[key] = dict(features["0"], styles=[{"style": style}])
    import playlist_assistant as assistant

    data = assistant.Catalog(list(rows.values()), features)
    assert {key for key in rows if assistant.genre_fit(data.tracks[key], "Hip hop") >= .54} == {"rap-3", "rap-4"}


def test_heavy_and_dance_use_distinct_audio_evidence(music, monkeypatch):
    rows, features = music
    monkeypatch.setattr(analysis, "_library_rows", lambda: list(rows.values()))
    for index, (genre, dance, energy, aggression, style) in enumerate([
        ("Metal", .20, .99, .99, "Rock---Death Metal"),
        ("Metal", .30, .05, .05, "Rock---Hard Rock"),
        ("K-Pop", 1., .97, .97, "Pop---K-pop"),
    ]):
        key = f"feature-{index}"
        rows[key] = dict(rows["0"], path=key, genre=genre, title=key, artist=key, albumartist=key)
        features[key] = dict(features["0"], dance=dance, energy=energy, mood_aggr=aggression,
                             styles=[{"style": style}])
    heavy, _ = build("musica para el gym bien pesada", music)
    dance, _ = build("lo mas bailable que tenga", music)
    assert heavy["paths"] == ["feature-0"]
    assert dance["paths"] == ["feature-2"]


def test_negated_known_context_is_understood(music):
    result, _ = build("sin musica pesada", music)
    assert result["spec"]["exclude"] == {"contexts": ["Heavy"]}


def test_similarity_suffix_preserves_artist_name_with_preposition(music):
    import playlist_assistant as assistant

    rows, features = music
    artist = "Cuarteto de Cristal"
    row = dict(rows["0"], artist=artist, albumartist=artist)
    data = assistant.Catalog([row], features)
    assert assistant.parse(f"{artist} y similares", data) == {"seed": "cuarteto de cristal"}
