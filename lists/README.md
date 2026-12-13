# Lists

Two opt-in list sets. A plain install of this repository imports **no lists at all**: it installs the mechanics, and
you choose your own lists or import these.

| set | what | import |
|---|---|---|
| **Main lists** (this folder) | Pi-hole denylist and allowlist (exact and regex), the blocklist subscriptions, and the encrypted-DNS resolver addresses the DNS lock blocks (IPv4 and IPv6) | `scripts/import-lists.sh --lists main` (or name single lists) |
| **Gig-app lists** (`gig-apps/`) | telemetry and tracking names used by gig-work apps, with evidence and status tiers | `scripts/import-lists.sh --gig-apps all` (or name platforms): audit only unless you add `--gig-enforce` |
| **Replay and analytics SDKs** (`replay-analytics/`) | session-replay, monitoring, analytics and engagement endpoints this resolver measured getting through | `grep -v '^#' lists/replay-analytics/replay-analytics.txt \| xargs -r sudo pihole deny --comment replay-analytics` (opt-in; see its README) |

These are the **reference implementation**: the lists our own production resolver runs, and the setup
*The Executive Standard* describes in
[One Resolver Everywhere](https://executivestandard.csexecutiveservices.com/p/one-resolver-everywherehtml).

## Files

| file | contents |
|---|---|
| `deny-exact.txt` | exact names on the denylist (Pi-hole domainlist type 1) |
| `deny-regex.txt` | denylist patterns (type 3) |
| `allow-exact.txt` | exact names on the allowlist (type 0) |
| `allow-regex.txt` | allowlist patterns (type 2) |
| `adlists.txt` | blocklist subscription URLs |
| `doh-ip4.txt`, `doh-ip6.txt` | public DNS-over-HTTPS resolver addresses the DNS lock blocks |
| `lists.json` | all of the above in one file, with counts and the export stamp |
| `CHANGES.md` | what changed since the previous export |

Each `.txt` file starts with `#` header lines (`generated-at`, `entries`); every other line is one entry.

## Where they come from

`scripts/export-lists.py` reads a live Pi-hole's `gravity.db` (read-only) and the DNS lock's nft sets. It leaves out
anything that would identify the network it came from:

- local and private names (`*.lan`, `*.local`, `*.home.arpa`, `*.internal`, tailnet names);
- private, CGNAT, loopback and documentation addresses;
- blocklist URLs that carry a user, password or query string, or point at a private host;
- every name in the exporter's own untracked exclude file, and the deployment names in `scripts/forbidden_names.py`.

Gig-app entries never land in the main lists. The exporter routes them to the gig-app data (`gig-apps/`), and that
subtree's own tool validates and builds its files.

## Weekly updates

`corporatetraveldc-dns-lists-export.timer` runs the export every Sunday at 07:30 UTC, after the DNS lock's resolver
list refresh. It never runs on a metered uplink, and it waits for the load gate. When the live lists differ from what
the repository holds, it does three things:

1. It writes a patch of just the changed list files against the current HEAD, with its sha256 pinned.
2. It writes a dated relay that lands the patch through the owner's own signed, guarded process.
3. It sends **one** nudge (ntfy and a short note) with the counts and the exact command to run.

The job never signs, commits or pushes. A narrow, separately provisioned push of `lists/` only is described in
`config/lists-export/export.conf.example`; it is off by default. See `IMPORT.md` to use the lists.

**Licences in this folder:**
- `doh-ip4.txt` comes from HaGeZi's DoH IP list (`ips/doh.txt`) and stays **GPL-3.0**. See `NOTICE-doh-ip4.md` and
  `LICENSE-GPL-3.0.txt`.
- `doh-ip6.txt` is the addresses public resolvers publish themselves (`config/dns-lock/doh_ip6_known.txt`). It is MIT.
- `gig-apps/` and `replay-analytics/` data are CC0 (their own `LICENSE-DATA`).
- Everything else is MIT.
