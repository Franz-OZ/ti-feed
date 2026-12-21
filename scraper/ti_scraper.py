#!/usr/bin/env python3
"""Collect recent posts from Transparency International chapter websites.

Usage:  .venv/bin/python scraper/ti_scraper.py [--days 14] [--only Country,Country]

Each site in sites.json is read through its WordPress REST API, RSS feed, sitemap
or HTML news listing (merged and de-duplicated). Every post published in the
window is stored in data/ti_posts.db (SQLite) and exported to data/ti_posts.jsonl
and data/ti_posts.csv.
"""
import argparse, csv, hashlib, json, re, sqlite3, sys, time, threading
import concurrent.futures as cf
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse, urlencode, parse_qsl, urlunparse
from xml.etree import ElementTree as ET

import feedparser, requests, trafilatura
from bs4 import BeautifulSoup
from dateutil import parser as dparser

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
UA = {
    # A full browser UA is required: bare "Mozilla/5.0" gets 466 on transparency.sk,
    # python-requests gets 406/redirects on ti-bih.org, seffaflik.org, transparency.mk.
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml,application/json;q=0.9,*/*;q=0.8",
    "Accept-Language": "en,*;q=0.5",
}
WP_SKIP_TYPES = {"pages", "media", "blocks", "templates", "template-parts", "navigation", "menu-items", "font-families",
                 "font-faces", "global-styles", "elementor_library", "jet-menu", "jet-engine", "jupiterx-popups",
                 "foogallery", "foogallery-album", "rm_content_editor", "e-floating-buttons", "wp_block", "wp_template"}
MAX_LISTING_LINKS = 60
# One dead or crawling site must not hold up the whole run (the daily job is stopped after 60 minutes).
GIVE_UP_AFTER = 3            # unanswered requests in a row
SITE_BUDGET = 25 * 60        # seconds

# ---------------------------------------------------------------- helpers

def norm_url(u):
    p = urlparse(u.strip())
    q = [(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith(("utm_", "fbclid", "gclid"))]
    path = p.path.rstrip("/") or "/"
    return urlunparse((p.scheme.lower(), p.netloc.lower().removeprefix("www."), path, "", urlencode(q), ""))

def to_dt(v):
    if not v:
        return None
    try:
        if isinstance(v, time.struct_time):
            return datetime(*v[:6], tzinfo=timezone.utc)
        d = dparser.parse(str(v))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None

MONTHS = {  # local month names -> number (sr/hr/bs, sl, mk, sq, ro, lv, de, it, sv)
    1: "januar januara siječanj siječnja јануари janar ianuarie janvāris januari jänner gennaio", 2: "februar februara veljača veljače февруари shkurt februarie februāris februari febbraio",
    3: "mart marta ožujak ožujka marec marca март mars martie marts märz marzo", 4: "april aprila travanj travnja април prill aprilie aprīlis aprile",
    5: "maj maja svibanj svibnja мај maj mai mais maijs maggio", 6: "jun juna lipanj lipnja junij junija јуни qershor iunie jūnijs juni giugno",
    7: "jul jula srpanj srpnja julij julija јули korrik iulie jūlijs juli luglio", 8: "avgust avgusta kolovoz kolovoza august augusta август gusht augusts augusti agosto",
    9: "septembar septembra rujan rujna september septembra септември shtator septembrie septembris settembre", 10: "oktobar oktobra listopad listopada oktober oktobra октомври tetor octombrie oktobris oktober ottobre",
    11: "novembar novembra studeni studenoga november novembra ноември nëntor noiembrie novembris novemberr novembre", 12: "decembar decembra prosinac prosinca december decembra декември dhjetor decembrie decembris dezember dicembre",
}
MONTH_RX = {w: n for n, ws in MONTHS.items() for w in ws.split()}

def page_date(html):
    """Fallback: find a dated phrase like '21 decembar 2026' or '21.12.2026' in the page text."""
    t = BeautifulSoup(html, "lxml").get_text(" ")
    t = re.sub(r"\s+", " ", t)
    for m in re.finditer(r"\b(\d{1,2})\.?\s+([a-zA-Zčćžšđëçăâîșțāēīūķļņ\u0400-\u04ff]+)\.?,?\s+(20\d\d)\b", t):
        mon = MONTH_RX.get(m.group(2).lower())
        if mon:
            try: return datetime(int(m.group(3)), mon, int(m.group(1)), tzinfo=timezone.utc)
            except ValueError: pass
    m = re.search(r"\b(\d{1,2})\.(\d{1,2})\.(20\d\d)\b", t)
    if m:
        try: return datetime(int(m.group(3)), int(m.group(2)), int(m.group(1)), tzinfo=timezone.utc)
        except ValueError: pass
    return None

def html_to_text(h):
    if not h:
        return ""
    s = BeautifulSoup(h, "lxml")
    for t in s(["script", "style", "noscript"]):
        t.decompose()
    txt = s.get_text("\n")
    return re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t\xa0]+", " ", txt)).strip()

def attachments(h, base):
    if not h:
        return []
    s = BeautifulSoup(h, "lxml")
    out = []
    for a in s.find_all("a", href=True):
        href = urljoin(base, a["href"])
        if re.search(r"\.(pdf|docx?|xlsx?|pptx?)($|\?)", href, re.I):
            out.append(href)
    return sorted(set(out))

TYPE_RULES = [
    ("press_release", r"press|pressemitteil|comunicat|priopćen|priopcen|pressiteade|tiedote|saopšten|saopsten|basın|basin|komunikat|soobshch|pranešim|persbericht|pressmeddel|δελτ|соопшт|прессрел|priop"),
    ("publication",   r"publi|report|rapport|bericht|izvješ|izvjes|raport|study|studie|analiz|research|valjaanne|issue|radovi|policy-brief|izvešt"),
    ("event",         r"event|veranstalt|evento|događ|dogadj|webinar|conference|konferen|seminar|workshop|delavnic|ünnep|forum|invitation|inbjudan|kutsu|üritus"),
    ("opinion",       r"blog|opinion|comment|kommentar|kolumn|column|op-ed|interview|gastbeitrag|vélemény|stav"),
    ("media",         r"podcast|video|galer|photo|media-coverage|u-medijima|in-the-media|medijima|presseschau"),
    ("campaign",      r"campaign|kampagne|kampanj|petition|peticij|donat|spend|giving"),
]

# Job adverts are hidden from the feed, so a wrong match loses a real post. Match whole words only
# ("intern" once hid every "Transparency International" headline): plain words count in the site's own
# section names, titles need an unambiguous phrase ("the regulator must do its job" is news).
JOB_SECTION = re.compile(r"\b(jobs?|careers?|vacanc(y|ies)|vacatures?|karriere|stellen(angebote?|ausschreibung(en)?)|internships?|lavora-con-noi|zaposlitev|zapošljavanje|zaposljavanje|állás(ok)?|praktikplats(er)?)\b")
JOB_TITLE = re.compile(r"\b(job (offer|opening|opportunity|vacancy|advert)s?|vacancy (notice|announcement)|(we are|we're|is|now) hiring|call for interns|internship (offer|opportunity|position|programme|program)s?|stellen(angebot|ausschreibung)|wir suchen dich|vacature|offre d.emploi|offre de stage|oferta de empleo|álláshirdetés|állásajánlat|iş ilanı|konkurs za posao|natječaj za radno mjesto|oglas za posao)\b")

def classify(source, categories, path, title):
    title = (title or "").lower()
    sections = " ".join([source or "", categories or "", path.rstrip("/").rsplit("/", 1)[0]]).lower()
    if JOB_SECTION.search(sections) or JOB_TITLE.search(title):
        return "job"
    blob = " ".join(p for p in (source, categories, path, title) if p).lower()
    for name, rx in TYPE_RULES:
        if re.search(rx, blob):
            return name
    return "news"

# ---------------------------------------------------------------- fetching

class Site:
    def __init__(self, country, cfg, meta, since):
        self.country, self.cfg, self.meta, self.since = country, cfg, meta, since
        self.base = cfg["base"].rstrip("/")
        self.timeout = cfg.get("timeout", 45)
        self.ignore_status = cfg.get("ignore_status", False)
        self.s = requests.Session(); self.s.headers.update(UA)
        self.log = []
        self.items = {}          # norm_url -> dict
        self.lang = None
        self.working = set()     # methods that returned something usable
        self.problems = []       # plain-language reasons why posts may be missing (shown on the site)
        self.last_err = ""
        self.unanswered = 0
        self.started = None

    def problem(self, text):
        if text not in self.problems:
            self.problems.append(text)

    def get(self, url, **kw):
        self.started = self.started or time.monotonic()
        if self.unanswered >= GIVE_UP_AFTER:
            return None
        if time.monotonic() - self.started > SITE_BUDGET:
            self.last_err = "too slow"
            self.problem("site too slow, stopped before the end")
            return None
        for attempt in range(2):
            try:
                r = self.s.get(url, timeout=self.timeout, **kw)
                self.unanswered = 0
                time.sleep(0.4)  # be polite
                if r.status_code >= 400 and not self.ignore_status:
                    self.log.append(f"HTTP {r.status_code} {url}")
                    self.last_err = f"HTTP {r.status_code}"
                    return None
                return r
            except Exception as e:
                err = e
                time.sleep(2)
        self.log.append(f"ERR {type(err).__name__} {url}")
        self.unanswered += 1
        if self.unanswered == GIVE_UP_AFTER:
            self.problem("site stopped answering")
        self.last_err = "timed out" if "Timeout" in type(err).__name__ else "no connection"
        return None

    def add(self, url, **f):
        key = norm_url(url)
        cur = self.items.get(key, {})
        for k, v in f.items():
            if v and not cur.get(k):
                cur[k] = v
        cur.setdefault("url", url)
        self.items[key] = cur

    # --- WordPress REST API
    def wp(self, types):
        auto = types == "auto"
        if auto:
            r = self.get(self.base + "/wp-json/wp/v2/types")
            if r is None:
                types = ["posts"]
                self.problem(f"list of post sections unavailable ({self.last_err})")
            else:
                try:
                    types = [v.get("rest_base") or k for k, v in r.json().items()]
                except Exception:
                    types = ["posts"]
                    self.problem("list of post sections unreadable")
                types = [t for t in types if t not in WP_SKIP_TYPES and re.fullmatch(r"[a-z0-9_-]+", t)]
        after = self.since.strftime("%Y-%m-%dT%H:%M:%S")
        n = 0
        for t in types:
            for page in range(1, 20):
                q = {"after": after, "per_page": 50, "page": page, "_embed": "wp:term,author"}
                r = self.get(f"{self.base}/wp-json/wp/v2/{t}?{urlencode(q)}")
                if r is None:
                    # plugin-made types often refuse public access; that is normal, not a fault
                    private = auto and t != "posts" and self.last_err in ("HTTP 400", "HTTP 401", "HTTP 403", "HTTP 404")
                    if not private:
                        self.problem(f"section '{t}' unavailable ({self.last_err})")
                    break
                try:
                    posts = r.json()
                except Exception:
                    posts = None
                if not isinstance(posts, list):
                    self.log.append(f"bad json {t}")
                    self.problem(f"section '{t}' returned something other than posts")
                    break
                self.working.add("wp")
                if not posts:
                    break
                for p in posts:
                    terms = [x.get("name") for grp in (p.get("_embedded", {}).get("wp:term") or []) for x in (grp or []) if isinstance(x, dict)]
                    auth = [a.get("name") for a in (p.get("_embedded", {}).get("author") or []) if isinstance(a, dict) and a.get("name")]
                    content_html = (p.get("content") or {}).get("rendered", "")
                    self.add(p["link"], title=html_to_text((p.get("title") or {}).get("rendered", "")),
                             published_at=to_dt(p.get("date_gmt") or p.get("date")), updated_at=to_dt(p.get("modified_gmt")),
                             source_type=t, categories=[x for x in terms if x], author=", ".join(auth),
                             excerpt=html_to_text((p.get("excerpt") or {}).get("rendered", "")),
                             content_html=content_html, method="wp_api")
                    n += 1
                if len(posts) < 50:
                    break
        self.log.append(f"wp {types}: {n}")

    # --- RSS / Atom
    def rss(self, urls):
        n = 0
        for u in urls:
            r = self.get(u)
            if r is None:
                self.problem(f"news feed unavailable ({self.last_err})")
                continue
            f = feedparser.parse(r.content)
            if not f.entries:
                self.problem("news feed is empty or unreadable")
                continue
            self.working.add("rss")
            for e in f.entries:
                d = to_dt(e.get("published_parsed") or e.get("updated_parsed") or e.get("published"))
                if d and d < self.since:
                    continue
                content = (e.get("content") or [{}])[0].get("value", "") if e.get("content") else ""
                self.add(e.get("link", ""), title=html_to_text(e.get("title", "")), published_at=d,
                         categories=[t.get("term") for t in e.get("tags", []) if t.get("term")],
                         author=e.get("author", ""), excerpt=html_to_text(e.get("summary", "")),
                         content_html=content, method="rss", source_type="feed")
                n += 1
        self.log.append(f"rss: {n}")

    # --- sitemap (lastmod only tells us what changed; real date comes from the page)
    def sitemap(self, urls, depth=0):
        n = 0
        for u in urls:
            r = self.get(u)
            if r is None:
                self.problem(f"sitemap unavailable ({self.last_err})")
                continue
            try:
                root = ET.fromstring(r.content)
            except ET.ParseError:
                self.problem("sitemap unreadable")
                continue
            self.working.add("sitemap")
            ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
            subs = [(l.findtext("sm:loc", "", ns), to_dt(l.findtext("sm:lastmod", "", ns))) for l in root.findall("sm:sitemap", ns)]
            if subs and depth < 2:
                keep = [loc for loc, lm in subs if (lm is None or lm >= self.since) and not re.search(r"(page|categor|tag|author|attachment|media)", loc)]
                self.sitemap(keep[:15], depth + 1)
            for l in root.findall("sm:url", ns):
                loc, lm = l.findtext("sm:loc", "", ns), to_dt(l.findtext("sm:lastmod", "", ns))
                if lm and lm >= self.since:
                    self.add(loc, method="sitemap", updated_at=lm, needs_date=True)
                    n += 1
        if depth == 0:
            self.log.append(f"sitemap: {n} candidates")

    # --- HTML listing pages
    def listing(self, cfg):
        rx = re.compile(cfg["pattern"])
        links = []
        for u in cfg["urls"]:
            r = self.get(u)
            if r is None:
                self.problem(f"news page {urlparse(u).path or '/'} unavailable ({self.last_err})")
                continue
            s = BeautifulSoup(r.text, "lxml")
            for a in s.find_all("a", href=True):
                h = urljoin(r.url, a["href"]).split("#")[0]
                if rx.search(h) and h not in links:
                    links.append(h)
        for h in links[:cfg.get("max_links", MAX_LISTING_LINKS)]:
            self.add(h, method="listing", needs_date=True)
        if links:
            self.working.add("listing")
        else:
            self.problem("no post links found on the news page (layout changed or access blocked)")
        self.log.append(f"listing: {len(links)} links")

    # --- full article fetch / enrichment
    def enrich(self, it):
        need_page = it.get("needs_date") or len(html_to_text(it.get("content_html", ""))) < 400
        if not need_page:
            return it
        r = self.get(it["url"])
        if r is None:
            it["page_failed"] = True
            return it
        html = r.text
        doc = trafilatura.bare_extraction(html, url=it["url"], with_metadata=True, include_comments=False)
        if doc is not None and hasattr(doc, "as_dict"):
            doc = doc.as_dict()
        doc = doc or {}
        main_html = trafilatura.extract(html, url=it["url"], output_format="html", include_links=True) or ""
        if not it.get("published_at"):
            d = to_dt(doc.get("date"))
            if d and d.year < 2005:      # trafilatura falls back to 2001-01-01 when it finds nothing
                d = None
            if self.cfg.get("prefer_page_date"):   # Serbia: trafilatura picks wrong years; "Datum kreiranja" is right
                d = page_date(html) or d
            it["published_at"] = d or page_date(html)
        if not it.get("title"):
            s = BeautifulSoup(html, "lxml")
            h1 = next((h.get_text(" ", strip=True) for h in s.find_all("h1") if len(h.get_text(strip=True)) > 12), None)
            og = (s.find("meta", property="og:title") or {}).get("content")
            it["title"] = h1 or og or doc.get("title")
        it["author"] = it.get("author") or doc.get("author")
        it["image_url"] = doc.get("image")
        if not it.get("categories"):
            it["categories"] = [c for c in (doc.get("categories") or []) + (doc.get("tags") or []) if c]
        if len(main_html) > len(it.get("content_html") or ""):
            it["content_html"] = main_html
        it["page_attachments"] = attachments(html, it["url"])
        m = re.search(r'<html[^>]*\blang="([a-zA-Z-]+)"', html)
        if m:
            it["lang"] = m.group(1).split("-")[0].lower()
        return it

    def run(self):
        m = self.cfg["methods"]
        r = self.get(self.base + "/")
        if r is not None:
            mm = re.search(r'<html[^>]*\blang="([a-zA-Z-]+)"', r.text)
            self.lang = mm.group(1).split("-")[0].lower() if mm else None
        if "wp" in m: self.wp(m["wp"])
        if "rss" in m: self.rss(m["rss"])
        if "sitemap" in m: self.sitemap(m["sitemap"])
        if "listing" in m: self.listing(m["listing"])
        out, pages, unopened, undated = [], 0, 0, 0
        for key, it in self.items.items():
            it = self.enrich(it)
            d = it.get("published_at")
            if it.get("needs_date"):
                pages += 1
                unopened += bool(it.get("page_failed"))
                undated += d is None
            if d is None:
                self.log.append(f"no date, skipped {it['url']}")
                continue
            if d < self.since:
                continue
            text = html_to_text(it.get("content_html", ""))
            path = urlparse(it["url"]).path
            out.append({
                "id": hashlib.sha1(key.encode()).hexdigest()[:16],
                "country": self.country,
                "organisation": self.meta.get("organisation", ""),
                "region_group": self.meta.get("group", ""),
                "site": urlparse(self.base).netloc,
                "url": it["url"],
                "title": (it.get("title") or "").strip(),
                "published_at": d.isoformat(),
                "updated_at": it["updated_at"].isoformat() if it.get("updated_at") else None,
                "language": it.get("lang") or self.lang,
                "post_type": classify(it.get("source_type") if it.get("source_type") not in ("posts", "feed") else "",
                                      " ".join(it.get("categories") or []), path, it.get("title")),
                "source_type": it.get("source_type"),
                "categories": sorted(set(it.get("categories") or [])),
                "author": it.get("author") or None,
                "excerpt": (it.get("excerpt") or text[:400]).strip(),
                "content_text": text,
                "content_html": it.get("content_html") or "",
                "word_count": len(text.split()),
                "attachments": sorted(set(attachments(it.get("content_html"), it["url"]) + it.get("page_attachments", []))),
                "image_url": it.get("image_url"),
                "method": it.get("method"),
                "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "content_hash": hashlib.sha1(text.encode()).hexdigest()[:16],
                "summary_en": None, "title_en": None, "topics": None,
            })
        if unopened >= 3 and unopened * 2 >= pages:
            self.problem(f"{unopened} of {pages} post pages could not be opened")
        if pages >= 3 and undated == pages:
            self.problem("no dates found on any post page")
            self.working.discard("listing")
        # same story reachable under two URLs (e.g. Serbia lists it in several sections)
        seen, uniq = set(), []
        for r in sorted(out, key=lambda r: -r["word_count"]):
            k = (re.sub(r"\W+", "", r["title"].lower()), r["published_at"][:10])
            if r["title"] and k in seen:
                continue
            seen.add(k); uniq.append(r)
        return uniq

    def state(self):
        return "failed" if not self.working else "partial" if self.problems else "ok"

# ---------------------------------------------------------------- storage

SCHEMA = """
CREATE TABLE IF NOT EXISTS posts (
  id TEXT PRIMARY KEY, country TEXT, organisation TEXT, region_group TEXT, site TEXT,
  url TEXT, title TEXT, title_en TEXT, published_at TEXT, updated_at TEXT, language TEXT,
  post_type TEXT, source_type TEXT, categories TEXT, author TEXT, excerpt TEXT,
  content_text TEXT, content_html TEXT, word_count INTEGER, attachments TEXT, image_url TEXT,
  summary_en TEXT, topics TEXT, method TEXT, fetched_at TEXT, content_hash TEXT);
CREATE INDEX IF NOT EXISTS posts_country_date ON posts(country, published_at);
"""
LIST_FIELDS = ("categories", "attachments", "topics")

def save(rows):
    DATA.mkdir(exist_ok=True)
    db = sqlite3.connect(DATA / "ti_posts.db")
    db.executescript(SCHEMA)
    for r in rows:
        old = db.execute("SELECT summary_en, title_en, topics, content_hash FROM posts WHERE id=?", (r["id"],)).fetchone()
        if old and old[3] == r["content_hash"]:   # keep summaries if content unchanged
            r["summary_en"], r["title_en"], r["topics"] = old[0], old[1], json.loads(old[2]) if old[2] else None
        vals = {k: (json.dumps(v, ensure_ascii=False) if k in LIST_FIELDS and v is not None else v) for k, v in r.items()}
        cols = ",".join(vals)
        db.execute(f"INSERT OR REPLACE INTO posts ({cols}) VALUES ({','.join('?' * len(vals))})", list(vals.values()))
    db.commit()
    all_rows = [dict(zip([c[0] for c in cur.description], row)) for cur in [db.execute("SELECT * FROM posts ORDER BY country, published_at DESC")] for row in cur.fetchall()]
    db.close()
    with open(DATA / "ti_posts.jsonl", "w", encoding="utf-8") as f:
        for r in all_rows:
            r = {k: (json.loads(v) if k in LIST_FIELDS and v else v) for k, v in r.items()}
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    cols = ["country", "published_at", "post_type", "language", "title", "title_en", "url", "word_count", "summary_en", "excerpt"]
    with open(DATA / "ti_posts.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore"); w.writeheader(); w.writerows(all_rows)
    return len(all_rows)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    since = datetime.now(timezone.utc) - timedelta(days=a.days)
    cfg = json.load(open(ROOT / "scraper" / "sites.json", encoding="utf-8"))["sites"]
    meta = {r["country"]: r for r in csv.DictReader(open(ROOT / "ti_chapters_eu_candidates.csv", encoding="utf-8"))}
    meta = {k: {"organisation": v["organisation"], "group": v["group"]} for k, v in meta.items()}
    only = {x.strip() for x in a.only.split(",") if x.strip()}
    sites = [Site(c, s, meta.get(c, {}), since) for c, s in cfg.items() if not only or c in only]
    rows, report = [], []
    with cf.ThreadPoolExecutor(8) as ex:
        futs = {ex.submit(s.run): s for s in sites}
        for fu in cf.as_completed(futs):
            s = futs[fu]
            try:
                got = fu.result()
            except Exception as e:
                got = []; s.log.append(f"CRASH {type(e).__name__}: {e}")
                s.working.clear(); s.problem(f"scraper error ({type(e).__name__})")
            rows += got
            report.append({"country": s.country, "site": urlparse(s.base).netloc, "posts": len(got),
                           "state": s.state(), "problems": s.problems, "log": s.log})
            print(f"{s.country:24} {len(got):3} posts   {s.state():8}" + " | ".join(s.problems + [""]) + " | ".join(l for l in s.log if not l.startswith('no date'))[:220], flush=True)
    total = save(rows)
    DATA.mkdir(exist_ok=True)
    run = {"run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "sites": sorted(report, key=lambda r: r["country"])}
    (DATA / "last_run_report.json").write_text(json.dumps(run, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n{len(rows)} posts this run since {since.date()}; {total} in database -> {DATA}")

if __name__ == "__main__":
    main()
