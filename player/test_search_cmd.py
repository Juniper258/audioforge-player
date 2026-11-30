import json
import pathlib
import shutil
import subprocess

import pytest

import remote


W = pathlib.Path(__file__).parent / "web"
node = pytest.mark.skipif(not shutil.which("node"), reason="node missing")


def run(js):
    code = f"const sc = require({json.dumps(str(W / 'searchcmd.js'))}); console.log(JSON.stringify({js}));"
    return json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)


@node
@pytest.mark.parametrize("text,cmd,words", [
    ("hello world", None, ["hello", "world"]),
    ("  Hello  ", None, ["hello"]),
    ("/nombre Imagine", "title", ["imagine"]),
    ("/nombre:Imagine", "title", ["imagine"]),
    ("/artista:José Pérez", "artist", ["jose", "perez"]),
    ("/ARTISTA jose", "artist", ["jose"]),
    ("/álbum Abbey Road", "album", ["abbey", "road"]),
    ("/album:abbey", "album", ["abbey"]),
    ("/disco abbey", "album", ["abbey"]),
    ("/title x", "title", ["x"]),
    ("/artist x", "artist", ["x"]),
    ("/playlist rock", "playlist", ["rock"]),
    ("/artista", "artist", []),
    ("/artista:", "artist", []),
    ("/desconocido algo", None, ["/desconocido", "algo"]),
    ("a /artista b", None, ["a", "/artista", "b"]),
    ("", None, []),
])
def test_parse(text, cmd, words):
    r = run(f"sc.parse({json.dumps(text)})")
    assert r == {"cmd": cmd, "words": words}


@node
def test_match_plain_searches_title_artist_album():
    rec = {"title": "Imagine", "artist": "John Lennon", "album": "Imagine LP"}
    assert run(f"sc.match(sc.parse('lennon imagine'), {json.dumps(rec)})") is True
    assert run(f"sc.match(sc.parse('beatles'), {json.dumps(rec)})") is False


@node
def test_match_command_only_looks_at_its_field():
    rec = {"title": "Imagine", "artist": "John Lennon", "album": "Abbey Road"}
    assert run(f"sc.match(sc.parse('/artista lennon'), {json.dumps(rec)})") is True
    assert run(f"sc.match(sc.parse('/artista imagine'), {json.dumps(rec)})") is False
    assert run(f"sc.match(sc.parse('/nombre imagine'), {json.dumps(rec)})") is True
    assert run(f"sc.match(sc.parse('/nombre lennon'), {json.dumps(rec)})") is False
    assert run(f"sc.match(sc.parse('/album abbey'), {json.dumps(rec)})") is True
    assert run(f"sc.match(sc.parse('/álbum imagine'), {json.dumps(rec)})") is False


@node
def test_match_command_without_words_matches_everything():
    assert run("sc.match(sc.parse('/artista'), {title:'a',artist:'b',album:'c'})") is True


@node
def test_scope_for_collections():
    assert run("sc.scope(sc.parse('x'), 'playlist')") is True
    assert run("sc.scope(sc.parse('/artista x'), 'playlist')") is False
    assert run("sc.scope(sc.parse('/playlist x'), 'playlist')") is True
    assert run("sc.scope(sc.parse('/artista x'), 'album')") is True
    assert run("sc.scope(sc.parse('/nombre x'), 'album')") is False
    assert run("sc.scope(sc.parse('/playlist x'), 'songs')") is False


def test_pages_use_it():
    for page in ("listen.html", "index.html"):
        s = (W / page).read_text()
        assert '<script src="searchcmd.js"></script>' in s and "searchCmd.parse" in s


def test_phone_search_endpoint_accepts_field():
    s = pathlib.Path(remote.__file__).read_text()
    assert 'field: str = ""' in s
