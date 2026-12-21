# TI chapters feed

A daily-updated, English-language feed of posts from Transparency International chapter websites in the EU, EU candidate countries and the Western Balkans.

**Site:** https://franz-oz.github.io/ti-feed/

## How it works

1. `scraper/ti_scraper.py` reads each chapter site listed in `scraper/sites.json` (WordPress API, RSS feed, sitemap or news page) and stores new posts in a local SQLite database (`data/ti_posts.db`, not committed).
2. `scraper/build_site.py` sends each new post to Claude (`claude-opus-5-5`) for an English title, a translated excerpt, a two-to-three-sentence summary, a post type and topics, then writes `site/posts.json`.
3. `site/index.html` shows the feed. The public data holds only titles, short excerpts, summaries and links: the full articles stay on the chapters' own websites.

A GitHub Actions workflow (`.github/workflows/daily.yml`) runs both steps every day at 05:30 UTC, commits `site/posts.json` and redeploys GitHub Pages. It needs one repository secret, `ANTHROPIC_API_KEY`; without it posts are published untranslated.

## Run locally

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python scraper/ti_scraper.py --days 30
ANTHROPIC_API_KEY=... .venv/bin/python scraper/build_site.py
python3 -m http.server --directory site
```

Translations and summaries are machine-generated; always check the original post before quoting it.
