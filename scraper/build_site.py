#!/usr/bin/env python3
"""Turn the scraped posts into the public feed (docs/posts.json).

- Reads full posts from data/ti_posts.db (written by ti_scraper.py).
- Keeps a permanent, accumulating archive in docs/posts.json: posts are added
  and updated, never removed. Titles, short excerpts and links only, never the
  full article text.

- Keeps the health of every chapter website in docs/status.json (shown on the
  page, and read by check_health.py).

Usage: .venv/bin/python scraper/build_site.py
"""
import json, re, sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import images
from textrules import clean_excerpt, clean_title, is_calendar

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "ti_posts.db"
OUT = ROOT / "docs" / "posts.json"
STATUS = ROOT / "docs" / "status.json"
SUMMARIES = ROOT / "data" / "summaries.json"
REPORT = ROOT / "data" / "last_run_report.json"
EXCERPT_CHARS = 320
HISTORY = 28    # runs kept per site: two weeks at two runs a day
DROPPED = {"Finland", "Luxembourg", "Poland", "Ukraine"}
SKIP_TYPES = {"job"}   # job adverts are not shown in the feed


def web_link(u):
    """Scraped links go on a public page: only ordinary web addresses, never javascript: or data: links."""
    return bool(re.match(r"https?://[^\s/]", u or "", re.I))


def trim(text, n=EXCERPT_CHARS):
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= n:
        return text
    cut = text[:n].rsplit(" ", 1)[0]
    return cut.rstrip(",.;:–-") + "…"


