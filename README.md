# TI chapters feed

A daily-updated feed of posts from Transparency International chapter websites in the EU, EU candidate countries and the Western Balkans.

**Site:** https://franz-oz.github.io/ti-feed/

## How it works

1. `scraper/ti_scraper.py` reads each chapter site listed in `scraper/sites.json` (WordPress API, RSS feed, sitemap or news page) and stores new posts in a local SQLite database (`data/ti_posts.db`, not committed).
2. `scraper/build_site.py` merges them into `site/posts.json`, keeping only titles, short excerpts and links: the full articles stay on the chapters' own websites.
3. `site/index.html` shows the feed, newest first, filterable by country and post type.

A GitHub Actions workflow (`.github/workflows/daily.yml`) runs both steps every day at 05:30 UTC, commits `site/posts.json` and redeploys GitHub Pages.

## Run locally

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python scraper/ti_scraper.py --days 30
.venv/bin/python scraper/build_site.py
python3 -m http.server --directory site
```

Posts appear in each site's own language.
