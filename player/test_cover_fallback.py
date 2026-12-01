from pathlib import Path


def test_cover_load_errors_use_the_missing_cover_placeholder():
    html = (Path(__file__).parent / "web" / "index.html").read_text()
    assert 'const placeholder = `<div class="ph ${cls}">${icon}</div>`;' in html
    assert 'data-ph="${esc(placeholder)}"' in html
    assert ': placeholder;' in html
    assert '''document.addEventListener("error", e => {
  if (e.target.matches?.("img[data-ph]")) e.target.outerHTML = e.target.dataset.ph;
}, true);''' in html
