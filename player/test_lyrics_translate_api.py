import pathlib
import re

import httpx
import pytest
from fastapi import HTTPException

import artist_metadata
import lyrics_api
import lyrics_translate
import player_state
import remote
import remote_security


WEB = pathlib.Path(__file__).parent / "web"
ORIGINAL_Q = player_state.q


@pytest.fixture(autouse=True)
def fake_backend(monkeypatch):
    lyrics_api.translate_lyrics.cache_clear()
    monkeypatch.setattr(lyrics_api, "_lyrics", lambda tid: {"text": "[00:01.00]Hello\n\n[00:02.00]World"})
    monkeypatch.setattr(lyrics_api, "_deepl", lambda lines, lang, context, hints=(): [f"{lang}:{x}" for x in lines])
    monkeypatch.setattr(player_state, "q", lambda sql, args=(): [])
    yield
    lyrics_api.translate_lyrics.cache_clear()


def test_translate_keeps_timestamps():
    r = lyrics_api.lyrics(1, translate="es")
    assert r["text"] == "[00:01.00]es:Hello\n\n[00:02.00]es:World"
    assert r["japanese"] is False


def test_no_translate_returns_original():
    assert lyrics_api.lyrics(1)["text"] == "[00:01.00]Hello\n\n[00:02.00]World"


def test_unknown_language_is_400():
    with pytest.raises(HTTPException) as e:
        lyrics_api.lyrics(1, translate="xx")
    assert e.value.status_code == 400


def test_network_failure_is_502(monkeypatch):
    def boom(lines, lang, context, hints=()):
        raise httpx.ConnectError("offline")
    monkeypatch.setattr(lyrics_api, "_deepl", boom)
    with pytest.raises(HTTPException) as e:
        lyrics_api.lyrics(1, translate="en")
    assert e.value.status_code == 502


def test_romaji_wins_only_for_japanese(monkeypatch):
    monkeypatch.setattr(lyrics_api, "to_romaji", lambda text: "ROMAJI")
    assert lyrics_api.lyrics(1, romaji=1, translate="es")["text"].startswith("[00:01.00]es:")
    monkeypatch.setattr(lyrics_api, "_lyrics", lambda tid: {"text": "[00:01.00]こんにちは"})
    r = lyrics_api.lyrics(1, romaji=1, translate="es")
    assert r["text"] == "ROMAJI" and r["japanese"] is True


def test_japanese_flag_comes_from_original_text(monkeypatch):
    monkeypatch.setattr(lyrics_api, "_lyrics", lambda tid: {"text": "[00:01.00]Hello"})
    assert lyrics_api.lyrics(1, translate="ja")["japanese"] is False


def test_phone_route_passes_translate(monkeypatch):
    monkeypatch.setattr(remote_security, "_remote_ok", lambda request: None)
    assert remote.l_lyrics(None, 1, translate="fr")["text"].startswith("[00:01.00]fr:")


def test_deepl_maps_translations_and_language(monkeypatch):
    seen = {}
    class R:
        def raise_for_status(self): pass
        def json(self): return {"translations": [{"text": "Hola"}, {"text": "Mundo"}]}
    def fake_post(url, headers=None, json=None, timeout=None):
        seen.update(url=url, data=json)
        return R()
    monkeypatch.undo()
    monkeypatch.setattr(player_state, "settings", lambda: {"deepl_key": "k:fx"})
    monkeypatch.setattr(httpx, "post", fake_post)
    assert lyrics_api._deepl(["Hello", "World"], "es", "Hello\nWorld\nAgain") == ["Hola", "Mundo"]
    assert seen["url"] == "https://api-free.deepl.com/v2/translate"
    assert seen["data"]["target_lang"] == "ES"
    assert seen["data"]["context"] == "Hello\nWorld\nAgain"
    assert seen["data"]["tag_handling"] == "xml" and seen["data"]["ignore_tags"] == ["x"]
    assert "custom_instructions" not in seen["data"]
    lyrics_api._deepl(["Hello"], "es", "Hello", ["hint"])
    assert seen["data"]["custom_instructions"] == ["hint"]


BOXING_LRC = """[00:10.00]It's KDA at the red stool
[01:02.00]We can go another round beneath the amber lights
[01:04.00]One more round under the roof"""


def test_boxing_sends_track_names_and_round_hint(monkeypatch):
    sent = {}

    table = {"It&#x27;s <x>KDA</x> at the red stool": "Es <x>KDA</x> junto al taburete rojo",
             "We can go another round beneath the amber lights": "Podemos pelear otro asalto bajo las luces ámbar",
             "One more round under the roof": "Otro asalto bajo el techo"}

    def fake_deepl(lines, lang, context, hints=()):
        sent.update(lines=lines, hints=hints)
        return [table[x] for x in lines]

    monkeypatch.setattr(lyrics_api, "_lyrics", lambda tid: {"text": BOXING_LRC})
    monkeypatch.setattr(lyrics_api, "_deepl", fake_deepl)
    monkeypatch.setattr(player_state, "q", lambda sql, args=(): [{"artist": "KDA, Madison Beer", "albumartist": "", "title": "POP/STARS", "album": ""}])
    out = lyrics_api.lyrics(1, translate="es")["text"]
    assert sent["lines"][0] == "It&#x27;s <x>KDA</x> at the red stool"
    assert any("asalto" in hint for hint in sent["hints"])
    assert any("feminine" in hint for hint in sent["hints"])
    assert out == "[00:10.00]Es KDA junto al taburete rojo\n[01:02.00]Podemos pelear otro asalto bajo las luces ámbar\n[01:04.00]Otro asalto bajo el techo"


