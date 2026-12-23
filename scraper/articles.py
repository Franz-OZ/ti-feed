#!/usr/bin/env python3
"""Keep the full text of every post in a private archive, and hand it to summarise.py.

The archive is a separate private repository (Franz-OZ/ti-feed-archive), checked out in archive/,
which .gitignore keeps out of this public one. One Markdown file per post:
archive/articles/<Country>/<date>-<id>.md. Never print article text here: the job's log is public.

Usage:  python scraper/articles.py     save new articles, and fetch any that are still missing
"""
import concurrent.futures as cf
import json, os, re, sqlite3, sys
from datetime import datetime, timezone
from pathlib import Path

import trafilatura

from textrules import full_text, strip_shortcodes
from ti_scraper import Site, html_to_text

ROOT = Path(__file__).resolve().parent.parent
POSTS, DB = ROOT / "docs" / "posts.json", ROOT / "data" / "ti_posts.db"
ARCHIVE = Path(os.environ.get("ARCHIVE_DIR") or ROOT / "archive")
MAX_FETCH = 10        # stop looking for a missing article after this many runs
FIELDS = ("id", "url", "title", "country", "organisation", "published_at", "language", "post_type", "attachments")


def texts_from_scrape():
    """Full article text of the posts read on this run (the database never leaves the machine)."""
    if not DB.exists():
        return {}
    db = sqlite3.connect(DB)
    return {i: full_text(text, lead if method == "wp_api" else "")
            for i, text, lead, method in db.execute("SELECT id, content_text, excerpt, method FROM posts")}


def complete(post, text):
    """False for an empty page or a block notice: far shorter than the article the scraper saw."""
    words = len((text or "").split())
    return words >= 100 or (words > 0 and words >= 0.3 * post["word_count"])


def fetch_texts(posts):
    """Open the pages of posts whose text isn't stored anywhere, one site at a time."""
    cfg = json.loads((ROOT / "scraper" / "sites.json").read_text(encoding="utf-8"))["sites"]
    by_site, out = {}, {}
    for p in posts:
        by_site.setdefault(p["country"], []).append(p)

    def one_site(country):
        site = Site(country, cfg[country], {}, None)
        got = {}
        for p in by_site[country]:
            if "/presscorner/detail/" in p["url"]:      # that page is empty without a browser; the text comes from the press service
                doc = site.press_doc(p["url"])
                if doc:
                    got[p["id"]] = full_text(html_to_text(doc.get("htmlContent")))
                continue
            r = site.get(p["url"])
            if r is not None:
                got[p["id"]] = full_text(strip_shortcodes(trafilatura.extract(r.text, url=p["url"], include_comments=False) or ""))
                if not complete(p, got[p["id"]]):
                    title = re.search(r"<title[^>]*>(.*?)</title>", r.text, re.S | re.I)
                    site.log.append(f"no article on the page (HTTP {r.status_code}, {len(r.text)} characters, page title: {title.group(1).strip()[:80] if title else 'none'}) {p['url']}")
        for line in site.log:
            print(f"  {country}: {line}", flush=True)
        return got

    with cf.ThreadPoolExecutor(8) as ex:
        for got in ex.map(one_site, [c for c in by_site if c in cfg]):
            out.update(got)
    return out


def stored():
    """{post id: file} for everything in the archive."""
    return {f.stem.rsplit("-", 1)[-1]: f for f in (ARCHIVE / "articles").glob("*/*.md")}


def read(path):
    return path.read_text(encoding="utf-8").split("\n---\n", 1)[1].strip()


def texts_from_archive():
    return {i: read(f) for i, f in stored().items()}


def write(post, text, path=None):
    path = path or ARCHIVE / "articles" / post["country"] / f"{post['published_at'][:10]}-{post['id']}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    head = "".join(f"{k}: {json.dumps(post.get(k), ensure_ascii=False)}\n" for k in FIELDS)
    path.write_text(f"---\n{head}saved_at: \"{datetime.now(timezone.utc).date()}\"\n---\n\n{text.strip()}\n", encoding="utf-8")


def edited(old, new):
    """True when sentences were added, removed or reworded, not just laid out differently."""
    squash = lambda t: re.sub(r"\W+", "", t).lower()
    a, b = squash(old), squash(new)
    missing = lambda text, other: any(len(x.split()) > 5 and squash(x) not in other for x in re.split(r"[\n.!?;]+", text))
    return a != b and (missing(old, b) or missing(new, a))


def redo_summaries(ids):
    """Ask summarise.py for a new summary of these posts; the old one stays until then."""
    path = ROOT / "data" / "summaries.json"
    if not ids or not path.exists():
        return
    lines = path.read_text(encoding="utf-8").split("\n")
    for n, line in enumerate(lines):
        if any(line.startswith(f'  "{i}": {{"language"') for i in ids) and '"redo"' not in line:
            lines[n] = line.replace("{", '{"redo": true, ', 1)
    path.write_text("\n".join(lines), encoding="utf-8")


def main():
    if not ARCHIVE.is_dir():
        sys.exit(f"::error::The private archive is not checked out in {ARCHIVE.name}/")
    posts = json.loads(POSTS.read_text(encoding="utf-8"))
    have, scraped = stored(), texts_from_scrape()
    tries_file = ARCHIVE / "missing.json"
    tries = json.loads(tries_file.read_text(encoding="utf-8")) if tries_file.exists() else {}
    new, changed = 0, []
    wanted = []
    for p in posts:
        text = scraped.get(p["id"]) or ""
        if p["id"] not in have:
            if complete(p, text) or (p["is_calendar"] and p["id"] in scraped):      # calendar entries can be a title only
                write(p, text); new += 1
            elif tries.get(p["id"], 0) < MAX_FETCH:
                wanted.append(p)
        elif complete(p, text):
            old = read(have[p["id"]])
            # the chapter edited the post; git keeps the earlier version. A much shorter text is more likely a bad read
            if edited(old, text) and len(text.split()) >= 0.7 * len(old.split()):
                write(p, text, have[p["id"]]); changed.append(p["id"])
    fetched = fetch_texts(wanted)
    for p in wanted:
        if complete(p, fetched.get(p["id"])):
            write(p, fetched[p["id"]]); new += 1
        else:
            tries[p["id"]] = tries.get(p["id"], 0) + 1
    redo_summaries(changed)
    have = stored()
    tries = {i: n for i, n in tries.items() if i not in have}
    tries_file.write_text(json.dumps(tries, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{new} articles added, {len(changed)} updated; {sum(p['id'] in have for p in posts)} of {len(posts)} posts archived in full")


if __name__ == "__main__":
    main()
