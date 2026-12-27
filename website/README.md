# LogicRook Studio website

[logicrook.dev](https://logicrook.dev/) hosts the [interactive demo](https://logicrook.dev/#try), [handbook](https://logicrook.dev/guide/), [videos](https://logicrook.dev/videos/), [counter lab](https://logicrook.dev/labs/basys-3/) and links to the [GitHub releases](https://github.com/leonaffi-byte/logicrook-studio/releases).

## Preview a change

From the repository root, use Python 3.11 or later and Node.js 22 or later.

```sh
python website/build.py --without-films
node --check website/src/studio.js
node website/test.mjs --without-films
python -m http.server 8137 --bind 127.0.0.1 --directory website/dist
```

Visit [the local site](http://127.0.0.1:8137/). Try the clock controls, change the increment in the counter, switch screenshots, open a lesson and check the handbook, lab and download links. The local server serves files directly. The Node test exercises the domain redirects, response headers and local links separately. Run it after the build so it can check the generated pages. Leave out `--without-films` in both commands to include the videos. The first build then downloads about 260 MB.

## Where to make changes

| Change | Update |
|---|---|
| Release or download | [Homepage](src/index.html) and the matching GitHub release. Keep the archive names, checksum link and version consistent. |
| Demo or measurements | [Interaction code](src/studio.js) and the initial values in the homepage. The build times come from the [ECP5 trials](../results/external-ecp5-2026-12-14/runs.csv). The lab page reuses the homepage demo and icons. The build copies the blocks between the `demo` and `symbols` comment markers. |
| Videos | [lessons.json](src/videos/lessons.json) holds the title, length, spoken text and checksum of every lesson, and the YouTube video of every chapter. The build writes the overview, one page per lesson and the training kit from it. The captions (`.vtt`), a 1280 by 720 WebP poster and a 640 by 360 `-small.webp` preview are in [videos](src/videos). The project files are in the [training kit](../training/README.md). The films are attached to the GitHub release named in lessons.json. The build downloads the missing ones into the media folder, which Git ignores, and compares the checksums. They are H.264 at 1920 by 1080 with AAC sound, start with their index (`-movflags +faststart`) and must stay below the 25 MiB limit of Cloudflare. [moved.mjs](moved.mjs) sends links to older videos to the lesson on the same topic. |
| Counter lab | [Lab page](src/labs/basys-3/index.html). The desktop steps follow the [generated panel counter](../gui/src/virtual_fpga/panel.rs). Update the answer key if that counter changes. |
| Layout and themes | [Style sheet](src/style.css) |
| Web fonts | Run the [font script](fonts.py) after the application fonts change. It needs fonttools and brotli. Commit the subset files it writes. The code font omits ligatures so that HDL operators stay as typed. |
| Link preview image | Render the [card template](social-card.html) at 1200 by 630 and save it over the [preview image](src/social.png). |
| Handbook, screenshots and fonts | Follow the [handbook maintenance map](../docs/guide/map.md) and rebuild. The [build script](build.py) includes the notices and links source references to GitHub. |
| Domain, redirects or headers | [Worker](worker.mjs), [hostnames](wrangler.jsonc), [tests](test.mjs), the canonical URL of each page, [robots.txt](src/robots.txt), [sitemap](src/sitemap.xml) and the repository homepage. The Worker adds the security headers and a one-day cache lifetime for fonts, icons, handbook screenshots and videos. It also answers byte ranges for the videos, which Safari needs. |
| New page | Add the file under src, copy it in the [build script](build.py) and list it in the [sitemap](src/sitemap.xml). Unknown paths show the [missing page](src/404.html). |

## Publish

Cloudflare serves the static files and handles the four hostnames. The Worker redirects HTTP, both www hosts and logicrook.com to HTTPS on logicrook.dev with status 308. Path and query strings are preserved.

Publishing is separate from pushing a Git commit. Build from a clean checkout with `python website/build.py --revision <published-commit>` so the guide links to the matching source revision. Build and test with the films, so leave out `--without-films`. From the website directory run `wrangler deploy --dry-run`, then `wrangler deploy` using the Cloudflare account that owns both domains. Verify the public homepage, a handbook deep link, the video page, the lab, a missing path and the redirects. Keep the generated dist directory and local Wrangler state out of Git.