def test_english_target_gets_no_spanish_hint(monkeypatch):
    sent = {}
    monkeypatch.setattr(lyrics_api, "_lyrics", lambda tid: {"text": BOXING_LRC})
    monkeypatch.setattr(lyrics_api, "_deepl", lambda lines, lang, context, hints=(): sent.update(hints=hints) or lines)
    lyrics_api.lyrics(1, translate="en")
    assert sent["hints"] == []


@pytest.mark.parametrize("page", ["index.html", "listen.html"])
def test_web_language_lists_match_server(page):
    s = (WEB / page).read_text()
    m = re.search(r"LY_LANGS = \[(.*?)\];", s, re.S)
    assert m, page
    assert re.findall(r'\["([a-z-]+)",', m.group(1)) == list(lyrics_api.TRANSLATE_LANGS)


def test_i18n_strings_exist():
    import i18n_es
    for k in ("Could not translate the lyrics", "Language not supported"):
        assert k in i18n_es.ES
    js = (WEB / "i18n.js").read_text()
    for k in ("Translate", "Translate the lyrics", "Translate to", "Could not translate the lyrics"):
        assert f'"{k}":' in js


def _body(src, head, end="\n}\n"):
    start = src.index(head)
    return src[start:src.index(end, start)]


def test_web_shows_original_first_and_translates_in_background():
    s = (WEB / "index.html").read_text()
    load = _body(s, "function lyLoad(t) {")
    assert load.index('api(lyUrl(t.id, ""))') < load.index("api(lyUrl(t.id, trl))")
    assert "if (!live()) return;\n      _lyPend = null; lyr.mode = key; lyApply(t, tr); lyRelines();" in load


def test_web_only_loads_lyrics_when_visible():
    s = (WEB / "index.html").read_text()
    render = _body(s, "async function lyRender() {")
    assert render.index("if (!lyr.active) return;") < render.index("await lyLoad(t)")
    assert "lyLoad(" not in _body(s, "function lyEditOpen(")
    assert "lyr.active && lyTrans" in _body(s, "async function poll(force) {")


def test_phone_card_skips_lyrics_when_now_is_hidden():
    s = (WEB / "listen.html").read_text()
    assert _body(s, "  function pvLoad() {", "\n  }\n").startswith('  function pvLoad() {\n    if ($("#now").hidden) return;')


def test_female_translation_has_its_own_cache_entry(monkeypatch):
    text = "[00:01.00]I keep the amber lantern"
    row = {"artist": "K/DA", "title": "Amber Lantern"}
    monkeypatch.setattr(lyrics_api, "_lyrics", lambda tid: {"text": text})
    monkeypatch.setattr(player_state, "q", lambda sql, args=(): [row])
    monkeypatch.setattr(lyrics_api, "_deepl", lambda lines, lang, context, hints=(): [
        "soy la guardiana del farol" if any("feminine" in hint for hint in hints) else "soy el guardián del farol"
    ])

    names = lyrics_translate.track_names(row)
    assert lyrics_api.translate_lyrics(text, "es", names) == "[00:01.00]soy el guardián del farol"
    assert lyrics_api.lyrics(1, translate="es")["text"] == "[00:01.00]soy la guardiana del farol"
    assert lyrics_api.lyrics(1, translate="en")["text"] == "[00:01.00]soy el guardián del farol"


def test_musicbrainz_group_gender_is_cached_and_lookup_errors_fall_back(monkeypatch):
    calls = []

    def mb(path, **params):
        calls.append(path)
        if path == "artist/group-id":
            return {"relations": [
                {"type": "member of band", "direction": "backward",
                 "artist": {"id": str(i)}}
                for i in range(3)
            ]}
        if params["query"].startswith("arid:"):
            return {"artists": [{"id": str(i), "gender": gender}
                                for i, gender in enumerate(("Male", "Male", "Female"))]}
        if params["query"] == 'artist:"Mixed Example"':
            return {"artists": [{"id": "group-id", "name": "Mixed Example", "type": "Group", "score": 100}]}
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(artist_metadata, "_mb", mb)
    monkeypatch.setattr(player_state, "q", ORIGINAL_Q)
    assert lyrics_api._lyrics_artist_gender("Mixed Example") == "male"
    assert lyrics_api._lyrics_artist_gender("Mixed Example") == "male"
    assert lyrics_api._lyrics_artist_gender("Offline Example") is None
    assert lyrics_api._lyrics_artist_gender("Offline Example") is None
    assert calls == ["artist", "artist/group-id", "artist", "artist"]
