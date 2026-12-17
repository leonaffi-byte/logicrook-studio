// Keep the handbook's path, query and browser fragment on the canonical domain.
const origin = 'https://logicrook.dev';
const security = {
  'Strict-Transport-Security': 'max-age=31536000',
  'X-Content-Type-Options': 'nosniff',
  'X-Frame-Options': 'DENY',
  'Referrer-Policy': 'strict-origin-when-cross-origin',
  'Permissions-Policy': 'camera=(), geolocation=(), microphone=()'
};
// Fonts, icons and handbook screenshots have stable names and change rarely.
// Pages, the script and the style sheet keep the default revalidation.
const day = /^\/(assets|guide\/images)\//;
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
    return response;
  }
};
