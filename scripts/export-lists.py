#!/usr/bin/env python3
"""scripts/export-lists.py -- export a live Pi-hole's lists and the DNS lock's encrypted-DNS address sets into
lists/, so someone else can import them (scripts/import-lists.sh) instead of building their own.

Reads, never writes, the live system:
  - gravity.db: domainlist (enabled entries; type 0 allow exact, 1 deny exact, 2 allow regex, 3 deny regex) and adlist
    (enabled subscriptions; type 0 block, 1 allow where the column exists). Opened read-only.
  - the DNS lock's nft sets doh_ip4 / doh_ip6 (`nft -j list set inet TABLE SET`), or JSON files with the same content.

Gig-app entries are ROUTED, not dropped, and never reach the default lists: an entry that is one of a platform's
entries in the gig-app data (lists/gig-apps/data/<platform>.json), or sits under the same vendor-named registrable
domain as one, is written to gig-observations.json in the output directory (not a list file: the weekly job merges
it into the gig-app data and rebuilds the subtree with its own tool, lists/gig-apps/tools/gigl.py). First seen comes
from --gig-meta or the entry's date_added. A vendor-named entry that matches no platform is left out.

Leaves out, and never names in the output (counts only; --show-excluded prints the names to the terminal for the
person running the export to confirm):
  - every entry carrying a name in scripts/forbidden_names.py DEPLOYMENT_TOKENS (personal and deployment names);
  - local and private names: *.ts.net, *.local, *.lan, *.home.arpa, *.internal, *.localdomain, *.localhost, *.arpa;
  - adlist URLs that are not plain http(s) to a public host, or that carry a user, password or query string;
  - addresses that are not global (private, CGNAT, loopback, link-local, ULA, documentation);
  - anything matched by the exclude file (default /etc/pihole-lists-export/exclude.conf, never tracked):
        suffix NAME      the name and everything under it
        exact NAME       that one entry
        token WORD       any entry containing WORD as a label or word
        net CIDR         addresses inside CIDR

Drift: with --previous DIR (the repo's current lists/) it writes CHANGES.md (added and removed per list) and keeps
the previous generated-at stamp when nothing changed, so a rerun produces identical files. A list that shrinks by more
than --max-drop (default 0.5) of its previous size refuses the export unless --allow-shrink.

  export-lists.py --gravity /etc/pihole/gravity.db --nft-table ctdc_dnslock --out DIR --previous lists/
  export-lists.py --gravity fixture.db --nft-json4 a.json --nft-json6 b.json --out DIR      (tests)
  --gig-data DIR        (default: lists/gig-apps/data beside this script's repo)
  --gig-meta FILE       {"name": {"discovered": "YYYY-MM-DD", "kind": "..."}} from your own watch (optional)
"""
from __future__ import annotations

import argparse
import datetime as dt
import ipaddress
import json
import re
import sqlite3
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True  # never leave __pycache__ in config/dns-lock (its tests check that folder's files)
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "config" / "dns-lock"))
import forbidden_names  # noqa: E402
import doh_list  # noqa: E402

DOMAIN_LISTS = {0: "allow-exact", 1: "deny-exact", 2: "allow-regex", 3: "deny-regex"}
LISTS = ("deny-exact", "deny-regex", "allow-exact", "allow-regex", "adlists", "doh-ip4", "doh-ip6")
LOCAL_SUFFIXES = ("ts.net", "local", "lan", "home.arpa", "internal", "localdomain", "localhost", "arpa")
DOMAIN_RE = re.compile(r"^[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?)+$")
DEFAULT_EXCLUDE = Path("/etc/pihole-lists-export/exclude.conf")
TITLES = {
    "deny-exact": "Pi-hole denylist, exact domains (domainlist type 1)",
    "deny-regex": "Pi-hole denylist, regex patterns (domainlist type 3)",
    "allow-exact": "Pi-hole allowlist, exact domains (domainlist type 0)",
    "allow-regex": "Pi-hole allowlist, regex patterns (domainlist type 2)",
    "adlists": "Pi-hole blocklist subscriptions (adlist URLs, block type)",
    "doh-ip4": "Encrypted-DNS resolver addresses, IPv4 (DNS lock set doh_ip4)",
    "doh-ip6": "Encrypted-DNS resolver addresses, IPv6 (DNS lock set doh_ip6)",
}


