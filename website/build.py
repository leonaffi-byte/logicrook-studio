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
for name in ("index.html", "style.css", "studio.js", "sitemap.xml", "robots.txt"):
    copyfile(project / "src" / name, web / name)
source = root / "docs/guide"
assets = web / "assets"
guide = web / "guide"
repo = "https://github.com/leonaffi-byte/logicrook-studio"
assets.mkdir(parents=True, exist_ok=True)
(guide / "images").mkdir(parents=True, exist_ok=True)

for file in ("app.svg", "mark-light.svg", "mark-dark.svg", "logo-dark.svg"):
    copyfile(root / "gui/assets/brand" / file, assets / file)
for file in ("Inter-Regular.ttf", "Inter-SemiBold.ttf", "JetBrainsMono-Regular.ttf", "Inter-OFL.txt", "JetBrainsMono-OFL.txt"):
    copyfile(root / "gui/assets/fonts" / file, assets / file)
copyfile(root / "licenses/ISC.txt", assets / "ISC.txt")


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
  <meta property="og:url" content="https://logicrook.dev/guide/">''')
(guide / "index.html").write_text(html, encoding="utf-8", newline="\n")
print("Imported handbook and licensed assets at", version)