def public_record(row, prev):
    # a page that failed to load must not replace the text collected on an earlier run
    if prev and row["word_count"] * 2 < prev["word_count"]:
        row = {**row, "excerpt": prev["excerpt"], "word_count": prev["word_count"], "title": row["title"] or prev["title"]}
    excerpt = clean_excerpt(row["excerpt"], row["title"])
    if len(excerpt) < 200:      # the headline was most of it: take more from the article itself
        excerpt = max(excerpt, clean_excerpt((row["content_text"] or "")[:1500], row["title"]), key=len)
    return {
        "id": row["id"], "country": row["country"], "organisation": row["organisation"],
        "region_group": row["region_group"], "site": row["site"], "url": row["url"],
        "published_at": row["published_at"], "language": row["language"],
        "title": clean_title(row["title"], row["organisation"]), "excerpt": trim(excerpt),
        "post_type": row["post_type"], "is_stub": row["word_count"] < 80,
        "is_calendar": is_calendar(row["source_type"], row["url"]),
        "attachments": json.loads(row["attachments"] or "[]"),
        "word_count": row["word_count"],
        "first_seen": (prev or {}).get("first_seen") or datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def story_key(r):
    return r["country"], re.sub(r"\W+", "", clean_title(r["title"], r["organisation"]).lower()), r["published_at"][:10]


def told_before(r, state):
    """EU-level sources publish the same thing twice, days apart: as news and as a publication or press release."""
    if r["region_group"] != "EU sources":
        return False
    key, day = story_key(r)[:2], datetime.fromisoformat(r["published_at"])
    return any(story_key(o)[:2] == key and abs(datetime.fromisoformat(o["published_at"]) - day) < timedelta(days=30)
               for o in state.values() if o["country"] == r["country"])


def is_quiet(dates, now):
    """No post for much longer than this site's usual gap (45 days when there is too little history)."""
    if not dates:
        return False
    recent = sorted(d for d in dates if d > now - timedelta(days=90))
    limit = 45
    if len(recent) >= 5:
        limit = max(14, 4 * (recent[-1] - recent[0]).days / (len(recent) - 1))
    return (now - max(dates)).days > limit


def update_status(posts, new):
    """Record how every site did on the last full run, plus a short history of earlier runs."""
    now = datetime.now(timezone.utc)
    status = json.loads(STATUS.read_text(encoding="utf-8")) if STATUS.exists() else {"run_at": None, "sites": {}}
    sites = status["sites"]
    run = json.loads(REPORT.read_text(encoding="utf-8")) if REPORT.exists() else {}
    if isinstance(run, dict) and run.get("run_at") and not run.get("only") and run["run_at"] != status["run_at"]:
        for r in run["sites"]:
            old = sites.get(r["country"], {})
            ok = r["state"] == "ok"
            sites[r["country"]] = {
                "site": r["site"], "state": r["state"], "problems": r["problems"],
                "failed_runs": 0 if ok else old.get("failed_runs", 0) + 1,
                "last_ok": run["run_at"] if ok else old.get("last_ok"),
                "new_posts": new.get(r["country"], 0),
                "history": (old.get("history", []) + [{"at": run["run_at"], "state": r["state"]}])[-HISTORY:],
            }
        status["run_at"] = run["run_at"]
    configured = json.loads((ROOT / "scraper" / "sites.json").read_text(encoding="utf-8"))["sites"]
    dates = {}
    for p in posts:
        dates.setdefault(p["country"], []).append(datetime.fromisoformat(p["published_at"]))
    status["sites"] = {c: s for c, s in sorted(sites.items()) if c in configured}
    for c, s in status["sites"].items():
        s["last_post"] = max(dates[c]).date().isoformat() if c in dates else None
        s["quiet"] = is_quiet(dates.get(c), now)
    STATUS.write_text(json.dumps(status, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def main():
    state = {}
    if OUT.exists():
        state = {r["id"]: r for r in json.loads(OUT.read_text(encoding="utf-8"))}
    for r in state.values():
        r["title"] = clean_title(r["title"], r["organisation"])
        r["excerpt"] = clean_excerpt(r["excerpt"], r["title"])
        r["is_calendar"] = is_calendar(None, r["url"])
    before = set(state)
    known = {story_key(r) for r in state.values()}
    if DB.exists():
        db = sqlite3.connect(DB)
        db.row_factory = sqlite3.Row
        for r in db.execute("SELECT * FROM posts ORDER BY published_at"):
            r = dict(r)
            if r["country"] in DROPPED or not web_link(r["url"]):
                continue
            # the same story can turn up under a second address on a later run
            if r["id"] not in state and (story_key(r) in known or told_before(r, state)):
                continue
            known.add(story_key(r))
            r["title"] = r["title"] or r["url"]
            state[r["id"]] = public_record(r, state.get(r["id"]))

    out = sorted((v for v in state.values() if v["country"] not in DROPPED and v["post_type"] not in SKIP_TYPES), key=lambda r: r["published_at"], reverse=True)
    # English titles and summaries, written by summarise.py
    store = json.loads(SUMMARIES.read_text(encoding="utf-8")) if SUMMARIES.exists() else {"posts": {}, "failed": {}, "error": None}
    for r in out:
        s = store["posts"].get(r["id"], {})
        r["title_en"], r["summary_en"], r["written_in"] = s.get("title"), s.get("summary"), s.get("language")
        r["topics"] = s.get("topics", [])
        r["no_english"] = store["failed"].get(r["id"], {}).get("tries", 0) >= 3      # summarise.py has given up on it
    pictures = images.choose(out, images.load())       # addresses only, found by images.py
    for r in out:
        r["image"] = pictures.get(r["id"])
        r["attachments"] = [a for a in r["attachments"] if web_link(a)]
    summaries = {"on": bool(store["posts"]), "waiting": sum(not r["title_en"] and not r["no_english"] for r in out), "error": store["error"]}
    OUT.parent.mkdir(exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("[\n" + ",\n".join(json.dumps(o, ensure_ascii=False) for o in out) + "\n]\n")
    (OUT.parent / "meta.json").write_text(json.dumps({"updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "posts": len(out), "summaries": summaries}))
    new = {}
    for r in out:
        if r["id"] not in before:
            new[r["country"]] = new.get(r["country"], 0) + 1
    update_status(out, new)
    print(f"{len(out)} posts in {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