class Excluder:
    def __init__(self, path: Path | None):
        self.suffix: set[str] = set()
        self.exact: set[str] = set()
        self.token: set[str] = set()
        self.nets: list = []
        if path and path.is_file():
            for n, line in enumerate(path.read_text().splitlines(), 1):
                line = line.split("#", 1)[0].strip()
                if not line:
                    continue
                kind, _, val = line.partition(" ")
                val = val.strip().lower().rstrip(".")
                if kind == "suffix" and val:
                    self.suffix.add(val)
                elif kind == "exact" and val:
                    self.exact.add(val)
                elif kind == "token" and val:
                    self.token.add(val)
                elif kind == "net" and val:
                    self.nets.append(ipaddress.ip_network(val, strict=False))
                else:
                    raise SystemExit(f"export-lists: {path} line {n}: expected 'suffix|exact|token|net VALUE'")

    def _under(self, name: str, suffixes) -> bool:
        return any(name == s or name.endswith("." + s) for s in suffixes)

    def text(self, entry: str) -> bool:
        """True when a domain, regex or URL must be left out."""
        e = entry.lower()
        if forbidden_names.hits(e, forbidden_names.DEPLOYMENT_TOKENS):
            return True
        toks = forbidden_names.tokens(e)
        if toks & self.token or e in self.exact:
            return True
        # a regex is checked on its de-escaped text, so ^(.+\.)?name\.lan$ is caught like name.lan
        plain = re.sub(r"\\(.)", r"\1", e).strip("^$")
        for name in {e, plain}:
            if self._under(name, LOCAL_SUFFIXES) or self._under(name, self.suffix):
                return True
        return False

    def addr(self, entry: str) -> bool:
        net = ipaddress.ip_network(entry, strict=False)
        return (not net.is_global) or any(net.version == x.version and net.subnet_of(x) for x in self.nets)

    def url(self, address: str) -> bool:
        try:
            u = urlsplit(address.strip())
        except ValueError:
            return True
        if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password or u.query:
            return True
        try:
            if not ipaddress.ip_address(u.hostname).is_global:
                return True
        except ValueError:
            pass
        return self.text(u.hostname) or self.text(address)


def load_platforms(data_dir: Path | None) -> dict[str, dict[str, set[str]]]:
    """{platform: {"names": its entry domains/patterns, "domains": its vendor-named registrable domains}} from the
    gig-app data files. Only a registrable domain that carries a vendor name routes by suffix, so a platform's entry
    on a shared third-party service never pulls that service's other names in."""
    out: dict[str, dict[str, set[str]]] = {}
    if not data_dir or not data_dir.is_dir():
        return out
    for f in sorted(data_dir.glob("*.json")):
        slug = f.stem
        if not re.fullmatch(r"[a-z0-9-]{1,32}", slug):
            continue
        doc = json.loads(f.read_text())
        names, doms = set(), set()
        for e in doc.get("entries", []):
            d = str(e.get("domain", "")).lower()
            names.add(d)
            if e.get("match", "exact") == "exact" and DOMAIN_RE.match(d):
                reg = ".".join(d.split(".")[-2:])
                if forbidden_names.hits(reg):
                    doms.add(reg)
        out[slug] = {"names": names, "domains": doms}
    return out


def platform_of(entry: str, platforms: dict[str, dict[str, set[str]]]) -> str | None:
    e = entry.lower()
    plain = re.sub(r"\\(.)", r"\1", e)
    for slug, p in platforms.items():
        if e in p["names"]:
            return slug
    for slug, p in platforms.items():
        for d in p["domains"]:
            if e == d or e.endswith("." + d) or re.search(r"(^|[^a-z0-9-])" + re.escape(d) + r"([^a-z0-9.-]|$)", plain):
                return slug
    return None


def read_gravity(db: Path):
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        doms = {name: [] for name in DOMAIN_LISTS.values()}
        dcols = {r[1] for r in con.execute("PRAGMA table_info(domainlist)")}
        q = "SELECT type, domain, " + ("date_added" if "date_added" in dcols else "NULL") + \
            " FROM domainlist WHERE enabled = 1"
        for typ, domain, added in con.execute(q):
            if typ in DOMAIN_LISTS and domain:
                doms[DOMAIN_LISTS[typ]].append((str(domain).strip(), added))
        cols = {r[1] for r in con.execute("PRAGMA table_info(adlist)")}
        q = "SELECT address, type FROM adlist WHERE enabled = 1" if "type" in cols else \
            "SELECT address, 0 FROM adlist WHERE enabled = 1"
        ads = {"block": [], "allow": []}
        for address, typ in con.execute(q):
            if address:
                ads["allow" if typ == 1 else "block"].append(str(address).strip())
        return doms, ads
    finally:
        con.close()


