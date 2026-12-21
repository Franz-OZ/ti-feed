#!/usr/bin/env python3
"""Fail the daily job when chapter websites stop working, so GitHub reports it.

Runs after the feed is published, so a failure here never holds back new posts.
One bad run is often a passing hiccup: a site is reported on its second bad run
in a row and then on every fourteenth (weekly, at two runs a day), or at once when half of all sites are down.
"""
import json, os, sys
from pathlib import Path

status = json.loads((Path(__file__).resolve().parent.parent / "docs" / "status.json").read_text(encoding="utf-8"))
sites = status["sites"]
bad = {c: s for c, s in sites.items() if s["state"] != "ok"}
lines = [f"- **{c}** ({s['site']}): {'; '.join(s['problems'])}. Bad runs in a row: {s['failed_runs']}" for c, s in bad.items()]
lines += [f"- {c} ({s['site']}): working, but unusually quiet; last post {s['last_post']}" for c, s in sites.items() if s["quiet"] and c not in bad]
text = f"{len(sites) - len(bad)} of {len(sites)} sites working\n\n" + "\n".join(lines)
print(text)
if os.environ.get("GITHUB_STEP_SUMMARY"):
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
        f.write("## Chapter websites\n\n" + text + "\n")

report = [c for c, s in bad.items() if s["failed_runs"] == 2 or s["failed_runs"] % 14 == 0]
if not sites or len(bad) * 2 >= len(sites):
    report = list(bad) or ["all sites"]
if report:
    print("::error::Posts may be missing from: " + ", ".join(report))
    sys.exit(1)
