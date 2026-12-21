#!/usr/bin/env python3
"""Turn the scraped posts into the public feed (docs/posts.json).

- Reads full posts from data/ti_posts.db (written by ti_scraper.py).
- Keeps a permanent, accumulating archive in docs/posts.json: posts are added
  and updated, never removed. Titles, short excerpts and links only, never the
  full article text.

Usage: .venv/bin/python scraper/build_site.py
"""
import json, re, sqlite3
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "ti_posts.db"
OUT = ROOT / "docs" / "posts.json"
EXCERPT_CHARS = 320
DROPPED = {"Finland", "Luxembourg", "Poland", "Ukraine"}
SKIP_TYPES = {"job"}   # job adverts are not shown in the feed


def trim(text, n=EXCERPT_CHARS):
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= n:
        return text
    cut = text[:n].rsplit(" ", 1)[0]
    return cut.rstrip(",.;:–-") + "…"


def public_record(row, prev):
    return {
        "id": row["id"], "country": row["country"], "organisation": row["organisation"],
        "region_group": row["region_group"], "site": row["site"], "url": row["url"],
        "published_at": row["published_at"], "language": row["language"],
        "title": row["title"], "excerpt": trim(row["excerpt"]),
        "post_type": row["post_type"], "is_stub": row["word_count"] < 80,
        "attachments": json.loads(row["attachments"] or "[]"),
        "word_count": row["word_count"],
        "first_seen": (prev or {}).get("first_seen") or datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def main():
    state = {}
    if OUT.exists():
        state = {r["id"]: r for r in json.loads(OUT.read_text(encoding="utf-8"))}
    if DB.exists():
        db = sqlite3.connect(DB)
        db.row_factory = sqlite3.Row
        for r in db.execute("SELECT * FROM posts"):
            r = dict(r)
            if r["country"] not in DROPPED:
                state[r["id"]] = public_record(r, state.get(r["id"]))

    out = sorted((v for v in state.values() if v["country"] not in DROPPED and v["post_type"] not in SKIP_TYPES), key=lambda r: r["published_at"], reverse=True)
    OUT.parent.mkdir(exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("[\n" + ",\n".join(json.dumps(o, ensure_ascii=False) for o in out) + "\n]\n")
    (OUT.parent / "meta.json").write_text(json.dumps({"updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "posts": len(out)}))
    print(f"{len(out)} posts in {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
