# Importing the lists

Nothing is imported unless you name it. Every import is additive: it never removes or changes an entry you
already have.

```
bash scripts/import-lists.sh --lists main                       # dry run: what each main list would add
bash scripts/import-lists.sh --lists deny-exact,adlists --commands   # the exact commands --apply would run
sudo bash scripts/import-lists.sh --lists deny-exact,adlists --apply
```

| list | what `--apply` runs |
|---|---|
| `deny-exact`, `allow-exact` | `pihole deny` / `pihole allow`, 100 names per call, each with an `imported:` comment |
| `deny-regex`, `allow-regex` | `pihole --regex` / `pihole --allow-regex` |
| `adlists` | adds each URL to `gravity.db` (`scripts/import-lists-adlist.py`), then `pihole -g` |
| `doh-ip4`, `doh-ip6` | `nft add element inet <table> doh_ip4|doh_ip6 { ... }` (default table `ctdc_dnslock`, `--nft-table`) |

The dry run reads your `gravity.db` read-only to show only what is new. Without read access it counts every entry as
new. Every line of every file is validated; nothing in a list is sourced or evaluated.

**The DNS lock sets** are re-rendered by `config/dns-lock/apply.sh --refresh` from its own sources, so imported
addresses last until the next refresh. To keep an IPv6 address for good, add it to
`config/dns-lock/doh_ip6_known.txt` from the provider's own documentation.

## Replay and analytics SDK list

Read `replay-analytics/README.md` first. It is opt-in and never part of `--lists main`. Import it with
`pihole deny` as shown there.

## Gig-app lists

Read `gig-apps/README.md` first. These lists are never part of `--lists main`.

```
bash scripts/import-lists.sh --gig-apps all                     # AUDIT: how often each name was looked up; adds nothing
sudo bash scripts/import-lists.sh --gig-apps all --gig-enforce --apply
```

- `--gig-enforce` imports only entries at the `listed` status by default (`--gig-status` widens it). An entry whose
  breakage is `breaks:*` is never imported, with any flag.
- `--gig-only-existing PLATFORM,...` imports, for those platforms, only entries you already have. Use it while you
  run a before/after trial on one platform, so the trial has one variable.
- An exact allow in Pi-hole always beats a deny, so a name you allowed on purpose stays allowed.