def read_set(fam: int, json_file: Path | None, table: str | None) -> list[str]:
    if json_file:
        text = json_file.read_text()
    elif table:
        text = subprocess.run(["nft", "-j", "list", "set", "inet", table, f"doh_ip{fam}"],
                              capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL).stdout
    else:
        return []
    return doh_list.from_nft_json(text, fam)


def _day(added, meta: dict) -> str | None:
    if meta.get("discovered"):
        return str(meta["discovered"])[:10]
    try:
        return dt.datetime.fromtimestamp(int(added), dt.timezone.utc).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OSError):
        return None


def collect(args) -> tuple[dict[str, list[str]], dict[str, list[str]], dict]:
    ex = Excluder(args.exclude)
    doms, ads = read_gravity(args.gravity)
    platforms = load_platforms(args.gig_data)
    meta = json.loads(args.gig_meta.read_text()) if args.gig_meta and args.gig_meta.is_file() else {}
    out: dict[str, list[str]] = {}
    gig: dict[str, dict[str, dict]] = {}
    dropped: dict[str, list[str]] = {k: [] for k in LISTS}
    for name, entries in doms.items():
        keep = []
        for e, added in entries:
            exact = name.endswith("exact")
            v = e.lower() if exact else e
            if exact and not DOMAIN_RE.match(v):
                dropped[name].append(e)
            elif ex.text(e):
                dropped[name].append(e)
            elif (slug := platform_of(v, platforms)) is not None:
                m = meta.get(v) or {}
                gig.setdefault(slug, {})[f"{name} {v}"] = {
                    "domain": v, "match": "exact" if exact else "regex", "list": name, "first_seen": _day(added, m),
                    **({"discovery": str(m["kind"])} if m.get("kind") else {})}
            elif forbidden_names.hits(v):
                dropped[name].append(e)
            else:
                keep.append(v)
        out[name] = sorted(set(keep))
    args._gig = {slug: [d[k] for k in sorted(d)] for slug, d in sorted(gig.items())}
    allow_ads = sorted({a for a in ads["allow"] if not ex.url(a)})
    out["adlists"] = sorted({a for a in ads["block"] if not ex.url(a)})
    dropped["adlists"] = [a for a in ads["block"] + ads["allow"] if ex.url(a)]
    for fam in (4, 6):
        name = f"doh-ip{fam}"
        vals = read_set(fam, getattr(args, f"nft_json{fam}"), args.nft_table)
        out[name] = sorted({v for v in vals if not ex.addr(v)}, key=_ipkey)
        dropped[name] = [v for v in vals if ex.addr(v)]
    for name, entries in out.items():  # belt and braces: no vendor or deployment name in the default lists
        for e in entries:
            if forbidden_names.hits(e) or forbidden_names.hits(e, forbidden_names.DEPLOYMENT_TOKENS):
                raise SystemExit(f"export-lists: REFUSED, an excluded name survived in {name}")
    return out, {"allow": allow_ads}, dropped


def _ipkey(v: str):
    n = ipaddress.ip_network(v, strict=False)
    return (n.version, int(n.network_address), n.prefixlen)


def read_previous(prev: Path | None) -> tuple[dict[str, list[str]], str | None]:
    if not prev or not (prev / "lists.json").is_file():
        return {}, None
    doc = json.loads((prev / "lists.json").read_text())
    old = {
        "deny-exact": doc.get("deny", {}).get("exact", []), "deny-regex": doc.get("deny", {}).get("regex", []),
        "allow-exact": doc.get("allow", {}).get("exact", []), "allow-regex": doc.get("allow", {}).get("regex", []),
        "adlists": doc.get("adlists", {}).get("block", []),
        "doh-ip4": doc.get("doh", {}).get("ip4", []), "doh-ip6": doc.get("doh", {}).get("ip6", []),
    }
    return old, doc.get("generated_at")


