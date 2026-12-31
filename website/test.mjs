import handler from './worker.mjs';
import moved from './moved.mjs';
import { strict as assert } from 'node:assert';
import { createHash } from 'node:crypto';
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
const {routes, assets} = JSON.parse(readFileSync(new URL('./wrangler.jsonc', import.meta.url)));
assert.equal(routes.length, 4);
assert.equal(assets.not_found_handling, '404-page');
const env = { ASSETS: {fetch: x => new Response(x.url, {
  status: x.url.endsWith('/missing') ? 404 : 200,
  headers: {'Cache-Control': 'public, max-age=0, must-revalidate', ETag: '"a"'}
})} };
function assertSecurityHeaders(res) {
  assert.equal(res.headers.get('X-Content-Type-Options'), 'nosniff');
  assert.equal(res.headers.get('X-Frame-Options'), 'DENY');
  assert.match(res.headers.get('Strict-Transport-Security'), /^max-age=\d+$/);
  const csp = res.headers.get('Content-Security-Policy');
  assert.ok(csp, 'Missing Content-Security-Policy header');
  const directives = Object.fromEntries(
    csp.split(';').map(part => part.trim()).filter(Boolean).map(part => {
      const [name, ...rest] = part.split(/\s+/);
      return [name, rest.join(' ')];
    })
  );
  assert.equal(directives['default-src'], "'none'");
  assert.equal(directives['object-src'], "'none'");
  assert.equal(directives['base-uri'], "'none'");
  assert.equal(directives['form-action'], "'none'");
  assert.equal(directives['frame-ancestors'], "'none'");
  assert.equal(directives['img-src'], "'self' data:");
  assert.equal(directives['font-src'], "'self'");
  assert.ok('upgrade-insecure-requests' in directives);
  assert.ok(directives['script-src']?.includes("'self'"));
  assert.ok(!directives['script-src'].includes("'unsafe-inline'"));
  assert.ok(!directives['script-src'].includes("'unsafe-eval'"));
}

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
      assertSecurityHeaders(res);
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
assert.equal(await cache('/videos/'), 'public, max-age=0, must-revalidate');
assert.equal(await cache('/videos/1-lesson/'), 'public, max-age=0, must-revalidate');
assert.equal(await cache('/videos/1-lesson.vtt'), 'public, max-age=86400');
assert.equal(await cache('/style.css'), 'public, max-age=0, must-revalidate');
assert.equal(await cache('/labs/basys-3/'), 'public, max-age=0, must-revalidate');
assert.equal(await cache('/assets/missing'), 'public, max-age=0, must-revalidate');
const missing = await handler.fetch(new Request('https://logicrook.dev/assets/missing'), env);
assert.equal(missing.status, 404);
assertSecurityHeaders(missing);
console.log('Cache, security headers and missing-page cases passed');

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

// Files of the first set of videos lead to the lesson on the same topic.
for (const [old, lesson] of moved) {
  const res = await handler.fetch(new Request('https://logicrook.dev/videos/' + old + '.mp4'), env);
  assert.equal(res.status, 301);
  assert.equal(res.headers.get('Location'), 'https://logicrook.dev/videos/' + lesson + '/');
  assertSecurityHeaders(res);
}
assert.equal((await handler.fetch(new Request('https://logicrook.dev/videos/constructor.mp4'), env)).status, 200);

