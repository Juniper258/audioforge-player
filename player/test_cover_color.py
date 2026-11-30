import json, re, subprocess
from pathlib import Path

HTML = (Path(__file__).parent / "web" / "listen.html").read_text()
FN = re.search(r"  function coverColor\(img\) \{.*?\n  \}\n", HTML, re.S).group(0)


def cover_color(px):
    data = [v for p in px for v in (*p, 255)]
    js = (
        "var D=%s;var document={createElement:function(){return{width:0,height:0,getContext:function(){"
        "return{drawImage:function(){},getImageData:function(){return{data:D}}}}}}};%s"
        "console.log(JSON.stringify(coverColor({})))" % (json.dumps(data), FN)
    )
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


def sat(c):
    return (max(c) - min(c)) / max(c)


def test_pale_cover_gets_more_saturated():
    pale = [(250, 215, 222)] * 576
    c = cover_color(pale)
    assert sat(c) > sat((250, 215, 222)) * 1.5
    assert c[0] > c[1] and c[0] > c[2]


def test_vivid_red_kept_over_pale_background():
    px = [(245, 240, 235)] * 400 + [(200, 30, 30)] * 176
    c = cover_color(px)
    assert c[0] > 150 and c[1] < 80 and c[2] < 80


def test_dynamo_orange_red_stays_intense():
    px = [(248, 40, 24)] * 200 + [(232, 56, 24)] * 120 + [(20, 20, 20)] * 150 + [(230, 200, 180)] * 106
    c = cover_color(px)
    assert sat(c) > 0.8 and c[0] > 220 and c[1] < 80 and c[2] < 60


def test_gray_cover_stays_gray():
    c = cover_color([(120, 120, 120)] * 576)
    assert sat(c) < 0.1
