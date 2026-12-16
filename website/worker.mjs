// Keep the handbook's path, query and browser fragment on the canonical domain.
const origin = 'https://logicrook.dev';
export default {
  fetch(request, env) {
    const url = new URL(request.url);
    if (url.origin !== origin) {
      return Response.redirect(origin + url.pathname + url.search, 308);
    }
    return env.ASSETS.fetch(request);
  }
};
