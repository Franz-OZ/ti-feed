#!/usr/bin/env python3
"""Find a picture for every post. Only its address is kept (data/images.json); the picture stays on the chapter's site.

Each post's page is opened once. First choice is the preview image the chapter set for social media,
then the first pictures inside the article. build_site.py picks one with choose().

Usage:  python scraper/images.py [--max 150] [--skip "Georgia,Portugal"]
"""
import argparse, json, re, sys
import concurrent.futures as cf
from collections import Counter
from pathlib import Path
from urllib.parse import quote, unquote, urljoin, urlparse

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
POSTS, STORE = ROOT / "docs" / "posts.json", ROOT / "data" / "images.json"
MAX_TRIES = 6
KEEP = 3              # addresses kept per post
REPEATED = 3          # a picture on this many posts of one chapter is decoration, not that post's picture
NOT_A_PICTURE = re.compile(r"logo|icon|avatar|author|gravatar|flag|banner|default|placeholder|spinner|loader|blank|pixel|mod_languages|/themes/|\.(svg|gif|ico)$", re.I)


def load():
    return json.loads(STORE.read_text(encoding="utf-8")) if STORE.exists() else {"posts": {}, "tries": {}}


def save(store):
    rows = lambda d: "{\n" + ",\n".join(f"  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in sorted(d.items())) + "\n }" if d else "{}"
    STORE.write_text(f'{{\n "posts": {rows(store["posts"])},\n "tries": {rows(store["tries"])}\n}}\n', encoding="utf-8")


def usable(src, base):
    """The full https address of a real picture, or None."""
    src = (src or "").strip()
    if not src or src.startswith("data:"):
        return None
    try:
        url = urljoin(base, src)
        part = urlparse(url)
        path = unquote(part.path)
    except ValueError:
        return None
    if part.scheme not in ("http", "https") or not part.netloc or NOT_A_PICTURE.search(path):
        return None
    size = re.search(r"-(\d+)x(\d+)\.\w+$", path)          # WordPress puts the size in the name
    if size and (int(size[1]) < 200 or int(size[2]) < 100 or int(size[1]) > 4 * int(size[2])):
        return None
    return quote(url.replace("http://", "https://", 1), safe="%/:=&?~#+!$,;'@()*[]")


def find(html, base):
    s = BeautifulSoup(html, "lxml")
    found = []
    for attrs in ({"property": "og:image"}, {"property": "og:image:secure_url"}, {"name": "twitter:image"}):
        for m in s.find_all("meta", attrs=attrs):
            found.append(usable(m.get("content"), base))
    for t in s(["header", "nav", "aside", "footer", "script", "noscript"]):
        t.decompose()
    for img in (s.find("article") or s.find("main") or s.find(attrs={"role": "main"}) or BeautifulSoup("", "lxml")).find_all("img"):
        found.append(usable(img.get("data-src") or img.get("data-lazy-src") or img.get("src"), base))
    return list(dict.fromkeys(u for u in found if u))[:KEEP]


def choose(posts, store):
    """{post id: address}, leaving out pictures a chapter puts on many posts."""
    used = Counter((p["country"], u) for p in posts for u in store["posts"].get(p["id"], []))
    out = {}
    for p in posts:
        good = [u for u in store["posts"].get(p["id"], []) if used[p["country"], u] < REPEATED]
        if good and not p["is_calendar"]:
            out[p["id"]] = good[0]
    return out


def main():
    from ti_scraper import Site
    ap = argparse.ArgumentParser()
    ap.add_argument("--max", type=int, default=150, help="most pages to open in one run")
    ap.add_argument("--skip", default="", help="countries to leave for another run")
    a = ap.parse_args()
    posts, store = json.loads(POSTS.read_text(encoding="utf-8")), load()
    cfg = json.loads((ROOT / "scraper" / "sites.json").read_text(encoding="utf-8"))["sites"]
    skip = {c.strip() for c in a.skip.split(",")}
    todo = [p for p in posts if not p["is_calendar"] and p["id"] not in store["posts"] and p["country"] in cfg
            and not cfg[p["country"]].get("no_embed")      # these sites refuse to show their pictures on other websites
            and p["country"] not in skip and store["tries"].get(p["id"], 0) < MAX_TRIES][:a.max]
    by_site = {}
    for p in todo:
        by_site.setdefault(p["country"], []).append(p)

    def one_site(country):
        site, got = Site(country, cfg[country], {}, None), {}
        for p in by_site[country]:
            r = site.get(p["url"])
            got[p["id"]] = find(r.text, p["url"]) if r is not None and r.status_code < 400 else None
        return country, got

    unread = Counter()
    with cf.ThreadPoolExecutor(8) as ex:
        for country, got in ex.map(one_site, by_site):
            for i, urls in got.items():
                if urls is None:
                    store["tries"][i] = store["tries"].get(i, 0) + 1
                    unread[country] += 1
                else:
                    store["posts"][i] = urls
                    store["tries"].pop(i, None)
    save(store)
    print(f"{len(todo)} pages checked, {sum(unread.values())} could not be opened {dict(unread) or ''}; "
          f"{len(choose(posts, store))} of {sum(not p['is_calendar'] for p in posts)} posts have a picture")


if __name__ == "__main__":
    main()
