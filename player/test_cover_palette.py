import json, re, subprocess
from pathlib import Path

HTML = (Path(__file__).parent / "web" / "index.html").read_text()
FN = "const _pal = new Map();\n" + re.search(r"function coverPalette\(key\) \{.*?\n\}\n", HTML, re.S).group(0)


def palette(px):
    data = [v for p in px for v in (*p, 255)]
    js = (
        "var D=%s;var document={createElement:function(){return{width:0,height:0,getContext:function(){"
        "return{drawImage:function(){},getImageData:function(){return{data:D}}}}}}};"
        "function Image(){var s=this;Object.defineProperty(s,'src',{set:function(){s.onload()}})}%s"
        "coverPalette('k').then(function(p){console.log(JSON.stringify(p))})" % (json.dumps(data), FN)
    )
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


def rgb(s):
    return [int(v) for v in re.findall(r"\d+", s)]


def sat(c):
    return (max(c) - min(c)) / max(c)


def test_dynamo_orange_red_accent_is_intense():
    px = [(248, 40, 24)] * 600 + [(232, 56, 24)] * 400 + [(20, 20, 20)] * 400 + [(230, 200, 180)] * 200
    c = rgb(palette(px)["c4"])
    assert sat(c) > 0.8 and c[0] > 220 and c[1] < 80 and c[2] < 60


def test_vivid_red_wins_over_pale_background():
    px = [(245, 240, 235)] * 1000 + [(200, 30, 30)] * 600
    c = rgb(palette(px)["c4"])
    assert c[0] > 200 and c[1] < 80 and c[2] < 80


def test_gray_cover_stays_gray():
    c = rgb(palette([(120, 120, 120)] * 1600)["c4"])
    assert sat(c) < 0.1
