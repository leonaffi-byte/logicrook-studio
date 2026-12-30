import moved from './moved.mjs';
// Keep the handbook's path, query and browser fragment on the canonical domain.
const origin = 'https://logicrook.dev';
// The hashes belong to the inline scripts of the pages. test.mjs compares them.
// Cloudflare adds its visitor statistics to the pages: a script of its own that reports to /cdn-cgi/ on this site.
const csp = [
  "default-src 'none'",
  "script-src 'self' 'sha256-DXm7kK0gBHzbvDvy8y1voYpjDpEoC8O4g96ThRbsBL4=' 'sha256-f3fCGxKxE3RV0c9nxAl9sAinQCdo0X5jZMX92d4/yA0=' https://static.cloudflareinsights.com",
  "connect-src 'self'",
  "script-src-attr 'unsafe-hashes' 'sha256-Ul1RMxNBbPGH9E+ofhdT7m0RVSwiCXU33cMrTtNPpo8='",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data:",
  "media-src 'self'",
  "font-src 'self'",
  "object-src 'none'",
  "base-uri 'none'",
  "form-action 'none'",
  "frame-ancestors 'none'",
  'upgrade-insecure-requests'
].join('; ');
const security = {
  'Strict-Transport-Security': 'max-age=31536000',
  'Content-Security-Policy': csp,
  'X-Content-Type-Options': 'nosniff',
  'X-Frame-Options': 'DENY',
  'Referrer-Policy': 'strict-origin-when-cross-origin',
  'Permissions-Policy': 'camera=(), geolocation=(), microphone=()'
};
// Fonts, icons, handbook screenshots and videos have stable names and change rarely.
// Pages, the script and the style sheet keep the default revalidation.
const day = /^\/(assets|guide\/images|videos)\/[^/]+\.\w+$/;
// Safari plays a video only if the server answers byte ranges. The static files do not.
async function bytes(request, response) {
  response.headers.set('Accept-Ranges', 'bytes');
  const range = /^bytes=(\d*)-(\d*)$/.exec(request.headers.get('Range') ?? '');
  const known = request.headers.get('If-Range');
  if (request.method !== 'GET' || !range || !(range[1] || range[2])) return response;
  if (known && known !== response.headers.get('ETag')) return response;
  const body = await response.arrayBuffer();
  const size = body.byteLength;
  const first = range[1] ? Number(range[1]) : Math.max(size - Number(range[2]), 0);
  const last = range[1] && range[2] ? Math.min(Number(range[2]), size - 1) : size - 1;
  const {headers} = response;
  if (first > last) {
    headers.set('Content-Range', `bytes */${size}`);
    headers.set('Content-Length', '0');
    return new Response(null, {status: 416, headers});
  }
  headers.set('Content-Range', `bytes ${first}-${last}/${size}`);
  headers.set('Content-Length', String(last - first + 1));
  return new Response(new Uint8Array(body, first, last - first + 1), {status: 206, headers});
}
export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.origin !== origin) {
      return new Response(null, {status: 308, headers: {...security, Location: origin + url.pathname + url.search}});
    }
    const lesson = moved.get(/^\/videos\/([^/]+)\.mp4$/.exec(url.pathname)?.[1]);
    if (lesson) return new Response(null, {status: 301, headers: {...security, Location: `${origin}/videos/${lesson}/`}});
    const found = await env.ASSETS.fetch(request);
    const response = new Response(found.body, found);
    for (const [name, value] of Object.entries(security)) response.headers.set(name, value);
    if (found.ok && day.test(url.pathname)) response.headers.set('Cache-Control', 'public, max-age=86400');
    return found.status === 200 && url.pathname.endsWith('.mp4') ? bytes(request, response) : response;
  }
};
