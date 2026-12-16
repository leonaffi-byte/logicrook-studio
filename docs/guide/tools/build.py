"""Build a local, searchable reader and a Markdown change map from the same pages."""
import argparse
import tomllib
from html import escape
from pathlib import Path
import re
from functools import lru_cache

from markdown_it import MarkdownIt
from catalog import PAGES, TOPICS

TOOLS = Path(__file__).resolve().parent
GUIDE = TOOLS.parent
ROOT = GUIDE.parents[1]
MARKDOWN = MarkdownIt("commonmark", {"html": False}).enable("table")
TAG = re.compile(r"^<!-- topics: ([a-z ]+) -->$", re.M)


def require(condition, message):
    if not condition:
        raise SystemExit(message)


@lru_cache(None)
def read(path):
    return path.read_text(encoding="utf-8")


def slug(title):
    return re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-")


def sources(topic):
    for item in TOPICS[topic][1].split():
        path, _, hint = item.replace("@", "gui/src/").partition(":")
        require((ROOT / path).is_file(), f"Missing source {path}")
        if hint:
            require(hint in read(ROOT / path), f"Missing symbol {path} {hint}")
        yield path, hint


def sections(pages):
    usage = {key: [] for key in TOPICS}
    images = set()
    for page, body in pages.items():
        for i, block in enumerate(re.split(r"(?m)(?=^## )", body)):
            title = block.splitlines()[0].lstrip("# ")
            link = f"{page}.md" + ("#" + slug(title) if i else "")
            tags = TAG.findall(block)
            if i:
                require(len(tags) == 1, f"Expected topics in {link}")
                keys = tags[0].split()
            else:
                keys = [k for k, v in TOPICS.items() if v[0] == page]
                if page == "README":
                    keys = ["setup", "projects"]
                if page == "first-build":
                    keys = ["build", "projects"]
            pictures = re.findall(r"!\[[^\]]+\]\((images/[^)]+)\)", block)
            images.update(pictures)
            for key in keys:
                require(key in usage, f"Unknown topic {key} in {link}")
                usage[key].append((page, link, title, pictures))
    actual = {p.relative_to(GUIDE).as_posix() for p in (GUIDE / "images").glob("*.png")}
    require(images == actual, f"Missing or unused screenshots {images ^ actual}")
    for path in actual:
        require((GUIDE / path).read_bytes().startswith(b"\x89PNG\r\n\x1a\n"), f"Invalid PNG {path}")
    for path in (GUIDE / "counter").glob("*.v"):
        require(read(path).strip() in pages["projects"], f"Update tutorial snippet for {path.name}")
    return usage


def topic_text(key, entries):
    primary, _, test = TOPICS[key]
    require(any(p == primary for p, *_ in entries), f"Missing primary page for {key}")
    files = [f"[`{p}`](../../{p})" + (f" · `{h}`" if h else "") for p, h in sources(key)]
    text = [f"## {key.capitalize()}", "", f"**Verify** — {test}", "",
            "**Code and related references** — " + ", ".join(files), ""]
    pictures = set()
    for p, link, name, images in sorted(entries, key=lambda x: x[0] != primary):
        use = "Primary" if p == primary else {
            "README": "Overview", "first-build": "Walkthrough", "help": "Recovery or definition",
            "cli": "Automation", "maintain": "Maintenance",
        }.get(p, "Related procedure")
        label = f"{PAGES[p][0]} / {name}" if "#" in link else name
        text.append(f"- {use} · [{label}]({link})")
        pictures.update(images)
    if pictures:
        text += ["", "**Review images** — " + ", ".join(f"[{Path(pic).stem}]({pic})" for pic in sorted(pictures))]
    return "\n".join(text)


