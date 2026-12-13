# Contributing a gig-app endpoint

Thank you. This list stays useful only with people on platforms the maintainers don't drive for. One rule shapes
everything below: **no proof, no entry, and no personal data, ever.**

## What to send

**Every contribution arrives as a pull request or an issue:** the "New gig-app endpoint" issue form, or a PR that
edits `data/<platform>.json`. There is one maintainer (the operator), who reviews, merges and alone can mark an
entry `listed`. Each entry needs:

- **The domain** (or a regex, marked `"match": "regex"`), the **platform** and a **category**: telemetry,
  analytics, ads, crash-reporting, attribution or unknown.
- **Breakage:**
  - `safe-to-block-tested` if you blocked it while working and nothing broke (say for how long, under `notes`);
  - `breaks:<what>` if blocking it broke something, for example `breaks:offers`;
  - otherwise `unknown`.
- **Evidence:** at least one item, each with a `date`, the **app and its version**, the OS, and the **method**,
  meaning how you saw it (your resolver's query log, a published list, a research paper, a tracker report).
  - **A public source:** give the `url` and that source's `license`. Facts like domain names may be cited; don't
    copy anyone's list wholesale.

## Never include

- account, driver, rider, courier or shopper IDs; emails; phone numbers;
- GPS coordinates, addresses or any location;
- device IDs (IMEI, advertising ID, serial numbers);
- tokens, keys, cookies or session values;
- your own or anyone's IP addresses. The only addresses allowed are in `dns-record` evidence, and they must be
  public;
- screenshots of trips, earnings or the map.

`tools/gigl.py validate` refuses most of these automatically. The maintainers check the rest by hand.

## How it's checked

- **The maintainer runs `python3 lists/gig-apps/tools/gigl.py validate` and the tests locally before merging.**
  There is no automated CI. The check covers the schema, duplicates across platforms, the privacy scrub, the rule
  that a claimed tier never exceeds what its evidence supports, and that only the maintainer is `listed_by`.
  You can run the same command before you open a PR.
- **A maintainer may record the name's DNS at review time** with `gigl.py record-dns`, from a network that doesn't
  block it, as extra evidence.
- **Tiers move up with evidence:** see the table in `README.md`. A second independent report or reproduction,
  from you or anyone, is the most useful thing you can add to an existing entry.
- **Releases:** after merging, the maintainer rebuilds the generated files with `gigl.py build`. Signing releases is
  the maintainer's own process; this folder holds no keys.

## Be careful

Report what you saw, not what you suspect. A name that "looks like tracking" can carry offers or navigation. If you
aren't sure, label it `unknown` and say so.
