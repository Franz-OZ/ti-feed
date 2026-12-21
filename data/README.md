# TI chapter posts — storage design

> The public site (`docs/posts.json`) carries titles, links and English summaries (`summaries.json`). Full articles are kept in a separate private repository, checked out in `archive/` (see `scraper/articles.py`). The English columns in the table below are not used.

Collected by `scraper/ti_scraper.py` (site rules in `scraper/sites.json`).
Re-run: `.venv/bin/python scraper/ti_scraper.py --days 14` (add `--only "Serbia,Germany"` for a few sites).

## Files

| File | What it is |
|---|---|
| `ti_posts.db` | **Source of truth.** SQLite, one row per post (table `posts`). Re-runs upsert by `id`, so the history accumulates. |
| `ti_posts.jsonl` | Full export, one JSON object per line (lists as real arrays). Good for feeding an LLM or loading into pandas. |
| `ti_posts.csv` | Light view for spreadsheets: no HTML or full text. |
| `last_run_report.json` | Per-site result of the last run: state (`ok`, `partial`, `failed`), problems, and the full log. `build_site.py` turns it into `docs/status.json`. |

## Table `posts`

Three layers: **identity → raw content → derived (enrichment)**. Raw fields are never overwritten by enrichment, so summaries can be regenerated any time.

| Column | Type | Layer | Notes |
|---|---|---|---|
| `id` | text PK | identity | sha1 of the normalised URL (no `www.`, no tracking params, no trailing slash). Stable across runs. |
| `country`, `organisation`, `region_group` | text | identity | From `ti_chapters_eu_candidates.csv` (`EU`, `Western Balkans (candidate)`, `Candidate`…). |
| `site`, `url` | text | identity | Canonical link to the post. |
| `published_at`, `updated_at` | ISO-8601 text | raw | UTC. `published_at` drives the time window. |
| `language` | text | raw | ISO 639-1 from the page `<html lang>` (falls back to the site's homepage language). |
| `title` | text | raw | Original-language title. |
| `post_type` | text | derived (rules) | One of `news`, `press_release`, `publication`, `event`, `opinion`, `job`, `media`, `campaign`. Rule-based from WP post type, categories, URL path and title; refine with the LLM pass. |
| `source_type`, `categories` | text / JSON array | raw | WordPress post type or `feed`; the site's own categories and tags. |
| `author` | text | raw | When the site exposes it. |
| `excerpt` | text | raw | The site's own teaser, or the first 400 characters. |
| `content_text` | text | raw | Full plain-text body (navigation and boilerplate removed). |
| `content_html` | text | raw | Full body HTML, kept so text can be re-extracted later without re-crawling. |
| `word_count` | int | raw | Quick filter for stubs (calendar entries, "office closed" notices). |
| `attachments` | JSON array | raw | Linked PDFs and Office docs: often the actual report. |
| `image_url` | text | raw | Lead image if found. |
| `method` | text | provenance | `wp_api`, `rss`, `sitemap` or `listing`: how the post was found. |
| `fetched_at`, `content_hash` | text | provenance | When it was scraped; hash of `content_text` to detect edits. |
| `title_en` | text | **derived (LLM)** | English title. |
| `summary_en` | text | **derived (LLM)** | 2–4 sentence English summary. Kept across re-runs unless `content_hash` changes. |
| `topics` | JSON array | **derived (LLM)** | Controlled vocabulary, e.g. `whistleblowing`, `public procurement`, `lobbying`, `political finance`, `beneficial ownership`, `judiciary`, `elections`, `media freedom`, `CPI`, `EU funds`. |

### Suggested additions for the enrichment pass

- `entities` (JSON): people, institutions and companies named. Useful for cross-country stories.
- `newsworthiness` (1–5) and `angle` (one line): to triage for The Herald.
- `is_stub` (bool): calendar entries, holiday notices and job ads, so they can be hidden by default.

## Why this shape

- **SQLite first**: zero setup, one file, queryable with SQL, and it opens in DB Browser, Datasette or pandas. Move to Postgres (plus pgvector for semantic search) only if several people write to it at once.
- **Raw and derived are kept apart**: scraping is slow and sites change, so we keep the full HTML once and can re-summarise or re-classify cheaply.
- **The URL hash as key** makes re-runs safe and stops duplicates when the same post appears in a feed and a listing.