def render(pages):
    nav, articles, anchors, destinations = [], [], set(), set()
    names = list(PAGES)
    group = None
    for index, (page, (label, category)) in enumerate(PAGES.items()):
        if category != group:
            nav.append(f"<h2>{escape(category)}</h2>")
            group = category
        nav.append(f'<a href="#{page}">{escape(label)}</a>')
        tokens = MARKDOWN.parse(TAG.sub("", pages[page]))
        outline = []
        for i, t in enumerate(tokens):
            if t.type == "heading_open":
                title = tokens[i+1].content
                heading = page if t.tag == "h1" else page + "/" + slug(title)
                require(heading not in anchors, f"Duplicate heading {heading}")
                anchors.add(heading)
                t.attrSet("id", heading)
                if t.tag == "h2":
                    outline.append(f'<a href="#{heading}">{escape(title)}</a>')
            for child in t.children or ():
                if child.type not in ("link_open", "image"):
                    continue
                attr = "src" if child.type == "image" else "href"
                url = child.attrGet(attr)
                if url.startswith("https://"):
                    continue
                path, _, anchor = url.partition("#")
                dest = Path(path).stem if path else page
                if path == "index.html":
                    child.attrSet(attr, "#README")
                elif (not path or path == dest + ".md") and dest in PAGES:
                    target = dest + ("/" + anchor if anchor else "")
                    destinations.add(target)
                    child.attrSet(attr, "#" + target)
                else:
                    require((GUIDE / path).exists(), f"Missing file {url} linked by {page}")
        html = MARKDOWN.renderer.render(tokens, MARKDOWN.options, {})
        previous = names[index-1] if index else None
        following = names[index+1] if index+1 < len(names) else None
        footer = '<footer>'
        if previous:
            footer += f'<a href="#{previous}">← {escape(PAGES[previous][0])}</a>'
        if following:
            footer += f'<a href="#{following}">{escape(PAGES[following][0])} →</a>'
        section = (f'<article data-page="{page}"><div class="copy"><div class="eyebrow">'
                   f'{escape(category)} &nbsp; / &nbsp; {index+1:02} of {len(names)}</div>'
                   f'{html}{footer}</footer></div><aside><h2>On this page</h2>'
                   f'{"".join(outline)}</aside></article>')
        articles.append(section)
    require(not destinations - anchors, f"Missing sections {destinations - anchors}")
    version = tomllib.loads(read(ROOT / "gui/Cargo.toml"))["package"]["version"]
    template = read(TOOLS / "template.html").replace("<!-- VERSION -->", escape(version))
    return template.replace("<!-- NAV -->", "\n".join(nav)).replace(
        "<!-- ARTICLES -->", "\n".join(articles))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--affected", nargs="+", metavar="TOPIC_OR_PATH")
    args = parser.parse_args()
    pages = {p: read(GUIDE / (p + ".md")) for p in PAGES if p != "map"}
    require({p.stem for p in GUIDE.glob("*.md")} <= PAGES.keys(), "Register new pages in catalog.py")
    usage = sections(pages)
    if args.affected:
        for query in args.affected:
            path = Path(query)
            if path.is_absolute() and path.is_relative_to(ROOT):
                path = path.relative_to(ROOT)
            matches = [k for k in TOPICS if k == query or
                       any(p == path.as_posix() for p, _ in sources(k))]
            require(matches, f"No mapped topic or source for {query}. Also search the handbook.")
            for k in matches:
                print(topic_text(k, usage[k]), "\n")
        return
    intro = ("# Maintenance map\n\nGenerated from [topic definitions](tools/catalog.py) and section tags. "
             "Follow the primary links first, then review every related procedure and image. "
             "The source links include symbol names to search for. "
             "See [updating the guide](maintain.md) for regeneration and checks.")
    pages["map"] = intro + "\n\n" + "\n\n".join(topic_text(k, values) for k, values in usage.items()) + "\n"
    outputs = {"map.md": pages["map"], "index.html": render(pages)}
    for name, contents in outputs.items():
        file = GUIDE / name
        if args.check:
            require(file.exists() and read(file) == contents, f"Outdated {name}. Run build.py.")
        else:
            file.write_text(contents, encoding="utf-8", newline="\n")
    print(f"{len(pages)} pages, {len(usage)} topics, {len(list((GUIDE/'images').glob('*.png')))} screenshots checked.")


if __name__ == "__main__":
    main()
