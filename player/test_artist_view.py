import pathlib
import re

WEB = pathlib.Path(__file__).parent / "web"
INDEX = (WEB / "index.html").read_text()
LISTEN = (WEB / "listen.html").read_text()
I18N = (WEB / "i18n.js").read_text()


def fn(src, name):
    m = re.search(r"^(?:async )?function " + name + r"\(.*?^}", src, re.S | re.M)
    assert m, name
    return m.group(0)


def test_no_download_and_listen_anywhere():
    for src in (INDEX, LISTEN):
        assert "Download and listen" not in src
        assert "Descargar y escuchar" not in src
    assert "Descargar y escuchar" not in I18N


def test_artist_page_has_visible_add_to_playlist():
    assert "bindPlayAll(a.ids)" in fn(INDEX, "vArtist")
    assert 'b.textContent = _t("Add to playlist…")' in fn(INDEX, "bindPlayAll")


def test_artist_owned_songs_come_before_discover_sections():
    body = fn(INDEX, "vArtist")
    assert body.index("songList(a.ids") < body.index('id="artdisc"')


def test_incomplete_album_has_download_the_rest():
    assert '_t("Download the rest")' in fn(INDEX, "albumFull")
    assert '"Download the rest"' in I18N


def test_horizontal_overflow_is_controlled():
    assert re.search(r"#view\s*\{[^}]*overflow-x:\s*clip", INDEX)
    assert re.search(r"\.recrow\s*\{[^}]*min-width:\s*0", INDEX)
    assert re.search(r"html,\s*body\s*\{[^}]*overflow-x:\s*hidden", LISTEN)


def test_lyrics_queue_is_on_the_right():
    css = re.search(r"\.lyfs \.lyb \{[^}]*\}", INDEX).group(0)
    assert "row-reverse" not in css
    html = INDEX[INDEX.index('id="lyb"'):]
    assert html.index('id="lycov"') < html.index('id="lyfsl"') < html.index('id="lyqp"')


def test_phone_has_visible_add_to_playlist_on_artist_and_list():
    assert 'id="artAdd"' in LISTEN and 'id="listAdd"' in LISTEN
    assert '$("#artAdd").onclick' in LISTEN and '$("#listAdd").onclick' in LISTEN
