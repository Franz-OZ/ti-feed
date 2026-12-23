# TI chapters feed

A daily-updated feed of posts from Transparency International chapter websites in the EU, EU candidate countries and the Western Balkans, plus three EU-level sources: the European Commission, Liberties and TI EU.

**Site:** https://franz-oz.github.io/ti-feed/

## How it works

1. `scraper/ti_scraper.py` reads each chapter site listed in `scraper/sites.json` (WordPress API, RSS feed, sitemap or news page) and stores new posts in a local SQLite database (`data/ti_posts.db`, not committed).
2. `scraper/build_site.py` merges them into `docs/posts.json`, keeping only titles, short excerpts and links: the full articles stay on the chapters' own websites.
3. `scraper/textrules.py` holds the rules for post types and for tidying titles and excerpts.
4. `docs/index.html` shows the feed, newest first, filterable by country and post type.

A GitHub Actions workflow (`.github/workflows/daily.yml`) runs both steps twice a day, at 05:30 and 16:30 UTC, commits `docs/` and redeploys GitHub Pages. Each run looks back 14 days, so posts are still picked up after a site or the job has been down for a while. Pages that earlier runs have already read are not opened again (`data/seen_pages.json` lists them), which keeps a run to a few minutes.

**EU-level sources:** entries in `sites.json` with their own `organisation` and `"group": "EU sources"` are not national chapters. Their posts have a light blue background. The Commission publishes far more than fits here, so `ti_scraper.py` searches its press service and keeps only items about the rule of law or corruption, by the rule in `on_topic()` (`textrules.py`): the headline says so, or the text mentions it at least 3 times per 1,000 words. Items it leaves out are marked `off_topic` in `data/seen_pages.json`; after changing the rule, remove those entries to have recent items checked again. Everything from Liberties' stories page and TI EU is kept.

**Pictures:** `scraper/images.py` opens each new post's page once and notes the address of its preview image, or else the first picture in the article, in `data/images.json`. No picture is stored: readers' browsers load it from the chapter's site, and the card closes the gap if that fails.

**Full articles:** `scraper/articles.py` saves the full text of every post to a separate private repository, checked out in `archive/`, which `.gitignore` keeps out of this one. The summaries are written from it. `scraper/connect_archive.sh` gives the daily job access, once.

**English summaries:** `scraper/summarise.py` has Claude Haiku read each new post in full and write an English title and a 2–3 sentence summary and pick one to three topics from a fixed list (`TOPICS`), stored in `data/summaries.json`. Each post is paid for once, and a run handles 40 posts at most. It needs the repository secret `ANTHROPIC_API_KEY` and only runs when the repository variable `SUMMARIES` is `on`. The "Summary sample" workflow tries it on a few posts without changing the site.

**When a site breaks:** every run records each site's health in `docs/status.json`, shown under "Site status" on the page with each site's last 28 checks. After publishing, `scraper/check_health.py` marks the run as failed (which makes GitHub notify the workflow's owner, if their notifications are on) when a site has had problems two runs in a row, again on every fourteenth, or at once if half of all sites are down. The feed itself is still updated.

## Run locally

```bash
python3 -m venv .venv && .venv/bin/pip install --require-hashes --only-binary :all: -r requirements.lock
.venv/bin/python scraper/ti_scraper.py --days 14
.venv/bin/python scraper/build_site.py
python3 -m http.server --directory docs
```

Posts appear in each site's own language.
