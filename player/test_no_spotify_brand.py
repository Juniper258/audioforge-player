import pathlib, re
W = pathlib.Path(__file__).parent / "web"

def test_no_brand_green_in_any_page():
    for f in W.glob("*.html"):
        s = f.read_text().lower()
        assert "#1ed760" not in s and "#1db954" not in s, f.name

def test_no_spotify_logo_svg():
    for f in W.glob("*.html"):
        s = f.read_text()
        assert not re.search(r"spotify:\s*`<svg", s), f.name
        assert "M6.5 9.3c3.6-1 7.9-.7 11 1.1" not in s, f.name
