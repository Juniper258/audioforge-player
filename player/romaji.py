import re
import threading


KANA = re.compile(r"[\u3040-\u30ff]")
_JP_RUN = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3000-\u303f\uff01-\uff9f々〆ヶー]+")
_cutlet = None
_cutlet_lock = threading.Lock()


def _romaji_line(line):
    global _cutlet
    with _cutlet_lock:
        if _cutlet is None:
            import cutlet
            _cutlet = cutlet.Cutlet()

        def run(m):
            r = _cutlet.romaji(m.group(0), capitalize=False).strip()
            a, b, t = m.start(), m.end(), m.string
            if a and t[a - 1].isalnum():
                r = " " + r
            if b < len(t) and t[b].isalnum():
                r += " "
            return r
        tags = "".join(re.findall(r"\[[^\]]*\]", line))
        text = re.sub(r"\[[^\]]*\]", "", line)
        return tags + re.sub(r"(?<=\S)  +(?=\S)", " ", _JP_RUN.sub(run, text))


def to_romaji(text):
    return "\n".join(_romaji_line(l) if _JP_RUN.search(l) else l for l in text.split("\n"))
