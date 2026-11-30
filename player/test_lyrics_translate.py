import lyrics_translate as lt


def fake(lines, context=""):
    return [f"ES:{x}" for x in lines]


def test_keeps_timestamps_and_translates_body():
    src = "[00:01.00]Hello\n[00:02.00][00:30.00]World"
    assert lt.translate_lines(src, fake) == "[00:01.00]ES:Hello\n[00:02.00][00:30.00]ES:World"


def test_keeps_metadata_tags_and_empty_lines():
    src = "[ar:Someone]\n[offset:500]\n\n[00:03.00]Line"
    assert lt.translate_lines(src, fake) == "[ar:Someone]\n[offset:500]\n\n[00:03.00]ES:Line"


def test_plain_text_without_tags():
    assert lt.translate_lines("a\nb", fake) == "ES:a\nES:b"


def test_chunks_long_songs():
    calls = []

    def spy(lines, context):
        calls.append(len(lines))
        return fake(lines)

    src = "\n".join(f"line {i}" for i in range(lt.CHUNK_LINES * 2 + 3))
    out = lt.translate_lines(src, spy)
    assert calls == [lt.CHUNK_LINES, lt.CHUNK_LINES, 3]
    assert out.split("\n")[-1] == "ES:line " + str(lt.CHUNK_LINES * 2 + 2)


def test_falls_back_per_line_when_count_differs():
    def broken(lines):
        return ["only one"]

    src = "one\ntwo"
    out = lt.translate_lines(src, lambda lines, context: broken(lines) if len(lines) > 1 else fake(lines))
    assert out == "ES:one\nES:two"



def test_every_chunk_gets_the_whole_song_as_context():
    seen = []

    def spy(lines, context):
        seen.append(context)
        return fake(lines)

    src = "[00:01.00]Moths in the pantry\n\n" + "\n".join(f"[00:02.00]Tap, tap {i}" for i in range(lt.CHUNK_LINES + 1))
    lt.translate_lines(src, spy)
    song = "\n".join(["Moths in the pantry"] + [f"Tap, tap {i}" for i in range(lt.CHUNK_LINES + 1)])
    assert len(seen) == 2 and seen == [song, song]


def test_repeated_lines_are_translated_once_and_match():
    sent = []

    def spy(lines, context):
        sent.extend(lines)
        return [f"T{len(sent) - len(lines) + i}" for i in range(len(lines))]

    src = "[00:01.00] Tap, tap, like\n[00:02.00]Other\n[00:03.00]Tap, tap, like"
    out = lt.translate_lines(src, spy).split("\n")
    assert sent == ["Tap, tap, like", "Other"]
    assert out == ["[00:01.00]T0", "[00:02.00]T1", "[00:03.00]T0"]


BOXING_LRC = """[00:10.00]The brass bell wakes the rafters
[00:12.00]Blue Finch, mind the bell!
[01:00.00]The referee folds his paper hat
[01:02.00]We can go another round beneath the amber lights
[01:04.00]One more round under the roof
[01:06.00]Leave my coat behind the red stool"""


def test_another_round_gets_a_spanish_hint_only():
    hints = lt.idiom_hints(BOXING_LRC, "es")
    assert len(hints) == 1 and "asalto" in hints[0] and len(hints[0]) <= 300
    assert lt.idiom_hints(BOXING_LRC, "en") == []
    assert lt.idiom_hints("Coming 'round again\nRound and round", "es") == []
    assert lt.idiom_hints("She goes one more round", "es")


def test_names_from_track_metadata():
    row = {"artist": "KDA, Madison Beer, i-dle & Jaira Burns feat. Someone", "albumartist": "TWICE",
           "title": "Billie Jean (Remastered)", "album": "POP/STARS"}
    assert lt.track_names(row) == ("Madison Beer", "Jaira Burns", "Billie Jean", "POP/STARS", "Someone", "i-dle", "TWICE", "KDA")
    for sung in ("Hurt", "Paz", "check", "screwed up", "What is Love?"):
        assert lt.track_names({"title": sung, "album": sung}) == ()
    assert lt.track_names(None) == ()


def test_protect_wraps_names_and_isolated_caps_and_escapes_xml():
    assert lt.protect("I've drawn a paper telescope (and TWICE)", ()) == "I&#x27;ve drawn a paper telescope (and <x>TWICE</x>)"
    assert lt.protect("TWICE!", ("TWICE",)) == "<x>TWICE</x>!"
    assert lt.protect("I said twice & Twice", ("TWICE",)) == "I said twice &amp; Twice"
    assert lt.protect("I CAN'T FOLD THE MOON tonight", ()) == "I CAN&#x27;T FOLD THE MOON tonight"
    assert lt.protect("ALL CAPS LINE", ()) == "ALL CAPS LINE"
    assert lt.protect("Me and Madison Beer", ("Madison Beer", "Beer")) == "Me and <x>Madison Beer</x>"
    assert lt.protect("Me and Madison Beer", ("Madison", "Madison Beer")) == "Me and <x>Madison Beer</x>"


def test_names_survive_translation_untouched():
    def deepl_like(lines, context):
        return [x.replace("and", "y").replace("TWICE", "DOS VECES") if "<x>" not in x else x.replace("and", "y") for x in lines]

    out = lt.translate_lines("[00:07.14](and TWICE) & more", deepl_like, ("TWICE",))
    assert out == "[00:07.14](y TWICE) & more"


def test_context_is_plain_text():
    seen = []
    lt.translate_lines("Hi TWICE & you", lambda lines, context: seen.append(context) or lines, ("TWICE",))
    assert seen == ["Hi TWICE & you"]


def test_track_gender_uses_known_artists_and_strict_majority():
    def lookup(name):
        return {"John": "male", "Paul": "male", "Jane": "female"}.get(name)

    for name in ("K/DA", "kda", "aespa", "TWICE", "BLACKPINK", "LE SSERAFIM", "NewJeans"):
        assert lt.track_gender({"artist": name}, lookup) == "female"
    assert lt.track_gender({"artist": "Jane"}, lookup) == "female"
    assert lt.track_gender({"artist": "John; Paul feat. Jane"}, lookup) == "male"
    assert lt.track_gender({"artist": "Jane & John"}, lookup) is None
    assert lt.track_gender({"artist": "Unknown", "albumartist": "TWICE"}, lookup) is None
    assert lt.track_gender({"artist": "", "albumartist": "TWICE"}, lookup) == "female"


def test_majority_ignores_unknown_credits():
    assert lt.majority_gender(["female", None, "female", None, None, "female", None]) == "female"
    assert lt.majority_gender(["male", None, "female", "male"]) == "male"
    assert lt.majority_gender([None, None]) is None
    assert lt.majority_gender(["male", "female"]) is None


def test_kda_firestarter_credit_is_female():
    known = {"miyeon": "female"}
    row = {"artist": "K/DA, League of Legends, i-dle, Mimi Webb, Sophie Powers, MIYEON, SOYEON"}
    assert lt.track_gender(row, lambda name: known.get(name.casefold())) == "female"
