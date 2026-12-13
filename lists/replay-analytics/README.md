# Replay and analytics SDK endpoints (opt-in)

Exact domains for session replay, real-user monitoring, product analytics and engagement SDKs. This reference
deployment's own resolver measured these as **getting through**: they were answered, not already blocked by the
subscribed adlists, during 2026-11-12 to 2026-12-12. It blocks them.

**Opt-in.** This list is never part of the default install, of `lists/deny-exact.txt`, or of `--lists main`. The
reference deployment keeps these entries out of its weekly main-list export (its exclude file), so they live only
here.

## Why a resolver list for this

Session-replay and analytics SDKs record what a person does inside an app or page: taps, scrolls, keystrokes,
screens. They send it to a third party. Your own resolver is the one layer that measures the exposure directly:
- it sees which of these services your devices actually contact, and how often;
- it can refuse the lookup before the SDK loads or uploads.

## Files

| file | what |
|---|---|
| `replay-analytics.txt` | one domain per line (with a `#` header); Pi-hole reads it as a domain list |
| `replay-analytics.json` | each entry's vendor, category (`session-replay`, `rum`, `experiment`, `engagement`), what it does, and the measured answered lookups in the evidence window |
| `LICENSE-DATA` | CC0 1.0 for the list data |

## Import

Exact denylist entries, tagged so you can find them again:

```
grep -v '^#' lists/replay-analytics/replay-analytics.txt | xargs -r sudo pihole deny --comment replay-analytics
sudo pihole reloaddns
```

To undo, run the same with `pihole deny remove`.

## What was left out, and why

Some measured services also got through. They are **not** listed here, because blocking them is known to break
things. The reference deployment watches them first:
- **feature-flag services:** some apps wait on them at start;
- **deep-link services:** shared and marketing links stop opening the app;
- **cookie-consent services:** consent banners on websites fail to load.

An entry moves into this list only after a watch period shows nothing breaks.

## Maintenance

- Maintainer: the operator.
- Proposals and evidence go in pull requests or issues. No CI.
- Each entry carries the measurement that put it here.
- Nothing is added on vendor reputation alone.
