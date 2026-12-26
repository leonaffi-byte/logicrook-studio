"""Build logicrook.dev with the illustrated handbook from this checkout."""
import argparse
from pathlib import Path
import re
from shutil import copyfile
from urllib.parse import unquote

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--revision", default="main", help="GitHub ref for handbook source links")
version = parser.parse_args().revision
if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", version):
    parser.error("Expected a commit hash, tag or simple branch name")

project = Path(__file__).resolve().parent
root = project.parent
web = project / "dist"
web.mkdir(exist_ok=True)
for name in ("index.html", "404.html", "style.css", "studio.js", "sitemap.xml", "robots.txt", "social.png"):
    copyfile(project / "src" / name, web / name)


def shared(name, page):
    """Return the block between <!--name--> and <!--/name--> on the homepage."""
    start, end = f"<!--{name}-->", f"<!--/{name}-->"
    if page.count(start) != 1 or page.count(end) != 1:
        raise ValueError(f"Expected one {name} block on the homepage")
    return page[page.index(start) + len(start):page.index(end)].strip("\n")


# Pages below the root reuse the homepage icons, and the lab its counter demo,
# so the controls and the model in studio.js cannot drift apart.
home = (project / "src/index.html").read_text(encoding="utf-8")
for page, blocks in (("labs/basys-3/index.html", ("symbols", "demo")), ("videos/index.html", ("symbols",))):
    text = (project / "src" / page).read_text(encoding="utf-8")
    for name in blocks:
        marker = f"<!--{name}-->"
        if text.count(marker) != 1:
            raise ValueError(f"{page} needs one {marker}")
        text = text.replace(marker, shared(name, home))
    (web / page).parent.mkdir(parents=True, exist_ok=True)
    (web / page).write_text(text, encoding="utf-8", newline="\n")
source = root / "docs/guide"
assets = web / "assets"
guide = web / "guide"
repo = "https://github.com/leonaffi-byte/logicrook-studio"
assets.mkdir(parents=True, exist_ok=True)
(guide / "images").mkdir(parents=True, exist_ok=True)

for file in ("app.svg", "mark-light.svg", "mark-dark.svg", "logo-dark.svg"):
    copyfile(root / "gui/assets/brand" / file, assets / file)
for file in ("Inter-OFL.txt", "JetBrainsMono-OFL.txt"):
    copyfile(root / "gui/assets/fonts" / file, assets / file)
# Subset WOFF2 copies of the application fonts. Regenerate them with fonts.py.
for file in ("Inter-Regular.woff2", "Inter-SemiBold.woff2", "JetBrainsMono-Regular.woff2"):
    copyfile(project / "src/fonts" / file, assets / file)
for file in ("Inter-Regular.ttf", "Inter-SemiBold.ttf", "JetBrainsMono-Regular.ttf"):
    (assets / file).unlink(missing_ok=True)
copyfile(root / "licenses/ISC.txt", assets / "ISC.txt")

(web / "videos").mkdir(exist_ok=True)
for file in sorted((project / "src/videos").iterdir()):
    if file.suffix in (".mp4", ".webp"):
        copyfile(file, web / "videos" / file.name)


def link(match):
    attr, path = match.groups()
    if path.startswith("images/"):
        image = (source / path).resolve(strict=True)
        if image.parent != source / "images" or image.suffix != ".png":
            raise ValueError(f"Unexpected guide asset {path}")
        copyfile(image, guide / path)
        return match[0]
    if path.startswith(("#", "https:", "http:")):
        return match[0]
    if path.startswith("../../gui/assets/brand/") and path.endswith(".svg"):
        url = "../assets/" + path.rsplit("/", 1)[1]
    else:
        rel, _, anchor = path.partition("#")
        file = (source / unquote(rel)).resolve(strict=True)
        kind = "tree" if file.is_dir() else "blob"
        url = f"{repo}/{kind}/{version}/" + file.relative_to(root).as_posix()
        if anchor:
            url += "#" + anchor
    return f'{attr}="{url}"'

html = re.sub(r'(href|src)="([^"]+)"', link, (source / "index.html").read_text(encoding="utf-8"))
html = html.replace('id="brand" href="#README" aria-label="LogicRook Studio handbook home"', 'id="brand" href="../" aria-label="LogicRook Studio home"')
html = html.replace("</style>", ":root{--link:#6234bd;--dark:#1e2028;--ink:#212129;--dim:#555464}</style>")
html = html.replace("<head>", '''<head>
  <link rel="canonical" href="https://logicrook.dev/guide/">
  <meta property="og:url" content="https://logicrook.dev/guide/">
  <meta name="description" content="The LogicRook Studio handbook. Set up devices, write and simulate HDL, run a first FPGA build, read timing reports and use the command line.">
  <meta property="og:type" content="article">
  <meta property="og:title" content="LogicRook Studio handbook">
  <meta property="og:description" content="Set up devices, write and simulate HDL, run a first FPGA build and read timing reports.">
  <meta property="og:image" content="https://logicrook.dev/social.png">
  <meta name="twitter:card" content="summary_large_image">''', 1)
# The handbook is one long page. Let the browser fetch screenshots as a reader
# reaches them. The first one stays eager because it is above the fold.
first = True
def lazy(match):
    global first
    if first:
        first = False
        return match[0]
    return match[0].replace("<img ", '<img loading="lazy" decoding="async" ', 1)
html = re.sub(r'<img src="images/[^>]*>', lazy, html)
(guide / "index.html").write_text(html, encoding="utf-8", newline="\n")
print("Imported handbook and licensed assets at", version)
