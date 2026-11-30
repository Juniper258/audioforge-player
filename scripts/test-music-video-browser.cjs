const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { readFileSync } = require('node:fs');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const port = Number(process.env.AF_TEST_PORT || 47701);
const desktop = 'http://127.0.0.1:' + port;
const mobile = 'http://127.0.0.1:' + (port + 1);
const token = 'video-browser-test';
const ticksPerSecond = Number(execFileSync('getconf', ['CLK_TCK']));
const real = { id: process.env.AF_VIDEO_REAL_ID || 'gdZLi9oWNZg', title: 'Dynamite (Official MV)', channel: 'HYBE LABELS' };
const alternate = { id: 'kXYiU_JCYtU', title: 'Numb (Official Music Video)', channel: 'Linkin Park' };
const expectedUrl = (id, origin = desktop) => 'https://www.youtube-nocookie.com/embed/' + id + '?autoplay=1&playsinline=1&rel=0&enablejsapi=1&origin=' + encodeURIComponent(origin);

async function post(path, body, method = 'POST') {
  const response = await fetch(desktop + path, {
    method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
  });
  assert(response.ok, path + ': ' + response.status);
  return response.json();
}

async function mockResolver(page) {
  let selected = null, calls = 0;
  await page.route(/\/api\/(?:l\/)?videos\/\d+$/, async route => {
    calls++;
    if (route.request().method() === 'PUT') selected = route.request().postDataJSON().id;
    await route.fulfill({ json: { videos: [real, alternate, { id: 'bad?id=1' }], selected } });
  });
  return { calls: () => calls, selected: () => selected };
}

function processes() {
  return execFileSync('ps', ['-eo', 'pid=,ppid=,rss=,args='], { encoding: 'utf8' })
    .trim().split('\n').map(line => {
      const [pid, ppid, rss, ...args] = line.trim().split(/\s+/);
      return { pid: Number(pid), ppid: Number(ppid), rss: Number(rss), args: args.join(' ') };
    });
}

function cpuSeconds(processInfo) {
  try {
    const stat = readFileSync('/proc/' + processInfo.pid + '/stat', 'utf8');
    const fields = stat.slice(stat.lastIndexOf(')') + 2).split(' ');
    return (Number(fields[11]) + Number(fields[12])) / ticksPerSecond;
  } catch (error) {
    if (error.code !== 'ENOENT' && error.code !== 'ESRCH') throw error;
    return 0;
  }
}

async function measure(phase, serverPid, browserPid, page) {
  if (!serverPid || !browserPid) return;
  function sample() {
    const list = processes();
    const server = list.find(p => p.pid === serverPid);
    const descendants = new Set([browserPid]);
    for (let size = 0; size !== descendants.size;) {
      size = descendants.size;
      for (const process of list) if (descendants.has(process.ppid)) descendants.add(process.pid);
    }
    const renderers = list.filter(p => descendants.has(p.pid) && p.args.includes('--type=renderer'));
    return { server: { ...server, seconds: cpuSeconds(server) },
      renderers: renderers.map(p => ({ ...p, seconds: cpuSeconds(p) })) };
  }
  const before = sample(), start = performance.now();
  await page.waitForTimeout(3000);
  const elapsed = (performance.now() - start) / 1000, after = sample();
  const cpu = seconds => Number((seconds * 100 / elapsed).toFixed(1));
  const rss = after.renderers.reduce((sum, p) => sum + p.rss, 0);
  const rendererSeconds = after.renderers.reduce((sum, p) =>
    sum + p.seconds - (before.renderers.find(old => old.pid === p.pid)?.seconds || 0), 0);
  console.log(JSON.stringify({ phase, serverRssKiB: after.server.rss,
    serverCpuPct: cpu(after.server.seconds - before.server.seconds),
    rendererRssKiB: rss, rendererCpuPct: cpu(rendererSeconds),
    rendererPids: after.renderers.map(p => p.pid) }));
}

