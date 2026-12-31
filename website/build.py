"""Build logicrook.dev with the illustrated handbook from this checkout."""
import argparse
import hashlib
from html import escape
import json
from pathlib import Path
import re
from shutil import copyfile
from urllib.parse import unquote
from urllib.request import urlretrieve
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--revision", default="main", help="GitHub ref for handbook source links")
parser.add_argument("--without-films", action="store_true", help="leave the video files out, for example to test the pages")
args = parser.parse_args()
version = args.revision
if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", version):
    parser.error("Expected a commit hash, tag or simple branch name")

project = Path(__file__).resolve().parent
root = project.parent
web = project / "dist"
web.mkdir(exist_ok=True)
repo = "https://github.com/leonaffi-byte/logicrook-studio"
for name in ("404.html", "style.css", "studio.js", "robots.txt", "social.png"):
    copyfile(project / "src" / name, web / name)


def shared(name, page):
    """Return the block between <!--name--> and <!--/name--> on the homepage."""
    start, end = f"<!--{name}-->", f"<!--/{name}-->"
    if page.count(start) != 1 or page.count(end) != 1:
        raise ValueError(f"Expected one {name} block on the homepage")
    return page[page.index(start) + len(start):page.index(end)].strip("\n")


def fill(page, **values):
    """Replace every {{name}}. A name without a value, or a value without a place, is a mistake."""
    names = set(re.findall(r"{{([a-z-]+)}}", page))
    values = {name.replace("_", "-"): value for name, value in values.items()}
    if names != set(values):
        raise ValueError(f"Placeholders differ: {names ^ set(values)}")
    return re.sub(r"{{([a-z-]+)}}", lambda match: str(values[match[1]]), page)


def write(page, text):
    (web / page).parent.mkdir(parents=True, exist_ok=True)
    (web / page).write_text(text, encoding="utf-8", newline="\n")


# Pages below the root reuse the homepage icons, and the lab its counter demo,
# so the controls and the model in studio.js cannot drift apart.
home = (project / "src/index.html").read_text(encoding="utf-8")


def blocks(page, *names):
    text = (project / "src" / page).read_text(encoding="utf-8")
    for name in names:
        marker = f"<!--{name}-->"
        if text.count(marker) != 1:
            raise ValueError(f"{page} needs one {marker}")
        text = text.replace(marker, shared(name, home))
    return text


write("labs/basys-3/index.html", blocks("labs/basys-3/index.html", "symbols", "demo"))

# The course. lessons.json holds the titles, the times and the spoken text.
course = json.loads((project / "src/videos/lessons.json").read_text(encoding="utf-8"))
chapters = course["chapters"]
lessons = [lesson for chapter in chapters for lesson in chapter["lessons"]]
recorded = course["recorded"]


here = ' aria-current="true"'


def clock(seconds):
    return f"{round(seconds) // 60}:{round(seconds) % 60:02}"


def card(lesson):
    name, was = lesson["id"], " ".join(lesson["was"])
    old = f' data-was="{was}"' if was else ""
    return (f'      <li id="{name}"><a href="{name}/"{old}><span class="thumb"><img src="{name}-small.webp" width="640" height="360" alt="" loading="lazy" decoding="async">'
            f'<time>{clock(lesson["seconds"])}</time></span><b>{escape(lesson["title"])}</b><small>{escape(lesson["about"])}.</small></a></li>')


def shelf(chapter):
    name = chapter["id"]
    yt = f' <a href="https://www.youtube.com/watch?v={escape(chapter["youtube"], quote=True)}">Watch this chapter on YouTube</a>' if chapter.get("youtube") else ""
    return "\n".join([f'  <section id="{name}" class="shelf" aria-labelledby="{name}-heading">', f'    <h2 id="{name}-heading">{escape(chapter["title"])}</h2>',
                      f'    <p class="desc">{escape(chapter["about"])}{yt}</p>', '    <ul class="cards">', *map(card, chapter["lessons"]), "    </ul>", "  </section>"])


write("videos/index.html", fill(blocks("videos/index.html", "symbols"), count=len(lessons), minutes=round(sum(lesson["seconds"] for lesson in lessons) / 60),
    first=lessons[0]["id"], recorded=recorded, revision=version, shelves="\n".join(map(shelf, chapters)),
    jump="".join(f'<a href="#{c["id"]}">{escape(c["title"])}</a>' for c in chapters)))

