const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { runInNewContext } = require('node:vm');

const app = { window: {}, location: { origin: 'http://127.0.0.1:47661' }, encodeURIComponent };
runInNewContext(readFileSync(require('node:path').join(__dirname, '../player/web/music-video.js'), 'utf8'), app);
const { embedUrl } = app.window.MusicVideo;
assert.equal(embedUrl('fJ9rUzIMcZQ'),
  'https://www.youtube-nocookie.com/embed/fJ9rUzIMcZQ?autoplay=1&playsinline=1&rel=0&enablejsapi=1&origin=http%3A%2F%2F127.0.0.1%3A47661');
for (const bad of [undefined, 12345678901, 'fJ9rUzIMcZQ\n', 'fJ9rUzIMcZQ?x=1', 'https://youtu.be/fJ9rUzIMcZQ']) {
  assert.equal(embedUrl(bad), null);
}