async function assertFrame(page, id) {
  const frame = page.locator('iframe.music-video-frame');
  await frame.waitFor();
  assert.equal(await frame.getAttribute('src'), expectedUrl(id, new URL(page.url()).origin));
  assert.equal(await frame.getAttribute('allow'), 'autoplay; encrypted-media; picture-in-picture; fullscreen');
  assert.equal(await frame.getAttribute('referrerpolicy'), 'strict-origin-when-cross-origin');
  const box = await frame.evaluate(el => {
    const f = el.getBoundingClientRect(), p = el.parentElement.getBoundingClientRect();
    const cover = el.parentElement.querySelector('img, .cov');
    return { fw: f.width, fh: f.height, pw: p.width, ph: p.height, top: f.top - p.top, bottom: p.bottom - f.bottom,
      cover: getComputedStyle(cover).visibility, sibling: !!el.parentElement.parentElement.querySelector('.music-video-controls') };
  });
  assert(Math.abs(box.fw - box.pw) < 1.5);
  assert(Math.abs(box.fw / box.fh - 16 / 9) < 0.02);
  assert(Math.abs(box.top - box.bottom) < 1.5);
  assert.equal(box.cover, 'hidden');
  assert.equal(box.sibling, false);
}

async function pick(page, trigger, name) {
  await trigger.click();
  await page.getByRole('button', { name }).click();
}