// After a build, every page in the sitemap and each local link on the new pages must exist.
const dist = new URL('./dist/', import.meta.url);
const withFilms = !process.argv.includes('--without-films');
if (existsSync(dist)) {
  const file = path => new URL('.' + path + (path.endsWith('/') ? 'index.html' : ''), dist);
  const sitemap = readFileSync(new URL('./sitemap.xml', dist), 'utf8');
  const pages = [...sitemap.matchAll(/<loc>https:\/\/logicrook\.dev([^<]*)<\/loc>/g)].map(m => m[1]);
  assert.ok(pages.includes('/labs/basys-3/'));
  assert.ok(pages.includes('/videos/'));
  let links = 0;
  const policy = (await handler.fetch(new Request('https://logicrook.dev/'), env)).headers.get('Content-Security-Policy');
  const allowed = code => policy.includes("'sha256-" + createHash('sha256').update(code).digest('base64') + "'");
  for (const page of [...pages, '/404.html']) {
    assert.ok(existsSync(file(page)), 'Missing page ' + page);
    const html = readFileSync(file(page), 'utf8');
    for (const [, attributes, code] of html.matchAll(/<script([^>]*)>([^]*?)<\/script>/g)) {
      if (code && !attributes.includes('ld+json')) assert.ok(allowed(code), 'worker.mjs lacks the hash of an inline script on ' + page);
    }
    for (const [, code] of html.matchAll(/ on[a-z]+="([^"]*)"/g)) assert.ok(allowed(code), 'worker.mjs lacks the hash of ' + code + ' on ' + page);
    assert.ok(!/<!--\/?(symbols|demo)-->/.test(html) || page === '/', 'Unfilled block on ' + page);
    for (const [, ref] of html.matchAll(/(?:href|src|poster)="([^"#:]+)(?:#[^"]*)?"/g)) {
      const target = new URL(ref, 'https://logicrook.dev' + page).pathname;
      if (target.endsWith('.mp4') && !withFilms) continue;
      assert.ok(existsSync(file(decodeURIComponent(target))), page + ' links to missing ' + ref);
      ++links;
    }
    const ids = new Set([...html.matchAll(/ id="([^"]+)"/g)].map(m => m[1]));
    for (const [, id] of html.matchAll(/ href="#([^"]+)"/g)) assert.ok(ids.has(id), 'No section ' + id + ' on ' + page);
    assert.ok(!html.includes('{{'), 'Empty placeholder on ' + page);
  }
  const {chapters} = JSON.parse(readFileSync(new URL('./src/videos/lessons.json', import.meta.url), 'utf8'));
  const lessons = chapters.flatMap(chapter => chapter.lessons);
  const overview = readFileSync(file('/videos/'), 'utf8');
  assert.ok(overview.includes(lessons.length + ' lessons'));
  assert.ok(!overview.includes('youtube.com/watch?v="'), 'Empty YouTube chapter link rendered');
  const ytLinks = [...overview.matchAll(/https:\/\/www\.youtube\.com\/watch\?v=([^"]+)/g)].map(m => m[1]);
  assert.deepEqual(ytLinks, chapters.filter(c => c.youtube).map(c => c.youtube), 'Chapter YouTube links differ');
  assert.deepEqual([...overview.matchAll(/<li id="([^"]+)"><a href="([^"]+)\/"/g)].map(m => [m[1], m[2]]), lessons.map(l => [l.id, l.id]), 'The page and the lessons differ');
  assert.deepEqual([...moved].sort(), lessons.flatMap(l => l.was.map(old => [old, l.id])).sort(), 'moved.mjs and lessons.json differ');
  for (const {id, steps, seconds} of lessons) {
    assert.ok(pages.includes('/videos/' + id + '/'), 'The sitemap lacks ' + id);
    assert.ok(readFileSync(file('/videos/' + id + '.vtt'), 'utf8').startsWith('WEBVTT'));
    assert.ok(steps.length && steps.every((step, i) => step.start < seconds && (!i || step.start > steps[i - 1].start)), 'Wrong times in ' + id);
  }
  if (withFilms) {
    const films = readdirSync(new URL('./videos/', dist)).filter(name => name.endsWith('.mp4'));
    assert.deepEqual(films.sort(), lessons.map(l => l.id + '.mp4').sort(), 'The lessons and the films differ');
    for (const name of films) assert.ok(statSync(new URL('./videos/' + name, dist)).size < 25 * 1024 * 1024, name + ' is too large');
  }
  console.log(pages.length + ' sitemap pages and ' + links + ' local links exist');
}
