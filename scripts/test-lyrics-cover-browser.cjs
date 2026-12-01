const assert = require("node:assert/strict");
const { chromium, devices } = require(process.env.PLAYWRIGHT_MODULE || "playwright");

const desktop = "http://127.0.0.1:47697";
const mobile = "http://127.0.0.1:47698";
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

async function measure(browser, phone, delayed) {
  const context = await browser.newContext(phone ? devices["Pixel 7"] : { viewport: { width: 1440, height: 900 } });
  let releaseFullSize;
  const fullSize = new Promise(resolve => { releaseFullSize = resolve; });
  try {
    const tracks = await (await context.request.get(desktop + "/api/tracks")).json();
    const songs = [1, 2, 3].map(number => tracks.find(track => track.title === "Song " + number));
    assert.ok(songs.every(song => song?.lyrics && song.cover), "The test instance must have three songs with distinct embedded covers and LRC files");
    assert.equal(new Set(songs.map(song => song.cover)).size, 3);
    const [, next] = songs;
    const page = await context.newPage();
    if (phone) await page.route(url => ["/api/library", "/api/l/browse"].includes(url.pathname), async route => {
      const response = await route.fetch();
      const body = (await response.text()).replaceAll('"' + next.cover + '"', '""');
      await route.fulfill({ response, body });
    });
    if (delayed) await page.route(url => url.pathname.endsWith("/" + next.cover) ||
        /\/lyrics\//.test(url.pathname), async route => {
      const url = new URL(route.request().url());
      if (url.pathname.endsWith("/lyrics/" + next.id)) await wait(500);
      if (url.pathname.endsWith("/" + next.cover)) {
        const size = url.searchParams.get("s");
        if (size === "4") await fullSize;
        if (size === "1") await wait(250);
      }
      await route.continue();
    });
    if (phone) {
      await page.addInitScript(queue => localStorage.setItem("af_listen", JSON.stringify({
        q: queue, o: [0, 1, 2], p: 0, sh: false, rp: false, at: 0
      })), songs);
      await page.goto(mobile + "/listen?k=local-lyr-cover-test", { waitUntil: "domcontentloaded" });
      await page.locator("#mini").dispatchEvent("click");
      await page.locator("#lyrBtn").dispatchEvent("click");
    } else {
      await page.goto(desktop);
      await page.evaluate(async ids => {
        await api("/api/play", { ids, start: 0, shuffle: false, paused: true });
        await poll(true);
      }, songs.map(song => song.id));
      await page.locator("#blyr").click();
    }
    const selectors = phone ? ["#miniTitle", "#lyrTitle", "#lyrCover"] : ["#nt", "#lycov .t", "#lycov img"];
    await page.waitForFunction(([bar, , cover]) => document.querySelector(bar)?.textContent === "Song 1" &&
      document.querySelector(cover)?.complete && document.querySelector(cover)?.naturalWidth, selectors);
    await wait(500);
    if (delayed) setTimeout(releaseFullSize, 650);
    const result = await page.evaluate(async ({ phone, selectors, track }) => {
      const [bar, title, cover] = selectors;
      const start = performance.now();
      const canvas = document.createElement("canvas");
      canvas.width = canvas.height = 1;
      const ctx = canvas.getContext("2d", { willReadFrequently: true });
      const result = {};
      const click = phone ? "#next" : "#bnext";
      document.querySelector(click).click();
      return new Promise((resolve, reject) => {
        function frame() {
          const elapsed = performance.now() - start;
          if (document.querySelector(bar)?.textContent === track.title) result.bar ??= elapsed;
          if (document.querySelector(title)?.textContent.startsWith(track.title)) result.title ??= elapsed;
          const image = document.querySelector(cover);
          if (image?.naturalWidth && getComputedStyle(image).opacity === "1" && image.getClientRects().length) {
            ctx.drawImage(image, 0, 0, 1, 1);
            const [r, g, b] = ctx.getImageData(0, 0, 1, 1).data;
            if (g > r + 30 && g > b + 30) {
              result.art ??= elapsed;
              if (image.currentSrc.includes("?s=4")) result.large ??= elapsed;
            } else if (result.art !== undefined) {
              result.blink = true;
            }
          } else if (result.art !== undefined) {
            result.blink = true;
          }
          if (elapsed > 3500 || (result.large !== undefined && result.title !== undefined) ||
              (result.art !== undefined && result.title !== undefined && elapsed > 2600)) {
            if (result.art === undefined || result.bar === undefined || result.title === undefined) return reject(new Error(JSON.stringify(result)));
            return resolve(result);
          }
          requestAnimationFrame(frame);
        }
        requestAnimationFrame(frame);
      });
    }, { phone, selectors, track: next });
    const { art, bar, title, large } = result;
    console.log(JSON.stringify({ phone, delayed, bar: Math.round(bar), title: Math.round(title),
      art: Math.round(art), lag: Math.round(art - bar), large: large === undefined ? null : Math.round(large) }));
    assert.ok(art - bar <= 34, "The cover should be visible within two frames of the playback bar");
    assert.ok(title - bar <= 17, "The lyrics title should update with the playback bar");
    assert.ok(large !== undefined, "The cover should reach full resolution");
    if (delayed) assert.ok(large - art >= 100, "The thumbnail should be visible while the full-size cover loads");
    assert.ok(!result.blink, "The thumbnail should stay visible until the full-size cover replaces it");
  } finally {
    releaseFullSize();
    await context.close();
  }
}

(async () => {
  const browser = await chromium.launch({ executablePath: "/usr/bin/chromium", args: ["--no-sandbox", "--mute-audio"] });
  try {
    for (const delayed of [false, true]) for (const phone of [false, true]) await measure(browser, phone, delayed);
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