def write(out_dir: Path, lists: dict[str, list[str]], extra: dict, dropped: dict, stamp: str, changes: str) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in LISTS:
        body = [f"# {name}.txt -- {TITLES[name]}",
                "# Exported from a live Pi-hole by scripts/export-lists.py; import with scripts/import-lists.sh.",
                "# See lists/README.md and lists/IMPORT.md.",
                f"# generated-at: {stamp}", f"# entries: {len(lists[name])}"]
        (out_dir / f"{name}.txt").write_text("\n".join(body + lists[name]) + "\n")
    doc = {
        "format": 1,
        "generated_at": stamp,
        "generator": "scripts/export-lists.py",
        "deny": {"exact": lists["deny-exact"], "regex": lists["deny-regex"]},
        "allow": {"exact": lists["allow-exact"], "regex": lists["allow-regex"]},
        "adlists": {"block": lists["adlists"], "allow": extra["allow"]},
        "doh": {"ip4": lists["doh-ip4"], "ip6": lists["doh-ip6"]},
        "counts": {name: len(lists[name]) for name in LISTS},
        "excluded_counts": {name: len(dropped[name]) for name in LISTS},
    }
    (out_dir / "lists.json").write_text(json.dumps(doc, indent=1, sort_keys=False) + "\n")
    (out_dir / "CHANGES.md").write_text(changes)


def write_gig(out_dir: Path, gig: dict[str, list[dict]]) -> None:
    """gig-observations.json: this network's own gig-app entries by platform, for the weekly job to merge into the
    gig-app data with that subtree's tool. Not a list file; never copied into a repository as is."""
    (out_dir / "gig-observations.json").write_text(json.dumps(gig, indent=1, sort_keys=True) + "\n")


def drift(old: dict[str, list[str]], new: dict[str, list[str]], stamp: str, had_previous: bool) -> tuple[str, bool]:
    lines = [f"# Changes in the exported lists ({stamp})", ""]
    if not had_previous:
        lines += ["First export: nothing to compare with.", ""]
    changed = False
    for name in LISTS:
        a, b = set(old.get(name, [])), set(new[name])
        add, rem = sorted(b - a), sorted(a - b)
        changed |= bool(add or rem)
        lines.append(f"- **{name}**: {len(b)} entries, +{len(add)} -{len(rem)}")
        if had_previous:
            lines += [f"  - added `{x}`" for x in add[:200]] + [f"  - removed `{x}`" for x in rem[:200]]
            if len(add) > 200 or len(rem) > 200:
                lines.append("  - (more than 200; compare the files)")
    return "\n".join(lines) + "\n", changed


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    p.add_argument("--gravity", type=Path, default=Path("/etc/pihole/gravity.db"))
    p.add_argument("--nft-table", help="read doh_ip4/doh_ip6 from this inet table (e.g. ctdc_dnslock)")
    p.add_argument("--nft-json4", type=Path)
    p.add_argument("--nft-json6", type=Path)
    p.add_argument("--exclude", type=Path, default=DEFAULT_EXCLUDE)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--previous", type=Path)
    p.add_argument("--max-drop", type=float, default=0.5)
    p.add_argument("--allow-shrink", action="store_true")
    p.add_argument("--show-excluded", action="store_true", help="print the excluded names (terminal only)")
    p.add_argument("--gig-data", type=Path, default=HERE.parent / "lists" / "gig-apps" / "data")
    p.add_argument("--gig-meta", type=Path)
    p.add_argument("--now", help=argparse.SUPPRESS)
    args = p.parse_args(argv)

    lists, extra, dropped = collect(args)
    old, old_stamp = read_previous(args.previous)
    for name in LISTS:
        before, after = len(old.get(name, [])), len(lists[name])
        if before >= 10 and after < before * (1 - args.max_drop) and not args.allow_shrink:
            raise SystemExit(f"export-lists: REFUSED, {name} shrank from {before} to {after} entries "
                             f"(more than {args.max_drop:.0%}); check the live lists, or rerun with --allow-shrink")
    stamp = args.now or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    _, changed = drift(old, lists, stamp, bool(old))
    if old and not changed and old_stamp:
        stamp = old_stamp
    changes, _ = drift(old, lists, stamp, bool(old))
    write(args.out, lists, extra, dropped, stamp, changes)
    write_gig(args.out, args._gig)
    for name in LISTS:
        print(f"   {name:12} {len(lists[name]):6} entries   {len(dropped[name]):4} left out")
    for slug, entries in args._gig.items():
        print(f"   gig-apps/{slug:12} {len(entries):4} own observations (opt-in list, not in the defaults)")
    print(f"   {'changed' if changed or not old else 'unchanged'} since the previous export; generated-at {stamp}")
    if args.show_excluded:
        for name in LISTS:
            for e in sorted(set(dropped[name])):
                print(f"   left out of {name}: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
