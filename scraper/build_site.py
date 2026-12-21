#!/usr/bin/env python3
"""Turn the scraped posts into the public feed (site/posts.json).

- Reads full posts from data/ti_posts.db (written by ti_scraper.py).
- Keeps an accumulating public state in site/posts.json: excerpts, links and
  English translations only, never the full article text.
- Any post that is new, changed, or not yet translated is sent to Claude for an
  English title, English excerpt, short English summary, post type and topics.
  Needs ANTHROPIC_API_KEY; without it the post is published untranslated and
  picked up again on a later run while it is still in the scrape window.

Usage: .venv/bin/python scraper/build_site.py
"""
import concurrent.futures as cf
import json, os, re, sqlite3, sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "ti_posts.db"
OUT = ROOT / "site" / "posts.json"
MODEL = "claude-opus-5-5"
EXCERPT_CHARS = 320
DROPPED = {"Finland", "Luxembourg", "Poland", "Ukraine"}

POST_TYPES = ["news", "press_release", "publication", "event", "opinion", "job", "media", "campaign"]
TOPICS = ["whistleblowing", "public procurement", "lobbying", "political finance", "elections", "beneficial ownership",
          "money laundering", "judiciary and rule of law", "media freedom", "civic space", "public integrity",
          "conflict of interest", "state-owned enterprises", "EU funds", "corruption perception index",
          "business integrity", "local government", "health", "education", "defence", "climate and energy",
          "open government", "asset declarations", "anti-corruption policy", "organisation news"]

SYSTEM = """You prepare posts from Transparency International chapter websites for an English-language news digest.
For each post you receive its country, original language, title, the site's excerpt and the full text.
Return:
- title_en: the title translated into natural English (if already English, keep it, fixing only obvious casing such as ALL CAPS).
- excerpt_en: a faithful English translation of the excerpt, at most two sentences.
- summary_en: two or three factual sentences in English saying what the chapter did, found, published or called for, with the key names, numbers and dates. No opinion, no hype, no preamble such as "This post".
- post_type: the best fit from the list.
- topics: one to three topics from the list.
- is_stub: true when the post has almost no substance (a calendar entry, office-closure notice, a bare link or image).
Translate names of institutions into English where a standard English name exists, keeping well-known acronyms."""

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["title_en", "excerpt_en", "summary_en", "post_type", "topics", "is_stub"],
    "properties": {
        "title_en": {"type": "string"},
        "excerpt_en": {"type": "string"},
        "summary_en": {"type": "string"},
        "post_type": {"type": "string", "enum": POST_TYPES},
        "topics": {"type": "array", "items": {"type": "string", "enum": TOPICS}},
        "is_stub": {"type": "boolean"},
    },
}


def trim(text, n=EXCERPT_CHARS):
    text = re.sub(r"\s+", " ", text or "").strip()
    if len(text) <= n:
        return text
    cut = text[:n].rsplit(" ", 1)[0]
    return cut.rstrip(",.;:–-") + "…"


def enrich(client, row):
    """One Claude call per post. Returns a dict, or None on refusal/error."""
    import anthropic
    user = (f"Country: {row['country']}\nLanguage: {row['language'] or 'unknown'}\n"
            f"Title: {row['title']}\nExcerpt: {trim(row['excerpt'], 600)}\n\nFull text:\n{row['content_text'] or '(none)'}")
    try:
        resp = client.beta.messages.create(
            model=MODEL,
            max_tokens=4000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=SYSTEM,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            messages=[{"role": "user", "content": user}],
        )
    except anthropic.APIStatusError as e:
        print(f"  ! API {e.status_code} for {row['url']}", file=sys.stderr)
        return None
    except anthropic.APIConnectionError as e:
        print(f"  ! connection error for {row['url']}: {e}", file=sys.stderr)
        return None
    if resp.stop_reason == "refusal":
        print(f"  ! refused: {row['url']}", file=sys.stderr)
        return None
    text = next((b.text for b in resp.content if getattr(b, "type", "") == "text"), "")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        print(f"  ! bad JSON for {row['url']}", file=sys.stderr)
        return None


def public_record(row, prev, tr):
    rec = {
        "id": row["id"], "country": row["country"], "organisation": row["organisation"],
        "region_group": row["region_group"], "site": row["site"], "url": row["url"],
        "published_at": row["published_at"], "language": row["language"],
        "title": row["title"], "excerpt": trim(row["excerpt"]),
        "attachments": json.loads(row["attachments"] or "[]"),
        "word_count": row["word_count"], "content_hash": row["content_hash"],
        "first_seen": (prev or {}).get("first_seen") or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "post_type": row["post_type"],
        "title_en": None, "excerpt_en": None, "summary_en": None, "topics": [], "is_stub": row["word_count"] < 80,
    }
    src = tr or (prev if prev and prev.get("content_hash") == row["content_hash"] else None)
    if src and src.get("summary_en"):
        for k in ("title_en", "excerpt_en", "summary_en", "topics", "is_stub", "post_type"):
            if src.get(k) is not None:
                rec[k] = src[k]
    return rec


def main():
    state = {}
    if OUT.exists():
        state = {r["id"]: r for r in json.loads(OUT.read_text(encoding="utf-8"))}
    rows = []
    if DB.exists():
        db = sqlite3.connect(DB); db.row_factory = sqlite3.Row
        rows = [dict(r) for r in db.execute("SELECT * FROM posts")]
    rows = [r for r in rows if r["country"] not in DROPPED]

    todo = [r for r in rows
            if not (state.get(r["id"], {}).get("summary_en") and state[r["id"]].get("content_hash") == r["content_hash"])]
    translations = {}
    if todo and (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
        import anthropic
        client = anthropic.Anthropic(max_retries=4)
        print(f"Translating {len(todo)} posts with {MODEL}…")
        with cf.ThreadPoolExecutor(4) as ex:
            for r, tr in zip(todo, ex.map(lambda r: enrich(client, r), todo)):
                if tr:
                    translations[r["id"]] = tr
        print(f"  {len(translations)}/{len(todo)} translated")
    elif todo:
        print(f"No ANTHROPIC_API_KEY: {len(todo)} posts left untranslated")

    for r in rows:
        state[r["id"]] = public_record(r, state.get(r["id"]), translations.get(r["id"]))
        if r["id"] in translations and DB.exists():   # keep the local DB in step
            t = translations[r["id"]]
            db.execute("UPDATE posts SET title_en=?, summary_en=?, topics=?, post_type=? WHERE id=?",
                       (t["title_en"], t["summary_en"], json.dumps(t["topics"]), t["post_type"], r["id"]))
    if DB.exists():
        db.commit()

    out = sorted((v for v in state.values() if v["country"] not in DROPPED), key=lambda r: r["published_at"], reverse=True)
    OUT.parent.mkdir(exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("[\n" + ",\n".join(json.dumps(o, ensure_ascii=False) for o in out) + "\n]\n")
    (OUT.parent / "meta.json").write_text(json.dumps({"updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "posts": len(out)}))
    missing = sum(1 for o in out if not o.get("summary_en"))
    print(f"{len(out)} posts in {OUT.relative_to(ROOT)} ({missing} without English yet)")


if __name__ == "__main__":
    main()
