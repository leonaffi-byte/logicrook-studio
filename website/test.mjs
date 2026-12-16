import handler from './worker.mjs';
import { strict as assert } from 'node:assert';
import { readFileSync } from 'node:fs';
const {routes} = JSON.parse(readFileSync(new URL('./wrangler.jsonc', import.meta.url)));
assert.equal(routes.length, 4);
for (const {pattern} of routes) {
  for (const scheme of ['http', 'https']) {
    for (const path of ['/', '/guide/?from=git&v=2', '/icons/file%20one.svg', '//example.org/']) {
      const req = new Request(scheme + '://' + pattern + path);
      const res = await handler.fetch(req, { ASSETS: {fetch: x => new Response(x.url)} });
      const expected = 'https://logicrook.dev' + path;
      if (req.url === expected) {
        assert.equal(res.status, 200);
        assert.equal(await res.text(), expected);
      } else {
        assert.equal(res.status, 308);
        assert.equal(res.headers.get('Location'), expected);
      }
    }
  }
}
console.log('32 host, protocol, path and query cases passed');
