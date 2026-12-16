# LogicRook Studio website

[logicrook.dev](https://logicrook.dev/) hosts the [interactive demo](https://logicrook.dev/#try), [handbook](https://logicrook.dev/guide/) and links to the [GitHub releases](https://github.com/leonaffi-byte/logicrook-studio/releases).

## Preview a change

From the repository root, use Python 3.11 or later and Node.js 22 or later.

```sh
python website/build.py
node --check website/src/studio.js
node website/test.mjs
python -m http.server 8137 --bind 127.0.0.1 --directory website/dist
```

Visit [the local site](http://127.0.0.1:8137/). Try the clock controls, switch screenshots and check the handbook and download links. The local server serves files directly. The Node test exercises the domain redirects separately.

## Where to make changes

| Change | Update |
|---|---|
| Release or download | [Homepage](src/index.html) and the matching GitHub release. Keep the archive names, checksum link and version consistent. |
| Demo or measurements | [Interaction code](src/studio.js) and the initial values in the homepage. The build times come from the [ECP5 trials](../results/external-ecp5-2026-12-14/runs.csv). |
| Layout and themes | [Style sheet](src/style.css) |
| Handbook, screenshots and fonts | Follow the [handbook maintenance map](../docs/guide/map.md) and rebuild. The [build script](build.py) includes the notices and links source references to GitHub. |
| Domain or redirects | [Worker](worker.mjs), [hostnames](wrangler.jsonc), [redirect tests](test.mjs), both canonical URLs, [robots.txt](src/robots.txt), [sitemap](src/sitemap.xml) and the repository homepage. |

## Publish

Cloudflare serves the static files and handles the four hostnames. The Worker redirects HTTP, both www hosts and logicrook.com to HTTPS on logicrook.dev with status 308. Path and query strings are preserved.

Publishing is separate from pushing a Git commit. Build from a clean checkout with `python website/build.py --revision <published-commit>` so the guide links to the matching source revision. Run the tests above. From the website directory run `wrangler deploy --dry-run`, then `wrangler deploy` using the Cloudflare account that owns both domains. Verify the public homepage, a handbook deep link and the redirects. Keep the generated dist directory and local Wrangler state out of Git.
