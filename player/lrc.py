"""LRC lyrics as AudioForge stores them (``Letras/<song>.lrc``, lines like ``[01:20.95] text``). Pure functions."""
import re

TAG = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\]")
OFFSET = re.compile(r"^\[offset:\s*([+-]?\d+)\s*\]", re.I | re.M)


def parse_lrc(text: str) -> dict:
    """{offset: seconds (LRC [offset:ms]: positive = lyrics earlier), lines: [(seconds, text)]}."""
    m = OFFSET.search(text or "")
    lines = []
    for line in (text or "").splitlines():
        for g in TAG.finditer(line):
            lines.append((int(g[1]) * 60 + float(g[2]), re.sub(r"\[[^\]]*\]", "", line).strip()))
    return {"offset": int(m[1]) / 1000 if m else 0.0, "lines": lines}


def _fmt(t: float) -> str:
    cs = max(0, round(t * 100))
    return f"[{cs // 6000:02d}:{cs % 6000 // 100:02d}.{cs % 100:02d}]"


def shift_lrc(text: str, delta: float) -> str:
    """Moves every time tag by ``delta`` seconds (never below 0); other lines stay as they are."""
    return TAG.sub(lambda g: _fmt(int(g[1]) * 60 + float(g[2]) + delta), text)
