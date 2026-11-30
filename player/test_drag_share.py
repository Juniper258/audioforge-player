"""Queue drag shows live feedback; "Share" makes a short link inside our own server (no external service)."""
import pathlib
import re


W = pathlib.Path(__file__).parent / "web"
S = pathlib.Path(__file__).parent / "remote.py"

def _html():
    return (W / "listen.html").read_text()

def test_drag_transform_not_overridden_by_row_animation():
    s = _html()
    m = re.search(r"\.row\.fade\.dragging,\s*\.row\.fade\.shift\{[^}]*animation:\s*none", s)
    assert m and m.start() > s.index(".row.fade{ animation")

def test_drag_has_destination_marker():
    s = _html()
    assert ".row.drop-to" in s and 'classList.toggle("drop-to"' in s

def test_drag_has_no_continuous_animation():
    s = _html()
    assert not re.search(r"\.row\.(dragging|shift|drop-to)[^}]*infinite", s)

def test_share_endpoint_validates_and_expires():
    s = S.read_text()
    assert '"/api/l/share"' in s and '"/s/{code}"' in s
    assert "SHARE_TTL" in s and "SHARE_MAX" in s
    assert re.search(r'kind\s+not in\s+\("song",\s*"playlist"\)', s)

def test_share_page_wires_own_link():
    s = _html()
    assert 'id="shOwn"' in s and 'api("api/l/share"' in s
    assert "location.hash" in s and "type=song" in s
