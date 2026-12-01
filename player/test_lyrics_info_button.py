from pathlib import Path


def test_info_button_leaves_fullscreen_lyrics_and_opens_now_playing():
    html = (Path(__file__).parent / "web" / "index.html").read_text()
    assert '''$("#bnpv").onclick = () => {
  if (lyr.fs) {
    lyFsClose();
    return toggleRight(true, "np");
  }
  toggleRight(undefined, "np");
};''' in html
