import handler from './worker.mjs';
import { strict as assert } from 'node:assert';
import { existsSync, readFileSync } from 'node:fs';
const {routes, assets} = JSON.parse(readFileSync(new URL('./wrangler.jsonc', import.meta.url)));
assert.equal(routes.length, 4);
assert.equal(assets.not_found_handling, '404-page');
const env = { ASSETS: {fetch: x => new Response(x.url, {
  status: x.url.endsWith('/missing') ? 404 : 200,
  headers: {'Cache-Control': 'public, max-age=0, must-revalidate', ETag: '"a"'}
})} };
let cases = 0;
for (const {pattern} of routes) {
  for (const scheme of ['http', 'https']) {
    for (const path of ['/', '/guide/?from=git&v=2', '/icons/file%20one.svg', '//example.org/']) {
      const req = new Request(scheme + '://' + pattern + path);
      const res = await handler.fetch(req, env);
      const expected = 'https://logicrook.dev' + path;
      if (req.url === expected) {
        assert.equal(res.status, 200);
        assert.equal(await res.text(), expected);
      } else {
        assert.equal(res.status, 308);
        assert.equal(res.headers.get('Location'), expected);
      }
      assert.equal(res.headers.get('X-Content-Type-Options'), 'nosniff');
      assert.match(res.headers.get('Strict-Transport-Security'), /^max-age=\d+$/);
      ++cases;
    }
  }
}
console.log(cases + ' host, protocol, path and query cases passed');

// Long-lived caching is limited to stable assets that were found.
const cache = async path => (await handler.fetch(new Request('https://logicrook.dev' + path), env)).headers.get('Cache-Control');
assert.equal(await cache('/assets/Inter-Regular.woff2'), 'public, max-age=86400');
assert.equal(await cache('/guide/images/chip.png'), 'public, max-age=86400');
assert.equal(await cache('/videos/1.mp4'), 'public, max-age=86400');
assert.equal(await cache('/style.css'), 'public, max-age=0, must-revalidate');
assert.equal(await cache('/labs/basys-3/'), 'public, max-age=0, must-revalidate');
assert.equal(await cache('/assets/missing'), 'public, max-age=0, must-revalidate');
const missing = await handler.fetch(new Request('https://logicrook.dev/assets/missing'), env);
assert.equal(missing.status, 404);
console.log('Cache and missing-page cases passed');

// Browsers seek in a video with byte ranges. The body of each test response is its own URL.
const video = 'https://logicrook.dev/videos/1.mp4';
for (const [headers, status, text, range] of [
  [{}, 200, video, null],
  [{Range: 'bytes=0-4'}, 206, 'https', 'bytes 0-4/34'],
  [{Range: 'bytes=30-'}, 206, '.mp4', 'bytes 30-33/34'],
  [{Range: 'bytes=30-99'}, 206, '.mp4', 'bytes 30-33/34'],
  [{Range: 'bytes=-4'}, 206, '.mp4', 'bytes 30-33/34'],
  [{Range: 'bytes=-99'}, 206, video, 'bytes 0-33/34'],
  [{Range: 'bytes=34-'}, 416, '', 'bytes */34'],
  [{Range: 'bytes=-0'}, 416, '', 'bytes */34'],
  [{Range: 'bytes=-'}, 200, video, null],
  [{Range: 'bytes=0-1,3-4'}, 200, video, null],
  [{Range: 'bytes=0-4', 'If-Range': '"a"'}, 206, 'https', 'bytes 0-4/34'],
  [{Range: 'bytes=0-4', 'If-Range': '"old"'}, 200, video, null]
]) {
  const res = await handler.fetch(new Request(video, {headers}), env);
  assert.equal(res.status, status, JSON.stringify(headers));
  assert.equal(res.headers.get('Content-Range'), range);
  assert.equal(res.headers.get('Accept-Ranges'), 'bytes');
  assert.equal(await res.text(), text);
}
const page = await handler.fetch(new Request('https://logicrook.dev/', {headers: {Range: 'bytes=0-4'}}), env);
assert.equal(page.status, 200);
console.log('Video range cases passed');

// After a build, every page in the sitemap and each local link on the new pages must exist.
const dist = new URL('./dist/', import.meta.url);
if (existsSync(dist)) {
  const file = path => new URL('.' + path + (path.endsWith('/') ? 'index.html' : ''), dist);
  const sitemap = readFileSync(new URL('./sitemap.xml', dist), 'utf8');
  const pages = [...sitemap.matchAll(/<loc>https:\/\/logicrook\.dev([^<]*)<\/loc>/g)].map(m => m[1]);
  assert.ok(pages.includes('/labs/basys-3/'));
  let links = 0;
  for (const page of [...pages, '/404.html']) {
    assert.ok(existsSync(file(page)), 'Missing page ' + page);
    const html = readFileSync(file(page), 'utf8');
    assert.ok(!/<!--\/?(symbols|demo)-->/.test(html) || page === '/', 'Unfilled block on ' + page);
    for (const [, ref] of html.matchAll(/(?:href|src|poster)="([^"#:]+)(?:#[^"]*)?"/g)) {
      const target = new URL(ref, 'https://logicrook.dev' + page).pathname;
      assert.ok(existsSync(file(decodeURIComponent(target))), page + ' links to missing ' + ref);
      ++links;
    }
    for (const [, name] of html.matchAll(/data-video="([^"]+)"/g)) {
      for (const type of ['.mp4', '.webp']) assert.ok(existsSync(file('/videos/' + name + type)), 'Missing ' + name + type);
    }
  }
  console.log(pages.length + ' sitemap pages and ' + links + ' local links exist');
}