template = blocks("videos/lesson.html", "symbols")
for chapter in chapters:
    for place, lesson in enumerate(chapter["lessons"], 1):
        name, at = lesson["id"], lessons.index(lesson)
        def step(s):
            return (f'      <li><a href="../{name}.mp4#t={s["start"]}" data-at="{s["start"]}" aria-label="Play from {clock(s["start"])}">{clock(s["start"])}</a>'
                    f'<div><h3>{escape(s["caption"])}</h3><p>{escape(s["text"])}</p></div></li>')
        turn = []
        if at:
            turn.append(f'<a class="btn alt" href="../{lessons[at - 1]["id"]}/">Previous</a>')
        turn.append(f'<a class="btn" href="../{lessons[at + 1]["id"]}/">Next: {escape(lessons[at + 1]["title"])}</a>' if at + 1 < len(lessons) else '<a class="btn" href="../">All lessons</a>')
        folder = f"{repo}/tree/{version}/training/{name}"
        data = {"@context": "https://schema.org", "@type": "VideoObject", "name": lesson["title"], "description": lesson["about"] + ".", "uploadDate": course["date"],
                "thumbnailUrl": f"https://logicrook.dev/videos/{name}.webp", "contentUrl": f"https://logicrook.dev/videos/{name}.mp4", "inLanguage": "en",
                "duration": f'PT{round(lesson["seconds"]) // 60}M{round(lesson["seconds"]) % 60}S', "transcript": " ".join(s["text"] for s in lesson["steps"])}
        write(f"videos/{name}/index.html", fill(template, id=name, title=escape(lesson["title"]), about=escape(lesson["about"]), length=clock(lesson["seconds"]), recorded=recorded,
            chapter=escape(chapter["title"]), chapter_id=chapter["id"], place=place, places=len(chapter["lessons"]), turn="".join(turn), steps="\n".join(map(step, lesson["steps"])),
            files=f'<a href="{folder}">Project files for this lesson</a> are in the <a href="../training-kit.zip" download>training kit</a>.' if lesson["files"] else "This lesson needs no project files.",
            data=json.dumps(data, ensure_ascii=False).replace("<", "\\u003c"),
            list="\n".join(f'      <li><a href="../{other["id"]}/"{here if other is lesson else ""}><b>{escape(other["title"])}</b><span>{clock(other["seconds"])}</span></a></li>' for other in chapter["lessons"])))

featured = [next(lesson for lesson in lessons if lesson["id"] == name) for name in course["featured"]]
write("index.html", fill(home, count=len(lessons), first=featured[0]["id"], first_title=escape(featured[0]["title"]), recorded=recorded,
    featured="\n".join(f'        <li><a href="videos/{lesson["id"]}/" data-video="{lesson["id"]}"{here if lesson is featured[0] else ""}><b>{escape(lesson["title"])}</b>'
                       f'<span>{clock(lesson["seconds"])}</span><small>{escape(lesson["about"])}.</small></a></li>' for lesson in featured)))
sitemap = (project / "src/sitemap.xml").read_text(encoding="utf-8")
write("sitemap.xml", sitemap.replace("</urlset>", "".join(f"  <url><loc>https://logicrook.dev/videos/{lesson['id']}/</loc></url>\n" for lesson in lessons) + "</urlset>"))

# The films are too large for Git. They are attached to a GitHub release and checked against lessons.json.
media = project / "media"
media.mkdir(exist_ok=True)
for lesson in lessons:
    for file in (f'{lesson["id"]}.vtt', f'{lesson["id"]}.webp', f'{lesson["id"]}-small.webp'):
        copyfile(project / "src/videos" / file, web / "videos" / file)
    if args.without_films:
        continue
    film = media / f'{lesson["id"]}.mp4'
    def intact():
        return film.exists() and hashlib.sha256(film.read_bytes()).hexdigest() == lesson["sha256"]
    if not intact():
        urlretrieve(f'{repo}/releases/download/{course["release"]}/{film.name}', film)
        if not intact():
            raise ValueError(f"{film.name} differs from lessons.json")
    copyfile(film, web / "videos" / film.name)
kept = {lesson["id"] for lesson in lessons}
for file in (web / "videos").iterdir():
    if file.is_file() and file.suffix in (".mp4", ".webp", ".vtt") and file.stem.removesuffix("-small") not in kept:
        file.unlink()
with ZipFile(web / "videos/training-kit.zip", "w", ZIP_DEFLATED) as kit:
    for file in sorted((root / "training").rglob("*")):
        if file.is_file():
            kit.writestr(ZipInfo("logicrook-training-kit/" + file.relative_to(root / "training").as_posix(), (2026, 1, 1, 0, 0, 0)), file.read_bytes(), ZIP_DEFLATED)

source = root / "docs/guide"
assets = web / "assets"
guide = web / "guide"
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