async function main() {
  const { AF_VIDEO_SERVER_PID, AF_CHROMIUM } = process.env;
  const serverPid = Number(AF_VIDEO_SERVER_PID);
  const tracks = await (await fetch(desktop + '/api/tracks')).json();
  assert(tracks.length >= 2);
  const ids = tracks.map(track => track.id);
  await post('/api/settings', { lang: 'en', remote_on: true, remote_token: token, music_videos: true }, 'PUT');
  await post('/api/play', { ids, paused: true, shuffle: false });
  const browser = await chromium.launch({
    executablePath: AF_CHROMIUM || '/usr/bin/chromium',
    args: ['--mute-audio', '--no-sandbox', '--autoplay-policy=no-user-gesture-required']
  });
  try {
    const root = processes().find(p => p.ppid === process.pid && p.args.includes('--mute-audio'));
    const pc = await browser.newPage({ viewport: { width: 1400, height: 880 } });
    pc.setDefaultTimeout(9000);
    const resolver = await mockResolver(pc);
    const errors = [];
    pc.on('pageerror', error => errors.push(error.message));
    const page = await pc.goto(desktop);
    assert.equal(page.headers()['content-security-policy'], 'frame-src https://www.youtube-nocookie.com');
    await pc.locator('#nt').waitFor();
    await pc.locator('#q').fill('Song 2');
    await pc.locator('#view').getByText('Song 2', { exact: true }).waitFor();
    await pc.locator('#q').fill('no such track');
    await pc.locator('#view').getByText(/Nothing matches/).waitFor();
    const recap = pc.waitForResponse(res => res.url() === desktop + '/api/recap');
    await pc.locator('[data-go="stats"]').click();
    assert.equal((await recap).status(), 200);
    await pc.getByRole('heading', { name: 'Recap', exact: true }).waitFor();
    const first = await pc.evaluate(() => S.track.id);
    await post('/api/lyrics/' + first, { text: '[00:00.10]The lantern hums in a paper tower' }, 'PUT');
    await pc.locator('#blyr').click();
    await pc.locator('#lyfs').getByText('The lantern hums in a paper tower', { exact: true }).waitFor();
    await pc.keyboard.press('Escape');
    assert.equal(resolver.calls(), 0);
    assert.equal(await pc.locator('iframe.music-video-frame').count(), 0);
    await pc.locator('#bnpv').click();
    const video = pc.locator('#npvid');
    await video.waitFor();
    assert.equal(await pc.locator('.music-video-controls').count(), 0);
    await measure('before', serverPid, root?.pid, pc);
    await post('/api/control/toggle', {});
    await pc.waitForFunction(() => S.track && !S.paused);
    const isEmbed = request => request.url() === expectedUrl(real.id);
    const request = pc.waitForRequest(isEmbed);
    const response = pc.waitForResponse(res => isEmbed(res.request()));
    await pick(pc, video, 'Watch music video');
    await assertFrame(pc, real.id);
    if (process.env.AF_SHOT_DIR) await pc.screenshot({ path: process.env.AF_SHOT_DIR + '/pc-video.png' });
    assert.equal((await request).headers()['referer'], desktop + '/');
    assert.equal((await response).status(), 200);
    const iframe = pc.frameLocator('iframe.music-video-frame');
    const media = iframe.locator('video').first();
    await media.waitFor({ state: 'attached', timeout: 18000 });
    await pc.locator('#rbody').evaluate(el => { el.scrollTop = 0; });
    try {
      await media.evaluate(el => new Promise((resolve, reject) => {
        if (el.currentTime > 0 && el.videoWidth) { resolve(); return; }
        const expires = setTimeout(() => reject(new Error('YouTube media did not advance')), 15000);
        const progressed = () => {
          if (el.currentTime > 0 && el.videoWidth) { clearTimeout(expires); resolve(); }
        };
        el.addEventListener('timeupdate', progressed);
        el.addEventListener('timeupdate', () => {
          if (el.currentTime > 0 && el.videoWidth) el.removeEventListener('timeupdate', progressed);
        });
      }));
    } catch (error) {
      console.error('YouTube response:', await iframe.locator('body').innerText(),
        await media.evaluate(el => ({ width: el.videoWidth, time: el.currentTime, state: el.readyState })));
      throw error;
    }
    assert.doesNotMatch(await iframe.locator('body').innerText(), /Error 153/);
    await measure('playing', serverPid, root?.pid, pc);
    await pick(pc, video, 'Back to the song');
    assert.equal(await pc.locator('iframe.music-video-frame').count(), 0);
    const state = await (await fetch(desktop + '/api/state')).json();
    assert.equal(state.paused, true);
    await measure('closed', serverPid, root?.pid, pc);
    await pc.route('https://www.youtube-nocookie.com/embed/**', route => route.fulfill({ body: 'Fixture' }));
    await pick(pc, video, 'Watch music video');
    console.log('Desktop fixture mounted');
    await video.click();
    await pc.getByRole('button', { name: 'Choose video' }).click();
    assert.equal(await pc.locator('.music-video-choice img').count(), 2);
    await pc.getByRole('button', { name: 'Another video' }).click();
    await assertFrame(pc, alternate.id);
    await pc.waitForFunction(() => !document.querySelector('.music-video-choice img'));
    assert.equal(resolver.selected(), alternate.id);
    const currentId = await pc.evaluate(() => S.track.id);
    await post('/api/play', { ids: [ids.find(id => id !== currentId)], paused: true });
    await pc.waitForFunction(() => !document.querySelector('iframe.music-video-frame'));
    await video.waitFor();
    assert.equal(await pc.locator('#npVideoArt.video-active').count(), 0);
    assert.deepEqual(errors, []);

    console.log('Desktop fixture lifecycle passed');
    const phone = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
    phone.setDefaultTimeout(9000);
    await mockResolver(phone);
    await phone.route('https://www.youtube-nocookie.com/embed/**', route => route.fulfill({ body: 'Fixture' }));
    phone.on('pageerror', error => errors.push(error.message));
    await phone.goto(mobile + '/listen?k=' + token + '#song=' + ids[0], { waitUntil: 'domcontentloaded' });
    await phone.locator('#listBody [data-i="0"]').click();
    assert.equal(await phone.locator('.music-video-controls').count(), 0);
    await phone.locator('#devBtn').click();
    await phone.getByRole('button', { name: /Watch music video|Ver videoclip/ }).waitFor();
    await phone.keyboard.press('Escape');
    await phone.locator('#devClose').click();
    const phoneEmbed = phone.waitForRequest(req => req.url() === expectedUrl(real.id, mobile));
    await pick(phone, phone.locator('#devBtn'), /Watch music video|Ver videoclip/);
    await assertFrame(phone, real.id);
    if (process.env.AF_SHOT_DIR) await phone.screenshot({ path: process.env.AF_SHOT_DIR + '/phone-video.png' });
    await pick(phone, phone.locator('#devBtn'), /Back to the song|Volver a la canci.n/);
    assert.equal(await phone.locator('iframe.music-video-frame').count(), 0);
    if (process.env.AF_SHOT_DIR) await phone.screenshot({ path: process.env.AF_SHOT_DIR + '/phone-song.png' });
    await pick(phone, phone.locator('#devBtn'), /Watch music video|Ver videoclip/);
    await assertFrame(phone, real.id);
    assert.equal((await phoneEmbed).headers()['referer'], mobile + '/');
    await phone.locator('#now [data-back]').click();
    assert.equal(await phone.locator('iframe.music-video-frame').count(), 0);
    assert.deepEqual(errors, []);
    console.log('Chromium muted: real YouTube played, desktop and mobile lifecycle passed');
  } finally {
    await browser.close();
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
