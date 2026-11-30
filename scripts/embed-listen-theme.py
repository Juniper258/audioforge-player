#!/usr/bin/env python3
import pathlib
import re

WEB = pathlib.Path(__file__).resolve().parent.parent / "player" / "web"
page = WEB / "listen.html"
css = (WEB / "listen-theme.css").read_text(encoding="utf-8")
block = f'<style id="themecss">\n{css}\n</style>\n'
html = page.read_text(encoding="utf-8")
html, n = re.subn(r'<style id="themecss">.*?</style>\n', lambda _: block, html, flags=re.S)
if n != 1:
    raise SystemExit("themecss block not found in listen.html")
page.write_text(html, encoding="utf-8")
