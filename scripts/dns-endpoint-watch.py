#!/usr/bin/env python3
"""scripts/dns-endpoint-watch.py -- watch one device's DNS for one app family's endpoints, from Pi-hole's own logs.

The mechanics only: every name it knows comes from your config file, and every list there starts empty. Fill it from
what YOU observe (config/dns-endpoint-watch/README.md); config/dns-endpoint-watch/watch.example.json shows the shape
with reserved example names.

What it does, every run (a timer, every few minutes):
  1. Denylist gaps: every name in `tracked_endpoints` must be on Pi-hole's exact denylist (gravity.db domainlist
     type 1). One alert per new gap set; a name in `operator_allowed` is never demanded back.
  2. Reconnect bursts: a query for any `marker_domains` name after `reconnect_gap_min` of silence opens a burst
     window (`burst_window_s` either side). The app re-resolving its markers is what a reconnect looks like.
  3. In a burst, each name under `watched_suffix` that was answered (not blocked) is classified:
       operator-allowed   in `operator_allowed` (logged, never alerted)
       safe-direct        in `known_safe_direct`
       standard           its CNAME chain ends under one of `known_good_cname_targets` (or stays under the suffix)
       NON-STANDARD       anything else: alert (priority 5)
     and a name never seen before from this device, in a burst, is alerted once (priority 4). New names outside any
     burst are logged only.
  4. Blocked lookups of the watched names are counted per name (first and last seen), for before/after comparisons.

  dns-endpoint-watch.py run          one pass (the timer)
  dns-endpoint-watch.py check-config validate the config and print what is being watched

Config: DNS_ENDPOINT_WATCH_CONFIG (default /etc/dns-endpoint-watch/watch.json). Reads Pi-hole's databases read-only
(the unit runs with the pihole group); writes only its state file. Optional ntfy push (docs/ALERTS.md).
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

CONFIG = Path(os.environ.get("DNS_ENDPOINT_WATCH_CONFIG", "/etc/dns-endpoint-watch/watch.json"))
DOMAIN_RE = re.compile(r"^[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?)+$")
LIST_KEYS = ("marker_domains", "known_good_cname_targets", "known_blocked", "known_safe_direct", "tracked_endpoints",
             "operator_allowed")
# Pi-hole v6 query status codes for a blocked answer (gravity, regex, exact denylist, and their CNAME variants)
BLOCKED_STATUS = (1, 4, 5, 9, 10, 11)
DEFAULTS = {
    "client_ip": "", "watched_suffix": "", "family_label": "the watched app", "reconnect_gap_min": 20,
    "burst_window_s": 120, "pihole_db": "/etc/pihole/pihole-FTL.db", "gravity_db": "/etc/pihole/gravity.db",
    "state_file": "/var/lib/dns-endpoint-watch/state.json", "ntfy": {}, **{k: [] for k in LIST_KEYS},
}


class ConfigError(Exception):
    pass


def load_config(path: Path = CONFIG) -> dict:
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError) as e:
        raise ConfigError(f"{path}: {type(e).__name__}") from None
    unknown = set(raw) - set(DEFAULTS) - {"_comment"}
    if unknown:
        raise ConfigError(f"unknown keys: {sorted(unknown)}")
    c = {**DEFAULTS, **{k: v for k, v in raw.items() if k != "_comment"}}
    try:
        ipaddress.ip_address(c["client_ip"])
    except ValueError:
        raise ConfigError("client_ip: one device address") from None
    c["watched_suffix"] = str(c["watched_suffix"]).lower().strip(".")
    if not DOMAIN_RE.match(c["watched_suffix"]):
        raise ConfigError("watched_suffix: a domain name")
    for k in LIST_KEYS:
        if not isinstance(c[k], list):
            raise ConfigError(f"{k}: a list")
        c[k] = [str(x).lower().strip(".") for x in c[k]]
        bad = [x for x in c[k] if not DOMAIN_RE.match(x)]
        if bad:
            raise ConfigError(f"{k}: not domain names: {len(bad)} entr{'y' if len(bad) == 1 else 'ies'}")
    c["reconnect_gap_min"] = float(c["reconnect_gap_min"])
    c["burst_window_s"] = float(c["burst_window_s"])
    return c


def under(name: str, suffix: str) -> bool:
    return name == suffix or name.endswith("." + suffix)


def ro(db: str) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=10)


def denylist(c: dict) -> set[str]:
    con = ro(c["gravity_db"])
    try:
        return {r[0].lower() for r in con.execute("SELECT domain FROM domainlist WHERE type = 1 AND enabled = 1")}
    finally:
        con.close()


def queries(c: dict, since: float) -> list[tuple[float, str, int]]:
    con = ro(c["pihole_db"])
    try:
        return [(float(t), str(d).lower(), int(s)) for t, d, s in con.execute(
            "SELECT timestamp, domain, status FROM queries WHERE client = ? AND timestamp > ? ORDER BY timestamp",
            (c["client_ip"], since))]
    finally:
        con.close()


def cname_chain(name: str) -> list[str]:
    try:
        out = subprocess.run(["dig", "+short", "+time=2", "+tries=1", name], capture_output=True, text=True,
                             timeout=8, stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [ln.strip().rstrip(".").lower() for ln in out.splitlines() if ln.strip().endswith(".")]


def classify(c: dict, name: str, chain_fn=cname_chain) -> str:
    if name in c["operator_allowed"]:
        return "operator-allowed"
    if name in c["known_safe_direct"]:
        return "safe-direct"
    chain = chain_fn(name)
    if not chain:
        return "standard"
    last = chain[-1]
    if under(last, c["watched_suffix"]) or any(under(last, t) for t in c["known_good_cname_targets"]):
        return "standard"
    return "NON-STANDARD"


def notify(c: dict, title: str, msg: str, priority: int) -> None:
    print(f"dns-endpoint-watch: {title}: {msg}", flush=True)
    n = c.get("ntfy") or {}
    if not n.get("url") or not n.get("topic"):
        return
    req = urllib.request.Request(f"{n['url'].rstrip('/')}/{n['topic']}", data=msg.encode()[:3500],
                                 headers={"Title": title, "Priority": str(priority)})
    tf = n.get("token_file")
    if tf and Path(tf).is_file():
        req.add_header("Authorization", f"Bearer {Path(tf).read_text().strip()}")
    try:
        urllib.request.urlopen(req, timeout=8).close()
    except OSError as e:
        print(f"dns-endpoint-watch: ntfy push failed (non-fatal): {type(e).__name__}", flush=True)


def run(c: dict, now: float | None = None, chain_fn=cname_chain, notify_fn=notify) -> dict:
    now = time.time() if now is None else now
    sf = Path(c["state_file"])
    state = json.loads(sf.read_text()) if sf.is_file() else {}
    report = {"gaps": [], "nonstandard": [], "novel_in_burst": [], "novel_elsewhere": [], "allowed_seen": []}

    # 1. denylist gaps
    want = sorted(set(c["tracked_endpoints"]) - set(c["operator_allowed"]))
    if want:
        gaps = sorted(set(want) - denylist(c))
        report["gaps"] = gaps
        if gaps and gaps != state.get("last_gaps"):
            notify_fn(c, "DNS watch: denylist gap", f"{len(gaps)} tracked endpoint(s) of {c['family_label']} are not "
                      f"on the Pi-hole denylist: {', '.join(gaps)}", 5)
        state["last_gaps"] = gaps

    since = float(state.get("last_ts", 0))
    rows = queries(c, since)
    if "seen" not in state:  # first run: learn what this device already resolves, alert nothing
        state["seen"] = sorted({d for _, d, _ in rows})
        marks = [t for t, d, _ in rows if d in c["marker_domains"]]
        if marks:
            state["last_marker_ts"] = marks[-1]
        state["last_ts"] = max([since] + [t for t, _, _ in rows])
        sf.parent.mkdir(parents=True, exist_ok=True)
        sf.write_text(json.dumps(state, indent=1))
        return report
    seen = set(state["seen"])

    # 4. blocked lookups of the watched names
    hits = state.setdefault("blocked_hits", {})
    for t, d, s in rows:
        if s in BLOCKED_STATUS and under(d, c["watched_suffix"]):
            h = hits.setdefault(d, {"count": 0, "first": t, "last": t})
            h["count"] += 1
            h["last"] = t

    # 2. reconnect windows from the marker names
    marks, prev = [], state.get("last_marker_ts")
    for t, d, _ in rows:
        if d in c["marker_domains"]:
            if prev is None or t - prev >= c["reconnect_gap_min"] * 60:
                marks.append(t)
            prev = t
    if prev is not None:
        state["last_marker_ts"] = prev
    windows = [w for w in state.get("windows", []) if now - w <= 3600] + marks
    state["windows"] = windows

    # 3. classify answered names in a burst
    for t, d, s in rows:
        in_burst = any(abs(t - w) <= c["burst_window_s"] for w in windows)
        if s in BLOCKED_STATUS:
            seen.add(d)
            continue
        if in_burst and under(d, c["watched_suffix"]):
            kind = classify(c, d, chain_fn)
            if kind == "NON-STANDARD" and d not in report["nonstandard"]:
                report["nonstandard"].append(d)
            elif kind == "operator-allowed" and d not in report["allowed_seen"]:
                report["allowed_seen"].append(d)
        if d not in seen:
            (report["novel_in_burst"] if in_burst else report["novel_elsewhere"]).append(d)
            seen.add(d)
    if report["nonstandard"]:
        notify_fn(c, "DNS watch: non-standard routing in a burst", f"{c['family_label']}: answered names whose CNAME "
                  f"chain leaves the known targets: {', '.join(report['nonstandard'])}", 5)
    if report["novel_in_burst"]:
        notify_fn(c, "DNS watch: new name in a burst", f"{c['family_label']}: first-seen names during a reconnect burst "
                  f"(the app behind the burst is not established): {', '.join(report['novel_in_burst'])}", 4)
    if report["novel_elsewhere"]:
        print(f"dns-endpoint-watch: new names outside any burst (informational): {len(report['novel_elsewhere'])}")
    state["seen"] = sorted(seen)
    state["last_ts"] = max([since] + [t for t, _, _ in rows])
    sf.parent.mkdir(parents=True, exist_ok=True)
    sf.write_text(json.dumps(state, indent=1))
    return report


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in ("run", "check-config"):
        print(__doc__, file=sys.stderr)
        return 2
    try:
        c = load_config()
    except ConfigError as e:
        print(f"dns-endpoint-watch: config: {e}", file=sys.stderr)
        return 1
    if argv[0] == "check-config":
        print(f"watching {c['client_ip']} for *.{c['watched_suffix']} ({c['family_label']}); "
              + ", ".join(f"{k} {len(c[k])}" for k in LIST_KEYS))
        return 0
    run(c)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
