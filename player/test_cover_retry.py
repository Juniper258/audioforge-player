import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(not shutil.which("node"), reason="node missing")
def test_list_cover_retries_once_on_reentry():
    page = (Path(__file__).parent / "web/listen.html").read_text(encoding="utf-8")
    start = page.index("  function observeListCovers(")
    script = page[start:page.index("\n  }\n", start) + len("\n  }\n")]
    subprocess.run(["node", "-e", script + """
const assert = require("node:assert/strict");
let callback;
let observer;
global.IntersectionObserver = class {
  constructor(fn) { callback = fn; observer = this; }
  observe(img) { this.image = img; }
  unobserve(img) { assert.equal(img, this.image); this.image = null; }
};
const urls = [];
const img = {
  dataset: { cover: "cover/one?s=1" },
  set src(url) { urls.push(url); }
};
const watches = observeListCovers();
watches.observe(img);
const enter = () => callback([{ target: img, isIntersecting: true }]);
enter();
assert.deepEqual(urls, ["cover/one?s=1"]);
img.onerror();
assert.equal(urls.length, 1);
callback([{ target: img, isIntersecting: false }]);
enter();
assert.deepEqual(urls, ["cover/one?s=1", "cover/one?s=1&retry=1"]);
assert.equal(observer.image, null);
assert.equal(img.onerror, null);
"""], check=True)
