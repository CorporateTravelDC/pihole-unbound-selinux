#!/usr/bin/env python3
"""scripts/import-lists-gig.py -- the gig-app side of scripts/import-lists.sh (opt-in lists; audit by default).

  import-lists-gig.py audit GIG_JSON PLATFORMS [--ftl DB] [--days N]
        how often this network looked each name up (adds nothing)
  import-lists-gig.py plan GIG_JSON PLATFORMS [--status S,S] [--only-existing P,P --gravity DB]
        "LIST<TAB>NAME" lines --gig-enforce would import

PLATFORMS is `all` or a comma list of platform slugs from GIG_JSON (lists/gig-apps/gig-apps.json, built by the
subtree's tools/gigl.py: platforms.<slug>.deny_exact / deny_regex, each entry with domain, status and breakage).
An entry whose breakage is breaks:* is never planned for import, with any flag; the audit shows it with its label.
  --status S,S          only entries with one of these statuses (default: listed, the subtree's own enforce rule)
  --only-existing P,P   for these platforms, only entries ALREADY on this Pi-hole's list of the same kind: nothing new
                        is blocked for them (for a platform under a before/after trial)
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from pathlib import Path

SECTIONS = {"deny_exact": "deny-exact", "deny_regex": "deny-regex"}
DOMAIN_RE = re.compile(r"^[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?)+$")
REGEX_RE = re.compile(r"^[^\s\"'`]{1,255}$")


def select(gig: Path, want: str) -> dict[str, list[dict]]:
    doc = json.loads(gig.read_text())
    plats = doc.get("platforms") or {}
    names = sorted(plats) if want == "all" else [w.strip() for w in want.split(",") if w.strip()]
    unknown = [n for n in names if n not in plats]
    if unknown:
        raise SystemExit(f"import-lists: no gig-app list named {', '.join(unknown)} (have: {', '.join(sorted(plats)) or 'none'})")
    out = {}
    for n in names:
        ents = []
        for key, lst in SECTIONS.items():
            for e in plats[n].get(key, []):
                name = str(e.get("domain", ""))
                ok = DOMAIN_RE.match(name) if lst == "deny-exact" else REGEX_RE.match(name)
                if not ok:
                    raise SystemExit(f"import-lists: gig-app list {n}: an invalid entry")
                ents.append({"list": lst, "name": name, "status": e.get("status", "proposed"),
                             "breakage": str(e.get("breakage", "unknown"))})
        out[n] = ents
    return out


def breaks(e: dict) -> list[str]:
    return [e["breakage"]] if e.get("breakage", "").startswith("breaks:") else []


def audit(sel: dict[str, list[dict]], ftl: Path, days: float) -> None:
    counts: dict[str, int] = {}
    readable = ftl.is_file()
    if readable:
        try:
            con = sqlite3.connect(f"file:{ftl}?mode=ro", uri=True, timeout=10)
            exact = sorted({e["name"] for ents in sel.values() for e in ents if e["list"].endswith("exact")})
            since = time.time() - days * 86400
            for i in range(0, len(exact), 500):
                chunk = exact[i:i + 500]
                q = f"SELECT domain, COUNT(*) FROM queries WHERE timestamp > ? AND domain IN ({','.join('?' * len(chunk))}) GROUP BY domain"
                counts.update({d: n for d, n in con.execute(q, [since, *chunk])})
            con.close()
        except sqlite3.Error:
            readable = False
    print(f"   audit only: nothing is added. Lookups in the last {days:g} days"
          + ("" if readable else f" (unknown: {ftl} not readable; run with sudo to count)") + ":")
    for slug, ents in sel.items():
        print(f"   {slug}: {len(ents)} entries")
        for e in ents:
            n = counts.get(e["name"]) if e["list"].endswith("exact") and readable else None
            lb = " ".join(breaks(e))
            print(f"      {e['list']:11} {e['name']:50} {'-' if n is None else n:>6}  {e['status']:12} {lb}")


TYPES = {"allow-exact": 0, "deny-exact": 1, "allow-regex": 2, "deny-regex": 3}


def existing(gravity: Path) -> set[tuple[str, str]]:
    """What this Pi-hole already has; empty when gravity.db cannot be read (so --only-existing plans nothing)."""
    try:
        con = sqlite3.connect(f"file:{gravity}?mode=ro", uri=True, timeout=10)
    except sqlite3.Error:
        return set()
    try:
        rev = {v: k for k, v in TYPES.items()}
        return {(rev[t], d) for t, d in con.execute("SELECT type, domain FROM domainlist") if t in rev}
    except sqlite3.Error:
        return set()
    finally:
        con.close()


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(usage=__doc__)
    p.add_argument("mode", choices=("audit", "plan"))
    p.add_argument("gig", type=Path)
    p.add_argument("platforms")
    p.add_argument("--ftl", type=Path, default=Path("/etc/pihole/pihole-FTL.db"))
    p.add_argument("--days", type=float, default=7)
    p.add_argument("--status", default="listed")
    p.add_argument("--only-existing", default="")
    p.add_argument("--gravity", type=Path, default=Path("/etc/pihole/gravity.db"))
    a = p.parse_args(argv)
    sel = select(a.gig, a.platforms)
    if a.mode == "audit":
        audit(sel, a.ftl, a.days)
        return 0
    statuses = {x for x in a.status.split(",") if x} or {"listed"}
    only = {x for x in a.only_existing.split(",") if x}
    have = existing(a.gravity) if only & set(sel) else set()
    for slug, ents in sel.items():
        for e in ents:
            if breaks(e):
                continue
            if e["status"] not in statuses:
                continue
            if slug in only and (e["list"], e["name"]) not in have:
                continue
            print(f"{e['list']}\t{e['name']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
