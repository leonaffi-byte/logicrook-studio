// Keep the handbook's path, query and browser fragment on the canonical domain.
const origin = 'https://logicrook.dev';
const security = {
  'Strict-Transport-Security': 'max-age=31536000',
  'X-Content-Type-Options': 'nosniff',
  'X-Frame-Options': 'DENY',
  'Referrer-Policy': 'strict-origin-when-cross-origin',
  'Permissions-Policy': 'camera=(), geolocation=(), microphone=()'
};
// Fonts, icons, handbook screenshots and videos have stable names and change rarely.
// Pages, the script and the style sheet keep the default revalidation.
const day = /^\/(assets|guide\/images|videos)\/./;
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
    const found = await env.ASSETS.fetch(request);
    const response = new Response(found.body, found);
    for (const [name, value] of Object.entries(security)) response.headers.set(name, value);
    if (found.ok && day.test(url.pathname)) response.headers.set('Cache-Control', 'public, max-age=86400');
    return found.status === 200 && url.pathname.endsWith('.mp4') ? bytes(request, response) : response;
  }
};
