# Gig-app telemetry lists (opt-in)

> **Driver safety first. Read this before you import anything.**
> Gig-platform apps (rideshare, delivery, shopping) depend on network calls to show offers, navigate, report your
> location and pay you. Blocking the wrong name can quietly cost you offers or break a trip. A platform may also
> treat blocking as tampering and deactivate your account.
> - **Import these lists in AUDIT mode first.** Audit mode watches and logs; it doesn't block.
> - **Block at your own risk,** and only entries in the `listed` tier.
> - **Never block anything labelled `breaks:*`.**
> - **If anything misbehaves, stop blocking at once.**

This folder is a separate, **opt-in** part of the repo. It is never included in the default lists or in "import
everything". You choose it explicitly (`--gig-apps` in the import tool).

## What's here

| Path | What it is |
|---|---|
| `data/<platform>.json` | the source of truth: one file per platform, every entry with its evidence |
| `<platform>.txt` | generated per platform: `# [deny-exact]` and `# [deny-regex]` sections, one entry per line with its status, breakage and category |
| `gig-apps-combined.txt` | generated: every platform in one file |
| `gig-apps.json` | generated: the one machine-readable import file for all gig apps (`default_mode: audit`, plus `enforce_eligible` per platform) |
| `tools/gigl.py` | validate, build, `record-dns` evidence, status counts (Python standard library only) |
| `CONTRIBUTING.md`, `SCHEMA.md`, `SOURCES.md` | how to add an entry with proof, the entry format, credits |
| `github/` | the issue form and PR template (copy into `.github/` on a forge that uses them) |

Platforms with files today: Uber, Lyft, DoorDash, Instacart, Grubhub, Amazon Flex, Walmart Spark, Shipt. A
platform with no entries yet is an invitation to contribute.

## Listed now: Uber (6 names, verified and listed)

These six are on the `listed` tier on the maintainer's own evidence and attestation: blocked on the maintainer's
own network while actively driving, proven over at least 3 months and as far back as 7 months in various periods,
without breaking the Uber Driver app (statement of 2026-12-11).

| Name | First seen | Note |
|---|---|---|
| `fpfcpn2u.uber.com` | 2026-08-12 | |
| `ak04a6qc.uber.com` | 2026-08-12 | |
| `driver.android.mobile-config.uber.com` | 2026-08-15 | |
| `pusher.uber.com` | 2026-08-19 | |
| `vehicles.uber.com` | 2026-09-04 | an allow before/after trial began 2026-12-11 on the maintainer's network: a measurement, not a breakage finding |
| `cn-geo1.uber.com` | 2026-09-10 | |

They run on the resolver setup described in The Executive Standard's
[One Resolver, Everywhere](https://executivestandard.csexecutiveservices.com/p/one-resolver-everywherehtml).
The publication's [Uber Series](https://executivestandard.csexecutiveservices.com/p/uber-series-catch-uphtml) is
written from the driver's seat. Neither post names these endpoints; this list is where they're published.

Your app version, platform settings and account may differ. Audit first even for listed names.

## How an entry earns its place

Every entry starts as `proposed` and moves up only with evidence. `tools/gigl.py validate` refuses an entry whose
claimed tier is higher than its evidence supports.

| Tier | Needs |
|---|---|
| `proposed` | at least one piece of evidence (no proof, no entry) |
| `corroborated` | two independent reporters, or one public source with a link and its license |
| `verified` | a maintainer's own observation, or two independent people reproducing it |
| `listed` | verified, the maintainer's sign-off (`listed_by`, `listed_on`), and breakage not `breaks:*` |
| `delisted` | a reason, and it's kept for the record. Delisted entries are never shipped. |

Maintainers can also validate after the fact. Anyone can re-check an entry, add a reproduction, or record what the
name resolves to with `tools/gigl.py record-dns <domain>`, run from a network that doesn't block it.

## Using it

1. **Audit.** Import with the main import tool and `--gig-apps`. The default mode is audit: the names are watched
   in your Pi-hole query log and nothing is blocked. Drive normally for a while, and note how often each name is
   asked for and whether anything breaks.
2. **Decide.** `gig-apps.json` lists each platform's `enforce_eligible` names: listed, and not labelled as breaking
   anything. Those are the only names the tool will offer to block.
3. **Report back.** What you saw, the app and its version, and whether anything broke, as an issue or PR (see
   `CONTRIBUTING.md`). That's how the lists keep up across platforms no single maintainer drives for.

## Who maintains it

One maintainer: the operator of this repo is the only person who can list an entry. `tools/gigl.py` holds that id
(`MAINTAINER`) and `validate` refuses any other `listed_by`. Everyone else contributes through pull requests or
issues (see `CONTRIBUTING.md`). Before merging, the maintainer runs `python3 lists/gig-apps/tools/gigl.py validate`
and the tests locally, then `gigl.py build`. No automated CI is involved.

## License

The list data (`data/` and the generated lists) is **CC0-1.0**, public domain (`LICENSE-DATA`). The tools are
**MIT** (`tools/LICENSE`). See `LICENSE`. Public sources are credited in `SOURCES.md` and on each entry, by
choice; only the facts (domain names) are taken, with citation.
