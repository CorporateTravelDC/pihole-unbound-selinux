#!/usr/bin/env python3
"""gigl.py -- the gig-app telemetry lists: validate, record DNS evidence, and build the importable files.

  gigl.py validate              schema, duplicates, privacy scrub, status-vs-evidence rules (exit 1 on any problem)
  gigl.py build                 write <platform>.txt, gig-apps-combined.txt and gig-apps.json beside data/
  gigl.py record-dns DOMAIN     append a dns-record evidence item (A/AAAA/CNAME at this moment) to that entry
  gigl.py status                per-platform counts by status

Data lives in lists/gig-apps/data/<platform>.json (one file per platform). Standard library only.
Status tiers, lowest to highest: proposed -> corroborated -> verified -> listed. delisted needs a reason.
  corroborated  two independent reporters, or at least one public source with a URL
  verified      a maintainer's own observation, or two independent reproductions
  listed        verified + breakage is not breaks:* + a maintainer's listed_by/listed_on
A claimed status may never exceed what the evidence supports. Nothing is ever imported as BLOCKING by default:
the generated files are meant for audit (watch, log, compare) unless the user opts in to enforce, and even then
only the `listed` tier is offered, never an entry labelled breaks:*.
"""
from __future__ import annotations

import datetime as dt
import ipaddress
import json
import re
import socket
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent          # lists/gig-apps
DATA = HERE / "data"
TIERS = ["proposed", "corroborated", "verified", "listed"]
# The single maintainer who may list entries (listed_by) and whose own observations count as maintainer evidence.
# Change it here only when maintainership changes; validate refuses any other listed_by.
MAINTAINER = "operator"
CATEGORIES = {"telemetry", "analytics", "ads", "crash-reporting", "attribution", "unknown"}
EVIDENCE_TYPES = {"own-observation", "public-source", "contributor-report", "dns-record"}
# own-observation may carry "attestation": true for the maintainer's own signed-off statement of long-running blocking
BREAKAGE = re.compile(r"^(safe-to-block-tested|unknown|breaks:[a-z0-9 ,/-]{3,80})$")
DOMAIN = re.compile(r"^(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# ---- privacy scrub: what a contribution must never carry --------------------------------------------------------
SCRUB = [
    ("email address", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("phone number", re.compile(r"(?<![\w.])(\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}(?!\w)")),
    ("GPS coordinates", re.compile(r"-?\d{1,3}\.\d{3,}\s*,\s*-?\d{1,3}\.\d{3,}")),
    ("street address", re.compile(r"\b\d{1,6}\s+[A-Z][a-z]+(\s[A-Z][a-z]+)*\s(St|Street|Ave|Avenue|Rd|Road|Blvd|Dr|Drive|Ln|Lane|Ct|Way)\b")),
    ("UUID / device or account id", re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")),
    ("IMEI-like number", re.compile(r"(?<!\d)\d{15}(?!\d)")),
    ("token or key", re.compile(r"\b(?:[A-Za-z0-9+/_-]{40,}|[0-9a-fA-F]{32,})\b")),
    ("bearer/API token marker", re.compile(r"(?i)\b(bearer|authorization|api[_-]?key|secret|password|session)\s*[:=]")),
    ("account or driver id label", re.compile(r"(?i)\b(driver|rider|courier|dasher|shopper|account|user)[ _-]?(id|uuid|number)\s*[:=#]")),
]
# IP addresses are allowed only inside dns-record evidence (`records`), and only public ones.
IP_TEXT = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])|(?<![\w:])[0-9a-fA-F]{1,4}(?::[0-9a-fA-F]{0,4}){2,7}(?![\w:])")


def _public_ip(text: str) -> bool:
    try:
        return ipaddress.ip_address(text).is_global
    except ValueError:
        return False


def scrub_problems(where: str, value) -> list[str]:
    """Problems found in any free text of an entry (records of dns-record evidence are checked separately)."""
    out = []
    if isinstance(value, dict):
        for k, v in value.items():
            if k == "records":
                for r in v if isinstance(v, list) else [v]:
                    for ip in IP_TEXT.findall(str(r)):
                        if not _public_ip(ip):
                            out.append(f"{where}.records: non-public address")
                continue
            if k in ("domain", "url"):
                continue                                   # the subject itself / a source link
            out += scrub_problems(f"{where}.{k}", v)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            out += scrub_problems(f"{where}[{i}]", v)
    elif isinstance(value, str):
        for label, rx in SCRUB:
            if rx.search(value):
                out.append(f"{where}: looks like a {label}; remove it")
        if IP_TEXT.search(value):
            out.append(f"{where}: IP addresses belong only in dns-record evidence")
    return out


# ---- status rules ------------------------------------------------------------------------------------------------
def supported_tier(entry: dict) -> str:
    ev = entry.get("evidence", [])
    reporters = {e.get("reporter") for e in ev if e.get("type") in ("own-observation", "contributor-report") and e.get("reporter")}
    public = [e for e in ev if e.get("type") == "public-source" and e.get("url", "").startswith("https://")]
    maintainer_obs = [e for e in ev if e.get("type") == "own-observation" and e.get("maintainer") is True
                      and e.get("reporter") == MAINTAINER]
    repro = {e.get("reporter") for e in ev if e.get("reproduced") is True and e.get("reporter")}
    tier = "proposed"
    if len(reporters) >= 2 or public or maintainer_obs:
        tier = "corroborated"
    if maintainer_obs or len(repro) >= 2:
        tier = "verified"
    if (tier == "verified" and not str(entry.get("breakage", "")).startswith("breaks:")
            and entry.get("listed_by") == MAINTAINER and DATE.match(str(entry.get("listed_on", "")))):
        tier = "listed"
    return tier


def entry_problems(platform: str, e: dict) -> list[str]:
    where = f"{platform}:{e.get('domain', '?')}"
    p = []
    match = e.get("match", "exact")
    if match not in ("exact", "regex"):
        p.append(f"{where}: match must be exact or regex")
    if match == "exact" and not DOMAIN.match(str(e.get("domain", ""))):
        p.append(f"{where}: not a valid lowercase domain")
    if match == "regex":
        try:
            re.compile(e.get("domain", ""))
        except re.error as err:
            p.append(f"{where}: regex does not compile ({err})")
    if e.get("listed_by") not in (None, MAINTAINER):
        p.append(f"{where}: listed_by must be the maintainer ({MAINTAINER!r}); contributions arrive as pull requests or issues")
    if e.get("platform") != platform:
        p.append(f"{where}: platform field must be {platform!r}")
    if e.get("category") not in CATEGORIES:
        p.append(f"{where}: category must be one of {sorted(CATEGORIES)}")
    if not BREAKAGE.match(str(e.get("breakage", ""))):
        p.append(f"{where}: breakage must be safe-to-block-tested, unknown or breaks:<what>")
    status = e.get("status")
    if status == "delisted":
        if not e.get("delisted_reason"):
            p.append(f"{where}: delisted needs delisted_reason")
    elif status not in TIERS:
        p.append(f"{where}: status must be one of {TIERS + ['delisted']}")
    elif TIERS.index(status) > TIERS.index(supported_tier(e)):
        p.append(f"{where}: status {status} is not supported by its evidence (supports {supported_tier(e)})")
    for f in ("first_seen", "last_confirmed"):
        if not DATE.match(str(e.get(f, ""))):
            p.append(f"{where}: {f} must be YYYY-MM-DD")
    ev = e.get("evidence")
    if not isinstance(ev, list) or not ev:
        p.append(f"{where}: at least one evidence item is required (no proof, no entry)")
        ev = []
    for i, item in enumerate(ev):
        t = item.get("type")
        if t not in EVIDENCE_TYPES:
            p.append(f"{where}: evidence[{i}].type must be one of {sorted(EVIDENCE_TYPES)}")
        if not DATE.match(str(item.get("date", ""))):
            p.append(f"{where}: evidence[{i}].date must be YYYY-MM-DD")
        if t == "public-source" and not (item.get("url", "").startswith("https://") and item.get("license")):
            p.append(f"{where}: evidence[{i}] public-source needs an https url and the source's license")
        if t in ("own-observation", "contributor-report") and not (item.get("method") and item.get("app")):
            p.append(f"{where}: evidence[{i}] needs app (name + version or 'unknown') and method")
    p += scrub_problems(where, e)
    return p


def load() -> dict[str, list[dict]]:
    out = {}
    for f in sorted(DATA.glob("*.json")):
        doc = json.loads(f.read_text())
        if doc.get("platform") != f.stem:
            raise SystemExit(f"{f.name}: top-level platform must be {f.stem!r}")
        out[f.stem] = doc.get("entries", [])
    return out


def validate(data: dict[str, list[dict]]) -> list[str]:
    problems, seen = [], {}
    for platform, entries in data.items():
        for e in entries:
            problems += entry_problems(platform, e)
            key = (e.get("match", "exact"), e.get("domain"))
            if key in seen:
                problems.append(f"{platform}:{e.get('domain')}: duplicate (also in {seen[key]})")
            seen[key] = platform
    return problems


# ---- outputs -----------------------------------------------------------------------------------------------------
HEADER = """# gig-apps/{name} -- generated by lists/gig-apps/tools/gigl.py on {when}. Do not edit; edit data/*.json.
# DEFAULT USE IS AUDIT (watch and log), NOT BLOCKING. Blocking gig-app endpoints can break offers, navigation,
# location or payouts, and a platform may treat it as tampering. Read lists/gig-apps/README.md first.
# Each line: <domain or regex>  # status=<tier> breakage=<label> category=<category>
"""


def _line(e: dict) -> str:
    return f"{e['domain']}  # status={e['status']} breakage={e['breakage']} category={e['category']}"


def build(data: dict[str, list[dict]], when: str | None = None) -> dict[str, str]:
    # deterministic: the newest date in the data, so a rebuild with unchanged data changes nothing (the maintainer can rebuild and diff)
    when = when or max((e.get("last_confirmed", "") for es in data.values() for e in es), default="") or "unknown"
    files, combined, doc = {}, [], {"generated_at": when, "default_mode": "audit",
                                     "enforce_rule": "status=listed and breakage not breaks:*", "platforms": {}}
    for platform, entries in sorted(data.items()):
        live = [e for e in entries if e.get("status") != "delisted"]
        exact = sorted((e for e in live if e.get("match", "exact") == "exact"), key=lambda e: e["domain"])
        rx = sorted((e for e in live if e.get("match") == "regex"), key=lambda e: e["domain"])
        body = HEADER.format(name=platform, when=when) + "# [deny-exact]\n" + "".join(_line(e) + "\n" for e in exact)
        body += "# [deny-regex]\n" + "".join(_line(e) + "\n" for e in rx)
        files[f"{platform}.txt"] = body
        combined += [(platform, e) for e in exact + rx]
        doc["platforms"][platform] = {
            "deny_exact": [{k: e[k] for k in ("domain", "status", "breakage", "category")} for e in exact],
            "deny_regex": [{k: e[k] for k in ("domain", "status", "breakage", "category")} for e in rx],
            "enforce_eligible": [e["domain"] for e in exact + rx
                                 if e["status"] == "listed" and not e["breakage"].startswith("breaks:")],
        }
    files["gig-apps-combined.txt"] = HEADER.format(name="combined (all platforms)", when=when) + "".join(
        f"{_line(e)} platform={p}\n" for p, e in sorted(combined, key=lambda x: (x[1].get("match", "exact"), x[1]["domain"])))
    files["gig-apps.json"] = json.dumps(doc, indent=2, sort_keys=True) + "\n"
    return files


def record_dns(domain: str, reporter: str = "maintainer") -> dict:
    """A dns-record evidence item for `domain` right now. Run it against a resolver that does NOT block the name
    (CI, or a machine outside your filtered network): a 0.0.0.0/:: answer is recorded as blocked-by-local-resolver."""
    records, cname = [], []
    try:
        out = subprocess.run(["dig", "+short", "+time=3", "+tries=1", domain, "CNAME"], capture_output=True,
                             text=True, timeout=10).stdout.split()
        cname = [c.rstrip(".") for c in out]
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        for fam, _, _, _, sa in socket.getaddrinfo(domain, None):
            records.append(sa[0])
    except socket.gaierror as err:
        records = [f"no-answer ({err.__class__.__name__})"]
    records = sorted(set(records))
    note = "blocked-by-local-resolver" if any(r in ("0.0.0.0", "::") for r in records) else "resolves"
    return {"type": "dns-record", "date": dt.date.today().isoformat(), "reporter": reporter,
            "method": "gigl.py record-dns (getaddrinfo + dig CNAME)", "records": records, "cname": cname, "note": note}


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "validate"
    data = load()
    if cmd == "validate":
        probs = validate(data)
        for p in probs:
            print("FAIL", p)
        print(f"gig-apps: {sum(len(v) for v in data.values())} entries, {len(data)} platforms, {len(probs)} problem(s)")
        return 1 if probs else 0
    if cmd == "build":
        probs = validate(data)
        if probs:
            print("refused: fix validation problems first (gigl.py validate)"); return 1
        for name, body in build(data).items():
            (HERE / name).write_text(body)
            print("wrote", name)
        return 0
    if cmd == "status":
        for platform, entries in sorted(data.items()):
            c = {t: 0 for t in TIERS + ["delisted"]}
            for e in entries:
                c[e.get("status", "proposed")] = c.get(e.get("status", "proposed"), 0) + 1
            print(f"{platform:14s} " + " ".join(f"{k}={v}" for k, v in c.items()))
        return 0
    if cmd == "record-dns" and len(argv) > 2:
        dom = argv[2]
        for platform, entries in data.items():
            for e in entries:
                if e.get("domain") == dom:
                    e.setdefault("evidence", []).append(record_dns(dom))
                    f = DATA / f"{platform}.json"
                    doc = json.loads(f.read_text()); doc["entries"] = entries
                    f.write_text(json.dumps(doc, indent=2) + "\n")
                    print(f"recorded dns evidence for {dom} in {f.name}")
                    return 0
        print(f"{dom}: no such entry"); return 1
    print(__doc__); return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
