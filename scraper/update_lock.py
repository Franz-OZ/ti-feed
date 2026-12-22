#!/usr/bin/env python3
"""Refresh requirements.lock: the newest versions allowed by requirements.txt, with their fingerprints.

The update job installs only what is in the lock file. Run this now and then, or when GitHub reports a
security problem in a package, then start a "Daily update" run by hand to see that it still works.

Usage: .venv/bin/python scraper/update_lock.py
"""
import json, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
HEAD = """# Exact versions the update job installs, each checked against its fingerprint, so a tampered or
# surprise release can't get in. Made by scraper/update_lock.py from requirements.txt; don't edit by hand.
"""


def resolve():
    """What pip would install on the GitHub machine (Linux, Python 3.12)."""
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "report.json"
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--dry-run", "--ignore-installed", "--only-binary", ":all:",
                        "--python-version", "3.12", "--platform", "manylinux_2_28_x86_64", "--platform", "manylinux2014_x86_64", "--target", tmp,
                        "--report", str(report), "-r", str(ROOT / "requirements.txt")], check=True)
        return [(i["metadata"]["name"], i["metadata"]["version"]) for i in json.loads(report.read_text())["install"]]


def lookup(item):
    name, version = item
    r = requests.get(f"https://pypi.org/pypi/{name}/{version}/json", timeout=30)
    r.raise_for_status()
    d = r.json()
    hashes = sorted({f["digests"]["sha256"] for f in d["urls"] if f["packagetype"] == "bdist_wheel" and not f["yanked"]})
    return name, version, hashes, [v["id"] for v in d.get("vulnerabilities") or [] if not v.get("withdrawn")]


with ThreadPoolExecutor(6) as ex:
    found = sorted(ex.map(lookup, resolve()), key=lambda f: f[0].lower())
for name, version, hashes, problems in found:
    if not hashes:
        sys.exit(f"{name} {version} has no ready-made package; nothing changed")
    if problems:
        print(f"warning: {name} {version} has known security problems: {', '.join(problems)}")
(ROOT / "requirements.lock").write_text(HEAD + "".join(
    f"{n}=={v} \\\n" + " \\\n".join(f"    --hash=sha256:{h}" for h in hs) + "\n" for n, v, hs, _ in found), encoding="utf-8")
print(f"{len(found)} packages locked")
